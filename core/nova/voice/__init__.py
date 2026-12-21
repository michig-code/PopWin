"""Novas Stimme und Ohren.

- voices.py: alle Stimmen aller Anbieter („openai:coral“), unabhängig davon, wer gerade antwortet
- speech.py: Vorlesen Satz für Satz (Gemini, OpenAI, Grok, Windows offline)
- samples.py: Hörproben, einmal aufgenommen und lokal gespeichert
- ptt.py: Taste halten (F9) und Diktat mit Live-Transkript
- wake.py: Weckwort „Nova“ offline mit Vosk
- live.py: Live-Gespräch (Gemini Live, OpenAI Realtime, Grok)
- audio.py: Mikrofon und Lautsprecher, Bluetooth-Schonung

VoiceHub hier ist das, was Panel und Sitzung von der Sprache sehen (ctx.nova.voice). Unter Linux und in Tests fasst er
weder Ton noch Mikrofon noch Netz an: Ohne sounddevice liest Nova nicht vor und spricht nicht live, die Taste und das
Weckwort gibt es nur unter Windows, Hörproben nimmt er nur dort von selbst auf.
"""
from __future__ import annotations

import logging
import sys
import threading

import shiboken6
from PySide6.QtCore import QObject, Signal

from core.nova.voice import audio, voices
from core.nova.voice.ptt import DEFAULT_KEY, KeyWatcher, Recorder

log = logging.getLogger(__name__)

SAMPLES_FOLDER = "hoerproben"
EARS_KEYS = ("nova", "nova.mic", "nova.ptt", "nova.ptt_key", "nova.wake_word", "nova.wake_phrase", "nova.wake_device")
LIVE_EVENTS = {"step": "step", "approval": "approval", "change": "change", "tasks": "tasks_changed", "limit": "limit"}


class VoiceHub(QObject):
    """Vorlesen, Taste halten, Diktat, Weckwort, Live-Gespräch und Hörproben an einer Stelle."""
    speaking_changed = Signal(bool)
    ptt_partial = Signal(str)  # Transkript bisher, fürs Eingabefeld
    ptt_done = Signal(str)  # fertiger Text: das Panel schickt ihn ab
    ptt_state = Signal(bool)  # Mikro offen (Taste gehalten, Diktat, nach dem Weckwort)
    mic_changed = Signal(bool)
    wake_changed = Signal(bool)  # hört gerade aufs Weckwort
    wake_model_loaded = Signal(str)  # '' = geladen, sonst die Fehlermeldung
    xai_voices_loaded = Signal(list)  # was xAI an Stimmen meldet (Hintergrund-Thread -> Hauptthread)

    def __init__(self, nova):
        super().__init__(nova)
        from core import nova_brain
        from core.nova.voice.samples import Samples
        self.nova = nova
        self.config = nova.ctx.config
        self.speech = None
        self.started = False
        self.wake = None
        self.wake_problem = ""
        self._loading_model = False
        self.samples = Samples(nova, nova_brain.NOVA_DATA / SAMPLES_FOLDER)
        self.samples.playing.connect(lambda key: self.speaking_changed.emit(bool(key)))
        self.recorder = Recorder(self, key_source=nova.gemini_key, models_source=self._dictation_models,
                                 device_source=lambda: self.config.get("nova.wake_device", "") or "")
        self.recorder.state.connect(self.ptt_state)
        self.recorder.partial.connect(self.ptt_partial)
        self.recorder.done.connect(self.ptt_done)
        self.recorder.failed.connect(self._note)
        self.keys = KeyWatcher(self)
        self.keys.pressed.connect(self.hold_started)
        self.keys.released.connect(self.hold_stopped)
        self.wake_model_loaded.connect(self._model_loaded)
        self.xai_voices_loaded.connect(self._xai_loaded)
        voices.remember_xai(self.config.get("nova.xai_voices") or [])
        changed = getattr(self.config, "changed", None)
        if changed is not None:
            changed.connect(self._on_config)

    # --- Start und Ende (Nova.start / Nova.stop) -------------------------------------------
    def start(self) -> None:
        self.started = True
        self._apply()
        self.refresh_xai_voices()
        if sys.platform == "win32" and not self.config.get("first_run", False):
            self.samples.start()  # nach der Ersteinrichtung: fehlende Hörproben im Hintergrund nachholen

    def refresh_xai_voices(self) -> None:
        """Fragt xAI im Hintergrund nach neuen und eigenen Grok-Stimmen (nur mit Grok-Key)."""
        key = voices.key_for(self.nova, voices.XAI)
        if not key:
            return

        def work() -> None:
            found = voices.fetch_xai_voices(key)
            if found:
                self.xai_voices_loaded.emit(found)
        threading.Thread(target=work, daemon=True, name="nova-xai-voices").start()

    def _xai_loaded(self, found: list) -> None:
        voices.remember_xai(found)
        if found != self.config.get("nova.xai_voices"):
            self.config.set("nova.xai_voices", found, record=False)
            if sys.platform == "win32" and not self.config.get("first_run", False):
                self.samples.start()  # Hörproben auch für die neuen Stimmen

    def stop(self) -> None:
        self.started = False
        self.keys.stop()
        self._stop_wake()
        self.recorder.stop(send=False)
        self.samples.cancel()
        self.silence()

    def _on_config(self, key: str) -> None:
        if not self.started:
            return
        if key in EARS_KEYS:
            self._apply(asked=key in ("nova", "nova.wake_word"))
        if key == "nova.mic":
            self.mic_changed.emit(self.mic_enabled())
        if key == "first_run" and not self.config.get("first_run", False) and sys.platform == "win32":
            self.samples.start()

    def _apply(self, asked: bool = False) -> None:
        """Taste und Weckwort nach den Einstellungen an- oder ausschalten."""
        mic = self.mic_enabled()
        if mic and self.config.get("nova.ptt", True):
            key = self.config.get("nova.ptt_key", DEFAULT_KEY) or DEFAULT_KEY
            if not self.keys.running or self.keys.key != key:
                self.keys.start(key)
        else:
            self.keys.stop()
        if mic and self.config.get("nova.wake_word", False):
            self._start_wake(asked)
        else:
            self._stop_wake()
        if not mic:
            self.recorder.stop(send=False)

    # --- Mikrofon an/aus (Statusleiste) ------------------------------------------------------
    def mic_enabled(self) -> bool:
        return bool(self.config.get("nova.mic", True))

    def set_mic_enabled(self, on: bool) -> None:
        if bool(on) == self.mic_enabled():
            return
        self.config.set("nova.mic", bool(on))
        if not on:
            self.recorder.stop(send=False)
            if self.nova.live is not None:
                self.nova.live.cancel()
        if not self.started:
            self.mic_changed.emit(bool(on))

    # --- Vorlesen ---------------------------------------------------------------------------
    def wants_speech(self) -> bool:
        return bool(self.config.get("nova.speak")) and audio.sounddevice() is not None

    def begin_answer(self):
        """Vor einer Antwort: liefert eine Funktion, die Textstücke zum Vorlesen annimmt, oder None."""
        self.silence()
        if not self.wants_speech():
            return None
        found = voices.speaking_voice(self.nova)
        if found is None:
            return None
        provider, name = found
        from core.nova.voice.speech import make_speech
        speech = self.speech = make_speech(provider, voices.key_for(self.nova, provider), name,
                                           self.config.get("nova.voice_style") or "", self)
        speech.speaking.connect(self.speaking_changed)
        speech.finished.connect(speech.deleteLater)
        speech.start()
        return speech.feed

    def finish_answer(self) -> None:
        if self.speaking:
            self.speech.finish()

    @property
    def speaking(self) -> bool:
        return self.speech is not None and shiboken6.isValid(self.speech) and self.speech.isRunning()

    def silence(self) -> None:
        """Nova verstummt: Vorlesen und Hörprobe. Das Live-Gespräch hält STOPP selbst an (Nova.abort)."""
        if self.speaking:
            self.speech.stop()
        self.samples.stop_playing()

    def level(self) -> float:
        """0..1 für den Orb: wer gerade zu hören ist, Nova, die Hörprobe oder das Mikrofon."""
        levels = [0.0, self.samples.level(), self.recorder.level]
        if self.speaking:
            levels.append(float(self.speech.level))
        live = self.nova.live
        if live is not None and shiboken6.isValid(live):
            levels.append(float(live.level))
        return max(0.0, min(1.0, max(levels)))

    # --- Taste halten und Diktat -----------------------------------------------------------------
    def hold_started(self) -> None:
        """Taste gedrückt gehalten: Nova verstummt und hört zu, solange die Taste unten ist."""
        if not self.mic_enabled():
            return
        self.silence()
        live = self.nova.live
        if live is not None:
            live.interrupt()  # im Gespräch hört Nova ohnehin zu: Sie soll nur aufhören zu reden
            return
        if not self.recorder.recording:
            self.recorder.start(auto_stop=False)

    def hold_stopped(self) -> None:
        if self.recorder.recording and not self.recorder.auto_stop:
            self.recorder.stop()

    def toggle_dictation(self) -> None:
        """Klick auf 🎤: diktieren, bis man eine Pause macht (oder noch einmal klickt)."""
        if self.recorder.recording:
            self.recorder.stop()
            return
        self.silence()
        settings = self.config.get("nova") or {}
        self.recorder.start(auto_stop=bool(settings.get("listen_auto_stop", True)),
                            silence=float(settings.get("listen_silence", 1.2) or 1.2),
                            max_seconds=float(self.config.get("launcher.voice_seconds", 60) or 60))

    def _dictation_models(self) -> list[str]:
        models = getattr(self.config, "models", None)
        try:
            return list(models("search")) if callable(models) else self.nova.gemini_models()
        except Exception:
            return self.nova.gemini_models()

    def _note(self, message: str) -> None:
        """Hinweis im Chat, aber nicht mitten in eine laufende Antwort hinein."""
        log.info("Nova Sprache: %s", message)
        if message and not self.nova.busy:
            self.nova.failed.emit(message)

    # --- Weckwort ------------------------------------------------------------------------------
    def _start_wake(self, asked: bool = False) -> None:
        if sys.platform != "win32":
            return
        from core.nova.voice import wake
        self.wake_problem = wake.problem()
        if self.wake_problem == "model":
            if asked:
                self.ask_wake_model()
            return
        if self.wake_problem:
            log.info("Weckwort aus: %s", self.wake_problem)
            return
        if self.wake is None:
            self.wake = wake.WakeListener(self, paused=self._wake_paused)
            self.wake.woke.connect(self._woke)
            self.wake.failed.connect(self._wake_failed)
            self.wake.active_changed.connect(self.wake_changed)
        phrase = self.config.get("nova.wake_phrase", wake.WAKE_PHRASE) or wake.WAKE_PHRASE
        device = self.config.get("nova.wake_device", "") or ""
        if not self.wake.running or self.wake.phrase != phrase or self.wake.device != device:
            self.wake.start(phrase, device)

    def _stop_wake(self) -> None:
        if self.wake is not None:
            self.wake.stop()

    def _wake_paused(self) -> bool:  # aus dem Weckwort-Thread
        nova = self.nova
        return (not self.mic_enabled() or self.speaking or self.recorder.recording or nova.live is not None
                or nova.worker is not None or bool(self.samples.now_playing))

    def _wake_failed(self, message: str) -> None:
        self.wake_problem = message
        log.info("Weckwort: %s", message)

    def _woke(self) -> None:
        if self.nova.busy or self.recorder.recording:
            return
        panel = getattr(self.nova.ctx, "nova_panel", None)
        if panel is not None and hasattr(panel, "reveal"):
            panel.reveal()
        if self.live_available():
            self.talk()
        else:
            self.toggle_dictation()

    def wake_model_missing(self) -> bool:
        from core.nova.voice import wake
        return wake.has_vosk() and not wake.model_ready()

    def ask_wake_model(self, parent=None) -> None:
        """Wie beim Nachladen von PresentMon: erst fragen, dann im Hintergrund laden."""
        if self._loading_model:
            return
        from PySide6.QtWidgets import QMessageBox
        from core import i18n
        from core.nova.voice import wake
        answer = QMessageBox.question(parent, "PopWin", i18n.translate(
            "Für das Weckwort „Nova“ braucht PopWin ein kleines deutsches Sprachmodell (Vosk, etwa {} MB). Es läuft "
            "offline auf deinem PC: Solange Nova schläft, verlässt kein Ton den Rechner. Jetzt laden?").format(wake.MODEL_MB))
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.download_wake_model()

    def download_wake_model(self) -> None:
        if self._loading_model:
            return
        self._loading_model = True

        def run() -> None:
            from core.nova.voice import wake
            try:
                wake.download_model()
                self.wake_model_loaded.emit("")
            except Exception as exc:  # Netz, Datei, kaputtes Archiv
                log.warning("Vosk-Modell nicht geladen: %s", exc)
                self.wake_model_loaded.emit(str(exc) or type(exc).__name__)
        threading.Thread(target=run, daemon=True, name="nova-vosk-laden").start()

    def _model_loaded(self, error: str) -> None:
        self._loading_model = False
        if error:
            from core import i18n
            self._note(f"{i18n.translate('Das Sprachmodell fürs Weckwort ließ sich nicht laden')}: {error}")
        elif self.started:
            self._apply()

    # --- Live-Gespräch ---------------------------------------------------------------------------
    def live_available(self) -> bool:
        from core.nova.voice.live import live_for
        return audio.sounddevice() is not None and live_for(self.nova) is not None

    def live_wanted(self) -> bool:
        """Getippte Nachrichten live beantworten? Nur mit Stimme im Live-Modus, und nur wenn der Live-Dienst die gewählte
        Stimme sprechen kann; sonst nimmt Nova das normale Modell und liest mit der gewählten Stimme vor."""
        settings = self.config.get("nova") or {}
        if not settings.get("speak") or settings.get("speak_engine", "live") != "live" or self.nova.live is not None:
            return False
        if audio.sounddevice() is None:
            return False
        from core.nova.voice.live import live_for, speaks
        found = live_for(self.nova)
        return found is not None and speaks(found[0], voices.chosen(settings))

    def talk(self) -> None:
        """🎤 gehalten, Orb, Weckwort: ein Gespräch beginnen; läuft eins, Nova unterbrechen oder „fertig“ sagen."""
        nova = self.nova
        live = nova.live
        if live is not None:
            speaker = live.speaker
            if speaker is not None and not speaker.idle():
                live.interrupt()
            else:
                live.finish_speaking()
            return
        if nova.worker is not None or not self.mic_enabled():
            return
        if not self.live_available():
            self.toggle_dictation()
            return
        self.start_live(nova._history(), "")

    def start_live(self, contents: list, typed: str = "") -> None:
        """Startet das Live-Gespräch; ohne Live-Dienst geht eine getippte Nachricht den normalen Weg."""
        from core.nova.voice.live import live_for
        nova = self.nova
        found = live_for(nova) if audio.sounddevice() is not None else None
        if found is None:
            if typed:
                nova._start(nova.api_key(), contents)
            else:
                self._note("Für ein Gespräch braucht Nova einen Gemini-Key und ein Mikrofon.")
            return
        cls, key = found
        self.silence()
        self.recorder.stop(send=False)
        talk = cls(nova, key, contents, typed)
        talk.heard.connect(nova.heard)
        talk.stage.connect(nova.stage)
        talk.listening.connect(nova.listening)
        talk.text.connect(nova.text)
        if hasattr(nova, "live_turn"):
            talk.turn_done.connect(nova.live_turn)
        talk.failed.connect(nova.failed)
        talk.event.connect(self._live_event)
        talk.finished.connect(lambda talk=talk: self._live_done(talk))
        nova.live = talk
        nova.busy_changed.emit(True)
        talk.start()

    def _live_event(self, kind: str, data) -> None:
        """Werkzeuge im Gespräch: dieselben Karten, Freigaben und Aufgabenlisten wie im Text-Chat."""
        if kind == "cost":
            self.nova.cost_changed.emit(float(data.get("today", 0.0)))
            return
        name = LIVE_EVENTS.get(kind)
        if name:
            getattr(self.nova, name).emit(data)

    def _live_done(self, talk) -> None:
        if self.nova.live is talk:
            self.nova.end_live(talk.heard_text, talk.answer, talk.all_exchanges())
        talk.deleteLater()
