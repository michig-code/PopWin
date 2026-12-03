"""Gespräch mit Grok-Stimme (nur Dev-Build): wie LiveTalk, aber über den Realtime-WebSocket von xAI.
Mikro, Lautsprecher, Werkzeuge und Freigaben sind dieselben wie bei Gemini Live."""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from datetime import datetime

from core import grok_client, nova_brain, nova_tools
from core.nova_voice import (NO_SPEECH_SECONDS, QUESTION_END, RATE_IN, RATE_OUT, LiveTalk, Microphone, Speaker,
                             text_context, voice_rule)

log = logging.getLogger(__name__)


async def _open(url: str, key: str):
    import websockets
    headers = {"Authorization": f"Bearer {key}"}
    try:
        return await websockets.connect(url, additional_headers=headers, max_size=None)
    except TypeError:  # ältere websockets-Versionen
        return await websockets.connect(url, extra_headers=headers, max_size=None)


class GrokTalk(LiveTalk):
    def run(self) -> None:
        try:
            asyncio.run(self._talk())
        except Exception as exc:
            log.warning("Grok live: %s", str(exc)[:200])
            self.failed.emit(f"Grok-Stimme: {str(exc)[:200]}")

    def _session(self) -> dict:
        nova = self.nova
        settings = nova.ctx.config.get("nova")
        prompt = nova_brain.system_prompt(nova.memory.as_prompt() if settings["allow_memory"] else "", datetime.now(),
                                          nova.artifacts.as_prompt(), nova_brain.active_persona(settings))
        prompt += voice_rule(settings["voice_style"]) + "\n\nDu sprichst gerade mit dem Host. Antworte kurz und natürlich, wie im Gespräch."
        return grok_client.realtime_session(prompt, settings.get("grok_voice", ""),
                                            grok_client.realtime_tools(nova_tools.declarations(settings)), RATE_IN, RATE_OUT)

    async def _talk(self) -> None:
        settings = self.nova.ctx.config.get("nova")
        model = (settings.get("grok_voice_model") or grok_client.DEFAULT_VOICE_MODEL).strip()
        loop = asyncio.get_running_loop()
        chunks: asyncio.Queue = asyncio.Queue()
        microphone = Microphone(loop, chunks)
        speaker = Speaker()
        self.stage.emit("verbindet")
        ws = None
        try:
            ws = await _open(f"{grok_client.REALTIME_URL}?model={model}", self.key)
            await ws.send(json.dumps(self._session()))
            for item in grok_client.realtime_context(text_context(self.contents[:-1] if self.typed else self.contents)):
                await ws.send(json.dumps(item))
            if self.typed:
                await ws.send(json.dumps({"type": "conversation.item.create", "item": {
                    "type": "message", "role": "user", "content": [{"type": "input_text", "text": self.typed}]}}))
                await ws.send(json.dumps({"type": "response.create"}))
                self.stage.emit("denkt nach")
            sender = asyncio.create_task(self._send_audio(ws, chunks, microphone))
            first = True
            try:
                while not self.cancelled:
                    if not (first and self.typed):
                        microphone.open()
                        self.listening.emit(True)
                        self.stage.emit("hört zu")
                    first = False
                    finished = await self._one_turn(ws, microphone, speaker)
                    if not finished or self.cancelled:
                        break
                    while not speaker.idle() and not self.cancelled:
                        await asyncio.sleep(0.1)
                    if not (settings["listen_followup"] and QUESTION_END.search(self.answer.strip())):
                        break
                    self.answer += "\n\n"
                    self.heard_text += "\n"
            finally:
                sender.cancel()
        finally:
            microphone.close()
            self.listening.emit(False)
            while not self.cancelled and not speaker.idle():
                await asyncio.sleep(0.1)
            speaker.close()
            if ws is not None:
                await ws.close()

    async def _send_audio(self, ws, chunks: asyncio.Queue, microphone: Microphone) -> None:
        while True:
            chunk = await chunks.get()
            if microphone.is_open:
                await ws.send(json.dumps({"type": "input_audio_buffer.append", "audio": base64.b64encode(chunk).decode()}))

    async def _commit(self, ws, microphone: Microphone) -> None:
        self._stop_microphone(microphone)
        await ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
        await ws.send(json.dumps({"type": "response.create"}))

    async def _one_turn(self, ws, microphone: Microphone, speaker: Speaker) -> bool:
        """Eine Frage und die Antwort darauf, samt Werkzeugen. Falsch heißt: nichts gehört oder abgebrochen."""
        from google.genai import types
        limit = self.nova.ctx.config.get("launcher.voice_seconds")
        spoke, heard, calls = False, "", []
        while not self.cancelled:
            if microphone.is_open:
                waited = time.monotonic() - microphone.opened_at
                if self.stop_listening.is_set():  # Klick aufs Mikro: fertig gesprochen
                    self.stop_listening.clear()
                    await self._commit(ws, microphone)
                elif not spoke and waited > NO_SPEECH_SECONDS:
                    self._stop_microphone(microphone)
                    self.failed.emit("Ich habe nichts gehört.")
                    return False
                elif waited > limit:
                    await self._commit(ws, microphone)
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=0.2)
            except asyncio.TimeoutError:
                continue
            if isinstance(raw, bytes):
                continue
            event = json.loads(raw)
            kind = event.get("type", "")
            if kind == "error":
                raise RuntimeError((event.get("error") or {}).get("message") or str(event)[:200])
            if kind == "input_audio_buffer.speech_started":
                spoke = True
            elif kind in ("conversation.item.input_audio_transcription.updated",
                          "conversation.item.input_audio_transcription.completed"):
                text = event.get("transcript") or ""
                if text.startswith(heard) and len(text) > len(heard):  # kommt kumuliert, gezeigt wird nur das Neue
                    spoke = True
                    piece, heard = text[len(heard):], text
                    self.heard_text += piece
                    self.heard.emit(piece)
            elif kind == "response.output_audio_transcript.delta":
                self._stop_microphone(microphone)
                self.answer += event.get("delta", "")
                self.text.emit(event.get("delta", ""))
            elif kind in ("response.output_audio.delta", "response.audio.delta"):
                self._stop_microphone(microphone)
                self.stage.emit("spricht")
                speaker.play(base64.b64decode(event.get("delta", "")))
            elif kind == "response.function_call_arguments.done":
                calls.append(event)
            elif kind == "response.done":
                if not calls:
                    return True
                while not speaker.idle() and not self.cancelled:  # sonst redet die nächste Antwort hinein
                    await asyncio.sleep(0.1)
                for call in calls:
                    try:
                        arguments = json.loads(call.get("arguments") or "{}")
                    except ValueError:
                        arguments = {}
                    function = types.FunctionCall(id=call.get("call_id"), name=call.get("name", ""), args=arguments)
                    parts = await asyncio.to_thread(self._use_tool, function)
                    result = parts[0].function_response.response
                    await ws.send(json.dumps({"type": "conversation.item.create", "item": {
                        "type": "function_call_output", "call_id": call.get("call_id"),
                        "output": json.dumps(result, ensure_ascii=False, default=str)}}))
                calls = []
                await ws.send(json.dumps({"type": "response.create"}))
                self.stage.emit("denkt nach")
        return False
