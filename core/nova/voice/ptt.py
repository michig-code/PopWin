"""Taste halten (Standard F9): solange sie gedrückt ist, hört Nova zu; beim Loslassen geht der Text ab.

Die Taste gilt global, auch wenn PopWin nicht vorn ist. Ein kleiner Thread fragt dafür alle 30 ms GetAsyncKeyState ab,
so kommt sich nichts mit den Low-Level-Hooks von core/shell_hooks.py in die Quere. Unter Linux und in Tests passiert
nichts. HoldKey ist die reine Zustandsmaschine (ohne Windows testbar).
"""
from __future__ import annotations

import logging
import sys
import threading
import time

from PySide6.QtCore import QObject, Signal

log = logging.getLogger(__name__)

POLL_SECONDS = 0.03
MIN_HOLD = 0.25  # kürzer ist ein versehentliches Tippen: Das Mikro geht gar nicht erst auf
MAX_HOLD = 120.0  # klemmt die Taste, hört Nova trotzdem irgendwann auf
DEFAULT_KEY = "f9"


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
