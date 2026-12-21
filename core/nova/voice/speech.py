"""Vorlesen: Nova spricht, während die Antwort entsteht, Satz für Satz.

SentenceCutter schneidet den ankommenden Text in Sätze. Die Stimme selbst kommt vom gewählten Anbieter
(siehe voices.py); GeminiSpeech ist die bisherige Gemini-Stimme.
"""
from __future__ import annotations

import logging
import queue
import re
import threading

from PySide6.QtCore import QThread, Slot

from core.gemini_client import client_for

log = logging.getLogger(__name__)

TTS_MODELS = ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts", "gemini-3.1-flash-tts-preview")
TTS_VOICE = "Zephyr"
TTS_RATE = 24000
TTS_LIMIT = 1200
TTS_MIN_SENTENCE = 18  # kürzere Stücke klängen abgehackt
TTS_LONG_SENTENCE = 140
SENTENCE_END = re.compile(r"[.!?…:]+[\"')\]]*\s|\n+")
PAUSE = re.compile(r"[,;]\s|\s-\s")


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


class GeminiSpeech(QThread):
    """Spricht, während die Antwort entsteht. Ein Thread holt Satz für Satz den Ton, dieser hier spielt ihn sofort ab,
    noch bevor der Satz ganz vertont ist. So wächst der Abstand zum Text nicht mit der Länge der Antwort."""

    def __init__(self, key: str, parent=None, voice: str = TTS_VOICE, style: str = ""):
        super().__init__(parent)
        self.key = key
        self.voice = voice or TTS_VOICE
        self.style = style
        self.cutter = SentenceCutter()
        self.sentences: queue.Queue = queue.Queue()
        self.sound: queue.Queue = queue.Queue()
        self.stopped = threading.Event()
        self.spoken = 0

    @Slot(str)
    def feed(self, chunk: str) -> None:
        self._queue(self.cutter.feed(chunk))

    def _queue(self, sentences: list[str]) -> None:
        for sentence in sentences:
            if self.spoken < TTS_LIMIT:
                self.spoken += len(sentence)
                self.sentences.put(sentence)

    def finish(self) -> None:
        self._queue(self.cutter.flush())
        self.sentences.put(None)

    def stop(self) -> None:
        self.stopped.set()
        self.sentences.put(None)
        self.sound.put(None)

    def _settings(self):
        from google.genai import types
        return types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=self.voice))))

    def _voice(self, client, sentence: str, models: list[str]) -> None:
        """Bleibt beim ersten Modell, das antwortet: Ein Wechsel mitten im Text hörte sich falsch an."""
        for model in list(models):
            try:
                started = False
                spoken = f"Sprich {self.style.strip().rstrip(':')}: {sentence}" if self.style.strip() else sentence
                for chunk in client.models.generate_content_stream(model=model, contents=spoken, config=self._settings()):
                    content = chunk.candidates[0].content if chunk.candidates else None
                    for part in (content.parts or []) if content else []:
                        if self.stopped.is_set():
                            return
                        if part.inline_data and part.inline_data.data:
                            started = True
                            self.sound.put(part.inline_data.data)
                if started:
                    return
            except Exception as exc:
                log.info("Vorlesen mit %s fehlgeschlagen: %s", model, str(exc)[:120])
            models.remove(model)

    def _fetch(self) -> None:
        client = client_for(self.key)
        models = list(TTS_MODELS)
        while not self.stopped.is_set():
            sentence = self.sentences.get()
            if sentence is None or not models:
                break
            self._voice(client, sentence, models)
        self.sound.put(None)

    def _open_output(self):
        import sounddevice
        output = sounddevice.RawOutputStream(samplerate=TTS_RATE, channels=1, dtype="int16")
        output.start()
        return output

    def run(self) -> None:
        threading.Thread(target=self._fetch, daemon=True, name="nova-tts").start()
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
                output = output or self._open_output()
                output.write(data[:usable])
        except Exception as exc:  # kein Lautsprecher oder gerade umgeschaltet: Der Text steht ja im Chat
            log.info("Abspielen fehlgeschlagen: %s", str(exc)[:120])
        finally:
            if output is not None:
                (output.abort if self.stopped.is_set() else output.stop)()
                output.close()


LiveSpeech = GeminiSpeech  # alter Name
