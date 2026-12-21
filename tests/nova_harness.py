"""Prüfstand für die neue Nova ohne Windows: Qt offscreen, Windows-Teile als Attrappen.

    QT_QPA_PLATFORM=offscreen python tests/nova_harness.py            # öffnet das Panel und speichert ein Bild
    from tests.nova_harness import make_ctx                          # in eigenen Prüfungen

Unter Windows wird nichts ersetzt; dort läuft alles echt.
"""
from __future__ import annotations

import os
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
WINDOWS = sys.platform == "win32"


def _noop(*_args, **_kwargs):
    return None


class _Thing(int):
    """Null, die man aufrufen und nach allem fragen kann: windll.user32.Irgendwas(...) ergibt wieder eine _Thing."""

    def __new__(cls):
        return super().__new__(cls, 0)

    def __call__(self, *_args, **_kwargs):
        return _Thing()

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _Thing()

    def __iter__(self):
        return iter(())


class _Anything(types.ModuleType):
    """Ein Modul, das jede Funktion „hat“ und nichts tut."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _Thing()


def stub_windows() -> None:
    if WINDOWS:
        return
    os.environ.setdefault("APPDATA", tempfile.mkdtemp(prefix="popwin-appdata-"))
    os.environ.setdefault("LOCALAPPDATA", os.environ["APPDATA"])
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    for name in ("winreg", "win32com", "win32com.client", "win32gui", "win32con", "win32api", "win32process", "pythoncom",
                 "pywintypes", "comtypes", "comtypes.client", "pycaw", "pycaw.pycaw", "winsdk", "keyring", "win32cred",
                 "core.win_api"):
        sys.modules.setdefault(name, _Anything(name))
    import ctypes
    if not hasattr(ctypes, "windll"):
        ctypes.windll = _Anything("windll")  # type: ignore[attr-defined]
        ctypes.WinDLL = lambda *a, **k: _Anything("dll")  # type: ignore[attr-defined]
        ctypes.WINFUNCTYPE = ctypes.CFUNCTYPE  # type: ignore[attr-defined]
    win_api = sys.modules["core.win_api"]
    win_api.list_windows = lambda *a, **k: []
    win_api.fullscreen_on = lambda *a, **k: False
    win_api.looks_fullscreen = lambda *a, **k: False


stub_windows()

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


class FakeConfig(QObject):
    """Wie config.config_manager.ConfigManager, nur im Speicher und ohne Anmeldespeicher."""
    changed = Signal(str)
    undo_changed = Signal()

    def __init__(self):
        super().__init__()
        from config.config_manager import DEFAULTS
        import copy
        self.data = copy.deepcopy(DEFAULTS)
        self.keys: dict[str, str] = {"nova_api_key": "test"}

    def get(self, dotted: str, default=None):
        node = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value, notify: bool = True, record=None) -> None:
        parts = dotted.split(".")
        node = self.data
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value
        if notify:
            self.changed.emit(dotted)

    def api_key(self, user: str = "gemini_api_key") -> str:
        return self.keys.get(user, "")

    def set_api_key(self, key: str, user: str = "gemini_api_key") -> bool:
        self.keys[user] = key
        return True


class FakeTheme(QObject):
    changed = Signal()
    mode = "dark"
    config = None  # FakeCtx setzt das; ohne config gibt es keinen echten Stil

    def meta(self, name: str = "") -> dict:
        from core.theme_manager import META_DEFAULTS
        return {**META_DEFAULTS, "blur": "acrylic", "rounded": "1", "corner": "16",
                "ind": "#8b6cff", "ind_active": "#00b7ff", "ind_light": "#5b4bff", "ind_active_light": "#35c4ff",
                "tint": "#202230", "tint_light": "#f0f0f8"}

    def tint(self, name: str = "") -> str:
        meta = self.meta(name)
        return (self.mode == "light" and meta["tint_light"]) or meta["tint"]

    def nova_classic(self, name: str) -> str:
        from core.theme_manager import THEME_DIR, NOVA_CLASSICS, _soft
        import re
        colors = NOVA_CLASSICS[name]
        values = {**colors, "accent_soft": _soft(colors["accent"], 0.3), "accent_edge": _soft(colors["accent"], 0.7),
                  "b3_soft": _soft(colors["b3"], 0.25)}
        qss = (THEME_DIR / "nova_classic.qss").read_text(encoding="utf-8")
        return re.sub(r"@(\w+)", lambda match: values[match[1]], qss)

    def stylesheet(self, name: str = "") -> str:
        """Der echte Stil des eingestellten PopWin-Themes, damit Bildschirmfotos wie in PopWin aussehen."""
        if self.config is None:
            return ""
        try:
            from core.theme_manager import ThemeManager
            if not hasattr(self, "_real"):
                self._real = ThemeManager(self.config)
            self.config.set("mode", self.mode, notify=False)
            return self._real.stylesheet(name)
        except Exception:  # ohne Theme-Dateien geht es auch, nur schlichter
            return ""


class FakeCtx(QObject):
    """Das Nötigste von main.PopWin: config, theme, nova, nova_panel."""

    def __init__(self):
        super().__init__()
        self.config = FakeConfig()
        self.theme = FakeTheme()
        self.theme.config = self.config
        self.bars: list = []
        self.nova = None
        self.nova_panel = None

    def is_exiting(self) -> bool:
        return False

    def open_settings_at(self, *_args) -> None:
        pass

    def __getattr__(self, name):  # alles Weitere: harmlos
        if name.startswith("__"):
            raise AttributeError(name)
        return _noop


def app() -> QApplication:
    return QApplication.instance() or QApplication(sys.argv[:1])


def make_ctx(panel: bool = False) -> FakeCtx:
    """ctx mit echter Nova-Sitzung (ohne Netz, solange niemand sendet); auf Wunsch auch mit Panel."""
    app()
    from core import nova_brain
    data = Path(tempfile.mkdtemp(prefix="nova-data-"))
    nova_brain.NOVA_DATA = data
    ctx = FakeCtx()
    from core.nova.session import Nova
    ctx.nova = Nova(ctx)
    if panel:
        from ui.nova.panel import NovaPanel
        ctx.nova_panel = NovaPanel(ctx)
    return ctx


if __name__ == "__main__":
    ctx = make_ctx(panel=True)
    ctx.nova_panel.reveal()
    app().processEvents()
    target = Path(tempfile.gettempdir()) / "nova-panel.png"
    ctx.nova_panel.grab().save(str(target))
    print(target)
