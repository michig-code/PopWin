"""„Sag Bescheid, wenn’s fertig ist“: wartet, bis der Fortschritt eines Tasks verschwindet, und meldet sich dann.

Den Fortschritt liest core/task_progress.py aus der Windows-Taskleiste (nur Windows 11). Ein Ende meldet dort niemand
ausdrücklich: Der Balken ist einfach weg. War er schon fast voll, gilt das als fertig. Verschwand er früher, kann der
Vorgang auch abgebrochen worden sein; dann sagt PopWin das so und fährt den PC auf keinen Fall herunter."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QObject, QTimer, Signal

from core.task_progress import BUSY, ERROR, progress_for

GONE_S = 5.0  # so lange muss der Balken weg sein: Zwischen zwei Dateien verschwindet er oft kurz
SURE = 0.85  # ab diesem letzten Stand gilt ein verschwundener Balken als fertig
TICK_MS = 1500
DONE, UNSURE, FAILED = "fertig", "unklar", "fehler"


@dataclass
class Watch:
    """Ein beobachteter Task. `feed` bekommt den Stand (Zustand, Wert) oder None und liefert am Ende das Ergebnis."""
    key: str
    target: str
    name: str
    shutdown: bool = False
    value: float = 0.0
    state: str = ""
    gone_since: float | None = None

    def feed(self, progress: tuple[str, float] | None, now: float) -> str:
        if progress is not None:
            self.gone_since = None
            self.state = progress[0]
            if self.state != BUSY:  # „unbestimmt“ hat keinen Wert, der letzte echte bleibt
                self.value = progress[1]
            return ""
        if self.gone_since is None:
            self.gone_since = now
        if now - self.gone_since < GONE_S:
            return ""
        if self.state == ERROR:
            return FAILED
        return DONE if self.value >= SURE else UNSURE


class FinishWatcher(QObject):
    """Alle Beobachtungen. Läuft nur, solange es eine gibt, auch hinter einem Vollbild-Spiel."""
    finished = Signal(object, str)  # Watch, Ergebnis
    changed = Signal()

    def __init__(self, source, clock, parent=None):
        super().__init__(parent)
        self.source = source  # core.task_progress.TaskProgressWatcher
        self.clock = clock
        self.watches: dict[str, Watch] = {}
        self._timer = QTimer(self, interval=TICK_MS)
        self._timer.timeout.connect(self.tick)

    def add(self, watch: Watch) -> None:
        self.watches[watch.key] = watch
        self.source.request()
        self._timer.start()
        self.changed.emit()

    def remove(self, key: str) -> None:
        if self.watches.pop(key, None) is not None:
            self.changed.emit()
        if not self.watches:
            self._timer.stop()

    def tick(self) -> None:
        self.source.request()  # sonst schläft das Auslesen ein, wenn die Taskbar im Spiel ruht
        now = self.clock()
        if not self.source.readable:  # Explorer startet neu: Ein fehlender Balken sagt gerade nichts
            for watch in self.watches.values():
                watch.gone_since = None
            return
        for watch in list(self.watches.values()):
            found = progress_for(self.source.entries, watch.key, watch.target, watch.name)
            result = watch.feed((found.state, found.value) if found is not None else None, now)
            if result:
                self.remove(watch.key)
                self.finished.emit(watch, result)

    def stop(self) -> None:
        self._timer.stop()
        self.watches.clear()
