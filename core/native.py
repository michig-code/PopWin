"""Rust-Core (Beta): zeitkritische Teile von PopWin in Rust, Quellcode in native/.

Das Modul `popwin_native` (core/popwin_native.pyd) übernimmt, wenn „Rust-Core“ in den Einstellungen (Beta) an ist:
- die globalen Maus- und Tastatur-Hooks (Desktop-Rechtsklick, Win+S, Win-Taste allein) in einem eigenen Thread ohne
  Python, damit die Maus nie auf Python warten muss,
- die Fensterliste der Taskbar und die Vollbild-Abfragen (ein EnumWindows-Durchlauf ohne Python-Rückrufe).
Fehlt das Modul oder ist der Schalter aus, läuft alles wie bisher in Python. Umschalten wirkt nach einem Neustart.

Zum Vergleichen schreibt PopWin in popwin.log, wie lange die Abfragen im Schnitt dauern („Leistung …“)."""
from __future__ import annotations

import logging
import time

log = logging.getLogger(__name__)
CONFIG_KEY = "rust_core"
_module = None
_load_error = ""
_active = False


def _load():
    global _module, _load_error
    if _module is None and not _load_error:
        try:
            from core import popwin_native  # type: ignore[attr-defined]
            _module = popwin_native
        except Exception as exc:  # fehlt in diesem Build, falsche Python-Version oder kein Windows
            _load_error = str(exc) or type(exc).__name__
    return _module


def available() -> bool:
    """Ist das Rust-Modul in diesem PopWin enthalten und ladbar?"""
    return _load() is not None


def load_error() -> str:
    _load()
    return _load_error


def version() -> str:
    module = _load()
    return str(getattr(module, "__version__", "")) if module else ""


def activate(enabled: bool) -> bool:
    """Beim Start einmal aufrufen. Gibt zurück, ob Rust-Core jetzt wirklich läuft."""
    global _active
    _active = bool(enabled) and available()
    if enabled and not _active:
        log.warning("Rust-Core ist eingeschaltet, aber nicht verfügbar (%s). PopWin nutzt Python.", _load_error)
    elif _active:
        log.info("Rust-Core aktiv (popwin_native %s)", version())
    return _active


def active() -> bool:
    return _active


def module():
    """Das Rust-Modul, wenn Rust-Core aktiv ist, sonst None."""
    return _module if _active else None


def engine() -> str:
    return "Rust" if _active else "Python"


class Timing:
    """Misst, wie lange eine oft laufende Abfrage braucht, und schreibt alle `every` Aufrufe einen Schnitt ins Log.
    So lassen sich Python und Rust direkt vergleichen, ohne Messprogramm."""

    def __init__(self, name: str, every: int = 1000):
        self.name, self.every = name, every
        self.calls = self.total_ns = self.max_ns = 0

    def add(self, started_ns: int) -> None:
        spent = time.perf_counter_ns() - started_ns
        self.calls += 1
        self.total_ns += spent
        self.max_ns = max(self.max_ns, spent)
        if self.calls >= self.every:
            self.flush()

    def flush(self) -> None:
        if self.calls:
            log.info("Leistung %s (%s): %d Aufrufe, Schnitt %.1f µs, max %.1f µs", self.name, engine(), self.calls,
                     self.total_ns / self.calls / 1000, self.max_ns / 1000)
        self.calls = self.total_ns = self.max_ns = 0
