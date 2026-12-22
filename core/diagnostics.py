"""Diagnose: Fehler dieser und der letzten Sitzung, Systeminfo und ein bereinigtes Log zum Weitergeben.

Ein Fehler soll nicht still verschwinden: `DiagnosticHub.error` meldet ihn, die Oberfläche zeigt dann einen kurzen
Hinweis (höchstens einmal in zehn Minuten). Beim Export werden Benutzername, Pfade unter dem Benutzerprofil und
E-Mail-Adressen ersetzt, damit man das Log bedenkenlos weitergeben kann."""
from __future__ import annotations

import faulthandler
import getpass
import json
import logging
import platform
import re
import sys
import tempfile
import time
import zipfile
from collections import deque
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QObject, Signal

from core.paths import DATA_DIR

log = logging.getLogger(__name__)
SESSION_MARK = "=== PopWin-Sitzung beginnt ==="
MAX_RECORDS = 200
HINT_GAP = 600.0  # Sekunden zwischen zwei Fehler-Hinweisen
LINE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}[,.]\d+) (\w+) ([^:]+): (.*)$")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


# --- Bereinigen ---------------------------------------------------------------------
def sanitize(text: str, user: str = "", home: str = "") -> str:
    """Ersetzt Benutzerprofil-Pfade (mit / und \\, beliebige Schreibweise), den Benutzernamen als ganzes Wort und
    E-Mail-Adressen durch Platzhalter."""
    user = user or _user()
    home = home or str(Path.home())
    result = text
    if home:
        variants = {home, home.replace("\\", "/"), home.replace("/", "\\")}
        for variant in sorted(variants, key=len, reverse=True):
            result = re.sub(re.escape(variant), "<Profil>", result, flags=re.IGNORECASE)
    result = EMAIL.sub("<E-Mail>", result)
    if user and len(user) >= 3:
        result = re.sub(rf"(?<![\w]){re.escape(user)}(?![\w])", "<Benutzer>", result, flags=re.IGNORECASE)
    return result


def _user() -> str:
    try:
        return getpass.getuser()
    except Exception:  # ohne Anmeldename (Dienst, Container)
        return ""


# --- Log lesen ---------------------------------------------------------------------
def parse_lines(lines: list[str]) -> list[dict]:
    """Logzeilen in Einträge; Folgezeilen (Tracebacks) hängen am Eintrag davor."""
    entries: list[dict] = []
    for line in lines:
        match = LINE.match(line.rstrip("\n"))
        if match:
            entries.append({"time": match[1], "level": match[2], "name": match[3], "message": match[4]})
        elif entries and line.strip():
            entries[-1]["message"] += "\n" + line.rstrip("\n")
    return entries


def sessions(entries: list[dict]) -> list[list[dict]]:
    """Teilt die Einträge an den Sitzungs-Markern; die letzte Liste ist die laufende Sitzung."""
    result: list[list[dict]] = [[]]
    for entry in entries:
        if SESSION_MARK in entry["message"]:
            result.append([])
        else:
            result[-1].append(entry)
    return [session for session in result if session] or [[]]


def problems(entries: list[dict]) -> list[dict]:
    return [entry for entry in entries if entry["level"] in ("WARNING", "ERROR", "CRITICAL")]


def read_log(log_dir: Path) -> list[dict]:
    lines: list[str] = []
    for name in ("popwin.log.1", "popwin.log"):  # die ältere Datei zuerst
        try:
            lines += (log_dir / name).read_text(encoding="utf-8", errors="replace").splitlines(True)
        except OSError:
            continue
    return parse_lines(lines)


def last_session_problems(log_dir: Path) -> list[dict]:
    """Warnungen und Fehler der vorigen Sitzung (vor dem letzten Start)."""
    all_sessions = sessions(read_log(log_dir))
    return problems(all_sessions[-2]) if len(all_sessions) >= 2 else []


# --- Laufende Sitzung --------------------------------------------------------------------
class DiagnosticHub(QObject):
    """Sammelt Warnungen und Fehler dieser Sitzung und meldet Fehler, gedrosselt, an die Oberfläche."""
    error = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.records: deque[dict] = deque(maxlen=MAX_RECORDS)
        self.last_hint = 0.0
        self.handler = RingHandler(self)

    def add(self, entry: dict, is_error: bool) -> None:
        self.records.append(entry)
        if is_error and time.monotonic() - self.last_hint >= HINT_GAP:
            self.last_hint = time.monotonic()
            self.error.emit(entry["message"].splitlines()[0][:160])


class RingHandler(logging.Handler):
    def __init__(self, hub: DiagnosticHub):
        super().__init__(level=logging.WARNING)
        self.hub = hub

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
            if record.exc_info and record.exc_info[1] is not None:
                message += f"\n{type(record.exc_info[1]).__name__}: {record.exc_info[1]}"
            entry = {"time": datetime.fromtimestamp(record.created).strftime("%Y-%m-%d %H:%M:%S"),
                     "level": record.levelname, "name": record.name, "message": message}
            self.hub.add(entry, record.levelno >= logging.ERROR)
        except Exception:  # ein Fehler beim Melden eines Fehlers darf nie weitere auslösen
            pass


# --- Systeminfo und Export ---------------------------------------------------------------
def system_info(version: str, screens: list[tuple[str, int, int, float]], dev: bool) -> dict:
    """Was beim Nachvollziehen hilft, ohne Persönliches: Versionen, Windows, Bildschirme (Name, Größe, Skalierung)."""
    try:
        from PySide6 import __version__ as pyside
    except ImportError:
        pyside = "?"
    return {"PopWin": version, "Dev-Build": dev, "Windows": platform.platform(), "Python": sys.version.split()[0],
            "PySide6": pyside, "Bildschirme": [f"{name}: {width}×{height} @ {round(ratio * 100)} %"
                                             for name, width, height, ratio in screens]}


def format_entry(entry: dict) -> str:
    return f"{entry['time']} {entry['level']} {entry['name']}: {entry['message']}"


def export_zip(target: Path, log_dir: Path, info: dict, settings: dict) -> Path:
    """Bereinigte Logs, Systeminfo und die Einstellungen ohne Privates in eine ZIP-Datei."""
    target = Path(target)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in ("popwin.log.1", "popwin.log"):
            path = log_dir / name
            if path.is_file():
                archive.writestr(name.replace(".log", ".txt"), sanitize(path.read_text(encoding="utf-8", errors="replace")))
        archive.writestr("system.json", sanitize(json.dumps(info, ensure_ascii=False, indent=2)))
        archive.writestr("einstellungen.json", sanitize(json.dumps(settings, ensure_ascii=False, indent=2, default=str)))
    return target


def default_export_name() -> str:
    return f"PopWin-Diagnose-{datetime.now():%Y%m%d-%H%M}.zip"


def popwin_processes(processes) -> list[tuple[str, float, float]]:
    """(Name, RAM in MB, CPU in %) der PopWin-Prozesse: Hauptprogramm, Hintergrund, Apps. `processes` sind psutil-Prozesse."""
    result = []
    for process in processes:
        try:
            with process.oneshot():
                cmdline = " ".join(process.cmdline()).lower()
                name = process.name()
                if "popwin" not in cmdline and "popwin" not in name.lower():
                    continue
                part = next((word for word in ("wallpaper", "explorer", "editor", "terminal", "studio", "stream",
                                               "watchdog", "nova_tool", "tts") if f" {word}" in cmdline), "PopWin")
                result.append((part, process.memory_info().rss / 1024 ** 2, process.cpu_percent(None)))
        except Exception:  # Prozess ist weg oder gehört einem anderen Benutzer
            continue
    return sorted(result, key=lambda row: row[1], reverse=True)


class LoadReader(QObject):
    """Liest die Last der PopWin-Prozesse in einem Hintergrund-Thread. Jeden Prozess fragt er nur einmal, ob er zu PopWin
    gehört: Alle 2 s die Befehlszeile aller Programme zu lesen hielt die Oberfläche jedes Mal rund 140 ms an."""
    ready = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._known: dict[int, object] = {}  # PID -> psutil-Prozess von PopWin, sonst None
        self._busy = False

    def request(self) -> None:
        import threading
        if not self._busy:
            self._busy = True
            threading.Thread(target=self._read, name="PopWin-Last", daemon=True).start()

    def _read(self) -> None:
        import psutil
        rows = []
        try:
            pids = set(psutil.pids())
            self._known = {pid: process for pid, process in self._known.items() if pid in pids}
            for pid in pids - set(self._known):
                self._known[pid] = None
                try:
                    process = psutil.Process(pid)
                    if "popwin" in process.name().lower() or "popwin" in " ".join(process.cmdline()).lower():
                        self._known[pid] = process
                except Exception:  # schon wieder weg oder gehört dem System
                    continue
            rows = popwin_processes([process for process in self._known.values() if process is not None])
        except Exception:
            log.debug("Last nicht lesbar", exc_info=True)
        self._busy = False
        try:
            self.ready.emit(rows)
        except RuntimeError:  # PopWin geht gerade zu
            pass


__all__ = ["SESSION_MARK", "DiagnosticHub", "sanitize", "parse_lines", "sessions", "problems", "read_log",
           "last_session_problems", "system_info", "export_zip", "format_entry", "default_export_name", "popwin_processes"]


# --- Hänger der Oberfläche ---------------------------------------------------------------
FREEZE_TICK = 0.05  # so oft meldet sich der UI-Thread
FREEZE_LIMIT = 0.12  # länger still: Tasten und Mausklicks warten spürbar
FREEZE_DEPTH = 6
CPU_EVERY = 5  # alle so viele Takte ohne Hänger misst die Wache die Rechenzeit der Threads neu (Ausgangsstand)
FREEZE_OTHERS_MS = 250  # ab so langen Hängern steht im Log auch, was die anderen Threads gerade tun
FREEZE_OTHERS_GAP = 30.0  # Sekunden zwischen zwei solchen Zeilen
# Wer hier wartet, hält die Oberfläche nicht auf
IDLE_FILES = ("threading.py", "queue.py", "selectors.py", "socket.py", "ssl.py", "subprocess.py")
CPU_SHOWN_MS = 20  # wer während eines Hängers weniger Rechenzeit hatte, fehlt in der Aufstellung
SELF_BUSY = 0.6  # so viel der Hängerzeit hat der Hauptthread selbst gerechnet: Er war es selbst
OTHER_BUSY = 0.5  # so viel rechnete ein anderer Thread, während der Hauptthread wartete


OWN_PARTS = ("core/", "ui/", "config/", "extensions/", "main.py")


def own_file(path: str, root: str) -> str:
    """Pfad relativ zu PopWin, leer bei fremdem Code. In der EXE nennt Python nur den relativen Pfad, und Dateien aus
    importierten Paketen liegen im Overlay-Ordner."""
    path = path.replace("\\", "/")
    for base in (root, str(DATA_DIR / "overlay")):
        base = base.replace("\\", "/").rstrip("/") + "/"
        if path.startswith(base):
            return path[len(base):]
    return path if path.startswith(OWN_PARTS) else ""


def freeze_spot(frame, root: str, depth: int = FREEZE_DEPTH) -> str:
    """Die PopWin-Stellen im Python-Stapel, innerste zuerst: „ui/taskbar.py:2010 _refresh ‹ main.py:640 _tick“."""
    parts = []
    while frame is not None and len(parts) < depth:
        path = own_file(frame.f_code.co_filename, str(root))
        if path and path != "core/diagnostics.py":
            parts.append(f"{path}:{frame.f_lineno} {frame.f_code.co_name}")
        frame = frame.f_back
    return " ‹ ".join(parts) or "Qt/Windows (ohne Python-Code)"


def busy_threads(frames: dict, root: str, skip: set[int], names: dict[int, str]) -> str:
    """Welche anderen Threads gerade etwas tun (nicht nur warten). Hält einer davon lange den Python-Lock (GIL),
    steht die Oberfläche still, und ihr eigener Stapel zeigt nur zufällig die Stelle, an der sie gerade war."""
    parts = []
    for ident, frame in frames.items():
        if ident in skip or frame is None:
            continue
        inner = frame.f_code.co_filename.replace("\\", "/").rsplit("/", 1)[-1]
        if inner in IDLE_FILES:
            continue
        spot = freeze_spot(frame, root, 3)
        if spot.startswith("Qt/Windows"):
            spot = f"{inner}:{frame.f_lineno} {frame.f_code.co_name}"  # fremdes Paket, z. B. psutil oder comtypes
        parts.append(f"{names.get(ident, ident)}: {spot}")
    return "; ".join(sorted(parts))


def thread_cpu() -> dict[int, float]:
    """Rechenzeit (Sekunden) jedes Threads dieses Prozesses nach Windows-Thread-Kennung, auch der ohne Python
    (Qt, Rust, COM). Leer, wenn Windows sie nicht verrät."""
    try:
        import psutil
        return {thread.id: thread.user_time + thread.system_time for thread in psutil.Process().threads()}
    except Exception:  # psutil fehlt oder der Prozess darf sich selbst nicht lesen
        return {}


def freeze_cause(ms: float, before: dict[int, float], after: dict[int, float], main: int,
                 names: dict[int, str]) -> tuple[str, str]:
    """Wer während eines Hängers gerechnet hat: (kurzes Urteil, Aufstellung). Rechnet der Hauptthread selbst fast
    die ganze Zeit, hält ihn eigene Arbeit auf (Zeichnen in Qt, Windows, Python). Rechnet er kaum, aber ein anderer
    Thread viel, wartet er auf den Python-Lock (GIL). Rechnet keiner, wartet er auf Windows oder eine andere App.
    `before` stammt von kurz vor dem Hänger, `after` von seinem Ende."""
    if not before or not after or ms <= 0:
        return "", ""
    used = {ident: (after[ident] - before.get(ident, 0.0)) * 1000 for ident in after}  # neu: alles seit dem Start
    own = used.get(main, 0.0)
    others = sorted(((spent, ident) for ident, spent in used.items() if ident != main and spent >= CPU_SHOWN_MS),
                    reverse=True)
    parts = [f"Hauptthread {round(own)} ms"] + [f"{names.get(ident, f'Thread {ident}')} {round(spent)} ms"
                                                for spent, ident in others[:4]]
    if own >= SELF_BUSY * ms:
        verdict = "Hauptthread rechnet selbst"
    elif others and others[0][0] >= OTHER_BUSY * ms:
        verdict = f"wartet auf {names.get(others[0][1], f'Thread {others[0][1]}')} (Python-Lock)"
    else:
        verdict = "wartet auf Windows oder eine andere App"
    return verdict, "Rechenzeit: " + ", ".join(parts)


STACK_THREAD = re.compile(r"^(?:Current thread|Thread) 0x([0-9a-f]+)")
STACK_LINE = re.compile(r'^  File "(.*)", line (\d+) in (.*)$')
STACK_ESCAPE = re.compile(r"\\x([89a-f][0-9a-f])|\\u([0-9a-f]{4})")  # so schreibt faulthandler Umlaute


def parse_stacks(text: str) -> dict:
    """Ausgabe von faulthandler als {Thread: innerster Frame}, mit denselben Feldern wie echte Frames."""
    def plain(part: str) -> str:
        return STACK_ESCAPE.sub(lambda match: chr(int(match[1] or match[2], 16)), part)
    stacks: dict = {}
    ident = last = None
    for line in text.splitlines():
        head = STACK_THREAD.match(line)
        if head:
            ident, last = int(head[1], 16), None
            continue
        entry = STACK_LINE.match(line)
        if entry is None or ident is None:
            continue
        frame = SimpleNamespace(f_code=SimpleNamespace(co_filename=plain(entry[1]), co_name=plain(entry[3])),
                                f_lineno=int(entry[2]), f_back=None)
        if last is None:
            stacks[ident] = frame
        else:
            last.f_back = frame
        last = frame
    return stacks


def read_stacks(target) -> dict:
    """Python-Stapel aller Threads, ohne einen Frame festzuhalten. sys._current_frames() ginge kürzer, hält aber die
    lokalen Variablen am Leben: Der QPainter eines paintEvent überlebt dann das Zeichnen, und Qt stürzt ab.
    `target` ist eine offene Datei; faulthandler schreibt direkt hinein."""
    target.seek(0)
    target.truncate()
    faulthandler.dump_traceback(target, all_threads=True)
    target.seek(0)
    return parse_stacks(target.read().decode("ascii", errors="replace"))


class FreezeWatch(QObject):
    """Merkt, wenn der UI-Thread länger als FREEZE_LIMIT nicht drankommt, und wo er gerade steckt. Ein Hintergrund-
    Thread liest dafür den Python-Stapel des UI-Threads; gesammelt je Stelle mit Anzahl und längster Dauer."""

    def __init__(self, root, parent=None):
        super().__init__(parent)
        import threading
        from PySide6.QtCore import QTimer
        self.root = str(root)
        self.on_freeze = None  # (Stelle, ms, Urteil), aus dem Thread der Wache; siehe core/feature_guard.py
        self.spots: dict[str, list[float]] = {}  # Stelle -> [Anzahl, längste ms, Summe ms]
        self._beat = time.monotonic()
        self._main = threading.get_ident()
        self._main_native = threading.get_native_id()
        self.causes: dict[str, dict[str, int]] = {}  # Stelle -> Urteil -> Anzahl
        self._cpu: dict[int, float] = {}
        self._others = ""
        self._others_logged = 0.0
        self._running = True
        self._awake = threading.Event()
        self._awake.set()
        self._timer = QTimer(self, interval=int(FREEZE_TICK * 1000))
        self._timer.timeout.connect(self._alive)
        self._timer.start()
        self._thread = threading.Thread(target=self._watch, name="PopWin-Hängerwache", daemon=True)
        self._thread.start()

    def _alive(self) -> None:
        self._beat = time.monotonic()

    def pause(self, paused: bool) -> None:
        """Im Spiel ruht die Wache: Sie weckt PopWin sonst 40-mal pro Sekunde, und niemand bedient gerade die Oberfläche."""
        if paused:
            self._awake.clear()
            self._timer.stop()
        elif self._running:
            self._beat = time.monotonic()
            self._timer.start()
            self._awake.set()

    def stop(self) -> None:
        self._running = False
        self._awake.set()
        self._timer.stop()

    def _watch(self) -> None:
        seen: dict[str, int] = {}
        frozen_since = None
        tick = 0
        dump = tempfile.TemporaryFile()
        while self._running:
            time.sleep(FREEZE_TICK)
            if not self._awake.is_set():
                frozen_since, seen = None, {}
                self._awake.wait()
                self._cpu = {}  # nach der Pause neu messen, sonst zählte die ganze Spielzeit mit
                continue
            beat = self._beat
            gap = time.monotonic() - beat
            if gap > FREEZE_LIMIT:
                if frozen_since != beat:  # neuer Hänger
                    frozen_since = beat
                    frames = read_stacks(dump)
                    frame = frames.get(self._main)
                    self._others = self._busy_others(frames)
                    seen = {}
                    spot = freeze_spot(frame, self.root)
                    seen[spot] = seen.get(spot, 0) + 1
                else:
                    frame = read_stacks(dump).get(self._main)
                    spot = freeze_spot(frame, self.root)
                    seen[spot] = seen.get(spot, 0) + 1
                self._longest = gap
            elif frozen_since is not None and seen:
                ms = getattr(self, "_longest", gap) * 1000
                verdict, detail = self._cause(ms)
                self.record(max(seen, key=seen.get), ms, self._others, verdict, detail)
                frozen_since, seen = None, {}
                self._cpu, tick = thread_cpu(), 0
            elif frozen_since is None:
                tick += 1
                if tick >= CPU_EVERY or not self._cpu:
                    self._cpu, tick = thread_cpu(), 0

    def _busy_others(self, frames: dict) -> str:
        try:
            import threading
            names = {thread.ident: thread.name for thread in threading.enumerate()}
            return busy_threads(frames, self.root, {self._main, threading.get_ident()}, names)
        except Exception:  # die Wache selbst darf nie stolpern
            return ""

    def _cause(self, ms: float) -> tuple[str, str]:
        """Urteil über den gerade beendeten Hänger. Der Ausgangsstand ist von vor dem Hänger: Hält ein anderer Thread
        den Python-Lock fest, kommt auch die Wache erst nach dem Hänger wieder dran."""
        try:
            import threading
            names = {thread.native_id: thread.name for thread in threading.enumerate() if thread.native_id}
            return freeze_cause(ms, self._cpu, thread_cpu(), self._main_native, names)
        except Exception:  # die Wache selbst darf nie stolpern
            return "", ""

    def record(self, spot: str, ms: float, others: str = "", verdict: str = "", detail: str = "") -> None:
        entry = self.spots.setdefault(spot, [0, 0.0, 0.0])
        entry[0] += 1
        entry[1] = max(entry[1], ms)
        entry[2] += ms
        if self.on_freeze is not None:
            self.on_freeze(spot, ms, verdict)
        if verdict:
            causes = self.causes.setdefault(spot, {})
            causes[verdict] = causes.get(verdict, 0) + 1
        if entry[0] == 1 or entry[0] % 25 == 0:
            log.warning("Oberfläche hing %d ms (%d. Mal) in %s%s", ms, entry[0], spot,
                        f" ({verdict}; {detail})" if verdict else "")
        now = time.monotonic()
        if (others or detail) and ms >= FREEZE_OTHERS_MS and now - self._others_logged >= FREEZE_OTHERS_GAP:
            self._others_logged = now
            log.warning("Während des Hängers (%d ms in %s) liefen: %s%s", ms, spot, others or "nur wartende Threads",
                        f" ({verdict}; {detail})" if verdict else "")

    def report(self, limit: int = 10) -> list[str]:
        """Die teuersten Stellen; dahinter, was dort meistens los war (siehe freeze_cause)."""
        ranked = sorted(self.spots.items(), key=lambda item: item[1][2], reverse=True)[:limit]
        lines = []
        for spot, (count, longest, total) in ranked:
            causes = self.causes.get(spot)
            why = ""
            if causes:
                verdict, times = max(causes.items(), key=lambda item: item[1])
                why = f" [meist: {verdict}, {times}×]"
            lines.append(f"{int(count)}× bis {int(longest)} ms (zusammen {int(total)} ms): {spot}{why}")
        return lines
