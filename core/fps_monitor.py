"""FPS messen mit Intels PresentMon (MIT-Lizenz, github.com/GameTechDev/PresentMon).

PresentMon liest die Bildausgabe eines Programms über ETW mit. PopWin startet die Konsolen-Version für genau einen
Prozess (das Spiel vorne), liest ihre CSV-Zeilen in einem Hintergrund-Thread und rechnet daraus FPS, 1 % Low und
Frametime. Die Rechnungen sind reine Funktionen (prüfbar ohne Windows).

Aufräumen ist wichtig, sonst bleiben ETW-Sitzungen übrig: PopWin nutzt einen eigenen Sitzungsnamen, übernimmt beim
Start eine liegengebliebene Sitzung (--stop_existing_session) und beendet sie nach dem Stoppen ausdrücklich
(--terminate_existing_session). Geht das Spiel zu, beendet sich PresentMon selbst (--terminate_on_proc_exit).

Rechte: ETW-Sitzungen dürfen nur Administratoren und Mitglieder der Gruppe „Leistungsprotokollbenutzer“
(S-1-5-32-559) starten. `grant_rights` nimmt das eigene Konto nach einer Admin-Rückfrage einmal in die Gruppe auf;
wirksam wird das nach dem nächsten Anmelden.

Mitgeliefert wird PresentMon in fester Version (build.py legt es nach `presentmon/` ins Paket). Fehlt es (etwa nach
einem Paket-Update ohne Neuinstallation), lädt PopWin es nach Rückfrage in den Datenordner, mit derselben Prüfung.
"""
from __future__ import annotations

import hashlib
import logging
import math
import os
import subprocess
import tempfile
import threading
import time
import urllib.request
from collections import Counter, deque
from pathlib import Path

from core.paths import DATA_DIR, ROOT

log = logging.getLogger(__name__)

PRESENTMON_VERSION = "2.6.0"
PRESENTMON_URL = (f"https://github.com/GameTechDev/PresentMon/releases/download/v{PRESENTMON_VERSION}/"
                  f"PresentMon-{PRESENTMON_VERSION}-x64.exe")
# Geprüft am 09.12.2026: eigener Download und der Digest, den GitHub zur Release-Datei anzeigt, stimmen überein.
PRESENTMON_SHA256 = "b2a706bc6ad475749e3b7e3409263aa1e6906d45bdcf993f6dbc0f660188f1af"
LICENSE_URL = f"https://raw.githubusercontent.com/GameTechDev/PresentMon/v{PRESENTMON_VERSION}/LICENSE.txt"
LICENSE_SHA256 = "4c949341b1893c8c6ad82f7fb4eedf622cd1fd9c22a9af8f19b2dac19d1947b6"
EXE_NAME = "PresentMon.exe"
LICENSE_NAME = "LICENSE.txt"
SESSION = "PopWinFPS"  # eigener Sitzungsname: stört kein anderes PresentMon und lässt sich gezielt beenden
PERF_LOG_USERS_SID = "S-1-5-32-559"  # Gruppe „Leistungsprotokollbenutzer“, in jeder Sprache gleich
BUNDLED_DIR = ROOT / "presentmon"
DATA_PM_DIR = DATA_DIR / "presentmon"

FPS_WINDOW_MS = 1000.0  # FPS und Frametime: die letzte Sekunde
LOW_WINDOW_MS = 10_000.0  # 1 % Low: die letzten zehn Sekunden
MAX_FRAME_MS = 5000.0  # längere Abstände sind Pausen (Ladebildschirm, minimiert), keine Frames
STALE_S = 5.0  # so lange ohne neue Zeile: keine FPS anzeigen
KEEP_FRAMES = 20_000


# --- Rechnen (rein, ohne Windows) --------------------------------------------------------
def recent(times: list[float], window_ms: float) -> list[float]:
    """Die letzten Frametimes, die zusammen gerade `window_ms` erreichen (älteste zuerst)."""
    total, count = 0.0, 0
    for value in reversed(times):
        total += value
        count += 1
        if total >= window_ms:
            break
    return times[len(times) - count:] if count else []


def fps_of(times: list[float], window_ms: float = FPS_WINDOW_MS) -> float | None:
    """Bilder pro Sekunde über das Zeitfenster: Anzahl / Summe der Abstände."""
    part = recent(times, window_ms)
    total = sum(part)
    return len(part) * 1000.0 / total if part and total > 0 else None


def frametime_of(times: list[float], window_ms: float = FPS_WINDOW_MS) -> float | None:
    """Mittlere Frametime in ms über das Zeitfenster."""
    part = recent(times, window_ms)
    return sum(part) / len(part) if part else None


def one_percent_low(times: list[float], window_ms: float = LOW_WINDOW_MS) -> float | None:
    """1 % Low als FPS: Mittel des langsamsten Hundertstels der Frames (mindestens eines), wie CapFrameX es rechnet."""
    part = recent(times, window_ms)
    if not part:
        return None
    worst = sorted(part, reverse=True)[:max(1, math.ceil(len(part) / 100))]
    mean = sum(worst) / len(worst)
    return 1000.0 / mean if mean > 0 else None


def parse_header(line: str) -> dict[str, int] | None:
    """Spaltennamen (klein) -> Stelle. None, wenn es keine Kopfzeile von PresentMon ist.
    v1 heißt die Spalte „msBetweenPresents“, v2 „MsBetweenPresents“; beides passt."""
    names = [part.strip().lower() for part in line.strip().split(",")]
    if "application" not in names or "msbetweenpresents" not in names:
        return None
    return {name: index for index, name in enumerate(names)}


def parse_row(line: str, columns: dict[str, int]) -> tuple[str, float] | None:
    """(Swapchain, Abstand zum vorigen Present in ms) aus einer CSV-Zeile; None bei Meldungen und kaputten Zeilen."""
    parts = line.strip().split(",")
    if len(parts) != len(columns):
        return None  # Warnung von PresentMon oder ein Komma im Programmnamen
    try:
        value = float(parts[columns["msbetweenpresents"]])
    except (ValueError, KeyError):
        return None  # „NA“ beim ersten Frame
    if not 0.0 < value <= MAX_FRAME_MS:
        return None
    chain = parts[columns["swapchainaddress"]] if "swapchainaddress" in columns else ""
    return chain, value


def main_chain(frames: list[tuple[str, float]], last: int = 600) -> str:
    """Die Swapchain mit den meisten Frames zuletzt: Spiele zeigen manchmal nebenher ein zweites Fenster (Launcher)."""
    counts = Counter(chain for chain, _value in frames[-last:])
    return counts.most_common(1)[0][0] if counts else ""


def frame_times(frames: list[tuple[str, float]]) -> list[float]:
    chain = main_chain(frames)
    return [value for name, value in frames if name == chain]


def summary(frames: list[tuple[str, float]]) -> dict[str, float | None]:
    """Alles, was das Overlay zeigt, aus den gesammelten Frames."""
    times = frame_times(frames)
    return {"fps": fps_of(times), "low": one_percent_low(times), "frametime": frametime_of(times)}


def command(exe: Path | str, pid: int) -> list[str]:
    return [str(exe), "--process_id", str(pid), "--output_stdout", "--v1_metrics", "--session_name", SESSION,
            "--stop_existing_session", "--terminate_on_proc_exit"]


def rights_problem(messages: list[str]) -> bool:
    """Hat PresentMon wegen fehlender Rechte abgebrochen?"""
    return any(line.lower().startswith("error") and "access denied" in line.lower() for line in messages)


# --- PresentMon finden und laden ------------------------------------------------------
def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


_verified: dict[str, tuple[int, int]] = {}  # Pfad -> (Größe, Zeit) beim letzten erfolgreichen Prüfen


def _verified_copy(path: Path) -> bool:
    """Die nachgeladene Kopie liegt in einem beschreibbaren Ordner: vor dem Start prüfen (ein Mal je Stand)."""
    try:
        stat = path.stat()
    except OSError:
        return False
    stamp = (stat.st_size, int(stat.st_mtime))
    if _verified.get(str(path)) == stamp:
        return True
    if PRESENTMON_SHA256 and sha256_of(path) == PRESENTMON_SHA256:
        _verified[str(path)] = stamp
        return True
    log.warning("PresentMon im Datenordner passt nicht zur erwarteten Prüfsumme: %s", path)
    return False


def find_presentmon() -> Path | None:
    """Erst die mitgelieferte Fassung im Programmordner, dann die nachgeladene im Datenordner."""
    bundled = BUNDLED_DIR / EXE_NAME
    if bundled.is_file():
        return bundled
    loaded = DATA_PM_DIR / EXE_NAME
    return loaded if loaded.is_file() and _verified_copy(loaded) else None


def _fetch(url: str, sha256: str, target: Path, timeout: float) -> None:
    """Lädt in eine Zwischendatei und legt sie nur bei passender Prüfsumme an ihren Platz."""
    if not sha256:
        raise ValueError("Keine Prüfsumme hinterlegt")
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(prefix=target.name + ".", suffix=".part", dir=target.parent)
    try:
        digest = hashlib.sha256()
        request = urllib.request.Request(url, headers={"User-Agent": "PopWin"})
        with os.fdopen(handle, "wb") as out, urllib.request.urlopen(request, timeout=timeout) as response:
            for block in iter(lambda: response.read(1 << 16), b""):
                digest.update(block)
                out.write(block)
        if digest.hexdigest() != sha256:
            raise ValueError(f"Prüfsumme stimmt nicht: {url}")
        os.replace(temp, target)
    finally:
        if os.path.exists(temp):
            os.remove(temp)


def download_presentmon(folder: Path = DATA_PM_DIR, timeout: float = 60.0) -> Path:
    """PresentMon samt Lizenztext in `folder` laden (geprüft). Fehler kommen als OSError/ValueError zurück."""
    target = folder / EXE_NAME
    if not (target.is_file() and PRESENTMON_SHA256 and sha256_of(target) == PRESENTMON_SHA256):
        _fetch(PRESENTMON_URL, PRESENTMON_SHA256, target, timeout)
    if not (folder / LICENSE_NAME).is_file():
        _fetch(LICENSE_URL, LICENSE_SHA256, folder / LICENSE_NAME, timeout)
    return target


# --- Rechte (Windows) -----------------------------------------------------------------
def has_rights() -> bool:
    """Darf PopWin eine ETW-Sitzung starten? Administrator oder Mitglied der Leistungsprotokollbenutzer.
    Im Zweifel ja: Dann versucht PresentMon es und meldet selbst, wenn es nicht geht."""
    try:
        import ctypes
        from ctypes import wintypes
        if ctypes.windll.shell32.IsUserAnAdmin():
            return True
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        sid = ctypes.c_void_p()
        if not advapi32.ConvertStringSidToSidW(PERF_LOG_USERS_SID, ctypes.byref(sid)):
            return True
        try:
            member = wintypes.BOOL()
            if not advapi32.CheckTokenMembership(None, sid, ctypes.byref(member)):
                return True
            return bool(member.value)
        finally:
            ctypes.windll.kernel32.LocalFree(sid)
    except Exception as exc:  # noqa: BLE001 - nur eine Vorabprüfung
        log.debug("Rechte für PresentMon nicht prüfbar: %s", exc)
        return True


def group_name() -> str:
    """Der Name der Gruppe in der Sprache dieses Windows (net localgroup braucht den Namen, nicht die SID)."""
    import ctypes
    from ctypes import wintypes
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    sid = ctypes.c_void_p()
    if not advapi32.ConvertStringSidToSidW(PERF_LOG_USERS_SID, ctypes.byref(sid)):
        return "Performance Log Users"
    try:
        name, domain = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256)
        name_size, domain_size, use = wintypes.DWORD(256), wintypes.DWORD(256), wintypes.DWORD()
        if advapi32.LookupAccountSidW(None, sid, name, ctypes.byref(name_size), domain, ctypes.byref(domain_size),
                                      ctypes.byref(use)):
            return name.value
        return "Performance Log Users"
    finally:
        ctypes.windll.kernel32.LocalFree(sid)


def user_account() -> str:
    """„PC\\Name“ des angemeldeten Kontos (auch bei Microsoft-Konten der lokale Name)."""
    import ctypes
    from ctypes import wintypes
    size = wintypes.ULONG(512)
    buffer = ctypes.create_unicode_buffer(size.value)
    try:
        if ctypes.windll.secur32.GetUserNameExW(2, buffer, ctypes.byref(size)):  # NameSamCompatible
            return buffer.value
    except Exception as exc:  # noqa: BLE001
        log.debug("Kontoname nicht lesbar: %s", exc)
    return f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}".lstrip("\\")


def grant_arguments(group: str, account: str) -> str:
    return f'localgroup "{group}" "{account}" /add'


def grant_rights(timeout_ms: int = 120_000) -> int | None:
    """Nimmt das eigene Konto in die Gruppe auf; Windows fragt nach Administratorrechten.
    Ergebnis: Exit-Code von net.exe (0 = geklappt), None = abgelehnt oder nicht startbar. Blockiert: nur im Thread rufen."""
    import ctypes
    from ctypes import wintypes

    class ShellExecuteInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
                    ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                    ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                    ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                    ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]

    info = ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x40  # SEE_MASK_NOCLOSEPROCESS
    info.lpVerb = "runas"
    info.lpFile = "net.exe"
    info.lpParameters = grant_arguments(group_name(), user_account())
    info.nShow = 0  # SW_HIDE
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)) or not info.hProcess:
        return None
    kernel32 = ctypes.windll.kernel32
    try:
        kernel32.WaitForSingleObject(info.hProcess, timeout_ms)
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code)):
            return None
        return int(code.value)
    finally:
        kernel32.CloseHandle(info.hProcess)


# --- Messen ---------------------------------------------------------------------------
class FpsMonitor:
    """Ein PresentMon für einen Prozess. `start` und `stop` kehren sofort zurück; gelesen wird im Hintergrund.
    Zustände: idle, starting, running, missing (kein PresentMon), no_rights, error."""

    def __init__(self, finder=find_presentmon):
        self._finder = finder
        self._lock = threading.Lock()
        self._frames: deque[tuple[str, float]] = deque(maxlen=KEEP_FRAMES)
        self._last_row = 0.0
        self._pid = 0
        self._process: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._stopping = threading.Event()
        self.state = "idle"
        self.message = ""

    @property
    def pid(self) -> int:
        return self._pid

    def start(self, pid: int) -> None:
        """Misst ab jetzt diesen Prozess. Derselbe noch einmal: nichts tun (auch nach einem Fehler nicht erneut)."""
        if not pid or pid == self._pid:
            return
        self.stop()
        previous = self._thread
        self._pid = pid
        self._stopping = threading.Event()
        with self._lock:
            self._frames.clear()
            self._last_row = 0.0
        self.state, self.message = "starting", ""
        self._thread = threading.Thread(target=self._run, args=(pid, self._stopping, previous),
                                        name="PopWin-FPS", daemon=True)
        self._thread.start()

    def stop(self, wait: float = 0.0) -> None:
        """Beendet PresentMon. Die ETW-Sitzung räumt der Lese-Thread danach selbst ab."""
        self._pid = 0
        self._stopping.set()
        process = self._process
        if process is not None and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass
        if self.state in ("starting", "running"):
            self.state = "idle"
        if wait and self._thread is not None:
            self._thread.join(wait)

    def snapshot(self) -> dict:
        with self._lock:
            frames = list(self._frames)
            stale = not self._last_row or time.monotonic() - self._last_row > STALE_S
        values = {"fps": None, "low": None, "frametime": None} if stale else summary(frames)
        return {**values, "state": self.state, "message": self.message}

    # --- Im Thread --------------------------------------------------------------------
    def _run(self, pid: int, stopping: threading.Event, previous: threading.Thread | None) -> None:
        if previous is not None:
            previous.join(10)  # erst muss die alte Sitzung weg, sonst räumt sie gleich die neue ab
        if stopping.is_set():
            return
        exe = self._finder()
        if exe is None:
            self._set_state(stopping, "missing")
            return
        messages: list[str] = []
        got_header = False
        try:
            process = subprocess.Popen(command(exe, pid), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            log.warning("PresentMon nicht startbar: %s", exc)
            self._set_state(stopping, "error", str(exc))
            return
        self._process = process
        if stopping.is_set():  # gestoppt, während wir starteten
            process.terminate()
        log.info("FPS-Messung für Prozess %s gestartet", pid)
        columns: dict[str, int] | None = None
        try:
            for line in process.stdout:
                if columns is None:
                    columns = parse_header(line)
                    if columns is not None:
                        got_header = True
                        self._set_state(stopping, "running")
                    elif line.strip() and len(messages) < 40:
                        messages.append(line.strip())
                    continue
                row = parse_row(line, columns)
                if row is not None:
                    with self._lock:
                        self._frames.append(row)
                        self._last_row = time.monotonic()
                elif line.lower().startswith(("error", "warning")) and len(messages) < 40:
                    messages.append(line.strip())
        except (OSError, ValueError) as exc:
            log.debug("PresentMon-Ausgabe nicht lesbar: %s", exc)
        finally:
            try:
                process.wait(5)
            except subprocess.TimeoutExpired:
                process.kill()
            self._process = None
        if stopping.is_set():
            self._end_session(exe)  # wir haben es abgeschossen: Die ETW-Sitzung bleibt sonst stehen
            return
        if rights_problem(messages):
            log.info("PresentMon: keine Rechte für die Messung")
            self._set_state(stopping, "no_rights")
        elif not got_header:
            log.warning("PresentMon beendet ohne Messung (%s): %s", process.returncode, " | ".join(messages[-5:]))
            self._set_state(stopping, "error", messages[-1] if messages else "")
        else:
            self._set_state(stopping, "idle")  # Spiel zu: PresentMon hat sich selbst sauber beendet

    def _set_state(self, stopping: threading.Event, state: str, message: str = "") -> None:
        if not stopping.is_set():
            self.state, self.message = state, message

    @staticmethod
    def _end_session(exe: Path) -> None:
        try:
            subprocess.run([str(exe), "--terminate_existing_session", "--session_name", SESSION],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            log.debug("PresentMon-Sitzung nicht beendet: %s", exc)

