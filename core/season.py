"""Winter und Silvester: Schnee auf dem Desktop von Dezember bis Februar und in der Silvesternacht ein Feuerwerk.

Gezeichnet wird in einem eigenen Prozess (wallpaper/winter.py), damit Taskbar und Suche nie darauf warten. Hier steht nur,
wann er laufen soll. Er läuft über das Programmteil „wallpaper“: Neue Teile kennt eine schon installierte EXE nicht."""
from __future__ import annotations

import logging
import os
import subprocess
from datetime import datetime, timedelta

from PySide6.QtCore import QObject, QTimer

from core.paths import ROOT, app_command

log = logging.getLogger(__name__)
SNOW_MONTHS = (12, 1, 2)
SNOW, FIREWORKS, PREVIEW = "s", "f", "p"
WINTER_FLAG = "--winter"
CHECK_MS = 20_000
EARLY = timedelta(minutes=2)  # so früh steht der Prozess bereit
SHOW = timedelta(minutes=3)  # so lange dauert das Feuerwerk
MAX_FAILURES = 3


def show_at(now: datetime) -> datetime:
    """Das nächste Mitternacht zum 1. Januar; während das Feuerwerk läuft, das von gerade eben."""
    this_year = datetime(now.year, 1, 1)
    return this_year if now < this_year + SHOW else datetime(now.year + 1, 1, 1)


def fireworks_running(now: datetime) -> bool:
    start = show_at(now)
    return start <= now < start + SHOW


def wanted(now: datetime, settings: dict) -> str:
    """Was der Prozess jetzt zeigen soll; leer heißt: gar kein Prozess."""
    if not settings.get("enabled"):
        return ""
    snow = settings.get("snow", True) and now.month in SNOW_MONTHS
    fire = settings.get("fireworks", True) and show_at(now) - EARLY <= now
    return (SNOW if snow else "") + (FIREWORKS if fire else "")


class SeasonPlayer(QObject):
    def __init__(self, ctx, clock=datetime.now):
        super().__init__(ctx)
        self.ctx, self.clock = ctx, clock
        self.process: subprocess.Popen | None = None
        self.previewing: subprocess.Popen | None = None
        self.running = ""
        self.failures = 0
        self._timer = QTimer(self, interval=CHECK_MS)
        self._timer.timeout.connect(self.sync)
        ctx.config.changed.connect(lambda key: key.startswith("season") and self.sync())

    def start(self) -> None:
        self.sync()

    def sync(self) -> None:
        settings = self.ctx.config.get("season") or {}
        if settings.get("enabled"):
            self._timer.start()
        else:
            self._timer.stop()
            self.failures = 0
        modes = wanted(self.clock(), settings)
        alive = self.process is not None and self.process.poll() is None
        if modes == self.running and (alive or not modes):
            return
        if modes == self.running and self.process is not None and self.process.poll() not in (0, None):
            self.failures += 1  # 0 heißt: Bildschirme haben sich geändert, dann kommt er passend neu
        self._end()
        self.running = modes
        if modes and self.failures < MAX_FAILURES:
            self.process = self._launch(modes)

    def _launch(self, modes: str) -> subprocess.Popen | None:
        amount = str((self.ctx.config.get("season") or {}).get("amount", "normal"))
        try:
            return subprocess.Popen(app_command("wallpaper", WINTER_FLAG, modes, str(os.getpid()), amount), cwd=ROOT,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            log.warning("Winter nicht gestartet: %s", exc)
            return None

    def preview(self) -> None:
        """Einmal kurz ansehen, unabhängig vom Datum und vom Schalter."""
        if self.previewing is None or self.previewing.poll() is not None:
            self.previewing = self._launch(PREVIEW)

    def _end(self) -> None:
        process, self.process = self.process, None
        if process is not None and process.poll() is None:
            process.terminate()

    def stop(self) -> None:
        self._timer.stop()
        self._end()
        self.running = ""
        if self.previewing is not None and self.previewing.poll() is None:
            self.previewing.terminate()
