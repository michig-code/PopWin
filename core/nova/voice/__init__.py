"""Novas Stimme und Ohren.

- speech.py: Vorlesen Satz für Satz (Gemini-Stimme; andere Anbieter in voices.py)
- VoiceHub hier: was das Panel und die Sitzung von der Sprache sehen
"""
from __future__ import annotations

import logging

import shiboken6
from PySide6.QtCore import QObject, Signal

log = logging.getLogger(__name__)


class VoiceHub(QObject):
    """Vorlesen der Antworten. Wird um Taste halten, Weckwort, Live-Gespräch und Hörproben erweitert."""
    speaking_changed = Signal(bool)

    def __init__(self, nova):
        super().__init__(nova)
        self.nova = nova
        self.speech = None

    def wants_speech(self) -> bool:
        return bool(self.nova.ctx.config.get("nova.speak")) and bool(self.nova.gemini_key())

    def begin_answer(self):
        """Vor einer Antwort: liefert eine Funktion, die Textstücke zum Vorlesen annimmt, oder None."""
        self.silence()
        if not self.wants_speech():
            return None
        from core.nova.voice.speech import GeminiSpeech
        config = self.nova.ctx.config
        self.speech = GeminiSpeech(self.nova.gemini_key(), self, config.get("nova.voice"), config.get("nova.voice_style"))
        self.speech.finished.connect(self.speech.deleteLater)
        self.speech.start()
        return self.speech.feed

    def finish_answer(self) -> None:
        if self.speaking:
            self.speech.finish()

    @property
    def speaking(self) -> bool:
        return self.speech is not None and shiboken6.isValid(self.speech) and self.speech.isRunning()

    def silence(self) -> None:
        if self.speaking:
            self.speech.stop()

    def level(self) -> float:
        return 0.0

    def start(self) -> None:
        pass

    def stop(self) -> None:
        self.silence()
