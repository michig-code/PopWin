"""KeyStack – eigene globale Tastenkürzel, als PopWin-Erweiterung.

Kürzel können gestapelt werden: Strg+M → P  (erst Strg+M, dann P).
Läuft im PopWin-Prozess (kein eigenes Tray, kein eigener Autostart); die Einstellungen stehen in PopWins Config unter
`extensions.keystack`. Eine vorhandene KeyStack.json lässt sich im Fenster importieren.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path

from core.i18n import translate
from PySide6.QtCore import QObject, QPropertyAnimation, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QStackedWidget,
    QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

APP_NAME = "KeyStack"
VERSION = "0.1"

# ---------------------------------------------------------------- Win32
ASSETS = Path(__file__).resolve().parent.parent / "assets"


class _NoWindows:
    """Attrappe außerhalb von Windows (Tests unter Linux): jede Funktion tut nichts und liefert 0."""

    def __getattr__(self, _name):
        return lambda *_args, **_kwargs: 0


if os.name == "nt":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    ole32 = ctypes.WinDLL("ole32")
else:
    user32 = kernel32 = shell32 = ole32 = _NoWindows()

user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.PeekMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, ctypes.c_void_p]
user32.SetTimer.restype = ctypes.c_size_t
user32.KillTimer.argtypes = [wt.HWND, ctypes.c_size_t]
user32.GetKeyNameTextW.argtypes = [wt.LONG, wt.LPWSTR, ctypes.c_int]
user32.GetForegroundWindow.restype = wt.HWND
user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
user32.GetAncestor.restype = wt.HWND
user32.GetWindow.argtypes = [wt.HWND, wt.UINT]
user32.GetWindow.restype = wt.HWND
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.IsIconic.argtypes = [wt.HWND]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
kernel32.CloseHandle.argtypes = [wt.HANDLE]
shell32.ShellExecuteW.argtypes = [wt.HWND, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, ctypes.c_int]
shell32.ShellExecuteW.restype = ctypes.c_void_p

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY, WM_TIMER, WM_QUIT = 0x0312, 0x0113, 0x0012
WM_RELOAD = 0x8000 + 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x1, 0x2, 0x4
CREATE_NO_WINDOW, CREATE_NEW_CONSOLE = 0x08000000, 0x00000010

MOD_ORDER = [(MOD_CONTROL, "Strg", 0x11), (MOD_ALT, "Alt", 0x12), (MOD_SHIFT, "Umschalt", 0x10), (MOD_WIN, "Win", 0x5B)]
MODIFIER_VKS = {0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5}
EXTENDED_VKS = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0x6F, 0x90,
                0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3}
SPECIAL_NAMES = {
    0x20: "Leertaste", 0x0D: "Enter", 0x1B: "Esc", 0x09: "Tab", 0x08: "Rücktaste", 0x2E: "Entf", 0x2D: "Einfg",
    0x24: "Pos1", 0x23: "Ende", 0x21: "Bild↑", 0x22: "Bild↓", 0x25: "←", 0x26: "↑", 0x27: "→", 0x28: "↓",
    0x2C: "Druck", 0x13: "Pause", 0x14: "Feststell", 0x5D: "Menü", 0xB3: "Play/Pause", 0xB0: "Nächster",
    0xB1: "Vorheriger", 0xB2: "Stopp", 0xAD: "Stumm", 0xAE: "Leiser", 0xAF: "Lauter",
}
MEDIA_ACTIONS = [
    (0xB3, "Play / Pause"), (0xB0, "Nächster Titel"), (0xB1, "Vorheriger Titel"), (0xB2, "Stopp"),
    (0xAF, "Lauter"), (0xAE, "Leiser"), (0xAD, "Stumm schalten"),
]
ACTION_TYPES = [
    ("program", "Programm / Datei / Ordner starten"),
    ("url", "Webseite öffnen"),
    ("media", "Medientaste (Musik steuern)"),
    ("keys", "Tastenkombination senden"),
    ("text", "Text einfügen"),
    ("command", "Befehl ausführen"),
]
PROGRAM_MODES = [
    ("start", "Immer neu starten"),
    ("focus", "Nach vorne holen, falls schon offen"),
    ("toggle", "Umschalten: nach vorne ↔ minimieren"),
]


def vk_name(vk: int) -> str:
    if vk in SPECIAL_NAMES:
        return SPECIAL_NAMES[vk]
    if 0x70 <= vk <= 0x87:
        return f"F{vk - 0x6F}"
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk)
    if 0x60 <= vk <= 0x69:
        return f"Num {vk - 0x60}"
    ch = user32.MapVirtualKeyW(vk, 2) & 0xFFFF
    if ch:
        return chr(ch).upper()
    sc = user32.MapVirtualKeyW(vk, 0)
    buf = ctypes.create_unicode_buffer(32)
    if sc and user32.GetKeyNameTextW(sc << 16, buf, 32):
        return buf.value
    return f"Taste {vk:02X}"


def combo_text(combo) -> str:
    mods, vk = combo
    return "+".join([n for f, n, _ in MOD_ORDER if mods & f] + [vk_name(vk)])


def steps_text(steps) -> str:
    return "  →  ".join(combo_text(s) for s in steps) if steps else "—"


# ---------------------------------------------------------------- Hotkey-Engine
class HotkeyEngine(QObject):
    """Eigener Thread mit Win32-Nachrichtenschleife, RegisterHotKey + Stapel (Akkorde)."""

    triggered = Signal(str)   # Kürzel-ID
    chord_wait = Signal(str)  # Text des angefangenen Stapels, "" = vorbei
    status = Signal(dict)     # Kürzel-ID -> Fehlertext ("" = bereit)

    def __init__(self):
        super().__init__()
        self._bindings: list[tuple[str, list[tuple[int, int]]]] = []
        self._timeout = 1500
        self._pause_reasons: set[str] = set()
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._tid = 0
        self._thread = threading.Thread(target=self._run, daemon=True, name="KeyStackHotkeys")
        self._thread.start()
        self._ready.wait(3)

    # ---- API (Hauptthread)
    def configure(self, bindings, timeout_ms: int):
        with self._lock:
            self._bindings = [(bid, [tuple(s) for s in steps]) for bid, steps in bindings]
            self._timeout = max(300, int(timeout_ms))
        self._post(WM_RELOAD)

    def set_paused(self, reason: str, paused: bool):
        with self._lock:
            (self._pause_reasons.add if paused else self._pause_reasons.discard)(reason)
        self._post(WM_RELOAD)

    def is_paused(self, reason: str = "user") -> bool:
        return reason in self._pause_reasons

    def stop(self):
        self._post(WM_QUIT)
        self._thread.join(1)

    def _post(self, msg):
        if self._tid:
            user32.PostThreadMessageW(self._tid, msg, 0, 0)

    # ---- Thread
    def _run(self):
        msg = wt.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0x400, 0x400, 0)  # Nachrichtenschlange anlegen
        self._tid = kernel32.GetCurrentThreadId()
        self._reg: dict[tuple, int] = {}
        self._ids: dict[int, tuple] = {}
        self._next_id = 1
        self._root = {"action": None, "kids": {}}
        self._node = None
        self._path: list[tuple] = []
        self._temp: set[tuple] = set()
        self._timer = 0
        self._ready.set()
        while True:
            r = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if r in (0, -1):
                break
            if msg.message == WM_HOTKEY:
                self._on_hotkey(int(msg.wParam))
            elif msg.message == WM_TIMER and self._timer and int(msg.wParam) == self._timer:
                self._end_chord(fire=True)
            elif msg.message == WM_RELOAD:
                self._reload()
        self._end_chord(fire=False)
        for c in list(self._reg):
            self._unregister(c)

    def _register(self, combo) -> bool:
        if combo in self._reg:
            return True
        hid = self._next_id
        self._next_id += 1
        if user32.RegisterHotKey(None, hid, combo[0] | MOD_NOREPEAT, combo[1]):
            self._reg[combo] = hid
            self._ids[hid] = combo
            return True
        return False

    def _unregister(self, combo):
        hid = self._reg.pop(combo, None)
        if hid:
            user32.UnregisterHotKey(None, hid)
            self._ids.pop(hid, None)

    def _reload(self):
        self._end_chord(fire=False)
        for c in list(self._reg):
            self._unregister(c)
        with self._lock:
            bindings = list(self._bindings)
            paused = bool(self._pause_reasons)
        root = {"action": None, "kids": {}}
        status = {}
        for bid, steps in bindings:
            if not steps:
                status[bid] = "keine Tasten"
                continue
            node = root
            for c in steps:
                node = node["kids"].setdefault(c, {"action": None, "kids": {}})
            if node["action"] is None:
                node["action"] = bid
                status[bid] = ""
            else:
                status[bid] = "doppelt"
        self._root = root
        if paused:
            status = {bid: ("pausiert" if not s else s) for bid, s in status.items()}
        else:
            failed = {c for c in root["kids"] if not self._register(c)}
            for bid, steps in bindings:
                if steps and steps[0] in failed and not status.get(bid):
                    status[bid] = "belegt (von Windows/anderem Programm)"
        self.status.emit(status)

    def _on_hotkey(self, hid: int):
        combo = self._ids.get(hid)
        if combo is None:
            return
        if self._node is not None:
            if combo in self._node["kids"]:
                self._enter(self._node["kids"][combo], combo)
                return
            self._end_chord(fire=True)  # andere Taste: angefangenen Stapel abschließen
        node = self._root["kids"].get(combo)
        if node:
            self._enter(node, combo)

    def _enter(self, node, combo):
        path = (self._path if self._node is not None else []) + [combo]
        self._end_chord(fire=False)
        if not node["kids"]:
            if node["action"]:
                self.triggered.emit(node["action"])
            return
        self._node, self._path = node, path
        for c in node["kids"]:
            if c not in self._reg and self._register(c):
                self._temp.add(c)
        with self._lock:
            timeout = self._timeout
        self._timer = user32.SetTimer(None, 0, timeout, None)
        self.chord_wait.emit("  →  ".join(combo_text(c) for c in path) + "  →  …")

    def _end_chord(self, fire: bool):
        if self._node is None:
            return
        node = self._node
        self._node, self._path = None, []
        if self._timer:
            user32.KillTimer(None, self._timer)
            self._timer = 0
        for c in self._temp:
            self._unregister(c)
        self._temp = set()
        self.chord_wait.emit("")
        if fire and node["action"]:
            self.triggered.emit(node["action"])


# ---------------------------------------------------------------- Eingaben senden
ULONG_PTR = ctypes.c_size_t


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


def _key(vk: int, up: bool = False, scan: int = 0, unicode: bool = False) -> INPUT:
    flags = KEYEVENTF_KEYUP if up else 0
    if unicode:
        flags |= KEYEVENTF_UNICODE
        vk = 0
    elif vk in EXTENDED_VKS:
        flags |= KEYEVENTF_EXTENDEDKEY
    inp = INPUT(type=1)
    inp.u.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    return inp


def send_inputs(inputs):
    if inputs:
        arr = (INPUT * len(inputs))(*inputs)
        user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))


def wait_modifiers_released(max_s: float = 2.0):
    end = time.time() + max_s
    while time.time() < end:
        if not any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x10, 0x11, 0x12, 0x5B, 0x5C)):
            break
        time.sleep(0.02)
    time.sleep(0.03)


def tap_key(vk: int):
    send_inputs([_key(vk), _key(vk, up=True)])


def send_combo(mods: int, vk: int):
    mvks = [mvk for f, _, mvk in MOD_ORDER if mods & f]
    seq = [_key(m) for m in mvks] + [_key(vk), _key(vk, up=True)] + [_key(m, up=True) for m in reversed(mvks)]
    send_inputs(seq)


def type_text(text: str):
    seq = []
    data = text.replace("\r\n", "\n").encode("utf-16-le")
    for i in range(0, len(data), 2):
        unit = int.from_bytes(data[i:i + 2], "little")
        if unit == 10:
            seq += [_key(0x0D), _key(0x0D, up=True)]
        else:
            seq += [_key(0, scan=unit, unicode=True), _key(0, up=True, scan=unit, unicode=True)]
    send_inputs(seq)


# ---------------------------------------------------------------- Fenster finden
WNDENUMPROC = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(wt.BOOL, wt.HWND, wt.LPARAM)


def process_name(pid: int) -> str:
    h = kernel32.OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return Path(buf.value).name.lower()
        return ""
    finally:
        kernel32.CloseHandle(h)


def find_windows(exe_name: str) -> list[int]:
    exe_name = exe_name.lower().strip()
    if exe_name and not exe_name.endswith(".exe"):
        exe_name += ".exe"
    found: list[int] = []
    cache: dict[int, str] = {}

    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):  # GW_OWNER
            return True
        if user32.GetWindowTextLengthW(hwnd) == 0:
            return True
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in cache:
            cache[pid.value] = process_name(pid.value)
        if cache[pid.value] == exe_name:
            found.append(int(hwnd))
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found


def bring_to_front(hwnd: int):
    user32.ShowWindow(hwnd, 9 if user32.IsIconic(hwnd) else 5)
    send_inputs([_key(0x12), _key(0x12, up=True)])  # Alt-Trick gegen Vordergrund-Sperre
    user32.SetForegroundWindow(hwnd)


# ---------------------------------------------------------------- Aktionen
class ActionRunner(QObject):
    error = Signal(str, str)  # Name, Fehlertext

    def run(self, binding: dict):
        threading.Thread(target=self._run, args=(dict(binding),), daemon=True).start()

    def _run(self, b: dict):
        ole32.CoInitializeEx(None, 0x2 | 0x4)
        try:
            t = b.get("type")
            if t == "program":
                self._program(b)
            elif t == "url":
                url = b.get("url", "").strip()
                if not url:
                    raise ValueError("keine Adresse eingetragen")
                if "://" not in url:
                    url = "https://" + url
                self._shell(url)
            elif t == "media":
                tap_key(int(b.get("media", 0xB3)))
            elif t == "keys":
                k = b.get("send") or []
                if not k:
                    raise ValueError("keine Tastenkombination eingetragen")
                wait_modifiers_released()
                send_combo(int(k[0][0]), int(k[0][1]))
            elif t == "text":
                wait_modifiers_released()
                type_text(b.get("text", ""))
            elif t == "command":
                cmd = b.get("command", "").strip()
                if not cmd:
                    raise ValueError("kein Befehl eingetragen")
                flags = CREATE_NO_WINDOW if b.get("hidden", True) else CREATE_NEW_CONSOLE
                subprocess.Popen(["cmd", "/c", cmd], creationflags=flags, cwd=str(Path.home()))
        except Exception as e:  # noqa: BLE001
            self.error.emit(b.get("name", "?"), str(e))

    def _program(self, b: dict):
        path = b.get("path", "").strip().strip('"')
        if not path:
            raise ValueError("kein Programm gewählt")
        mode = b.get("mode", "start")
        proc = b.get("process", "").strip() or (Path(path).name if path.lower().endswith(".exe") else "")
        if mode != "start" and proc:
            wins = find_windows(proc)
            if wins:
                fg = user32.GetForegroundWindow()
                fg_root = int(user32.GetAncestor(fg, 3) or 0) if fg else 0
                if mode == "toggle" and fg_root in wins:
                    user32.ShowWindow(fg_root, 6)  # SW_MINIMIZE
                else:
                    bring_to_front(wins[0])
                return
        if path.lower().startswith("shell:"):
            subprocess.Popen(["explorer.exe", path])
            return
        cwd = str(Path(path).parent) if Path(path).parent.exists() else None
        self._shell(path, b.get("args", "").strip() or None, cwd)

    @staticmethod
    def _shell(target: str, args: str | None = None, cwd: str | None = None):
        r = shell32.ShellExecuteW(None, "open", target, args, cwd, 1)
        if (r or 0) <= 32:
            raise OSError(f"konnte „{target}“ nicht öffnen (Code {r})")


# ---------------------------------------------------------------- Einstellungen
DEFAULT_SETTINGS = {
    "toast": True,
    "toast_chord": True,
    "toast_pos": "unten rechts",
    "toast_ms": 1400,
    "toast_style": "dunkel",
    "chord_timeout": 1500,
}
TOAST_POSITIONS = ["oben links", "oben Mitte", "oben rechts", "unten links", "unten Mitte", "unten rechts"]
TOAST_STYLES = {
    "dunkel": ("#1d1f26", "#f1f3f8", "#8aa4ff"),
    "hell": ("#fbfbfd", "#1c1d22", "#3b5bdb"),
    "akzent": ("#3b5bdb", "#ffffff", "#ffd43b"),
}


def default_bindings() -> list[dict]:
    m = [MOD_CONTROL, ord("M")]

    def b(name, steps, **kw):
        return {"id": uuid.uuid4().hex, "name": name, "enabled": True, "steps": steps, **kw}

    return [
        b("Musik: Play / Pause", [m, [0, ord("P")]], type="media", media=0xB3),
        b("Musik: Nächster Titel", [m, [0, ord("N")]], type="media", media=0xB0),
        b("Musik: Vorheriger Titel", [m, [0, ord("V")]], type="media", media=0xB1),
        b("Musik-App öffnen (Pfad eintragen!)", [m, [0, ord("M")]], type="program", path="", mode="focus",
          enabled=False),
        b("Rechner", [[MOD_CONTROL | MOD_ALT, ord("R")]], type="program", path="calc.exe", mode="start"),
    ]


def merge_config(stored: dict | None) -> dict:
    """Gespeicherter Stand (PopWin-Config oder KeyStack.json) mit Standardwerten ergänzt; ohne Kürzel die Beispiele."""
    stored = stored if isinstance(stored, dict) else {}
    settings = dict(DEFAULT_SETTINGS)
    settings.update({k: v for k, v in (stored.get("settings") or {}).items() if k in DEFAULT_SETTINGS})
    bindings = stored.get("bindings")
    if not isinstance(bindings, list):
        bindings = default_bindings()
    clean = []
    for b in bindings:
        if isinstance(b, dict) and isinstance(b.get("steps"), list):
            clean.append({**b, "id": b.get("id") or uuid.uuid4().hex})
    return {"settings": settings, "bindings": clean}


def import_keystack(data: dict, current: dict) -> dict:
    """KeyStack.json übernehmen: ihre Kürzel ersetzen die bisherigen, Einstellungen werden ergänzt."""
    merged = merge_config(data)
    if not isinstance(data.get("bindings"), list):
        merged["bindings"] = list(current.get("bindings") or [])
    settings = dict(current.get("settings") or DEFAULT_SETTINGS)
    settings.update({k: v for k, v in (data.get("settings") or {}).items() if k in DEFAULT_SETTINGS})
    merged["settings"] = settings
    return merged


# ---------------------------------------------------------------- Optik
ACCENT = "#8aa4ff"


def make_icon() -> QIcon:
    return QIcon(str(ASSETS / "keystack.ico"))


class Toast(QWidget):
    """Kleine Einblendung am Bildschirmrand, klickdurchlässig."""

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.settings = DEFAULT_SETTINGS
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 12, 18, 12)
        lay.setSpacing(2)
        self.title = QLabel()
        self.sub = QLabel()
        for l in (self.title, self.sub):
            l.setStyleSheet("background: transparent;")
            lay.addWidget(l)
        self._anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._anim.finished.connect(self._anim_done)
        self._hide_timer = QTimer(self, singleShot=True, timeout=self.fade_out)
        self._colors = TOAST_STYLES["dunkel"]

    def show_message(self, title: str, sub: str = "", sticky: bool = False, warn: bool = False):
        st = self.settings
        bg, fg, acc = TOAST_STYLES.get(st.get("toast_style"), TOAST_STYLES["dunkel"])
        if warn:
            acc = "#ff8a8a"
        self._colors = (bg, fg, acc)
        self.title.setText(title)
        self.title.setStyleSheet(f"background: transparent; color: {fg}; font: 600 11pt 'Segoe UI';")
        self.sub.setText(sub)
        self.sub.setVisible(bool(sub))
        self.sub.setStyleSheet(f"background: transparent; color: {acc}; font: 10pt 'Segoe UI';")
        self.adjustSize()
        self._place()
        self._anim.stop()
        if not self.isVisible():
            self.setWindowOpacity(0.0)
            self.show()
        self._anim.setDuration(120)
        self._anim.setStartValue(self.windowOpacity())
        self._anim.setEndValue(0.96)
        self._anim.start()
        self.update()
        self._hide_timer.stop()
        if not sticky:
            self._hide_timer.start(int(st.get("toast_ms", 1400)))

    def fade_out(self):
        if not self.isVisible():
            return
        self._hide_timer.stop()
        self._anim.stop()
        self._anim.setDuration(260)
        self._anim.setStartValue(self.windowOpacity())
        self._anim.setEndValue(0.0)
        self._anim.start()

    def _anim_done(self):
        if self.windowOpacity() <= 0.01:
            self.hide()

    def _place(self):
        geo = QGuiApplication.primaryScreen().availableGeometry()
        pos = self.settings.get("toast_pos", "unten rechts")
        m = 24
        w, h = self.width(), self.height()
        x = {"links": geo.left() + m, "Mitte": geo.center().x() - w // 2}.get(pos.split()[-1], geo.right() - w - m)
        y = geo.top() + m if pos.startswith("oben") else geo.bottom() - h - m
        self.move(x, y)

    def paintEvent(self, _):
        bg, _fg, acc = self._colors
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 12, 12)
        p.fillPath(path, QColor(bg))
        p.setPen(QColor(acc))
        p.drawPath(path)
        p.fillRect(QRectF(1, 12, 3, self.height() - 24), QColor(acc))


# ---------------------------------------------------------------- Tasten aufnehmen
def qt_mods(e) -> int:
    m = e.modifiers()
    r = 0
    if m & Qt.KeyboardModifier.ControlModifier:
        r |= MOD_CONTROL
    if m & Qt.KeyboardModifier.AltModifier:
        r |= MOD_ALT
    if m & Qt.KeyboardModifier.ShiftModifier:
        r |= MOD_SHIFT
    if m & Qt.KeyboardModifier.MetaModifier:
        r |= MOD_WIN
    return r


class KeyCapture(QLineEdit):
    """Feld, das Tastendrücke aufnimmt. Mehrere Kombis hintereinander = Stapel."""

    changed = Signal()

    def __init__(self, engine: HotkeyEngine, max_steps: int = 3):
        super().__init__()
        self.setObjectName("capture")
        self.setReadOnly(True)
        self.engine = engine
        self.max_steps = max_steps
        self.steps: list[list[int]] = []
        self.setPlaceholderText("Hier klicken und Tasten drücken …")
        self.setContextMenuPolicy(Qt.NoContextMenu)

    def set_steps(self, steps):
        self.steps = [list(s) for s in (steps or [])][: self.max_steps]
        self._refresh()

    def clear_steps(self):
        self.steps = []
        self._refresh()
        self.changed.emit()

    def _refresh(self, pending_mods: int = 0):
        parts = [combo_text(s) for s in self.steps]
        if pending_mods:
            parts.append("+".join(n for f, n, _ in MOD_ORDER if pending_mods & f) + "+ …")
        self.setText("  →  ".join(parts))

    def focusInEvent(self, e):
        self.engine.set_paused("capture", True)  # eigene Kürzel stören beim Aufnehmen nicht
        super().focusInEvent(e)

    def focusOutEvent(self, e):
        self.engine.set_paused("capture", False)
        self._refresh()
        super().focusOutEvent(e)

    def event(self, e):
        if e.type() == e.Type.KeyPress and e.key() in (Qt.Key_Tab, Qt.Key_Backtab):
            self.keyPressEvent(e)
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if e.isAutoRepeat():
            return
        vk = e.nativeVirtualKey()
        mods = qt_mods(e)
        if not vk:
            return
        if vk in MODIFIER_VKS:
            self._refresh(mods)
            return
        if len(self.steps) >= self.max_steps:
            self.steps = []
        self.steps.append([mods, vk])
        self._refresh()
        self.changed.emit()

    def keyReleaseEvent(self, e):
        self._refresh(qt_mods(e) if e.nativeVirtualKey() in MODIFIER_VKS else 0)


# ---------------------------------------------------------------- App-Auswahl (Startmenü)
class AppPicker(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("App aus dem Startmenü wählen")
        self.resize(460, 520)
        lay = QVBoxLayout(self)
        self.filter = QLineEdit(placeholderText="Suchen … (z. B. Spotify)")
        self.list = QListWidget()
        lay.addWidget(self.filter)
        lay.addWidget(self.list)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.filter.textChanged.connect(self._filter)
        self.list.itemDoubleClicked.connect(lambda _: self.accept())
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            apps = self._load()
        finally:
            QApplication.restoreOverrideCursor()
        for name, appid in sorted(apps, key=lambda a: a[0].lower()):
            it = QListWidgetItem(name)
            it.setData(Qt.UserRole, appid)
            it.setToolTip(appid)
            self.list.addItem(it)
        self.filter.setFocus()

    @staticmethod
    def _load():
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"],
                capture_output=True, timeout=30, creationflags=CREATE_NO_WINDOW,
            ).stdout.decode("utf-8", "replace")
            data = json.loads(out or "[]")
            if isinstance(data, dict):
                data = [data]
            return [(d["Name"], d["AppID"]) for d in data if d.get("Name") and d.get("AppID")]
        except Exception:  # noqa: BLE001
            return []

    def _filter(self, text):
        t = text.lower()
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(t not in it.text().lower())

    def selected(self):
        it = self.list.currentItem()
        return (it.text(), it.data(Qt.UserRole)) if it else None


# ---------------------------------------------------------------- Kürzel bearbeiten
class BindingDialog(QDialog):
    def __init__(self, binding: dict, engine: HotkeyEngine, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Kürzel bearbeiten")
        self.setMinimumWidth(560)
        self.engine = engine
        self.b = dict(binding)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        form.setVerticalSpacing(10)

        self.name = QLineEdit(self.b.get("name", ""))
        self.name.setPlaceholderText("z. B. Spotify öffnen")
        form.addRow("Name", self.name)

        self.capture = KeyCapture(engine)
        self.capture.set_steps(self.b.get("steps"))
        clear = QPushButton("Leeren")
        clear.clicked.connect(self.capture.clear_steps)
        row = QHBoxLayout()
        row.addWidget(self.capture, 1)
        row.addWidget(clear)
        form.addRow("Tasten", row)
        hint = QLabel("Kombination drücken, z. B. Strg+M. Zum Stapeln einfach weitere Tasten hinterher "
                      "drücken: Strg+M → P (bis zu 3 Schritte).")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        form.addRow("", hint)

        self.type = QComboBox()
        for key, label in ACTION_TYPES:
            self.type.addItem(label, key)
        form.addRow("Aktion", self.type)
        lay.addLayout(form)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._page_program())
        self.pages.addWidget(self._page_url())
        self.pages.addWidget(self._page_media())
        self.pages.addWidget(self._page_keys())
        self.pages.addWidget(self._page_text())
        self.pages.addWidget(self._page_command())
        lay.addWidget(self.pages)
        self.type.currentIndexChanged.connect(self.pages.setCurrentIndex)
        idx = next((i for i, (k, _) in enumerate(ACTION_TYPES) if k == self.b.get("type", "program")), 0)
        self.type.setCurrentIndex(idx)
        self.pages.setCurrentIndex(idx)

        self.enabled = QCheckBox("Aktiv")
        self.enabled.setChecked(self.b.get("enabled", True))
        lay.addWidget(self.enabled)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Speichern")
        bb.button(QDialogButtonBox.Ok).setObjectName("Primary")
        bb.button(QDialogButtonBox.Cancel).setText("Abbrechen")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        (self.name if not self.name.text() else self.capture).setFocus()

    # ---- Seiten
    def _form_page(self):
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(0, 6, 0, 6)
        f.setLabelAlignment(Qt.AlignRight)
        f.setVerticalSpacing(10)
        return w, f

    def _page_program(self):
        w, f = self._form_page()
        self.path = QLineEdit(self.b.get("path", ""))
        self.path.setPlaceholderText("Programm, Datei, Ordner oder shell:AppsFolder\\…")
        browse = QPushButton("Datei …")
        browse.clicked.connect(self._browse)
        folder = QPushButton("Ordner …")
        folder.clicked.connect(self._browse_folder)
        apps = QPushButton("App wählen …")
        apps.setObjectName("Primary")
        apps.clicked.connect(self._pick_app)
        r = QHBoxLayout()
        r.addWidget(self.path, 1)
        r.addWidget(browse)
        r.addWidget(folder)
        r.addWidget(apps)
        f.addRow("Ziel", r)
        self.args = QLineEdit(self.b.get("args", ""))
        self.args.setPlaceholderText("optional")
        f.addRow("Parameter", self.args)
        self.mode = QComboBox()
        for k, label in PROGRAM_MODES:
            self.mode.addItem(label, k)
        self.mode.setCurrentIndex(next((i for i, (k, _) in enumerate(PROGRAM_MODES)
                                        if k == self.b.get("mode", "focus")), 1))
        f.addRow("Wenn offen", self.mode)
        self.process = QLineEdit(self.b.get("process", ""))
        self.process.setPlaceholderText("z. B. Spotify.exe – nötig für „nach vorne holen“ bei Store-Apps")
        f.addRow("Prozess", self.process)
        return w

    def _page_url(self):
        w, f = self._form_page()
        self.url = QLineEdit(self.b.get("url", ""))
        self.url.setPlaceholderText("z. B. youtube.com")
        f.addRow("Adresse", self.url)
        return w

    def _page_media(self):
        w, f = self._form_page()
        self.media = QComboBox()
        for vk, label in MEDIA_ACTIONS:
            self.media.addItem(label, vk)
        self.media.setCurrentIndex(next((i for i, (vk, _) in enumerate(MEDIA_ACTIONS)
                                         if vk == self.b.get("media", 0xB3)), 0))
        f.addRow("Taste", self.media)
        hint = QLabel("Funktioniert mit Spotify, Apple Music, YouTube im Browser usw.")
        hint.setObjectName("Muted")
        f.addRow("", hint)
        return w

    def _page_keys(self):
        w, f = self._form_page()
        self.send = KeyCapture(self.engine, max_steps=1)
        self.send.set_steps(self.b.get("send"))
        f.addRow("Senden", self.send)
        hint = QLabel("Diese Kombination wird an das aktive Fenster geschickt (z. B. Strg+Umschalt+Esc).")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        f.addRow("", hint)
        return w

    def _page_text(self):
        w, f = self._form_page()
        self.text = QPlainTextEdit(self.b.get("text", ""))
        self.text.setPlaceholderText("Text, der ins aktive Fenster getippt wird (z. B. E-Mail-Signatur)")
        self.text.setFixedHeight(110)
        f.addRow("Text", self.text)
        return w

    def _page_command(self):
        w, f = self._form_page()
        self.command = QLineEdit(self.b.get("command", ""))
        self.command.setPlaceholderText("z. B. shutdown /s /t 60")
        f.addRow("Befehl", self.command)
        self.hidden = QCheckBox("Ohne Konsolenfenster ausführen")
        self.hidden.setChecked(self.b.get("hidden", True))
        f.addRow("", self.hidden)
        return w

    # ---- Knöpfe
    def _browse(self):
        p, _ = QFileDialog.getOpenFileName(self, "Programm oder Datei wählen", str(Path.home()),
                                           "Programme (*.exe *.lnk *.bat *.cmd);;Alle Dateien (*)")
        if p:
            self._set_target(os.path.normpath(p), Path(p).stem)

    def _browse_folder(self):
        p = QFileDialog.getExistingDirectory(self, "Ordner wählen", str(Path.home()))
        if p:
            self._set_target(os.path.normpath(p), Path(p).name)

    def _pick_app(self):
        dlg = AppPicker(self)
        if dlg.exec() and dlg.selected():
            name, appid = dlg.selected()
            self._set_target("shell:AppsFolder\\" + appid, name)
            if appid.lower().endswith(".exe"):
                self.process.setText(Path(appid.replace("\\", "/")).name)

    def _set_target(self, target, name):
        self.path.setText(target)
        if target.lower().endswith(".exe"):
            self.process.setText(Path(target).name)
        if not self.name.text().strip():
            self.name.setText(f"{name} öffnen")

    def _accept(self):
        steps = self.capture.steps
        if not steps:
            QMessageBox.warning(self, APP_NAME, "Bitte erst eine Tastenkombination drücken.")
            self.capture.setFocus()
            return
        if steps[0][0] == 0 and not (0x70 <= steps[0][1] <= 0x87 or steps[0][1] in SPECIAL_NAMES):
            r = QMessageBox.question(
                self, APP_NAME,
                f"„{combo_text(steps[0])}“ hat keine Strg/Alt/Win-Taste. Dann kannst du diese Taste "
                "nirgends mehr normal tippen. Trotzdem so speichern?")
            if r != QMessageBox.Yes:
                return
        t = self.type.currentData()
        b = self.b
        b.update(name=self.name.text().strip() or steps_text(steps), steps=steps, type=t,
                 enabled=self.enabled.isChecked())
        if t == "program":
            b.update(path=self.path.text().strip(), args=self.args.text().strip(),
                     mode=self.mode.currentData(), process=self.process.text().strip())
        elif t == "url":
            b["url"] = self.url.text().strip()
        elif t == "media":
            b["media"] = self.media.currentData()
        elif t == "keys":
            b["send"] = self.send.steps
        elif t == "text":
            b["text"] = self.text.toPlainText()
        elif t == "command":
            b.update(command=self.command.text().strip(), hidden=self.hidden.isChecked())
        self.accept()

    def done(self, r):
        self.engine.set_paused("capture", False)
        super().done(r)

    def result_binding(self) -> dict:
        return self.b


def action_text(b: dict) -> str:
    t = b.get("type")
    if t == "program":
        p = b.get("path", "")
        if not p:
            return translate("Programm: (nicht gewählt)")
        return translate("Öffnen:") + " " + (p.split("\\")[-1].split("!")[0] if p.startswith("shell:") else Path(p).name or p)
    if t == "url":
        return translate("Webseite:") + " " + b.get("url", "")
    if t == "media":
        return translate("Medien:") + " " + translate(dict(MEDIA_ACTIONS).get(b.get("media"), "?"))
    if t == "keys":
        return translate("Sendet:") + " " + steps_text(b.get("send"))
    if t == "text":
        s = b.get("text", "").replace("\n", " ⏎ ")
        return translate("Text:") + " " + (s[:30] + "…" if len(s) > 30 else s)
    if t == "command":
        return translate("Befehl:") + " " + b.get("command", "")
    return "?"


# ---------------------------------------------------------------- Hauptfenster
class KeyStackPanel(QWidget):
    """Inhalt des KeyStack-Fensters: Kürzel-Liste und Einstellungen."""

    def __init__(self, app: "KeyStackService"):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)

        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(make_icon().pixmap(36, 36))
        title = QLabel(APP_NAME)
        title.setStyleSheet("font-size: 16pt; font-weight: 700;")
        self.state = QLabel()
        self.state.setObjectName("Muted")
        self.pause_btn = QPushButton("Pausieren")
        self.pause_btn.setCheckable(True)
        self.pause_btn.toggled.connect(self.app.set_user_paused)
        head.addWidget(logo)
        head.addWidget(title)
        head.addSpacing(10)
        head.addWidget(self.state)
        head.addStretch(1)
        head.addWidget(self.pause_btn)
        lay.addLayout(head)

        tabs = QTabWidget()
        tabs.addTab(self._tab_bindings(), "Kürzel")
        tabs.addTab(self._tab_settings(), "Einstellungen")
        lay.addWidget(tabs, 1)
        self.refresh()

    # ---- Kürzel-Tab
    def _tab_bindings(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["", "Name", "Tasten", "Aktion", "Status"])
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.setColumnWidth(0, 34)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.itemChanged.connect(self._item_changed)
        self.table.cellDoubleClicked.connect(lambda r, c: self.edit() if c else None)
        lay.addWidget(self.table, 1)

        btns = QHBoxLayout()
        new = QPushButton("+  Neues Kürzel")
        new.setObjectName("Primary")
        new.clicked.connect(self.new)
        btns.addWidget(new)
        for label, fn in (("Bearbeiten", self.edit), ("Duplizieren", self.duplicate),
                          ("Löschen", self.delete), ("Jetzt ausführen", self.test)):
            b = QPushButton(label)
            b.clicked.connect(fn)
            btns.addWidget(b)
        btns.addStretch(1)
        lay.addLayout(btns)
        return w

    def _selected_index(self):
        r = self.table.currentRow()
        return r if 0 <= r < len(self.app.cfg["bindings"]) else None

    def refresh(self):
        bindings = self.app.cfg["bindings"]
        self.table.blockSignals(True)
        self.table.setRowCount(len(bindings))
        for r, b in enumerate(bindings):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            chk.setCheckState(Qt.Checked if b.get("enabled", True) else Qt.Unchecked)
            self.table.setItem(r, 0, chk)
            self.table.setItem(r, 1, QTableWidgetItem(b.get("name", "")))
            keys = QTableWidgetItem(steps_text(b.get("steps")))
            keys.setFont(QFont("Segoe UI", 10, QFont.DemiBold))
            keys.setForeground(QColor(ACCENT))
            self.table.setItem(r, 2, keys)
            self.table.setItem(r, 3, QTableWidgetItem(action_text(b)))
            self.table.setItem(r, 4, QTableWidgetItem())
        self.table.blockSignals(False)
        self.update_status()

    def update_status(self):
        st = self.app.status
        active = 0
        self.table.blockSignals(True)
        for r, b in enumerate(self.app.cfg["bindings"]):
            it = self.table.item(r, 4)
            if it is None:
                continue
            if not b.get("enabled", True):
                text, color = translate("aus"), "#6b7080"
            else:
                s = st.get(b["id"])
                if s is None:
                    text, color = "…", "#6b7080"
                elif s == "":
                    text, color = "● " + translate("bereit"), "#6fdc8c"
                    active += 1
                elif s == "pausiert":
                    text, color = translate("pausiert"), "#e0b55a"
                else:
                    text, color = "⚠ " + translate(s), "#ff8a8a"
            it.setText(text)
            it.setForeground(QColor(color))
        self.table.blockSignals(False)
        paused = self.app.engine.is_paused("user")
        self.state.setText("pausiert" if paused else f"{active} Kürzel aktiv")
        self.pause_btn.blockSignals(True)
        self.pause_btn.setChecked(paused)
        self.pause_btn.setText("Fortsetzen" if paused else "Pausieren")
        self.pause_btn.blockSignals(False)

    def _item_changed(self, item):
        if item.column() == 0:
            self.app.cfg["bindings"][item.row()]["enabled"] = item.checkState() == Qt.Checked
            self.app.apply()

    def new(self):
        dlg = BindingDialog({"id": uuid.uuid4().hex, "type": "program", "mode": "focus", "enabled": True},
                            self.app.engine, self)
        if dlg.exec():
            self.app.cfg["bindings"].append(dlg.result_binding())
            self.app.apply()
            self.table.selectRow(len(self.app.cfg["bindings"]) - 1)

    def edit(self):
        i = self._selected_index()
        if i is None:
            return
        dlg = BindingDialog(self.app.cfg["bindings"][i], self.app.engine, self)
        if dlg.exec():
            self.app.cfg["bindings"][i] = dlg.result_binding()
            self.app.apply()
            self.table.selectRow(i)

    def duplicate(self):
        i = self._selected_index()
        if i is None:
            return
        b = json.loads(json.dumps(self.app.cfg["bindings"][i]))
        b.update(id=uuid.uuid4().hex, name=b.get("name", "") + " (Kopie)", enabled=False)
        self.app.cfg["bindings"].insert(i + 1, b)
        self.app.apply()
        self.table.selectRow(i + 1)

    def delete(self):
        i = self._selected_index()
        if i is None:
            return
        b = self.app.cfg["bindings"][i]
        if QMessageBox.question(self, APP_NAME, f"„{b.get('name')}“ löschen?") == QMessageBox.Yes:
            del self.app.cfg["bindings"][i]
            self.app.apply()

    def test(self):
        i = self._selected_index()
        if i is not None:
            self.app.runner.run(self.app.cfg["bindings"][i])

    # ---- Einstellungen-Tab
    def _tab_settings(self):
        s = self.app.cfg["settings"]
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(20, 18, 20, 18)
        f.setVerticalSpacing(12)
        f.setLabelAlignment(Qt.AlignRight)

        def section(text):
            l = QLabel(text)
            l.setStyleSheet(f"color: {ACCENT}; font-weight: 600; margin-top: 6px;")
            f.addRow(l)

        section("Einblendung")
        self.s_toast = QCheckBox("Beim Auslösen kurz anzeigen, welches Kürzel lief")
        self.s_toast.setChecked(s["toast"])
        self.s_toast.toggled.connect(lambda v: self._set("toast", v))
        f.addRow("", self.s_toast)
        self.s_toast_chord = QCheckBox("Bei Stapel-Kürzeln anzeigen, dass auf die nächste Taste gewartet wird")
        self.s_toast_chord.setChecked(s["toast_chord"])
        self.s_toast_chord.toggled.connect(lambda v: self._set("toast_chord", v))
        f.addRow("", self.s_toast_chord)
        self.s_pos = QComboBox()
        for position in TOAST_POSITIONS:  # gespeichert wird der deutsche Wert, angezeigt die Übersetzung
            self.s_pos.addItem(translate(position), position)
        self.s_pos.setCurrentIndex(max(0, self.s_pos.findData(s["toast_pos"])))
        self.s_pos.currentIndexChanged.connect(lambda _i: self._set("toast_pos", self.s_pos.currentData(), preview=True))
        f.addRow("Position", self.s_pos)
        self.s_style = QComboBox()
        for style in TOAST_STYLES:
            self.s_style.addItem(translate(style), style)
        self.s_style.setCurrentIndex(max(0, self.s_style.findData(s["toast_style"])))
        self.s_style.currentIndexChanged.connect(lambda _i: self._set("toast_style", self.s_style.currentData(),
                                                                      preview=True))
        f.addRow("Stil", self.s_style)
        self.s_ms = QSpinBox(minimum=400, maximum=8000, singleStep=100, suffix=" ms")
        self.s_ms.setValue(s["toast_ms"])
        self.s_ms.valueChanged.connect(lambda v: self._set("toast_ms", v))
        f.addRow("Anzeigedauer", self.s_ms)

        section("Stapel-Kürzel")
        self.s_chord = QSpinBox(minimum=300, maximum=5000, singleStep=100, suffix=" ms")
        self.s_chord.setValue(s["chord_timeout"])
        self.s_chord.valueChanged.connect(lambda v: self._set("chord_timeout", v, reload=True))
        f.addRow("Wartezeit auf nächste Taste", self.s_chord)

        section("Daten")
        load = QPushButton("KeyStack.json importieren …")
        load.clicked.connect(self._import)
        f.addRow("", load)
        hint = QLabel("Übernimmt Kürzel und Einstellungen aus dem eigenständigen KeyStack. Die bisherigen Kürzel "
                      "hier werden dabei ersetzt.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        f.addRow("", hint)
        return w

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, "KeyStack.json wählen", str(Path.home()), "KeyStack (*.json)")
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("keine KeyStack-Datei")
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, APP_NAME, f"Datei ließ sich nicht lesen: {e}")
            return
        self.app.cfg = import_keystack(data, self.app.cfg)
        self.app.apply()
        self.load_settings()

    def load_settings(self):
        """Felder im Einstellungen-Tab nach einem Import neu befüllen."""
        s = self.app.cfg["settings"]
        for widget, value in ((self.s_toast, s["toast"]), (self.s_toast_chord, s["toast_chord"])):
            widget.blockSignals(True)
            widget.setChecked(bool(value))
            widget.blockSignals(False)
        for widget, value in ((self.s_pos, s["toast_pos"]), (self.s_style, s["toast_style"])):
            widget.blockSignals(True)
            widget.setCurrentIndex(max(0, widget.findData(value)))
            widget.blockSignals(False)
        for widget, value in ((self.s_ms, s["toast_ms"]), (self.s_chord, s["chord_timeout"])):
            widget.blockSignals(True)
            widget.setValue(int(value))
            widget.blockSignals(False)

    def _set(self, key, value, preview=False, reload=False):
        self.app.cfg["settings"][key] = value
        if reload:
            self.app.apply()
        else:
            self.app.save()
        if preview:
            self.app.toast.show_message("So sieht die Einblendung aus", "Strg+M  →  P")


# ---------------------------------------------------------------- Dienst in PopWin
class KeyStackService(QObject):
    """Läuft, solange die Erweiterung an ist: Kürzel aktiv, Einblendung, Fenster auf Wunsch."""

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.cfg = merge_config(ctx.config.get("extensions.keystack"))
        self.status: dict[str, str] = {}
        self.engine = HotkeyEngine()
        self.runner = ActionRunner()
        self.toast = Toast()
        self.toast.settings = self.cfg["settings"]
        self.engine.triggered.connect(self._triggered)
        self.engine.chord_wait.connect(self._chord_wait)
        self.engine.status.connect(self._status)
        self.runner.error.connect(lambda n, e: self.toast.show_message(f"⚠ {n}", e, warn=True))
        self.window = None
        self.panel = None
        self.apply()

    def save(self):
        self.ctx.config.set("extensions.keystack", json.loads(json.dumps(self.cfg)))

    def show_window(self):
        from ui.window_frame import NativeWindow
        if self.window is None:
            self.window = NativeWindow(self.ctx, APP_NAME, icon="keystack")
            self.panel = KeyStackPanel(self)
            layout = QVBoxLayout(self.window.content)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(self.panel)
            self.window.resize(900, 560)
        self.window.show()
        self.window.setWindowState(self.window.windowState() & ~Qt.WindowMinimized)
        self.window.raise_()
        self.window.activateWindow()

    def apply(self, save: bool = True):
        if save:
            self.save()
        self.toast.settings = self.cfg["settings"]
        active = [(b["id"], b.get("steps") or []) for b in self.cfg["bindings"] if b.get("enabled", True)]
        self.engine.configure(active, self.cfg["settings"].get("chord_timeout", 1500))
        if self.panel is not None:
            self.panel.refresh()

    def active_count(self) -> int:
        return sum(1 for b in self.cfg["bindings"] if b.get("enabled", True) and self.status.get(b["id"]) == "")

    def set_user_paused(self, paused: bool):
        self.engine.set_paused("user", paused)
        if self.cfg["settings"].get("toast"):
            self.toast.show_message(translate("{} pausiert").format(APP_NAME) if paused
                                    else translate("{} läuft wieder").format(APP_NAME))

    def _status(self, status: dict):
        self.status = status
        if self.panel is not None:
            self.panel.update_status()

    def _triggered(self, bid: str):
        b = next((x for x in self.cfg["bindings"] if x["id"] == bid), None)
        if not b:
            return
        self._waiting = False
        if self.cfg["settings"].get("toast"):
            self.toast.show_message(b.get("name", ""), steps_text(b.get("steps")))
        elif self.toast.isVisible():
            self.toast.fade_out()
        self.runner.run(b)

    def _chord_wait(self, text: str):
        if text and self.cfg["settings"].get("toast_chord"):
            self.toast.show_message("Nächste Taste …", text, sticky=True)
            self._waiting = True
        elif not text and self.toast.isVisible() and getattr(self, "_waiting", False):
            self.toast.fade_out()
        if not text:
            self._waiting = False

    def stop(self):
        self.engine.stop()
        self.toast.hide()
        if self.window is not None:
            self.window.close()
            self.window.deleteLater()
            self.window = self.panel = None
