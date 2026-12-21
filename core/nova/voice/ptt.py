"""Taste halten (Standard F9): solange sie gedrückt ist, hört Nova zu; beim Loslassen geht der Text ab.

Die Taste gilt global, auch wenn PopWin nicht vorn ist. Ein kleiner Thread fragt dafür alle 30 ms GetAsyncKeyState ab,
so kommt sich nichts mit den Low-Level-Hooks von core/shell_hooks.py in die Quere. Unter Linux und in Tests passiert
nichts. HoldKey ist die reine Zustandsmaschine (ohne Windows testbar).

Recorder nimmt auf, solange gehalten oder diktiert wird, und schreibt mit dem bestehenden Diktat (Gemini) mit: Unterwegs
kommt alle paar Sekunden eine Zwischenfassung (fürs Eingabefeld), am Ende der fertige Text. Das Mikrofon ist nur in
dieser Zeit offen und meidet ein Bluetooth-Headset, wenn es ein anderes gibt (core/nova/voice/audio.py).
"""
from __future__ import annotations

import logging
import sys
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal

from core.nova.voice import audio

log = logging.getLogger(__name__)

POLL_SECONDS = 0.03
MIN_HOLD = 0.25  # kürzer ist ein versehentliches Tippen: Das Mikro geht gar nicht erst auf
MAX_HOLD = 120.0  # klemmt die Taste, hört Nova trotzdem irgendwann auf
DEFAULT_KEY = "f9"
PARTIAL_SECONDS = 1.6  # so oft zeigt das Eingabefeld, was Nova bisher verstanden hat
TICK_MS = 150


def key_code(text: str) -> int | None:
    """'f9' -> virtueller Tastencode. Nur eine einzelne Taste, ohne Strg/Alt (die braucht man fürs Halten nicht)."""
    names = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "pause": 0x13, "scrolllock": 0x91, "capslock": 0x14,
             **{f"f{i}": 0x6F + i for i in range(1, 25)}, "insert": 0x2D, "home": 0x24, "end": 0x23}
    name = (text or "").strip().lower()
    if name in names:
        return names[name]
    if len(name) == 1 and name.isalnum():
        return ord(name.upper())
    return None


class HoldKey:
    """Aus „gedrückt / nicht gedrückt“ in festen Abständen werden Ereignisse: start, stop, tap (zu kurz)."""
    IDLE, DOWN, HOLDING = "idle", "down", "holding"

    def __init__(self, min_hold: float = MIN_HOLD, max_hold: float = MAX_HOLD):
        self.min_hold = min_hold
        self.max_hold = max_hold
        self.state = self.IDLE
        self.since = 0.0

    def feed(self, down: bool, now: float) -> list[str]:
        if self.state == self.IDLE:
            if down:
                self.state, self.since = self.DOWN, now
                return self.feed(True, now) if self.min_hold <= 0 else []
            return []
        if self.state == self.DOWN:
            if not down:
                self.state = self.IDLE
                return ["tap"]
            if now - self.since >= self.min_hold:
                self.state = self.HOLDING
                return ["start"]
            return []
        if self.state == self.HOLDING:
            if not down:
                self.state = self.IDLE
                return ["stop"]
            if now - self.since >= self.max_hold:
                self.state = "stuck"  # erst nach dem Loslassen wieder bereit
                return ["stop"]
            return []
        if not down:  # stuck
            self.state = self.IDLE
        return []


class KeyWatcher(QObject):
    """Meldet Halten und Loslassen der Taste, global. Signale kommen im Hauptthread an."""
    pressed = Signal()
    released = Signal()
    tapped = Signal()

    def __init__(self, parent=None, poll=None):
        super().__init__(parent)
        self.key = DEFAULT_KEY
        self.poll = poll  # zum Testen: (code) -> gedrückt?
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, key: str) -> bool:
        self.stop()
        self.key = key or DEFAULT_KEY
        poll = self.poll
        if poll is None:
            if sys.platform != "win32":
                return False
            poll = _windows_poll()
            if poll is None:
                return False
        code = key_code(self.key)
        if code is None:
            log.info("Taste halten: unbekannte Taste %r", self.key)
            return False
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(poll, code, self._stop), daemon=True, name="nova-ptt")
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(0.5)

    def _run(self, poll, code: int, stop: threading.Event) -> None:
        machine = HoldKey()
        signals = {"start": self.pressed, "stop": self.released, "tap": self.tapped}
        while not stop.wait(POLL_SECONDS):
            try:
                down = bool(poll(code))
            except Exception:
                down = False
            for event in machine.feed(down, time.monotonic()):
                signals[event].emit()


def _windows_poll():
    try:
        import ctypes
        user32 = ctypes.windll.user32
        user32.GetAsyncKeyState.restype = ctypes.c_short
        return lambda code: user32.GetAsyncKeyState(code) & 0x8000
    except Exception as exc:
        log.info("Taste halten nicht verfügbar: %s", exc)
        return None


class SilenceGate:
    """Merkt am Pegel, ob jemand spricht und wann er fertig ist (Weckwort und Diktat ohne Taste hören damit auf).
    Die ersten Stücke zeigen, wie laut die Stille ist."""
    NOISE_BLOCKS = 3
    FLOOR = 350.0  # leiser ist nie Sprache (RMS)
    FACTOR = 3.0
    NO_SPEECH = 8.0  # so lange wartet Nova aufs erste Wort

    def __init__(self, silence: float = 1.2):
        self.silence = silence
        self.noise: list[float] = []
        self.spoke = False
        self.last_voice = 0.0
        self.started: float | None = None

    def threshold(self) -> float:
        noise = sum(self.noise) / len(self.noise) if self.noise else 0.0
        return max(self.FLOOR, noise * self.FACTOR)

    def feed(self, rms: float, now: float) -> None:
        if self.started is None:
            self.started = now
        if len(self.noise) < self.NOISE_BLOCKS and not self.spoke:
            self.noise.append(rms)
            return
        if rms >= self.threshold():
            self.spoke = True
            self.last_voice = now

    def finished(self, now: float) -> bool:
        if self.spoke:
            return now - self.last_voice >= self.silence
        return self.started is not None and now - self.started >= self.NO_SPEECH


class Recorder(QObject):
    """Nimmt auf und schreibt mit. Signale: state(an/aus), partial(Text bisher), done(fertiger Text), failed(Meldung).

    transcribe(wav) -> Worker mit den Signalen transcribed(str) und failed(str); Standard ist das Gemini-Diktat.
    Zum Testen lassen sich Mikrofon (make_mic) und Mitschrift (transcribe) ersetzen."""
    state = Signal(bool)
    partial = Signal(str)
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, parent=None, key_source=None, models_source=None, device_source=None, transcribe=None, make_mic=None):
        super().__init__(parent)
        self.key_source = key_source or (lambda: "")
        self.models_source = models_source or (lambda: [])
        self.device_source = device_source or (lambda: "")
        self.transcribe = transcribe or self._gemini_worker
        self.make_mic = make_mic or (lambda on_chunk, device: audio.Microphone(on_chunk, audio.RATE_IN, device))
        self.microphone = None
        self.gate: SilenceGate | None = None
        self.auto_stop = False
        self.max_seconds = MAX_HOLD
        self._frames: list[bytes] = []
        self._lock = threading.Lock()
        self._started = 0.0
        self._last_partial = 0.0
        self._partial_worker = None
        self._final_worker = None
        self._timer = QTimer(self, interval=TICK_MS)
        self._timer.timeout.connect(self._tick)

    @property
    def recording(self) -> bool:
        return self.microphone is not None

    @property
    def level(self) -> float:
        microphone = self.microphone
        return float(getattr(microphone, "level", 0.0)) if microphone is not None else 0.0

    def start(self, auto_stop: bool = False, silence: float = 1.2, max_seconds: float = MAX_HOLD) -> bool:
        """auto_stop: hört nach einer Pause von selbst auf (Weckwort, Diktat per Klick). Taste halten: nein."""
        if self.recording:
            return True
        if not self.key_source():
            self.failed.emit("Für die Spracheingabe braucht es einen Gemini API-Key.")
            return False
        with self._lock:
            self._frames = []
        self.gate = SilenceGate(silence)
        self.auto_stop = auto_stop
        self.max_seconds = max_seconds
        microphone = self.make_mic(self._on_chunk, self.device_source() or "")
        try:
            microphone.open()
        except Exception as exc:
            log.info("Mikrofon nicht verfügbar: %s", exc)
            self.failed.emit("Das Mikrofon konnte nicht geöffnet werden.")
            return False
        self.microphone = microphone
        self._started = self._last_partial = time.monotonic()
        self._timer.start()
        self.state.emit(True)
        return True

    def _on_chunk(self, chunk: bytes) -> None:  # Audio-Thread
        with self._lock:
            self._frames.append(chunk)
        gate = self.gate
        if gate is not None:
            gate.feed(audio.loudness(chunk), time.monotonic())

    def audio(self) -> bytes:
        with self._lock:
            return b"".join(self._frames)

    def _tick(self) -> None:
        if not self.recording:
            self._timer.stop()
            return
        now = time.monotonic()
        gate = self.gate
        if now - self._started >= self.max_seconds or (self.auto_stop and gate is not None and gate.finished(now)):
            self.stop()
        elif gate is not None and gate.spoke and now - self._last_partial >= PARTIAL_SECONDS:
            self._show_partial(now)

    def _show_partial(self, now: float) -> None:
        if self._partial_worker is not None:  # eine Zwischenfassung auf einmal reicht
            return
        self._last_partial = now
        worker = self._partial_worker = self.transcribe(audio.wav_bytes(self.audio(), audio.RATE_IN))
        worker.transcribed.connect(lambda text: self.recording and text and self.partial.emit(text))
        worker.finished.connect(lambda: setattr(self, "_partial_worker", None))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def stop(self, send: bool = True) -> None:
        """Mikro zu. send: das Gesagte mitschreiben und als done melden; sonst verwerfen."""
        microphone, self.microphone = self.microphone, None
        if microphone is None:
            return
        self._timer.stop()
        microphone.close()
        self.state.emit(False)
        data = self.audio()
        gate = self.gate
        if not send:
            return
        if not data or (gate is not None and not gate.spoke):  # nur Stille: nichts verschicken, was Tokens kostet
            self.failed.emit("Ich habe nichts gehört.")
            return
        worker = self._final_worker = self.transcribe(audio.wav_bytes(data, audio.RATE_IN))
        worker.transcribed.connect(self.done)
        worker.failed.connect(self.failed)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _gemini_worker(self, wav: bytes):
        from core.gemini_client import TranscribeWorker
        return TranscribeWorker(self.key_source(), self.models_source(), wav, self)
