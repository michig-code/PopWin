"""Live-Gespräch: flüssiges Hin und Her mit Stimme, unterbrechbar, Werkzeuge wie im Text-Chat.

Nova nimmt den Live-Dienst des gewählten Anbieters: OpenAI Realtime, Grok Realtime, sonst Gemini Live (braucht den
Gemini-Key). Ein weiterer Anbieter ist eine weitere Unterklasse von LiveTalk; LIVE sagt, wer welche nimmt.

Werkzeuge laufen über core.nova.agent.Agent.use_tool: dieselben Freigaben, Schritt-Karten und Aufgabenlisten wie im
Text-Chat. Die Ereignisse kommen als Signal `event(art, daten)` heraus; VoiceHub reicht sie an ctx.nova weiter.

Mikrofon: offen, solange Nova zuhört. Während Nova spricht, bleibt es offen, damit man sie unterbrechen kann, außer es
ist ein Bluetooth-Headset (das fiele sonst in den Telefon-Modus) oder nova.live_interrupt ist aus. Taste halten oder
der Knopf unterbrechen Nova immer. Kommt nach Novas Antwort eine Weile nichts mehr, ist das Gespräch vorbei.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import threading
import time

from PySide6.QtCore import QThread, Signal

from core.nova.voice import voices
from core.nova.voice.audio import Microphone, Speaker

log = logging.getLogger(__name__)

GEMINI_RATE_IN, OPENAI_RATE = 16000, 24000
CONTEXT_MESSAGES = 16  # so viel vom Text-Chat kennt Nova im Gespräch
IDLE_SECONDS = 10  # so lange wartet Nova nach ihrer Antwort auf eine neue Frage
FIRST_WORD_SECONDS = 8  # so lange wartet das offene Mikro auf das erste Wort
TALK_LIMIT = 60  # Sekunden am Stück, die eine Frage höchstens dauert
VOICE_LEVEL = 0.05  # ab diesem Pegel (0..1) zählt das Mikro als „jemand spricht“
VOICE_RULE = "\n\nDu sprichst gerade mit dem Host. Antworte kurz und natürlich, wie im Gespräch."
LIVE_DEFAULT_MODEL = "gemini-3.8-live"
LIVE_FALLBACK_MODEL = "gemini-3.1-flash-live-preview"
OPENAI_URL = "wss://api.openai.com/v1/realtime"
OPENAI_MODELS = ("gpt-realtime-2.1", "gpt-realtime-2", "gpt-realtime")  # developers.openai.com, Dezember 2026
OPENAI_TRANSCRIBE = "gpt-4o-mini-transcribe"
XAI_URL = "wss://api.grok.com/v1/realtime"
XAI_MODEL = "grok-voice-latest"  # docs.grok.com: zeigt auf grok-voice-3.0
FATAL_ERRORS = ("invalid_api_key", "model_not_found", "insufficient_quota", "session_expired")


def live_models(name: str | None) -> list[str]:
    """Reihenfolge der Versuche: das gewählte Gemini-Live-Modell, dann das bewährte alte."""
    if not name or "2.0-flash-live" in name or "2.5-flash-native" in name:
        name = LIVE_DEFAULT_MODEL
    return list(dict.fromkeys([name, LIVE_FALLBACK_MODEL]))


def text_turns(contents: list, limit: int = CONTEXT_MESSAGES) -> list[tuple[str, str]]:
    """(Rolle, Text) des lesbaren Teils vom Chat; halbe Werkzeug-Aufrufe brächten die Live-Verbindung durcheinander."""
    turns = []
    for content in contents[-limit:]:
        texts = [part.text for part in content.parts or [] if getattr(part, "text", None) and not getattr(part, "thought", False)]
        if texts:
            turns.append(("model" if content.role == "model" else "user", "\n".join(texts)))
    return turns


def voice_rule(style: str) -> str:
    return f"\n\nSTIMME: Sprich so: {style.strip()}." if (style or "").strip() else ""


class LiveTalk(QThread):
    """Ein Gespräch. Unterklassen schreiben nur _talk() für ihren Dienst."""
    heard = Signal(str)  # was Nova gerade vom Host verstanden hat, Stück für Stück
    stage = Signal(str)  # verbindet, hört zu, denkt nach, spricht
    listening = Signal(bool)
    text = Signal(str)  # Novas Antwort, mitgeschrieben
    failed = Signal(str)
    event = Signal(str, object)  # Agent-Ereignisse der Werkzeuge: step, approval, change, tasks
    turn_done = Signal()  # ein Wechsel ist vorbei: die nächste Nachricht bekommt eine neue Blase
    provider = ""

    def __init__(self, nova, key: str, contents: list, typed: str = ""):
        super().__init__(nova)
        from core.nova.agent import Agent
        self.nova = nova
        self.key = key
        self.contents = contents
        self.typed = typed  # getippt statt gesprochen: Nova antwortet trotzdem mit Stimme
        self.settings = dict(nova.settings() or {})
        self.answer = ""
        self.heard_text = ""
        self.exchanges: list[tuple[str, str]] = []  # (gesagt, Antwort) je Wechsel, für den Chat-Verlauf
        self._turn_heard = ""
        self._turn_answer = ""
        self._cancelled = threading.Event()
        self.stop_listening = threading.Event()
        self.interrupted = threading.Event()
        self.microphone: Microphone | None = None
        self.speaker: Speaker | None = None
        self.muted = False  # 🎤 im Gespräch ausgeschaltet
        self.turns: Turns | None = None
        self.agent = Agent(None, nova.toolset, nova.settings, on_event=lambda kind, data: self.event.emit(kind, data),
                           allowed_now=nova.allowed_now, tasks=nova.tasks)

    # --- Steuerung (Hauptthread) --------------------------------------------------------
    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    def cancel(self) -> None:
        """STOPP: sofort Schluss, auch mitten im Satz."""
        self._cancelled.set()
        self.agent.stop()
        if self.speaker is not None:
            self.speaker.flush()

    def resolve(self, number: int, allowed: bool, for_chat: bool = False) -> None:
        self.agent.resolve(number, allowed, for_chat)

    def set_muted(self, muted: bool) -> None:
        """Klick auf 🎤 im Gespräch: Mikro aus (Nova hört nichts mehr) oder wieder an. Stumm wartet das Gespräch,
        statt nach der Wartezeit zu enden; wieder an, beginnt die Wartezeit von vorn."""
        self.muted = bool(muted)
        if self.muted:
            self.close_mic()
        elif self.turns is not None:
            self.turns.needs_listen = True

    def finish_speaking(self) -> None:
        """Der Host sagt per Klick, dass er fertig ist; sonst merkt der Dienst das an der Pause."""
        self.stop_listening.set()

    def interrupt(self) -> None:
        """Nova verstummt, der Host ist dran (Taste halten, Klick auf den Orb)."""
        if self.speaker is not None:
            self.speaker.flush()
        self.interrupted.set()

    @property
    def level(self) -> float:
        """Wer gerade zu hören ist, der Host oder Nova: so stark reagiert der Orb."""
        speaker, microphone = self.speaker, self.microphone
        if speaker is not None and not speaker.idle():
            return speaker.level
        return microphone.level if microphone is not None and microphone.is_open else 0.0

    # --- Gemeinsames --------------------------------------------------------------------
    def run(self) -> None:
        try:
            asyncio.run(self._talk())
        except Exception as exc:
            if not self.cancelled:
                log.warning("Nova live (%s): %s", self.provider, str(exc)[:200])
                try:
                    from core.gemini_client import friendly_error
                    message = friendly_error(exc)
                except Exception:
                    message = str(exc)[:300]
                self.failed.emit(message)
        finally:
            if self.microphone is not None:
                self.microphone.close()
            if self.speaker is not None:
                self.chime("end")
                waited = time.monotonic()
                while not self.speaker.idle() and time.monotonic() - waited < 1.0:
                    time.sleep(0.05)
                self.speaker.close()
            self.listening.emit(False)

    async def _talk(self) -> None:  # pragma: no cover - je Anbieter
        raise NotImplementedError

    def system_prompt(self) -> str:
        return self.nova.system_prompt() + voice_rule(self.settings.get("voice_style", "")) + VOICE_RULE

    def context(self) -> list[tuple[str, str]]:
        return text_turns(self.contents[:-1] if self.typed else self.contents)

    def declarations(self) -> list[dict]:
        return self.nova.toolset.declarations(self.settings)

    def use_tool(self, call_id: str, name: str, args: dict) -> tuple[dict, bytes | None]:
        """Ein Werkzeug mit Freigabe und Karte; dazu ein Bildschirmfoto, falls es eins gemacht hat."""
        from core.nova.providers import Call
        result = self.agent.use_tool(Call(call_id, name, dict(args or {})))
        return result, self.nova.toolset.take_image()

    def barge_in(self) -> bool:
        microphone = self.microphone
        return bool(self.settings.get("live_interrupt", True)) and not (microphone is not None and microphone.bluetooth)

    def listen_after_answer(self) -> bool:
        return bool(self.settings.get("listen_after_answer", True))

    def idle_seconds(self) -> float:
        return float(self.settings.get("live_idle_seconds") or IDLE_SECONDS)

    def add_heard(self, text: str) -> None:
        if text:
            self.heard_text += text
            self._turn_heard += text
            self.heard.emit(text)

    def add_answer(self, text: str) -> None:
        if text:
            self.answer += text
            self._turn_answer += text
            self.text.emit(text)

    def end_turn(self) -> None:
        if self.answer and not self.answer.endswith("\n\n"):
            self.answer += "\n\n"
        if self.heard_text and not self.heard_text.endswith("\n"):
            self.heard_text += "\n"
        if self._turn_heard.strip() or self._turn_answer.strip():
            self.exchanges.append((self._turn_heard.strip(), self._turn_answer.strip()))
        self._turn_heard = self._turn_answer = ""
        self.turn_done.emit()

    def all_exchanges(self) -> list[tuple[str, str]]:
        """Alle Wechsel, dazu ein angefangener, falls das Gespräch mittendrin endet."""
        rest = [(self._turn_heard.strip(), self._turn_answer.strip())] \
            if self._turn_heard.strip() or self._turn_answer.strip() else []
        return [*self.exchanges, *rest]

    def chime(self, kind: str) -> None:
        """Kleiner Ton, wenn das Gespräch beginnt ("start") und endet ("end"); Einstellung nova.live_sounds."""
        if self.speaker is None or not self.settings.get("live_sounds", True):
            return
        with contextlib.suppress(Exception):
            from core.nova.voice.audio import chime
            self.speaker.play(chime(kind, self.speaker.rate))

    def open_mic(self) -> None:
        if self.muted:
            return
        if self.microphone is not None and not self.microphone.is_open:
            self.microphone.open()
            self.listening.emit(True)
            self.stage.emit("hört zu")

    def close_mic(self) -> None:
        if self.microphone is not None and self.microphone.is_open:
            self.microphone.close()
            self.listening.emit(False)


class Turns:
    """Wann das Gespräch weitergeht oder vorbei ist (ohne Ton testbar)."""

    def __init__(self, idle: float, first_word: float = FIRST_WORD_SECONDS, follow_up: bool = True):
        self.idle = idle
        self.first_word = first_word
        self.follow_up = follow_up  # nach der Antwort weiter zuhören (Einstellung nova.listen_after_answer)
        self.waiting_since: float | None = None
        self.answers = 0
        self.spoke = False
        self.needs_listen = True

    def ready(self, now: float) -> bool:
        """Nova ist fertig und still: ab jetzt zählt die Wartezeit. Wahr, wenn sie gerade erst zu zählen beginnt."""
        if not self.needs_listen:
            return False
        self.needs_listen, self.waiting_since, self.spoke = False, now, False
        return True

    def heard_voice(self, now: float) -> None:
        """Das Mikro hört jemanden reden, auch bevor der Dienst etwas mitschreibt: die Wartezeit beginnt neu.
        Sonst endet ein Gespräch, während man noch einen langen Satz sagt."""
        if self.waiting_since is not None:
            self.waiting_since = now

    def user_spoke(self) -> None:
        self.spoke = True
        self.waiting_since = None

    def answered(self) -> None:
        self.answers += 1
        self.needs_listen = True

    def done(self) -> bool:
        """Nova hat geantwortet und soll danach nicht weiter zuhören: das Gespräch endet, das Mikro bleibt zu."""
        return not self.follow_up and self.answers > 0

    def over(self, now: float) -> bool:
        """Vorbei: niemand sagt etwas. Vor der ersten Antwort zählt die kürzere Frist fürs erste Wort."""
        if self.waiting_since is None or self.spoke:
            return False
        limit = self.idle if self.answers else self.first_word
        return now - self.waiting_since > limit


class GeminiLive(LiveTalk):
    """Gemini Live (google-genai): Ton rein und raus, beides live mitgeschrieben."""
    provider = voices.GEMINI

    def _voice(self) -> str:
        provider, name = voices.chosen(self.settings)
        return name if provider == voices.GEMINI else voices.DEFAULTS[voices.GEMINI]

    def _config(self):
        from google.genai import types
        detection = types.AutomaticActivityDetection(
            disabled=False, silence_duration_ms=int(float(self.settings.get("listen_silence", 1.0)) * 1000),
            end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_HIGH)
        return types.LiveConnectConfig(
            response_modalities=[types.Modality.AUDIO], system_instruction=self.system_prompt(),
            speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=self._voice()))),
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            realtime_input_config=types.RealtimeInputConfig(automatic_activity_detection=detection),
            tools=self.declarations() or None)

    async def _connect(self, stack: contextlib.AsyncExitStack, client):
        """Verbindet mit dem ersten Live-Modell, das antwortet. So bleibt die Stimme, auch wenn ein Name nicht stimmt."""
        error: Exception | None = None
        for model in live_models(self.settings.get("live_model")):
            try:
                return await stack.enter_async_context(client.aio.live.connect(model=model, config=self._config()))
            except Exception as exc:
                log.info("Gemini Live mit %s nicht erreichbar: %s", model, str(exc)[:160])
                error = exc
        raise error or RuntimeError("Kein Live-Modell eingestellt")

    async def _talk(self) -> None:
        from google.genai import types
        from core.gemini_client import client_for
        loop = asyncio.get_running_loop()
        chunks: asyncio.Queue = asyncio.Queue()

        def on_chunk(chunk: bytes) -> None:
            with contextlib.suppress(RuntimeError):  # die Verbindung ist schon zu
                loop.call_soon_threadsafe(chunks.put_nowait, chunk)
        self.microphone = Microphone(on_chunk, GEMINI_RATE_IN, self.settings.get("wake_device", ""))
        speaker = self.speaker = Speaker(OPENAI_RATE)
        self.stage.emit("verbindet")
        async with contextlib.AsyncExitStack() as stack:
            session = await self._connect(stack, client_for(self.key))
            turns = [types.Content(role=role, parts=[types.Part(text=text)]) for role, text in self.context()]
            if self.typed:
                turns.append(types.Content(role="user", parts=[types.Part(text=self.typed)]))
                await session.send_client_content(turns=turns, turn_complete=True)
                self.stage.emit("denkt nach")
            elif turns:
                await session.send_client_content(turns=turns, turn_complete=False)
            sender = asyncio.create_task(self._send_audio(session, chunks))
            try:
                await self._loop(session, speaker, nova_turn=bool(self.typed))
            finally:
                sender.cancel()
            while not speaker.idle() and not self.cancelled:
                await asyncio.sleep(0.1)

    async def _send_audio(self, session, chunks: asyncio.Queue) -> None:
        from google.genai import types
        while True:
            chunk = await chunks.get()
            if self.microphone is not None and self.microphone.is_open:  # was nach dem Zumachen kommt, zählt nicht
                await session.send_realtime_input(audio=types.Blob(data=chunk, mime_type=f"audio/pcm;rate={GEMINI_RATE_IN}"))

    async def _loop(self, session, speaker: Speaker, nova_turn: bool) -> None:
        self.chime("start")  # das Mikro geht erst auf, wenn der Ton verklungen ist
        from google.genai import types
        turns = self.turns = Turns(self.idle_seconds(), follow_up=self.listen_after_answer())
        played, turn_text = False, ""
        receiver = session.receive().__aiter__()
        while not self.cancelled:
            now = time.monotonic()
            if not nova_turn and speaker.idle():
                if turns.done():
                    break
                self.open_mic()
                if turns.ready(now):
                    self.stage.emit("hört zu")
            if self.muted:
                turns.waiting_since = None  # stumm geschaltet: das Gespräch wartet
            else:
                microphone = self.microphone
                if microphone is not None and microphone.is_open and microphone.level > VOICE_LEVEL:
                    turns.heard_voice(now)
                if turns.over(now):
                    break
            if self.stop_listening.is_set() or (self.microphone and self.microphone.is_open and turns.spoke
                                                and now - self.microphone.opened_at > TALK_LIMIT):
                self.stop_listening.clear()
                await session.send_realtime_input(audio_stream_end=True)
            if self.interrupted.is_set():
                self.interrupted.clear()
                nova_turn = False
            try:
                message = await asyncio.wait_for(receiver.__anext__(), timeout=0.2)
            except asyncio.TimeoutError:
                continue
            except StopAsyncIteration:
                receiver = session.receive().__aiter__()  # receive() endet nach jedem Zug
                continue
            if message.tool_call:
                nova_turn = True
                self.stage.emit("arbeitet")
                responses = []
                for call in message.tool_call.function_calls:
                    result, image = await asyncio.to_thread(self.use_tool, call.id or call.name, call.name, dict(call.args or {}))
                    responses.append(types.FunctionResponse(id=call.id, name=call.name, response=result))
                    if image:  # das Bildschirmfoto geht als Bild in die Verbindung
                        await session.send_realtime_input(video=types.Blob(data=image, mime_type="image/jpeg"))
                await session.send_tool_response(function_responses=responses)
                self.stage.emit("denkt nach")
                continue
            content = message.server_content
            if not content:
                continue
            if content.input_transcription and content.input_transcription.text:
                turns.user_spoke()
                self.add_heard(content.input_transcription.text)
            if content.output_transcription and content.output_transcription.text:
                nova_turn = True
                turn_text += content.output_transcription.text
                self.add_answer(content.output_transcription.text)
            for part in (content.model_turn.parts or []) if content.model_turn else []:
                if part.inline_data and part.inline_data.data:
                    nova_turn, played = True, True
                    if not self.barge_in():
                        self.close_mic()
                    self.stage.emit("spricht")
                    speaker.play(part.inline_data.data)
            if content.interrupted:
                speaker.flush()
            if content.turn_complete:
                if not played and turn_text.strip():
                    await self._fallback_tts(turn_text.strip(), speaker)
                turns.answered()
                self.end_turn()
                played, turn_text, nova_turn = False, "", False

    async def _fallback_tts(self, text: str, speaker: Speaker) -> None:
        """Lieferte das Live-Modell keinen Ton (bei sehr langen Kontexten), liest die TTS-Stimme vor."""
        from core.nova.voice.speech import GeminiSpeech, speakable

        def fetch() -> None:
            speech = GeminiSpeech(self.key, None, self._voice(), self.settings.get("voice_style", ""))
            speech.stopped = self._cancelled
            for data in speech.synthesize(speakable(text)):
                speaker.play(data)
        self.stage.emit("spricht")
        with contextlib.suppress(Exception):
            await asyncio.to_thread(fetch)


class RealtimeTalk(LiveTalk):
    """OpenAI Realtime über WebSocket (GA-Ereignisse). Grok spricht dasselbe Protokoll."""
    provider = voices.OPENAI
    url = OPENAI_URL
    transcribe = OPENAI_TRANSCRIBE

    def models(self) -> list[str]:
        chosen = (self.settings.get("openai_live_model") or "").strip()
        return list(dict.fromkeys([m for m in (chosen, *OPENAI_MODELS) if m]))

    def voice(self) -> str:
        provider, name = voices.chosen(self.settings)
        return name if provider == voices.OPENAI and name in voices.OPENAI_LIVE_VOICES else voices.DEFAULTS[voices.OPENAI]

    def tools(self) -> list[dict]:
        from core import ai_providers
        return [{"type": "function", **spec} for spec in ai_providers.tool_specs(self.declarations())]

    def session_config(self) -> dict:
        silence = int(float(self.settings.get("listen_silence", 1.0)) * 1000)
        audio_in = {"format": {"type": "audio/pcm", "rate": OPENAI_RATE},
                    "turn_detection": {"type": "server_vad", "silence_duration_ms": silence, "create_response": True,
                                       "interrupt_response": True}}
        if self.transcribe:
            audio_in["transcription"] = {"model": self.transcribe, "language": "de"}
        session = {"type": "realtime", "instructions": self.system_prompt(), "output_modalities": ["audio"],
                   "audio": {"input": audio_in, "output": {"format": {"type": "audio/pcm", "rate": OPENAI_RATE},
                                                           "voice": self.voice()}}}
        tools = self.tools()
        if tools:
            session["tools"], session["tool_choice"] = tools, "auto"
        return session

    def context_items(self) -> list[dict]:
        items = []
        for role, text in self.context():
            kind = "output_text" if role == "model" else "input_text"
            items.append({"type": "conversation.item.create", "item": {
                "type": "message", "role": "assistant" if role == "model" else "user", "content": [{"type": kind, "text": text}]}})
        return items

    async def _connect(self):
        from websockets.asyncio.client import connect
        error: Exception | None = None
        for model in self.models():
            try:
                return await connect(f"{self.url}?model={model}", additional_headers={"Authorization": f"Bearer {self.key}"},
                                     max_size=None, open_timeout=15)
            except Exception as exc:
                log.info("%s Realtime mit %s nicht erreichbar: %s", self.provider, model, str(exc)[:160])
                error = exc
        raise error or RuntimeError("Kein Realtime-Modell eingestellt")

    async def _talk(self) -> None:
        loop = asyncio.get_running_loop()
        socket_ready: list = []

        def on_chunk(chunk: bytes) -> None:
            if socket_ready:
                with contextlib.suppress(RuntimeError):
                    loop.call_soon_threadsafe(chunks.put_nowait, chunk)
        chunks: asyncio.Queue = asyncio.Queue()
        self.microphone = Microphone(on_chunk, OPENAI_RATE, self.settings.get("wake_device", ""))
        speaker = self.speaker = Speaker(OPENAI_RATE)
        self.stage.emit("verbindet")
        socket = await self._connect()
        try:
            await self._send(socket, {"type": "session.update", "session": self.session_config()})
            for item in self.context_items():
                await self._send(socket, item)
            if self.typed:
                await self._send(socket, {"type": "conversation.item.create", "item": {
                    "type": "message", "role": "user", "content": [{"type": "input_text", "text": self.typed}]}})
                await self._send(socket, {"type": "response.create"})
                self.stage.emit("denkt nach")
            socket_ready.append(True)
            sender = asyncio.create_task(self._send_audio(socket, chunks))
            try:
                await self._loop(socket, speaker, nova_turn=bool(self.typed))
            finally:
                sender.cancel()
            while not speaker.idle() and not self.cancelled:
                await asyncio.sleep(0.1)
        finally:
            await socket.close()

    @staticmethod
    async def _send(socket, message: dict) -> None:
        await socket.send(json.dumps(message))

    async def _send_audio(self, socket, chunks: asyncio.Queue) -> None:
        while True:
            chunk = await chunks.get()
            if self.microphone is not None and self.microphone.is_open:
                await self._send(socket, {"type": "input_audio_buffer.append", "audio": base64.b64encode(chunk).decode("ascii")})

    async def _loop(self, socket, speaker: Speaker, nova_turn: bool) -> None:
        self.chime("start")
        turns = self.turns = Turns(self.idle_seconds(), follow_up=self.listen_after_answer())
        calls: list[dict] = []
        while not self.cancelled:
            now = time.monotonic()
            if not nova_turn and speaker.idle():
                if turns.done():
                    break
                self.open_mic()
                if turns.ready(now):
                    self.stage.emit("hört zu")
            if self.muted:
                turns.waiting_since = None  # stumm geschaltet: das Gespräch wartet
            else:
                microphone = self.microphone
                if microphone is not None and microphone.is_open and microphone.level > VOICE_LEVEL:
                    turns.heard_voice(now)
                if turns.over(now):
                    break
            if self.stop_listening.is_set():
                self.stop_listening.clear()
                await self._send(socket, {"type": "input_audio_buffer.commit"})
                await self._send(socket, {"type": "response.create"})
            if self.interrupted.is_set():
                self.interrupted.clear()
                await self._send(socket, {"type": "response.cancel"})
                nova_turn = False
            try:
                raw = await asyncio.wait_for(socket.recv(), timeout=0.2)
            except asyncio.TimeoutError:
                continue
            message = json.loads(raw)
            kind = message.get("type", "")
            if kind in ("response.output_audio.delta", "response.audio.delta"):
                nova_turn = True
                if not self.barge_in():
                    self.close_mic()
                self.stage.emit("spricht")
                speaker.play(base64.b64decode(message.get("delta", "")))
            elif kind in ("response.output_audio_transcript.delta", "response.audio_transcript.delta",
                          "response.output_text.delta"):
                nova_turn = True
                self.add_answer(message.get("delta", ""))
            elif kind in ("conversation.item.input_audio_transcription.delta",
                          "conversation.item.input_audio_transcription.updated"):  # .updated: Grok
                turns.user_spoke()
                self.add_heard(message.get("delta", ""))
            elif kind == "conversation.item.input_audio_transcription.completed":
                turns.user_spoke()
                if not self.heard_text.strip():
                    self.add_heard(message.get("transcript", ""))
                self.end_turn()
            elif kind == "input_audio_buffer.speech_started":
                turns.user_spoke()
                speaker.flush()  # der Host redet dazwischen: Nova verstummt
                self.stage.emit("hört zu")
            elif kind == "input_audio_buffer.speech_stopped":
                self.stage.emit("denkt nach")
            elif kind == "response.function_call_arguments.done":
                calls.append(message)
            elif kind == "response.done":
                if calls:
                    await self._answer_calls(socket, calls)
                    calls = []
                    continue
                turns.answered()
                self.end_turn()
                nova_turn = False
            elif kind == "error":
                error = message.get("error") or {}
                log.info("%s Realtime: %s", self.provider, str(error.get("message", error))[:200])
                if error.get("type") == "authentication_error" or error.get("code") in FATAL_ERRORS:
                    raise RuntimeError(error.get("message") or "Realtime-Fehler")

    async def _answer_calls(self, socket, calls: list[dict]) -> None:
        self.stage.emit("arbeitet")
        for call in calls:
            try:
                args = json.loads(call.get("arguments") or "{}")
            except ValueError:
                args = {"_invalid": "Die Angaben kamen kaputt an. Versuch es noch einmal."}
            result, image = await asyncio.to_thread(self.use_tool, call.get("call_id", ""), call.get("name", ""), args)
            await self._send(socket, {"type": "conversation.item.create", "item": {
                "type": "function_call_output", "call_id": call.get("call_id", ""),
                "output": json.dumps(result, ensure_ascii=False, default=str)}})
            if image:
                picture = "data:image/jpeg;base64," + base64.b64encode(image).decode("ascii")
                await self._send(socket, {"type": "conversation.item.create", "item": {
                    "type": "message", "role": "user", "content": [{"type": "input_image", "image_url": picture}]}})
        if not self.cancelled:
            await self._send(socket, {"type": "response.create"})
            self.stage.emit("denkt nach")


class GrokTalk(RealtimeTalk):
    """Grok Voice (xAI): dieselben Ereignisse wie OpenAI Realtime, eigene Stimmen."""
    provider = voices.XAI
    url = XAI_URL
    transcribe = ""  # Grok schreibt selbst mit; ein OpenAI-Modell gibt es dort nicht

    def models(self) -> list[str]:
        chosen = (self.settings.get("xai_live_model") or "").strip()
        return list(dict.fromkeys([m for m in (chosen, XAI_MODEL) if m]))

    def voice(self) -> str:
        provider, name = voices.chosen(self.settings)
        return name if provider == voices.XAI else voices.DEFAULTS[voices.XAI]

    def session_config(self) -> dict:
        session = super().session_config()
        session["voice"] = self.voice()  # docs.grok.com: die Stimme steht direkt in session
        return session


LIVE = {voices.GEMINI: GeminiLive, voices.OPENAI: RealtimeTalk, voices.XAI: GrokTalk}


def speaks(talk: type[LiveTalk], voice: tuple[str, str]) -> bool:
    """Kann dieser Live-Dienst die gewählte Stimme sprechen? Sonst klänge Nova im Gespräch plötzlich anders."""
    provider, name = voice
    if talk.provider != provider:
        return False
    return name in voices.OPENAI_LIVE_VOICES if provider == voices.OPENAI else True


def live_for(nova) -> tuple[type[LiveTalk], str] | None:
    """Welcher Live-Dienst mit welchem Key: der des Chat-Anbieters, sonst Gemini Live. None: kein Key."""
    chat = nova.provider().id
    if chat in LIVE and chat != voices.GEMINI:
        key = voices.key_for(nova, chat)
        if key:
            return LIVE[chat], key
    key = nova.gemini_key()
    return (GeminiLive, key) if key else None
