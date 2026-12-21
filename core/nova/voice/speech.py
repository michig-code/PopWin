"""Vorlesen: Nova spricht, während die Antwort entsteht, Satz für Satz.

SentenceCutter schneidet den ankommenden Text in Sätze. Speech holt Satz für Satz den Ton vom Anbieter der gewählten
Stimme und spielt ihn sofort ab, noch bevor der Satz ganz vertont ist. So wächst der Abstand zum Text nicht mit der Länge
der Antwort. Je Anbieter gibt es eine Unterklasse, die nur `synthesize(satz)` kennt (16-Bit-PCM, mono, 24 kHz):
Gemini, OpenAI, Grok (xAI) und die Windows-Stimmen offline.
"""
from __future__ import annotations

import json
import logging
import queue
import re
import sys
import threading
import types
import urllib.request

from PySide6.QtCore import QThread, Signal, Slot

from core.nova.voice import voices
from core.nova.voice.audio import RATE_OUT, level_of, loudness, sounddevice

log = logging.getLogger(__name__)

TTS_MODELS = ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts", "gemini-3.1-flash-tts-preview")
TTS_VOICE = "Zephyr"
TTS_RATE = RATE_OUT
TTS_LIMIT = 1200  # so viele Zeichen einer Antwort liest Nova höchstens vor
TTS_MIN_SENTENCE = 18  # kürzere Stücke klängen abgehackt
TTS_LONG_SENTENCE = 140
TTS_FAILURES = 2  # so viele Sätze dürfen scheitern, dann schweigt Nova lieber
SENTENCE_END = re.compile(r"[.!?…:]+[\"')\]]*\s|\n+")
PAUSE = re.compile(r"[,;]\s|\s-\s")
HTTP_TIMEOUT = 30
OPENAI_SPEECH_URL = "https://api.openai.com/v1/audio/speech"
OPENAI_TTS_MODEL = "gpt-4o-mini-tts"  # /v1/audio/speech, Ausgabe pcm: 24 kHz, 16 Bit, mono
XAI_TTS_URLS = ("https://api.grok.com/v1/tts", "https://api.x.ai/v1/tts")  # docs.x.ai (jetzt docs.grok.com)
METER_BYTES = 2 * RATE_OUT // 10


def speakable(text: str) -> str:
    """Was vorgelesen werden soll: ohne Markdown-Zeichen, aus Links bleibt der Text."""
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    return " ".join(re.sub(r"[*_#`>~|]", "", text).split())


class SentenceCutter:
    """Schneidet den ankommenden Text in Sätze. Je früher ein Stück fertig ist, desto früher kann Nova sprechen."""

    def __init__(self):
        self.buffer = ""
        self.in_code = False

    def feed(self, chunk: str) -> list[str]:
        self.buffer += chunk
        sentences = []
        while True:
            match = SENTENCE_END.search(self.buffer, TTS_MIN_SENTENCE)
            if match is None and len(self.buffer) > TTS_LONG_SENTENCE:
                match = PAUSE.search(self.buffer, TTS_MIN_SENTENCE)
            if match is None:
                return sentences
            piece, self.buffer = self.buffer[:match.end()], self.buffer[match.end():]
            sentences += self._clean(piece)

    def flush(self) -> list[str]:
        piece, self.buffer = self.buffer, ""
        return self._clean(piece)

    def _clean(self, piece: str) -> list[str]:
        spoken = []
        for part in re.split(r"(```)", piece):
            if part == "```":
                self.in_code = not self.in_code  # Code vorzulesen hilft niemandem
            elif not self.in_code and (text := speakable(part)):
                spoken.append(text)
        return spoken


def styled(sentence: str, style: str) -> str:
    """Gemini kennt keine eigene Anweisung für die Sprechweise: Sie steht vor dem Satz."""
    return f"Sprich {style.strip().rstrip(':')}: {sentence}" if style.strip() else sentence


def post_stream(url: str, key: str, body: dict, stopped: threading.Event):
    """POST mit JSON, liefert den Ton in Stücken, sobald sie ankommen."""
    request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST", headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "PopWin"})
    with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
        for block in iter(lambda: response.read(METER_BYTES), b""):
            if stopped.is_set():
                return
            yield block


class Speech(QThread):
    """Liest vor, was über feed() hereinkommt. Unterklassen liefern in synthesize() den Ton zu einem Satz."""
    speaking = Signal(bool)
    provider = ""

    def __init__(self, key: str = "", parent=None, voice: str = "", style: str = ""):
        super().__init__(parent)
        self.key = key
        self.voice = voice or voices.DEFAULTS.get(self.provider, "")
        self.style = style or ""
        self.cutter = SentenceCutter()
        self.sentences: queue.Queue = queue.Queue()
        self.sound: queue.Queue = queue.Queue()
        self.stopped = threading.Event()
        self.spoken = 0
        self.level = 0.0
        self.failures = 0

    def synthesize(self, sentence: str):  # pragma: no cover - je Anbieter
        raise NotImplementedError

    @Slot(str)
    def feed(self, chunk: str) -> None:
        self._queue(self.cutter.feed(chunk))

    def _queue(self, sentences: list[str]) -> None:
        for sentence in sentences:
            if self.spoken < TTS_LIMIT:
                self.spoken += len(sentence)
                self.sentences.put(sentence)

    def say(self, text: str) -> None:
        """Ein fertiger Text auf einmal (etwa Rückfall im Live-Gespräch)."""
        self.feed(text)
        self.finish()

    def finish(self) -> None:
        self._queue(self.cutter.flush())
        self.sentences.put(None)

    def stop(self) -> None:
        self.stopped.set()
        self.sentences.put(None)
        self.sound.put(None)

    def _fetch(self) -> None:
        while not self.stopped.is_set():
            sentence = self.sentences.get()
            if sentence is None:
                break
            try:
                for data in self.synthesize(sentence):
                    if self.stopped.is_set():
                        break
                    self.sound.put(data)
            except Exception as exc:
                self.failures += 1
                log.info("Vorlesen (%s) fehlgeschlagen: %s", self.provider, str(exc)[:160])
                if self.failures >= TTS_FAILURES:
                    break
        self.sound.put(None)

    def _open_output(self):
        sd = sounddevice()
        if sd is None:
            raise RuntimeError("sounddevice fehlt")
        output = sd.RawOutputStream(samplerate=TTS_RATE, channels=1, dtype="int16")
        output.start()
        return output

    def run(self) -> None:
        threading.Thread(target=self._fetch, daemon=True, name=f"nova-tts-{self.provider}").start()
        output = None
        rest = b""
        try:
            while True:
                data = self.sound.get()
                if data is None or self.stopped.is_set():
                    break
                data = rest + data
                usable = len(data) - len(data) % 2  # Ton kommt in Blöcken, die mitten im 16-Bit-Wert enden können
                rest = data[usable:]
                if output is None:
                    output = self._open_output()
                    self.speaking.emit(True)
                for start in range(0, usable, METER_BYTES):
                    if self.stopped.is_set():
                        break
                    piece = data[start:min(usable, start + METER_BYTES)]
                    self.level = level_of(loudness(piece))
                    output.write(piece)
        except Exception as exc:  # kein Lautsprecher oder gerade umgeschaltet: Der Text steht ja im Chat
            log.info("Abspielen fehlgeschlagen: %s", str(exc)[:120])
        finally:
            self.level = 0.0
            if output is not None:
                (output.abort if self.stopped.is_set() else output.stop)()
                output.close()
                self.speaking.emit(False)


class GeminiSpeech(Speech):
    """Die Gemini-Stimmen über die TTS-Modelle. Bleibt beim ersten Modell, das antwortet: Ein Wechsel mitten im Text
    hörte sich falsch an."""
    provider = voices.GEMINI

    def __init__(self, key: str, parent=None, voice: str = TTS_VOICE, style: str = ""):
        super().__init__(key, parent, voice if voice in voices.GEMINI_VOICES else TTS_VOICE, style)
        self.models = list(TTS_MODELS)
        self._client = None

    def _settings(self):
        from google.genai import types as genai
        return genai.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=genai.SpeechConfig(voice_config=genai.VoiceConfig(
                prebuilt_voice_config=genai.PrebuiltVoiceConfig(voice_name=self.voice))))

    def synthesize(self, sentence: str):
        if self._client is None:
            from core.gemini_client import client_for
            self._client = client_for(self.key)
        for model in list(self.models):
            started = False
            try:
                stream = self._client.models.generate_content_stream(model=model, contents=styled(sentence, self.style),
                                                                     config=self._settings())
                for chunk in stream:
                    content = chunk.candidates[0].content if chunk.candidates else None
                    for part in (content.parts or []) if content else []:
                        if self.stopped.is_set():
                            return
                        if part.inline_data and part.inline_data.data:
                            started = True
                            yield part.inline_data.data
                if started:
                    return
            except Exception as exc:
                if started:
                    raise
                log.info("Vorlesen mit %s fehlgeschlagen: %s", model, str(exc)[:120])
            self.models.remove(model)
        raise RuntimeError("Kein Gemini-Sprachmodell erreichbar")


class OpenAISpeech(Speech):
    """OpenAI /v1/audio/speech; die Sprechweise geht als instructions mit."""
    provider = voices.OPENAI
    model = OPENAI_TTS_MODEL

    def synthesize(self, sentence: str):
        body = {"model": self.model, "voice": self.voice, "input": sentence, "response_format": "pcm"}
        if self.style.strip():
            body["instructions"] = f"Sprich {self.style.strip()}."
        yield from post_stream(OPENAI_SPEECH_URL, self.key, body, self.stopped)


class GrokSpeech(Speech):
    """xAI /v1/tts: Deutsch über language, Ausgabe roh als PCM mit 24 kHz."""
    provider = voices.XAI

    def synthesize(self, sentence: str):
        body = {"text": sentence, "voice_id": self.voice, "language": "de",
                "output_format": {"codec": "pcm", "sample_rate": TTS_RATE}}
        error: Exception | None = None
        for url in XAI_TTS_URLS:
            started = False
            try:
                for block in post_stream(url, self.key, body, self.stopped):
                    started = True
                    yield block
                return
            except OSError as exc:  # api.grok.com ist neu; der alte Name bleibt der Rückfall
                if started:
                    raise
                error = exc
        raise error or RuntimeError("Grok-Stimme nicht erreichbar")


class WindowsSpeech(Speech):
    """Die Windows-Stimmen (OneCore und SAPI) über tts/audio.py: offline und kostenlos."""
    provider = voices.WINDOWS

    def __init__(self, key: str = "", parent=None, voice: str = "", style: str = ""):
        super().__init__(key, parent, voice, style)
        self._engine = types.SimpleNamespace(_sapi_voice=None, _winsdk_synth=None, _winsdk_loop=None)

    def synthesize(self, sentence: str):
        if sys.platform != "win32":
            raise RuntimeError("Windows-Stimmen gibt es nur unter Windows")
        import numpy
        from tts.audio import RobotVoiceEngine, _com_scope, resample_1d
        voice_id = "" if self.voice in ("", "auto") else self.voice
        kind, _sep, raw = voice_id.partition(":")
        if kind == "sapi":
            with _com_scope():
                pcm, rate = RobotVoiceEngine._synthesize_sapi(self._engine, sentence, raw, 100, False)
        else:
            pcm, rate = RobotVoiceEngine._synthesize_winsdk(self._engine, sentence, raw, 100, False)
        if rate != TTS_RATE:
            pcm = resample_1d(pcm, rate, TTS_RATE)
        yield (numpy.clip(pcm, -1.0, 1.0) * 32767).astype(numpy.int16).tobytes()


SPEECH = {voices.GEMINI: GeminiSpeech, voices.OPENAI: OpenAISpeech, voices.XAI: GrokSpeech, voices.WINDOWS: WindowsSpeech}


def make_speech(provider: str, key: str, voice: str, style: str = "", parent=None) -> Speech:
    return SPEECH.get(provider, GeminiSpeech)(key, parent, voice, style)


def synthesize_text(provider: str, key: str, voice: str, text: str, style: str = "", stopped: threading.Event | None = None) -> bytes:
    """Der ganze Ton zu einem kurzen Text auf einmal, ohne abzuspielen (für die Hörproben)."""
    speech = make_speech(provider, key, voice, style)
    if stopped is not None:
        speech.stopped = stopped
    data = b"".join(speech.synthesize(speakable(text)))
    return data[:len(data) - len(data) % 2]


LiveSpeech = GeminiSpeech  # alter Name
