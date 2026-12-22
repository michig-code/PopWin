"""Selbstschutz: Macht eine einzelne Funktion immer wieder Ärger, pausiert PopWin nur sie, der Rest läuft weiter.

Ärger heißt: Fehler im Code der Funktion, Hänger, die dort entstehen, oder ein Absturz mitten darin. Schuld bekommt eine
Funktion nur, wenn die innerste PopWin-Stelle ihr gehört. Was nur über sie aufgerufen wurde, etwa ein Neuaufbau der
Taskbar nach einer geänderten Einstellung, zählt nicht. Im Zweifel bleibt alles an."""
from __future__ import annotations

import faulthandler
import logging
import re
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal

from core.diagnostics import own_file

log = logging.getLogger(__name__)
CONFIG_KEY = "diagnostics.guard"
PAUSED_KEY = "diagnostics.paused"  # Schalter -> Version, mit der pausiert wurde
CRASHES_KEY = "diagnostics.crashes"  # Schalter -> Zeiten der letzten Abstürze
ERROR, FREEZE, CRASH = "error", "freeze", "crash"
WINDOW_S = 300.0  # nur was so dicht beieinander liegt, zählt zusammen
LIMITS = {ERROR: 5, FREEZE: 3}
LONG_FREEZE_MS = 500  # kürzere Hänger merkt sich nur die Diagnose
CRASH_LIMIT = 2
CRASH_DAYS = 7
# Helfer, die jede Funktion benutzt: Stecken sie fest, liegt es an dem, der sie gerufen hat.
NEUTRAL = ("core/win_api.py", "core/native.py", "core/i18n.py", "core/diagnostics.py", "core/feature_guard.py",
           "config/config_manager.py", "ui/base.py", "ui/animation.py")
PYTHON_LOCK = "(Python-Lock)"  # Urteil der Hängerwache: Ein anderer Thread war schuld
SPOT = re.compile(r"([\w./-]+\.py):\d+")
FATAL = re.compile(r"Fatal Python error:|Windows fatal exception: (access violation|stack overflow|int divide by zero)")
DUMP_LINE = re.compile(r'File "([^"]+)", line \d+')


@dataclass(frozen=True)
class Guarded:
    path: str  # Schalter in den Einstellungen
    label: str
    files: tuple[str, ...]


FEATURES: tuple[Guarded, ...] = (
    Guarded("fps_overlay.enabled", "FPS-Overlay in Spielen", ("ui/fps_overlay.py", "core/fps_monitor.py")),
    Guarded("game_library.enabled", "Spiele-Bibliothek", ("ui/games_window.py", "core/game_library.py")),
    Guarded("music_history.enabled", "Musik-Verlauf", ("core/music_history.py", "ui/music_history_view.py",
                                                      "ui/widgets/music_history.py")),
    Guarded("lyrics.enabled", "Songtexte", ("core/lyrics.py", "ui/lyrics_view.py", "ui/widgets/lyrics.py")),
    Guarded("calendar.enabled", "Kalender", ("ui/calendar_panel.py", "core/calendar_events.py")),
    Guarded("brightness.enabled", "Helligkeit pro Bildschirm", ("core/brightness.py",)),
    Guarded("wallpaper.enabled", "Animierter Hintergrund", ("core/wallpapers.py",)),
    Guarded("season.enabled", "Winter und Silvester", ("core/season.py",)),
    Guarded("shelf.enabled", "Ablage", ("core/shelf.py", "ui/shelf.py")),
    Guarded("taskbar.preview", "Fenster-Vorschau", ("ui/task_preview.py",)),
    Guarded("window_rules.enabled", "Fenster-Regeln", ("core/window_placer.py", "core/window_rules.py")),
    Guarded("privacy.clipboard_history", "Zwischenablage-Verlauf", ("core/clip_history.py", "ui/clip_panel.py")),
    Guarded("performance.overload_hint", "Hinweis bei Überlastung", ("core/perf_watch.py", "ui/perf_hint.py")),
)


def owner(files: list[str]) -> Guarded | None:
    """Wem gehört die innerste Stelle? `files` relativ zu PopWin, innerste zuerst."""
    for file in files:
        if file not in NEUTRAL:
            return next((feature for feature in FEATURES if file in feature.files), None)
    return None


def spot_files(spot: str) -> list[str]:
    """Dateien aus einer Stelle der Hängerwache: „ui/a.py:3 x ‹ main.py:9 y“."""
    return SPOT.findall(spot)


def traceback_files(tb, root: str) -> list[str]:
    found = []
    while tb is not None:
        name = own_file(tb.tb_frame.f_code.co_filename, root)
        if name:
            found.append(name)
        tb = tb.tb_next
    return found[::-1]


def dump_files(text: str, root: str) -> list[str]:
    """Der abgestürzte Thread aus der letzten Aufzeichnung von faulthandler, innerste Stelle zuerst."""
    header = max(text.rfind("Windows fatal exception:"), text.rfind("Fatal Python error:"))
    start = text.find("Current thread", max(header, 0))
    if header < 0 or start < 0 or not FATAL.match(text, header):
        return []  # manche Ausnahmen fängt Windows selbst ab, die sind kein Absturz
    block = text[start:].split("\n\n", 1)[0]
    return [name for name in (own_file(path, root) for path in DUMP_LINE.findall(block)) if name]


class ErrorTap(logging.Handler):
    """Hört Fehler mit Traceback mit. Kommt aus jedem Thread, deshalb nur ein Signal an den Hauptthread."""

    def __init__(self, guard: "FeatureGuard"):
        super().__init__(level=logging.ERROR)
        self.guard = guard

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if record.exc_info and record.exc_info[2] is not None:
                feature = owner(traceback_files(record.exc_info[2], self.guard.root))
                if feature is not None:
                    self.guard.trouble.emit(feature.path, ERROR)
        except Exception:  # der Selbstschutz darf nie selbst zum Fehler werden
            pass


class FeatureGuard(QObject):
    trouble = Signal(str, str)  # Schalter, Art
    paused = Signal(object, str, int)  # Guarded, Art, wie oft

    def __init__(self, config, root: str, version: str, folder: Path, clock=time.monotonic, parent=None):
        super().__init__(parent)
        self.config, self.root, self.version, self.folder, self.clock = config, root, version, folder, clock
        self._times: dict[tuple[str, str], deque] = defaultdict(deque)
        self.handler = ErrorTap(self)
        self._dump = None
        self.trouble.connect(self.report, Qt.ConnectionType.QueuedConnection)

    # --- Ärger zählen ------------------------------------------------------------------
    def on_freeze(self, spot: str, ms: float, verdict: str) -> None:
        """Aus dem Thread der Hängerwache."""
        if ms < LONG_FREEZE_MS or PYTHON_LOCK in verdict:
            return
        feature = owner(spot_files(spot))
        if feature is not None:
            self.trouble.emit(feature.path, FREEZE)

    def report(self, path: str, kind: str) -> None:
        now = self.clock()
        times = self._times[path, kind]
        times.append(now)
        while now - times[0] > WINDOW_S:
            times.popleft()
        if len(times) >= LIMITS[kind]:
            count = len(times)
            times.clear()
            self.pause(path, kind, count)

    def pause(self, path: str, kind: str, count: int) -> None:
        feature = next((item for item in FEATURES if item.path == path), None)
        if feature is None or not self.config.get(CONFIG_KEY, True) or not self.config.get(path):
            return
        log.warning("Selbstschutz: %s pausiert (%s, %d-mal)", path, kind, count)
        self.config.set(PAUSED_KEY, {**self.pauses(), path: self.version}, record=False)
        self.config.set(path, False, record=False)
        self.paused.emit(feature, kind, count)

    # --- Pausiertes --------------------------------------------------------------------
    def pauses(self) -> dict[str, str]:
        return dict(self.config.get(PAUSED_KEY) or {})

    def paused_features(self) -> list[Guarded]:
        """Was der Selbstschutz ausgeschaltet hat und noch aus ist."""
        known = self.pauses()
        return [feature for feature in FEATURES if feature.path in known and not self.config.get(feature.path)]

    def resume(self, path: str) -> None:
        self.forget(path)
        self.config.set(path, True, record=False)

    def forget(self, path: str) -> None:
        """Aus lassen: ab jetzt eine normale Einstellung."""
        self.config.set(PAUSED_KEY, {key: value for key, value in self.pauses().items() if key != path}, record=False)

    def retry_after_update(self) -> list[Guarded]:
        """Mit einer neuen Version bekommt jede pausierte Funktion eine neue Chance."""
        again = [feature for feature in self.paused_features() if self.pauses()[feature.path] != self.version]
        for feature in again:
            self.resume(feature.path)
        return again

    # --- Abstürze ----------------------------------------------------------------------
    @property
    def dump_path(self) -> Path:
        return self.folder / "absturz.txt"

    @property
    def marker_path(self) -> Path:
        return self.folder / ".laeuft"

    def start(self) -> None:
        """Beim Start: Endete die letzte Sitzung mit einem Absturz in einer Funktion? Danach neu mitschreiben."""
        self.retry_after_update()
        try:
            crashed = self.marker_path.exists()
            text = self.dump_path.read_text(encoding="utf-8", errors="replace") if crashed and self.dump_path.exists() else ""
            feature = owner(dump_files(text, self.root)) if text else None
            if text:
                log.error("PopWin ist zuletzt abgestürzt:\n%s", text[text.rfind("Current thread"):][:1500])
            if feature is not None:
                self._crashed(feature)
            self.marker_path.write_text(self.version, encoding="utf-8")
            self._dump = open(self.dump_path, "w", encoding="utf-8")  # bleibt offen: faulthandler schreibt direkt hinein
            faulthandler.enable(self._dump, all_threads=False)
        except OSError as exc:
            log.info("Absturz-Aufzeichnung nicht möglich: %s", exc)

    def _crashed(self, feature: Guarded) -> None:
        now = time.time()
        crashes = dict(self.config.get(CRASHES_KEY) or {})
        recent = [stamp for stamp in crashes.get(feature.path, []) if now - stamp < CRASH_DAYS * 86400] + [now]
        if len(recent) >= CRASH_LIMIT:
            self.pause(feature.path, CRASH, len(recent))
            recent = []
        crashes[feature.path] = recent
        self.config.set(CRASHES_KEY, crashes, record=False)

    def stop(self) -> None:
        """Ordentlich beendet: kein Absturz."""
        if self._dump is not None:
            faulthandler.disable()
            self._dump.close()
            self._dump = None
        self.marker_path.unlink(missing_ok=True)
