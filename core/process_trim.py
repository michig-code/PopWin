"""Windows entlasten: Hintergrund-Programme von Windows, die PopWin ersetzt oder die viele nicht brauchen,
werden beendet, solange PopWin läuft. Jedes einzeln einschaltbar, ab Werk ist alles aus.

Nur genau diese Programmnamen und nur in der eigenen Windows-Sitzung. Windows startet sie bei Bedarf selbst
wieder (z. B. Win+W für die Widgets); PopWin schaut deshalb jede Minute erneut nach."""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass

from PySide6.QtCore import QObject, QTimer

log = logging.getLogger(__name__)
CHECK_MS = 60_000
MAX_WAIT_S = 30 * 60  # so lange lässt PopWin ein Programm höchstens in Ruhe, das Windows immer wieder startet


@dataclass(frozen=True)
class Candidate:
    key: str
    label: str
    processes: tuple[str, ...]
    hint: str


CANDIDATES = (
    Candidate("widgets", "Windows-Widgets", ("widgets.exe", "widgetservice.exe"),
              "Die Widget-Leiste von Windows (Win+W). PopWin hat eigene Widgets."),
    Candidate("search", "Oberfläche der Windows-Suche", ("searchhost.exe",),
              "Nur das Suchfenster, nicht der Datei-Index. PopWin hat eine eigene Suche."),
    Candidate("gamebar", "Xbox Game Bar im Hintergrund", ("gamebar.exe", "gamebarftserver.exe"),
              "Win+G startet sie bei Bedarf wieder. Aus lassen, wenn du damit aufnimmst."),
    Candidate("phone", "Smartphone-Link im Hintergrund", ("phoneexperiencehost.exe",),
              "Nur einschalten, wenn du dein Handy nicht mit dem PC verbindest."),
    Candidate("copilot", "Copilot im Hintergrund", ("copilot.exe",),
              "Die Copilot-App von Microsoft. Nova bleibt davon unberührt."),
)
# Was PopWin nie anfasst, egal was in den Einstellungen steht
PROTECTED = {"explorer.exe", "dwm.exe", "csrss.exe", "winlogon.exe", "svchost.exe", "lsass.exe", "services.exe",
             "searchindexer.exe", "python.exe", "pythonw.exe", "popwin.exe"}


def wanted_names(enabled: dict) -> set[str]:
    """Programmnamen, die laut Einstellungen beendet werden sollen; Geschütztes fällt immer heraus."""
    names = {name for candidate in CANDIDATES if enabled.get(candidate.key) for name in candidate.processes}
    return names - PROTECTED


def matching(processes, names: set[str], session: int, own_pid: int) -> list:
    """Laufende Prozesse mit genau diesen Namen in der eigenen Sitzung, nie PopWin selbst."""
    found = []
    for process in processes:
        try:
            info = process.info
            if process.pid == own_pid or (info.get("name") or "").lower() not in names:
                continue
            if info.get("session", session) != session:
                continue
            found.append(process)
        except Exception:  # Prozess ist inzwischen weg
            continue
    return found


def _session_of(pid: int) -> int:
    import ctypes
    session = ctypes.c_ulong()
    ctypes.windll.kernel32.ProcessIdToSessionId(pid, ctypes.byref(session))
    return session.value


def trim(enabled: dict, skip: frozenset[str] | set[str] = frozenset()) -> list[str]:
    """Beendet die gewählten Programme einmal, außer `skip`; gibt zurück, was beendet wurde."""
    import psutil
    from core.system_status import snapshot_processes
    names = wanted_names(enabled) - skip
    if not names:
        return []
    session = _session_of(os.getpid())
    processes = []
    for pid, name, _cpu, _memory in snapshot_processes():  # ein Aufruf für alle statt einer je Prozess
        if name.lower() not in names:
            continue
        try:
            process = psutil.Process(pid)
            process.info = {"name": name, "session": _session_of(pid)}
        except Exception:  # schon wieder weg
            continue
        processes.append(process)
    stopped = []
    for process in matching(processes, names, session, os.getpid()):
        try:
            process.terminate()
            stopped.append(process.info.get("name", ""))
        except Exception as exc:
            log.debug("Nicht beendet: %s", exc)
    if stopped:
        log.info("Windows entlastet: %s", ", ".join(stopped))
    return stopped


class ProcessTrimmer(QObject):
    """Schaut jede Minute nach, aber nur, solange mindestens ein Haken gesetzt ist. Startet Windows ein Programm jedes Mal
    sofort neu (WidgetService), verdoppelt sich der Abstand bis 30 Minuten: Beenden und Neustarten im Minutentakt kostet
    mehr Leistung, als es spart."""

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config
        self.timer = QTimer(self, interval=CHECK_MS)
        self.timer.timeout.connect(self.run)
        self._busy = False
        self._waits: dict[str, tuple[float, float]] = {}  # Programm -> (wieder erlaubt ab, aktueller Abstand)
        config.changed.connect(lambda key: key.startswith("windows_trim") and self.sync())

    def enabled(self) -> dict:
        return self.config.get("windows_trim") or {}

    def sync(self) -> None:
        if any(self.enabled().values()):
            self.timer.start()
            QTimer.singleShot(2000, self.run)
        else:
            self.timer.stop()

    def resting(self, now: float) -> set[str]:
        return {name for name, (until, _wait) in self._waits.items() if now < until}

    def note_stopped(self, stopped: list[str], now: float) -> None:
        for name in {name.lower() for name in stopped}:
            until, wait = self._waits.get(name, (0.0, 0.0))
            again = wait and now - until < 2 * CHECK_MS / 1000  # gleich nach der Pause schon wieder da
            wait = min(MAX_WAIT_S, wait * 2) if again else CHECK_MS / 1000
            self._waits[name] = (now + wait - 5, wait)  # 5 s Spielraum, sonst verpasst der Minutentakt den Zeitpunkt

    def run(self) -> None:
        if not self._busy:
            self._busy = True
            threading.Thread(target=self._work, args=(dict(self.enabled()),), name="PopWin-Entlasten", daemon=True).start()

    def _work(self, enabled: dict) -> None:
        try:
            now = time.monotonic()
            self.note_stopped(trim(enabled, self.resting(now)), now)
        except Exception:
            log.debug("Entlasten fehlgeschlagen", exc_info=True)
        finally:
            self._busy = False
