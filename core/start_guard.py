"""Startprüfung nach einem Paket-Import: Kommt PopWin danach nicht hoch, nimmt sie den Import von selbst zurück.

Ablauf (nur aus dem Quellordner; die EXE schützt sich über core/overlay.py):
- `arm` merkt sich vor dem Schreiben, welcher Import auf Probe läuft, und legt eine Kopie dieser Datei zu den
  Sicherungen. Die Kopie ist der Helfer: Sie stammt aus dem Stand, der noch lief, ein Paket kann sie nicht beschädigen.
- Beim Neustart nach dem Import startet der Helfer PopWin und schaut zu. Stürzt es ab, bevor `started` kommt, spielt er
  die Sicherungen zurück und startet PopWin noch einmal.
- Startet PopWin ohne Helfer (Autostart, Doppelklick), übernimmt `begin` in main.py: Ein Fehler beim Start ruft den
  Helfer, und ein Absturz ohne Python-Fehler fällt beim nächsten Start auf.

Diese Datei benutzt nichts aus PopWin, damit sie auch neben kaputten Programmteilen und als Kopie läuft."""
from __future__ import annotations

import atexit
import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKUPS = ROOT / "config" / "package-backups"  # wie core.paths.PACKAGE_BACKUPS im Quellordner
PROBE_FILE = "startprobe.json"  # Importe auf Probe; weg, sobald PopWin damit sauber hochgekommen ist
NOTICE_FILE = "zurueckgesetzt.json"  # was zurückgenommen wurde, für den Hinweis nach dem Start
HELPER_FILE = "start_helfer.py"
HELPER_ENV = "POPWIN_STARTHELFER"
APP_MUTEX = "PopWin.SingleInstance"  # wie main._MUTEX_NAME
START_MUTEX = "PopWin.Starting"
ERROR_ALREADY_EXISTS = 183
SYNCHRONIZE = 0x00100000
POLL_S = 0.5
HANG_POLLS = 360  # rund 3 Minuten; gezählt statt gestoppt, damit Standby des PCs nicht als Hänger gilt
OLD_EXIT_S = 60
LOCKED_PAUSES_S = (0.1, 0.2, 0.4, 0.8)

_watching: Path | None = None  # Sicherungsordner, solange dieser Start noch nicht als gelungen gilt
_on_probe: list[str] = []  # die Importe, mit denen dieser Start läuft
_supervised = False


def write_atomic(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=target.parent, prefix=".popwin-", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        for pause in (*LOCKED_PAUSES_S, None):  # OneDrive oder der Virenscanner halten Dateien manchmal kurz fest
            try:
                os.replace(temporary, target)
                break
            except PermissionError:
                if pause is None:
                    raise
                time.sleep(pause)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


# --- Merker ----------------------------------------------------------------------------------
def probe(backups: Path) -> dict:
    """{"records": Sicherungsordner in Import-Reihenfolge, "attempts": Startversuche, "error": letzter Fehler} oder leer."""
    try:
        data = json.loads((Path(backups) / PROBE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) and isinstance(data.get("records"), list) else {}


def _save_probe(backups: Path, data: dict) -> None:
    write_atomic(Path(backups) / PROBE_FILE, json.dumps(data, ensure_ascii=False).encode("utf-8"))


def arm(backups: Path, record: str) -> None:
    """Vor dem Schreiben eines Imports. Laufen schon Importe auf Probe, gehört dieser dazu, und der Helfer bleibt der
    vom letzten Stand, der wirklich lief."""
    data = probe(backups)
    if not data:
        write_atomic(Path(backups) / HELPER_FILE, Path(__file__).read_bytes())
    _save_probe(backups, {"records": data.get("records", []) + [record], "attempts": 0, "error": ""})


# --- Zurücksetzen ------------------------------------------------------------------------------
def restore(folder: Path) -> None:
    """Stand vor einem Import wiederherstellen: gesicherte Dateien zurück, neu angelegte weg."""
    record_file = Path(folder) / "record.json"
    record = json.loads(record_file.read_text(encoding="utf-8"))
    root = Path(record["root"])
    for path in record["written"] + record["deleted"]:
        saved = Path(folder) / "files" / path
        if saved.is_file():
            write_atomic(root / path, saved.read_bytes())
        elif path in record["added"]:
            (root / path).unlink(missing_ok=True)
    record["undone"] = True
    write_atomic(record_file, json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8"))


def reset(backups: Path, error: str = "") -> list[str]:
    """Alle Importe auf Probe zurücknehmen, den neuesten zuerst. Liefert ihre Namen; leer = es gab nichts zu tun.
    Was jetzt in den Dateien steht, landet vorher in einem eigenen Ordner: Vielleicht hat jemand daran weitergearbeitet."""
    backups = Path(backups)
    data = probe(backups)
    aside = backups / f"zurueckgesetzt-{time.strftime('%Y%m%d-%H%M%S')}"
    names = []
    for folder in reversed([backups / name for name in data.get("records", [])]):
        try:
            record = json.loads((folder / "record.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # Import kam nie bis zum Schreiben
        if record.get("undone"):
            continue
        for path in record["written"]:
            current, kept = Path(record["root"]) / path, aside / path
            if current.is_file() and not kept.exists():
                kept.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(current, kept)
        restore(folder)
        names.insert(0, record["name"])
    if names:
        notice = {"names": names, "error": error or data.get("error", ""), "saved": str(aside)}
        write_atomic(backups / NOTICE_FILE, json.dumps(notice, ensure_ascii=False).encode("utf-8"))
    (backups / PROBE_FILE).unlink(missing_ok=True)
    return names


def take_notice(backups: Path) -> dict:
    """Hinweis auf ein Zurücksetzen, genau einmal; leer, wenn es keins gab."""
    target = Path(backups) / NOTICE_FILE
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        target.unlink()
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


# --- In PopWin -----------------------------------------------------------------------------------
def _already_starting() -> bool:
    """Läuft PopWin schon, oder startet es gerade? Dann sagt dieser Start nichts über den Import aus. Der eigene
    Start-Mutex bleibt absichtlich offen; Windows gibt ihn frei, sobald der Prozess endet, auch bei einem Absturz."""
    if os.name != "nt":
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenMutexW.restype = kernel32.CreateMutexW.restype = ctypes.c_void_p
    running = kernel32.OpenMutexW(SYNCHRONIZE, False, APP_MUTEX)
    if running:
        kernel32.CloseHandle(ctypes.c_void_p(running))
        return True
    kernel32.CreateMutexW(None, False, START_MUTEX)
    return ctypes.get_last_error() == ERROR_ALREADY_EXISTS


def begin(backups: Path = BACKUPS) -> None:
    """Ganz oben in main.py, vor allen anderen PopWin-Modulen."""
    global _watching, _supervised, _on_probe
    _supervised = bool(os.environ.pop(HELPER_ENV, ""))  # nicht an Programme weitergeben, die PopWin startet
    data = probe(backups)
    if not data or getattr(sys, "frozen", False) or os.environ.get("POPWIN_SMOKE") or _already_starting():
        return
    if data.get("attempts"):  # der letzte Start kam nicht bis `started` und konnte es auch nicht mehr melden
        _spawn_helper(backups, failed=True)
        sys.exit(1)
    _save_probe(backups, {**data, "attempts": 1})
    _watching, _on_probe = Path(backups), data["records"]
    atexit.register(_ended)


def started() -> None:
    """PopWin läuft (oder wurde normal beendet): Der Import hat die Probe bestanden."""
    global _watching
    if _watching is None:
        return
    backups, _watching = _watching, None
    newer = [name for name in probe(backups).get("records", []) if name not in _on_probe]
    if newer:  # kam erst während dieses Starts dazu und wartet noch auf seinen Neustart
        _save_probe(backups, {"records": newer, "attempts": 0, "error": ""})
    else:
        (backups / PROBE_FILE).unlink(missing_ok=True)


def _ended() -> None:
    """PopWin endet, bevor der Start als gelungen galt: Grund festhalten und, falls niemand zuschaut, den Helfer holen."""
    if _watching is None:
        return
    error = getattr(sys, "last_value", None)
    text = "".join(traceback.format_exception(error)) if error is not None else ""
    _save_probe(_watching, {**probe(_watching), "error": text})
    if not _supervised:
        _spawn_helper(_watching, failed=True)


def restart(command: list[str], root: Path = ROOT, backups: Path = BACKUPS) -> None:
    """PopWin neu starten; steht ein Import auf Probe, schaut der Helfer dabei zu."""
    if probe(backups) and not getattr(sys, "frozen", False):
        _spawn_helper(backups, failed=False)
    else:
        _popen(command, root)


def _popen(command: list[str], root: Path, env: dict | None = None) -> subprocess.Popen:
    return subprocess.Popen(command, cwd=root, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _spawn_helper(backups: Path, failed: bool) -> None:
    windowless = Path(sys.executable).with_name("pythonw.exe")
    helper = Path(backups) / HELPER_FILE
    _popen([str(windowless if windowless.exists() else sys.executable), str(helper if helper.exists() else __file__),
            str(ROOT), str(backups), str(os.getpid()), "failed" if failed else "watch"], ROOT)


# --- Der Helfer (eigener Prozess) ------------------------------------------------------------------
def _wait_for_exit(pid: int) -> None:
    """Erst wenn das alte PopWin weg ist, sind sein Mutex und seine Dateien frei."""
    import psutil
    try:
        psutil.Process(pid).wait(OLD_EXIT_S)
    except psutil.Error:  # schon beendet, oder es hängt beim Beenden: trotzdem weitermachen
        pass


def _launch(root: Path, watched: bool) -> subprocess.Popen:
    env = {**os.environ, HELPER_ENV: "1"} if watched else None
    return _popen([sys.executable, str(root / "main.py")], root, env)


def watch(process: subprocess.Popen, backups: Path, polls: int = HANG_POLLS, pause: float = POLL_S) -> str:
    """Schaut einem Start zu. Leer = gelungen, sonst was schiefging."""
    reported = False  # der neue Stand kennt die Startprüfung und hat sich gemeldet
    for _ in range(polls):
        code = process.poll()
        data = probe(backups)
        if not data or code == 0 or (reported and not data.get("attempts")):
            return ""
        reported = reported or bool(data.get("attempts"))
        if code is not None:
            return data.get("error") or f"PopWin ist beim Start abgestürzt (Code {code & 0xFFFFFFFF:#x})."
        time.sleep(pause)
    if not reported:  # dieser Stand kennt die Startprüfung nicht und meldet sich nie
        (backups / PROBE_FILE).unlink(missing_ok=True)
        return ""
    process.kill()
    process.wait()
    return "PopWin hing beim Start."


def help_start(root: Path, backups: Path, pid: int, failed: bool) -> None:
    _wait_for_exit(pid)
    error = "" if failed else watch(_launch(root, watched=True), backups)
    if (failed or error) and reset(backups, error):
        _launch(root, watched=False)


if __name__ == "__main__":
    help_start(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), sys.argv[4] == "failed")
