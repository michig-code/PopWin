"""Reine Logik, ohne Fenster und ohne Eingriff ins System. Start: python tests/test_logic.py"""
import asyncio
import ctypes
import collections
import importlib.util
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import unittest.mock
import uuid
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import faulthandler  # noqa: E402
# Harter Absturz (Qt, Windows): Python-Stapel aller Threads samt laufendem Test in diese Datei; tests/find_crash.py liest sie.
CRASH_LOG = open(Path(tempfile.gettempdir()) / "popwin-test-crash.txt", "w", encoding="utf-8")
faulthandler.enable(file=CRASH_LOG, all_threads=True)

import shiboken6  # noqa: E402
import main as popwin_main
import psutil
from PySide6.QtCore import QDate, QDateTime, QEvent, QMimeData, QObject, QPoint, QPointF, QRect, QRectF, Qt, QTime, QTimer, QUrl
from PySide6.QtGui import QColor, QContextMenuEvent, QCursor, QIcon, QFontMetricsF, QGuiApplication, QImage, QPainter, QPixmap, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QGridLayout, QCheckBox, QComboBox, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidgetItem, QMenu, QMessageBox, QPushButton, QScrollArea, QSpinBox,
    QToolButton, QVBoxLayout, QWidget,
)
from win32com.client import Dispatch

from config.config_manager import DEFAULTS, ConfigManager, _merge
from core import nova_brain, theme_maker
from core import fullscreen, win_api
from core.app_index import App, AppIndex
from core.media_controller import RECONNECT_AFTER, MediaController
from core.monitor_manager import native_rect, screen_key
from core.notifications import (
    Notice, app_name, format_age, from_filetime, local_image, parse_payload, read_notices, to_filetime, visible_notices,
)
from core.paths import app_command, app_from_arguments
from core.replacements import is_editor, is_explorer, is_studio, is_terminal, launch, taskbar_slot
from core.quick_settings import FocusTimer, format_remaining
from core import windows_pins
from core.windows_pins import ordered_shortcuts, store_apps, store_pin, unpin_verb
import explorer.app as explorer_app
from explorer.app import (
    EMPTY_PREVIEW, TORN_WINDOWS, archive_stem, read_thumbnail, tab_title, free_name, inside_itself, ordered_places, ExplorerWindow, Pane, PreviewPane, date_bucket, is_torn_out, file_category, grouped_entries, is_slow_click, type_label,
)
from core.nova.voice.speech import GeminiSpeech, SentenceCutter
from core.shell_hooks import KBDLLHOOKSTRUCT, MOD_ALT, MOD_CONTROL, ShellHooks, parse_hotkey
from core.win_api import _abgr, covers_monitor
from ui import one_player
from ui.context_menu import ContextMenu, trim_separators, unique_path
from ui.search_launcher import is_run_target, parse_mode_command, split_ai_prefix
from ui.animation import WindowAnimator, animation_duration
from editor.app import EditorWindow
from editor.widget import LANGUAGES, CodeEditor, EditorPanel, decode, highlight_rules, language_of
from stream.app import Capture, canvas_size, cursor_spot, frame_bytes, layout_rects
from studio.app import parse_commands, run_line, same_file, word_at
from studio.formatter import TOKEN_SCRIPT, FormatOptions, format_lines, joined, only_lines, same_code
from studio.debugger import quoted, BreakPoint, console_command, host_script, outline, parse_problems, read_state, run_command, write_plan
from studio.settings import SCHEMES, COLOR_LABELS, DEFAULTS as STUDIO_DEFAULTS, colors_of, load_settings
from editor.widget import BreakMark, CodeEditor
from ui.search_launcher import wants_studio
from terminal.app import clean_command
from terminal.widget import TerminalWidget, color_of, profiles, to_key_text
from ui import base
from ui.base import EDGE_LEVELS, G, IconButton, NovaButton, edge_reveals, glyph_icon, themed_menu
from ui.column_layout import ColumnLayout, column_count
from ui.monitor_map import MonitorEntry, MonitorNumbers, MonitorTile, fit_rects
from ui.notification_panel import NoticeCard
from explorer.app import PreviewPane, add_text_menu
from ui import desktop_groups, file_dialog
from ui.audio_mixer import AppRow
from ui.stat_pages import CachePanel, LineChart, gigabytes
from core.shell_hooks import KBDLLHOOKSTRUCT, VK_LWIN, VK_S, WM_KEYDOWN, ShellHooks
from ui.audio_outputs import AudioOutputs
from ui.taskbar import FOLD_HOLD_MS, FolderButton, mark_y, pin_key_of_window, web_app_name
from ui.widgets import clear_icons
from ui.pin_editor import TopItemsEditor
from ui.quick_panel import QuickPanel
from ui.search_actions import typed_actions
from ui.nova.cards import ApprovalCard, StepCard
from ui.nova.chat import BUBBLE_PAD_X, FIELD_CHROME
from ui.pin_editor import PinEditor, TopItemsEditor, WindowsPinEditor, match_ai_answer
from ui.settings_window import LABEL_ROLE, SettingsWindow
from ui.start_menu import StartMenu
from ui.task_preview import TaskPreview
from ui.taskbar import (
    MEDIA_WIDTHS, SEARCH_WIDTHS, Dock, synced_order, aligned_x, format_size, in_hot_zone, merge_pins, pin_for_path, shows_all_windows,
)
from ui.widgets import WIDGET_TYPES
from ui.widgets.clock import ClockWidget
from ui.widgets.gallery import WidgetGallery
from ui.widgets.metrics import CpuWidget, NetworkWidget, format_speed
from ui.widgets.system import format_uptime
from ui.widgets.time_widgets import format_stopwatch
from ui.clock_place import ClockPill, PlacePicker
from ui import window_frame
from core import updater
from ui.update_dialog import UpdateDialog
from ui.dock_tools import tools_wanted
from config.config_manager import migrate_clock
from ui.topbar import (MIDDLE, TOP_ITEMS, TopBar, center_layout, complete_order, format_center, format_clock, store_zones,
                       top_zones)

import chess

from core import audio_mixer, cleanup, hardware, i18n, net_stats, wallpapers, nova_brain, nova_chess, nova_tools, system_status
ROOT_PATH = Path(__file__).resolve().parent.parent
from core import theme_manager
from core.theme_manager import NOVA_CLASSICS, PRESETS
from terminal.widget import PADDING, TerminalWidget
from core.nova import permissions as nova_permissions
from core.nova.agent import Agent
from core.nova.edits import EditJournal
from core.nova.history import ChatLog, history_entries, strip_images, summary_plan, trim_history
from core.nova.memory import Memory
from core.nova.providers import Call, CostMeter
from core.nova.session import is_key_error
from core.nova.tasks import TaskList
from core.nova.tools import Toolset, grid_to_pixel
from core.nova.voice import live as nova_live
from core import nova_artifacts, nova_watch
from core.nova_artifacts import ArtifactStore
from core.nova_connections import Connections
from ui import dock_tools
from ui.nova_artifacts_view import ArtifactEditor, ArtifactsView, ConnectionForm, NovaNotice
from ui.search_actions import SpeechGate, VoiceInput
from ui.widgets.notes import NotesWidget

app = QApplication([])
from core.main_thread_gc import MainThreadGC  # noqa: E402
# Wie im Programm: Python räumt nur im Hauptthread auf. Sonst zerstörte der Vorschaubild-Thread Qt-Objekte früherer
# Tests, während der Hauptthread Ereignisse verarbeitet (Absturz in Qt6Core.dll mitten in der ganzen Reihe).
MAIN_THREAD_GC = MainThreadGC(app)
CONTEXTS = []


def release_contexts(_cls=None) -> None:
    """Nach jeder Testklasse: ihre PopWin-Kontexte abbauen und freigeben. Sonst liefen am Ende der Suite Dutzende
    vollständige PopWins mit allen Timern nebeneinander, ein einziges processEvents() dauerte 190 ms, und Tests, die
    einige Sekunden auf einen Hintergrund-Thread warten, schafften ihre Frist nicht mehr."""
    import gc
    while CONTEXTS:
        context = CONTEXTS.pop()
        context.shutdown()
        context.deleteLater()
    # Fenster ohne Eltern löscht Qt nicht von selbst, auch wenn Python sie vergessen hat: Sie liefen samt Timern weiter.
    for window in QApplication.topLevelWidgets():
        window.hide()
        window.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    base.PopupPanel._open_panel = None  # merkt sich klassenweit das offene Panel; das ist jetzt gelöscht
    gc.collect()


unittest.TestCase.tearDownClass = classmethod(release_contexts)


def dispose(*widgets) -> None:
    """Fenster eines Tests gleich am Ende abbauen, nicht erst mit der Klasse: Timer stoppen, abdocken, löschen.
    Laufen sie weiter (die Topbar fragt jede Sekunde Windows ab), knallt es oft erst Tests später."""
    from PySide6.QtCore import QTimer as _Timer
    for widget in widgets:
        if widget is None or not shiboken6.isValid(widget):
            continue
        for timer in widget.findChildren(_Timer):
            timer.stop()
        if hasattr(widget, "drop_pill"):
            widget.drop_pill()
        if getattr(widget, "_registered", False):
            widget.undock()
        widget.hide()
        widget.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


class TestClipboard:
    """Die Zwischenablage der Tests. Die echte teilt der unsichtbare Desktop mit der Sitzung des Nutzers: Ein Test
    überschrieb sonst, was der Nutzer gerade kopiert hatte, und scheiterte, wenn er währenddessen selbst kopierte."""

    class _Signal:
        """Ersatz für dataChanged: Der Zwischenablage-Verlauf hängt sich an, Tests lösen ihn nie aus."""
        def connect(self, *_args):
            pass

        def disconnect(self, *_args):
            pass

    def __init__(self):
        self.data = QMimeData()
        self.dataChanged = self._Signal()

    def mimeData(self, *_mode):
        return self.data

    def setMimeData(self, data, *_mode):
        self.data = data

    def clear(self, *_mode):
        self.data = QMimeData()

    def text(self, *_mode):
        return self.data.text()

    def setText(self, text, *_mode):
        self.data = QMimeData()
        self.data.setText(text)


TEST_CLIPBOARD = TestClipboard()
QGuiApplication.clipboard = staticmethod(lambda: TEST_CLIPBOARD)


explorer_app.STORE = Path(tempfile.mkdtemp()) / "explorer.json"  # Tests fassen die echten Ansichten nie an


# Was Fenster oder Fokus des Nutzers träfe, auch von einem unsichtbaren Desktop aus: AppBars teilen den Platz der ganzen Sitzung.
# Tests, die genau diese Funktionen prüfen (mit nachgebautem user32), holen sie aus UNSTUBBED zurück.
UNSTUBBED = {name: getattr(win_api, name) for name in ("force_foreground", "set_zorder", "fill_monitor", "top_windows")}
for _name, _stub in (("appbar_register", lambda *a: None), ("appbar_remove", lambda *a: None),
                     ("appbar_set_pos", lambda hwnd, edge, monitor, thickness, current=None: tuple(monitor)),
                     ("force_foreground", lambda *a: None), ("set_zorder", lambda *a: None), ("set_corners", lambda *a: True), ("move_desktop_icon", lambda *a: None),
                     ("desktop_command", lambda *a: None), ("send_keys", lambda *a: None), ("own_by_desktop", lambda *a: True),
                     ("shell_open", lambda *a: True), ("watch_foreground", lambda callback: 0),
                     ("watch_new_windows", lambda callback: 0), ("watch_move_end", lambda callback: 0)):  # kein Test startet je ein echtes Programm, eine Datei oder Webseite
    setattr(win_api, _name, _stub)
# Registry, Aufgabenplanung und Fenster-Hooks des Nutzers bleiben unberührt; die echten Funktionen prüfen eigene Tests mit Attrappen.
REAL_WIN_API = {name: getattr(win_api, name) for name in (
    "suppress_secondary_taskbars", "restore_secondary_taskbars", "install_logon_task", "remove_logon_task",
    "ensure_logon_task", "watch_window_changes", "_in_background", "fullscreen_present")}
for _name, _stub in (("suppress_secondary_taskbars", lambda: False), ("restore_secondary_taskbars", lambda notify: False),
                     ("install_logon_task", lambda *a: False), ("remove_logon_task", lambda: None),
                     ("ensure_logon_task", lambda *a: None), ("watch_window_changes", lambda callback, known: 0),
                     ("_in_background", lambda job, *a: None), ("_schtasks", lambda *a: False),
                     ("fullscreen_present", lambda monitor: False), ("normal_app_in_front", lambda monitor: False),
                     ("fill_monitor", lambda hwnd, monitor: None),
                     # Der Vollbild-Wächter sieht in Tests kein echtes Spiel; Tests, die eins brauchen, geben es ihm vor.
                     ("top_windows", lambda monitors: {m: (0, False) for m in monitors}),
                     ("foreground_is_app", lambda: True)):
    setattr(win_api, _name, _stub)
import core.brightness as _brightness  # noqa: E402
# Kein Test fragt echte Bildschirme ab oder stellt ihre Helligkeit um (WMI und DDC/CI).
_brightness._internal = _brightness._external = lambda: []
_brightness._set_internal = lambda percent: None
_brightness._set_external = lambda key, percent: None


class ResetContext(popwin_main.PopWinApp):
    """Echte Teile mit Wegwerf-Einstellungen; nichts wird gestartet oder angezeigt."""

    def __init__(self):
        config = ConfigManager(Path(tempfile.mkdtemp()) / "settings.json")
        keys: dict[str, str] = {}  # Tests fassen den Windows-Anmeldespeicher nie an
        config.api_key = lambda user="gemini_api_key": keys.get(user, "")
        config.set_api_key = lambda key, user="gemini_api_key": bool(keys.update({user: key}) if key else keys.pop(user, None)) or True
        config.keys = keys
        super().__init__(config)
        folder = Path(tempfile.mkdtemp())
        self.nova.memory = Memory(folder / "memory.json")  # Novas echtes Gedächtnis bleibt unberührt
        self.nova.toolbox.memory = self.nova.memory
        self.nova.use_artifacts(ArtifactStore(folder / "artifacts"))  # und ihre echten Artefakte auch
        self.config.data["lyrics"]["online"] = False  # Tests fragen nie lrclib.net
        self.config.data["nova"]["reserve_space"] = False  # sonst schrumpfte jeder Test den echten Arbeitsbereich
        self.nova.log = ChatLog(folder / "chat.json")
        self.nova.journal = self.nova.toolset.journal = EditJournal(folder / "sicherungen")  # Sicherungen und Kosten
        self.nova.meter = CostMeter(folder / "kosten.json")  # landen nie in Novas echtem Datenordner
        self.wallpaper.sync = lambda: None  # ein Test darf nie echte Programme wie Wallpaper Engine starten oder beenden
        self.trimmer.run = lambda: []  # „Windows entlasten“ beendet in Tests nie ein echtes Programm
        theme_maker.CUSTOM_DIR = folder / "themes"  # eigene Themes nie in den echten Datenordner
        CONTEXTS.append(self)


class ModeCommands(unittest.TestCase):
    def test_spec_examples(self):
        self.assertEqual(parse_mode_command("whitemode aktivieren"), "light")
        self.assertEqual(parse_mode_command("darkmode deaktivieren"), "light")
        self.assertEqual(parse_mode_command("darkmode aktivieren"), "dark")
        self.assertEqual(parse_mode_command("whitemode deaktivieren"), "dark")

    def test_variants(self):
        self.assertEqual(parse_mode_command("  WhiteMode   Aktivieren "), "light")
        self.assertEqual(parse_mode_command("dark mode an"), "dark")

    def test_no_match(self):
        self.assertIsNone(parse_mode_command("darkmode"))
        self.assertIsNone(parse_mode_command("wie aktiviere ich windows"))
        self.assertIsNone(parse_mode_command("darkmode aktivieren aus"))


class Launcher(unittest.TestCase):
    def test_ai_prefix(self):
        self.assertEqual(split_ai_prefix("? hallo"), "hallo")
        self.assertEqual(split_ai_prefix("ai: hallo"), "hallo")
        self.assertEqual(split_ai_prefix("AI:hallo"), "hallo")
        self.assertIsNone(split_ai_prefix("hallo?"))

    def test_run_targets(self):
        for text in ("cmd", "regedit", "control", "mspaint", "shell:startup", "services.msc"):
            self.assertTrue(is_run_target(text), text)
        self.assertFalse(is_run_target("gibtsnichtxyz"))


class WinKey(unittest.TestCase):
    """Spielt Tastenfolgen durch die Hook-Logik, ohne einen echten Hook zu installieren."""
    WIN, D, UP = 0x5B, 0x44, 0x0101

    def setUp(self):
        self.hooks = ShellHooks("alt+space", False, False, True)
        self.hooks._win_held = lambda: True  # die Taste ist hier nur gespielt, nicht wirklich gedrückt
        self.tapped = []
        self.hooks.win_key_tapped.connect(lambda: self.tapped.append(1))
        win_api.send_keys = lambda *keys: None
        win_api.user32.CallNextHookEx = lambda *args: 0

    def press(self, message, key):
        event = KBDLLHOOKSTRUCT(vkCode=key)
        self.hooks._on_key(0, message, ctypes.addressof(event))

    def test_tap_triggers(self):
        self.press(0x100, self.WIN)
        self.press(self.UP, self.WIN)
        self.assertEqual(len(self.tapped), 1)

    def test_key_repeat_counts_once(self):
        for _ in range(5):
            self.press(0x100, self.WIN)
        self.press(self.UP, self.WIN)
        self.assertEqual(len(self.tapped), 1)

    def test_combination_stays_with_windows(self):
        self.press(0x100, self.WIN)
        self.press(0x100, self.D)
        self.press(self.UP, self.D)
        self.press(self.UP, self.WIN)
        self.assertEqual(self.tapped, [])

    def _win_s(self, modifier_held: bool) -> list:
        opened = []
        self.hooks.override_win_s = True
        self.hooks.launcher_requested.connect(lambda: opened.append(1))
        self.hooks._other_modifier_held = lambda: modifier_held
        self.press(0x100, self.WIN)
        self.press(0x100, 0x53)
        self.press(self.UP, 0x53)
        self.press(self.UP, self.WIN)
        return opened

    def test_plain_win_s_opens_the_launcher(self):
        self.assertEqual(len(self._win_s(False)), 1)

    def test_win_shift_s_stays_the_windows_screenshot(self):
        self.assertEqual(self._win_s(True), [])
        self.assertEqual(self.tapped, [])

    def test_disabled_keeps_windows_key(self):
        self.hooks.remap_win_key = False
        self.press(0x100, self.WIN)
        self.press(self.UP, self.WIN)
        self.assertEqual(self.tapped, [])


class Hotkeys(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_hotkey("alt+space"), (MOD_ALT, 0x20))
        self.assertEqual(parse_hotkey("Ctrl + K"), (MOD_CONTROL, ord("K")))
        self.assertIsNone(parse_hotkey("alt"))
        self.assertIsNone(parse_hotkey("foo+bar"))


class Formats(unittest.TestCase):
    def test_clock(self):
        now = QDateTime(QDate(2026, 3, 7), QTime(9, 5, 2))
        self.assertEqual(format_clock(now), ("09:05:02", "07.03.2026"))

    def test_size(self):
        self.assertEqual(format_size(512), "512 B")
        self.assertEqual(format_size(1536), "1,5 KB")

    def test_abgr(self):
        self.assertEqual(_abgr("#11223344"), 0x44332211)


class Config(unittest.TestCase):
    def test_merge_rejects_wrong_types(self):
        merged = _merge(DEFAULTS, {"theme": 5, "context_menu": {"font_size": "x", "enabled": False}})
        self.assertEqual(merged["theme"], DEFAULTS["theme"])
        self.assertEqual(merged["context_menu"]["font_size"], DEFAULTS["context_menu"]["font_size"])
        self.assertFalse(merged["context_menu"]["enabled"])

    def test_roundtrip_and_broken_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            config = ConfigManager(path)
            config.set("launcher.gemini_model", "test")
            self.assertEqual(ConfigManager(path).get("launcher.gemini_model"), "test")
            path.write_text("{kaputt", encoding="utf-8")
            self.assertEqual(ConfigManager(path).get("launcher.gemini_model"), DEFAULTS["launcher"]["gemini_model"])
            self.assertTrue(path.with_suffix(".broken.json").exists())

    def test_old_gemini_models_move_on(self):
        from config.config_manager import migrate_gemini_models
        old = {"launcher": {"search_models": "gemini-2.5-flash-lite, gemini-2.0-flash,gemini-3.5-flash-lite",
                            "repair_models": "gemini-2.5-flash"}, "nova": {"models": "gemini-3.5-flash,gemini-2.5-pro"}}
        migrate_gemini_models(old)
        self.assertEqual(old["launcher"]["search_models"], "gemini-3.5-flash-lite")
        self.assertEqual(old["launcher"]["repair_models"], "gemini-3.5-flash-lite")
        self.assertEqual(old["nova"]["models"], "gemini-3.5-flash,gemini-3.5-flash-lite")

    def test_key_never_in_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            ConfigManager(path).save()
            self.assertNotIn("api", json.dumps(json.loads(path.read_text(encoding="utf-8"))).lower())


class MonitorProfiles(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / "settings.json"
        self.config = ConfigManager(self.path)

    def tearDown(self):
        self.folder.cleanup()

    def test_all_monitors_on_and_synced_by_default(self):
        self.assertTrue(self.config.synced)
        self.assertTrue(self.config.bar_on("topbar", "A", False))
        self.assertTrue(self.config.bar_on("taskbar", "B", False))

    def test_bar_only_on_primary(self):
        self.config.set_bar_screens("topbar", "primary", [])
        self.assertTrue(self.config.bar_on("topbar", "A", True))
        self.assertFalse(self.config.bar_on("topbar", "B", False))
        self.assertTrue(self.config.bar_on("taskbar", "B", False))

    def test_bar_on_chosen_monitors(self):
        self.config.set_bar_screens("taskbar", "custom", ["B", "C"])
        self.assertFalse(self.config.bar_on("taskbar", "A", True))
        self.assertTrue(self.config.bar_on("taskbar", "B", False))
        self.config.set_bar_screens("taskbar", "custom", [])
        self.assertFalse(self.config.bar_on("taskbar", "B", False))

    def test_bar_choice_is_independent_of_sync(self):
        self.config.set_bar_screens("topbar", "custom", ["A"])
        self.config.set_monitor_mode("separate")
        self.assertFalse(self.config.bar_on("topbar", "B", False))
        self.config.set_monitor_mode("sync")
        self.assertFalse(self.config.bar_on("topbar", "B", False))

    def test_sync_changes_every_monitor(self):
        self.config.set_monitor("A", "theme", "clean")
        self.assertEqual(self.config.monitor("B")["theme"], "clean")

    def test_separate_changes_only_one_and_starts_from_shared(self):
        self.config.set_monitor(None, "icon_size", 30)
        self.config.set_monitor_mode("separate")
        self.config.set_monitor("A", "theme", "clean")
        self.assertEqual(self.config.monitor("A")["theme"], "clean")
        self.assertEqual(self.config.monitor("A")["icon_size"], 30)
        self.assertEqual(self.config.monitor("B")["theme"], "")

    def test_switching_back_keeps_individual_profiles(self):
        self.config.set_monitor_mode("separate")
        self.config.set_monitor("A", "theme", "clean")
        self.config.set_monitor_mode("sync")
        self.assertEqual(self.config.monitor("A")["theme"], "")
        self.config.set_monitor_mode("separate")
        self.assertEqual(ConfigManager(self.path).monitor("A")["theme"], "clean")

    def test_copy_to_all(self):
        self.config.set_monitor_mode("separate")
        self.config.set_monitor("A", "theme", "clean")
        self.config.set_monitor("B", "theme", "minimalist")
        self.config.copy_profile_to_all("A", ["A", "B"])
        self.assertEqual(self.config.monitor("B")["theme"], "clean")

    def test_signal_tells_bars_whether_to_rebuild(self):
        seen = []
        self.config.changed.connect(seen.append)
        self.config.set_monitor("A", "icon_size", 30)
        self.config.set_monitor("A", "theme", "clean")
        self.assertEqual(seen, ["profile", "monitors"])


class QuietStart(unittest.TestCase):
    """Ein Start von PopWin öffnet nie von selbst ein Fenster, nur beim allerersten Mal die Setup-Seite."""

    def test_first_start_shows_setup_once(self):
        ctx = ResetContext()
        opened = []
        ctx.settings.open_page = lambda setup=False: opened.append(setup)
        for name in ("_apply_native_taskbar", "rebuild_bars", "_restart_hooks", "import_windows_pins"):
            setattr(ctx, name, lambda *a: None)
        for part in (ctx.status, ctx.media, ctx.apps, ctx.notifications, ctx.widgets, ctx.extensions, ctx.nova,
                     ctx.task_progress):
            part.start = lambda *a: None
        ctx.desktop_groups.sync = lambda: None
        with unittest.mock.patch.object(win_api, "ensure_start_menu_entry"), unittest.mock.patch.object(win_api, "move_autostart_link"), \
                unittest.mock.patch("main.QTimer.singleShot") as later:
            ctx.start()
            setups = lambda: [c for c in later.call_args_list if c.args[-1] == ctx.show_setup]
            self.assertEqual(len(setups()), 1)  # ab 4.0: der animierte Setup-Bildschirm statt der Einstellungsseite
            ctx.start()  # jeder weitere Start: keine Einrichtung mehr, höchstens „Was ist neu“
            self.assertEqual(len(setups()), 1)
        self.assertEqual(opened, [])

    def test_second_start_and_restart_open_nothing(self):
        source = (ROOT_PATH / "main.py").read_text(encoding="utf-8")
        self.assertNotIn("notify_running_instance", source)
        self.assertNotIn("open_explorer()", source.split("def main", 1)[1])


class WindowsPins(unittest.TestCase):
    def test_store_apps_from_text(self):
        text = "junk SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify x Microsoft.Paint_8wekyb3d8bbwe!App"
        self.assertEqual(store_apps(text), ["SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify",
                                            "Microsoft.Paint_8wekyb3d8bbwe!App"])

    def test_store_pin_matches_running_exe(self):
        pin = store_pin("SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify")
        self.assertEqual((pin["name"], pin["exe"]), ("Spotify", "spotify.exe"))
        self.assertEqual(pin["target"], "shell:AppsFolder\\SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify")

    def test_shortcut_special_cases(self):
        original = win_api.shortcut_target
        try:
            win_api.shortcut_target = lambda path: r"C:\Users\x\AppData\Local\Discord\Update.exe"
            self.assertEqual(pin_for_path(r"C:\p\Discord.lnk")["exe"], "discord.exe")
            win_api.shortcut_target = lambda path: ""
            self.assertEqual(pin_for_path(r"C:\p\File Explorer.lnk")["exe"], "explorer.exe")
            self.assertNotIn("exe", pin_for_path(r"C:\p\Etwas.lnk"))
        finally:
            win_api.shortcut_target = original

    def test_windows_order(self):
        self.assertEqual(ordered_shortcuts(["B.lnk", "A.lnk", "C.lnk"], "..C.lnk..B.lnk.."), ["C.lnk", "B.lnk", "A.lnk"])

    def test_merge_keeps_existing_and_skips_duplicates(self):
        old = [{"name": "Explorer", "target": "explorer.exe"}]
        new = [{"name": "File Explorer", "target": "x.lnk", "exe": "explorer.exe"},
               {"name": "Discord", "target": "d.lnk", "exe": "discord.exe"}]
        self.assertEqual([p["name"] for p in merge_pins(old, new)], ["Explorer", "Discord"])


class Widgets(unittest.TestCase):
    def context(self):
        ctx = ResetContext()
        ctx.widgets.windows.clear()
        return ctx

    def test_every_widget_builds_with_defaults_and_each_option(self):
        ctx = self.context()
        for kind, cls in WIDGET_TYPES.items():
            spec = {"id": kind, "type": kind, "data": {}, "options": {}}
            ctx.config.data["widgets"].append(spec)
            window = cls(ctx, spec)
            ctx.widgets.windows[kind] = window
            for option in window.all_options():
                if option.kind == "bool":
                    window.set_option(option.key, not window.option(option.key))
                elif option.kind == "int":
                    window.set_option(option.key, option.high)
                elif option.kind == "choice":
                    for value in option.choices:
                        window.set_option(option.key, value)
                else:
                    window.set_option(option.key, "#FF8800")
            self.assertTrue(window.DESCRIPTION, kind)

    def test_old_saved_widget_still_loads(self):
        ctx = self.context()
        window = ClockWidget(ctx, {"id": "alt", "type": "clock"})
        self.assertEqual(window.option("size"), 40)

    def test_option_is_saved(self):
        ctx = self.context()
        spec = {"id": "a", "type": "cpu", "data": {}}
        ctx.config.data["widgets"].append(spec)
        window = CpuWidget(ctx, spec)
        ctx.widgets.windows["a"] = window
        window.set_option("style", "graph")
        self.assertEqual(json.loads(ctx.config.path.read_text(encoding="utf-8"))["widgets"][0]["options"]["style"], "graph")

    def test_formats(self):
        self.assertEqual(format_speed(512), "512 B/s")
        self.assertEqual(format_speed(1536), "1,5 KB/s")
        self.assertEqual(format_uptime(90061), "1 T 1 Std 1 Min")
        self.assertEqual(format_stopwatch(65.5), "01:05,50")
        self.assertEqual(format_stopwatch(65.5, False), "01:05")

    def test_gallery_add_and_remove(self):
        ctx = self.context()
        gallery = WidgetGallery(ctx)
        gallery._add("gpu")
        self.assertEqual(gallery.chooser.count(), 1)
        gallery._remove(gallery.current)
        self.assertEqual(ctx.config.get("widgets"), [])
        self.assertIsNone(gallery.current)

    def test_notes_widget_expands_freely_downwards(self):
        # [Antigravity: Notiz-Widget vergrößert & verkleinert sich frei über Eckgriff inkl. Textfeld]
        from PySide6.QtGui import QMouseEvent
        ctx = self.context()
        spec = {"id": "notes_1", "type": "notes", "data": {}, "options": {"width": 260, "height": 0}}
        ctx.config.data["widgets"].append(spec)
        w = NotesWidget(ctx, spec)
        w.show()
        self.addCleanup(w.hide)
        self.assertFalse(hasattr(w, "bottom_grip"))
        initial_w = w.width()
        initial_h = w.height()
        initial_edit_h = w.edit.height()

        # 1. Vergrößern nach rechts und unten per Eckgriff (w.grip)
        grip = w.grip
        press_pos = grip.mapToGlobal(QPoint(8, 8))
        grip.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, QPoint(8, 8), press_pos, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        drag_pos = press_pos + QPoint(100, 150)
        grip.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, QPoint(108, 158), drag_pos, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))

        self.assertGreater(w.width(), initial_w + 50)
        self.assertGreater(w.height(), initial_h + 100)
        self.assertGreater(w.edit.height(), initial_edit_h + 100)

        # Loslassen speichert Breite und Höhe atomar
        grip.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, QPoint(108, 158), drag_pos, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(w.spec["options"]["width"], w.width())
        self.assertEqual(w.spec["options"]["height"], w.height())
        enlarged_h = w.height()
        enlarged_edit_h = w.edit.height()
        self.assertGreater(enlarged_edit_h, initial_edit_h + 100)

        # 2. Wieder verkleinern per Eckgriff
        press_pos = grip.mapToGlobal(QPoint(8, 8))
        grip.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, QPoint(8, 8), press_pos, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        drag_pos = press_pos + QPoint(-50, -50)
        grip.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, QPoint(-42, -42), drag_pos, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))

        self.assertLess(w.height(), enlarged_h)
        self.assertLess(w.edit.height(), enlarged_edit_h)

        grip.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, QPoint(-42, -42), drag_pos, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(w.spec["options"]["width"], w.width())
        self.assertEqual(w.spec["options"]["height"], w.height())

    def test_network_widget_resize_and_shrink(self):
        # [Antigravity: Netz-Tempo Widget lässt sich über Eckgriff frei vergrößern und verkleinern]
        from PySide6.QtGui import QMouseEvent
        ctx = self.context()
        spec = {"id": "net_test", "type": "network", "data": {}, "options": {}}
        ctx.config.data["widgets"].append(spec)
        w = NetworkWidget(ctx, spec)
        w.show()
        self.addCleanup(w.hide)
        initial_w = w.width()
        initial_h = w.height()
        self.assertGreater(w.gauge.height(), 0)
        self.assertTrue(w.download.text().startswith("↓"))
        self.assertTrue(w.upload.text().startswith("↑"))

        # 1. Vergrößern (+60, +70)
        grip = w.grip
        press_pos = grip.mapToGlobal(QPoint(8, 8))
        grip.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, QPoint(8, 8), press_pos, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        drag_pos = press_pos + QPoint(60, 70)
        grip.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, QPoint(68, 78), drag_pos, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        grip.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, QPoint(68, 78), drag_pos, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))

        enlarged_w = w.width()
        enlarged_h = w.height()
        self.assertGreater(enlarged_w, initial_w)
        self.assertGreater(enlarged_h, initial_h)
        self.assertEqual(w.spec["options"]["width"], enlarged_w)
        self.assertEqual(w.spec["options"]["height"], enlarged_h)

        # 2. Wieder verkleinern (-60, -70)
        press_pos = grip.mapToGlobal(QPoint(8, 8))
        grip.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, QPoint(8, 8), press_pos, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        drag_pos = press_pos + QPoint(-60, -70)
        grip.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, QPoint(-52, -62), drag_pos, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        grip.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, QPoint(-52, -62), drag_pos, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))

        self.assertLess(w.width(), enlarged_w)
        self.assertLess(w.height(), enlarged_h)
        self.assertEqual(w.width(), initial_w)
        self.assertEqual(w.height(), initial_h)


class WinKeyDock(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()
        self.ctx.monitors.is_primary = lambda screen: True
        self.ctx.config.set("start_menu.win_key_screen", "primary")
        self.calls = []

    def dock(self, auto_hide: bool) -> Dock:
        self.ctx.config.set_monitor(None, "auto_hide", auto_hide)
        dock = Dock(self.ctx, app.primaryScreen(), "bottom")
        self.ctx.bars = [dock]
        self.ctx.start_menu.toggle = lambda anchor: self.calls.append(anchor)
        return dock

    def test_visible_dock_opens_home_at_once(self):
        dock = self.dock(False)
        dock.show_then(lambda: self.calls.append("sofort"))
        self.assertEqual(self.calls, ["sofort"])

    def test_hidden_dock_reveals_first_then_opens_home(self):
        dock = self.dock(True)
        dock._revealed = False
        self.ctx._on_win_key()
        self.assertTrue(dock._revealed and dock.isVisible())
        self.assertEqual(self.calls, [dock.start])  # sofort: das Menü rechnet die Verschiebung selbst heraus
        dock.hide()

    def test_open_home_keeps_the_dock(self):
        dock = self.dock(True)
        self.assertFalse(dock._keeps_open())
        self.ctx.start_menu.isVisible = lambda: True
        self.assertTrue(dock._keeps_open())

    def test_home_follows_the_cursor(self):
        here = self.dock(False)
        other = Dock(self.ctx, app.primaryScreen(), "top")
        other._screen = object()  # steht für einen anderen Bildschirm
        self.ctx.bars = [other, here]
        screen = app.primaryScreen()
        original = QGuiApplication.screenAt
        QGuiApplication.screenAt = staticmethod(lambda position: screen)
        self.ctx.config.set("start_menu.win_key_screen", "cursor")
        try:
            with unittest.mock.patch.object(popwin_main.Dock, "bar_screen", new_callable=unittest.mock.PropertyMock) as prop:
                prop.side_effect = lambda: screen
                self.assertIs(self.ctx._home_dock(), other)
            QGuiApplication.screenAt = staticmethod(lambda position: None)
            self.assertIsNone(self.ctx._home_dock())  # keine Taskbar dort: Menü frei unter der Maus
        finally:
            QGuiApplication.screenAt = original

    def test_only_the_anchoring_dock_stays_open(self):
        dock = self.dock(True)
        other = Dock(self.ctx, app.primaryScreen(), "top")
        menu = self.ctx.start_menu
        menu.isVisible = lambda: True
        menu.anchor = other.start
        self.assertTrue(other._keeps_open())
        self.assertFalse(dock._keeps_open())


class HotZone(unittest.TestCase):
    AREA = (0, 0, 1920, 1080)

    def test_zone_depth_follows_the_setting(self):
        self.assertTrue(in_hot_zone(500, 1060, self.AREA, "bottom", 24))
        self.assertFalse(in_hot_zone(500, 1050, self.AREA, "bottom", 24))
        self.assertTrue(in_hot_zone(500, 10, self.AREA, "top", 24))

    def test_other_monitor_does_not_count(self):
        self.assertFalse(in_hot_zone(2500, 1070, self.AREA, "bottom", 24))


class ExplorerGroups(unittest.TestCase):
    def test_categories(self):
        self.assertEqual(file_category("Urlaub.JPG", False), "Bilder")
        self.assertEqual(file_category("track.flp", False), "Audio")
        self.assertEqual(file_category("Ordner.jpg", True), "Ordner")
        self.assertEqual(file_category("etwas.xyz", False), "Andere")

    def test_date_buckets(self):
        monday_noon = time.mktime((2026, 10, 28, 12, 0, 0, 0, 0, -1))  # ein Mittwoch
        self.assertEqual(date_bucket(monday_noon - 3600, monday_noon), "Heute")
        self.assertEqual(date_bucket(monday_noon - 86400, monday_noon), "Gestern")
        self.assertEqual(date_bucket(monday_noon - 2 * 86400, monday_noon), "Diese Woche")
        self.assertEqual(date_bucket(monday_noon - 10 * 86400, monday_noon), "Dieser Monat")
        self.assertEqual(date_bucket(monday_noon - 90 * 86400, monday_noon), "Früher")

    def test_grouping_a_real_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "sub").mkdir()
            (root / "b.txt").touch()
            (root / "a.png").touch()
            groups = grouped_entries(folder, "type", time.time())
            self.assertEqual(list(groups), ["Ordner", "Bilder", "Dokumente"])
            self.assertEqual(list(grouped_entries(folder, "date", time.time())), ["Heute"])


class Defaults(unittest.TestCase):
    def test_default_lookup(self):
        self.assertEqual(ConfigManager.default_of("launcher.width"), 640)
        self.assertEqual(ConfigManager.default_of("context_menu.size"), "normal")

    def test_every_settings_control_can_reset(self):
        window = SettingsWindow(ResetContext())
        spins = window.findChildren(QSpinBox)
        self.assertGreater(len(spins), 5)
        for spin in spins:
            buttons = spin.parent().findChildren(IconButton)
            self.assertEqual(len(buttons), 1, spin.suffix())

    def test_dock_height_reset_returns_to_theme(self):
        ctx = ResetContext()
        window = SettingsWindow(ctx)
        ctx.config.set_monitor(None, "dock_height", 80)
        window._fill_taskbar_monitors()
        spin = next(s for s in window.taskbar_monitors.findChildren(QSpinBox) if s.value() == 80)
        spin.parent().findChild(IconButton).click()
        self.assertEqual(ctx.config.monitor()["dock_height"], 0)


class QuickSettings(unittest.TestCase):
    def test_remaining(self):
        self.assertEqual(format_remaining(1500), "25:00")
        self.assertEqual(format_remaining(61), "01:01")
        self.assertEqual(format_remaining(-3), "00:00")

    def test_focus_timer_starts_idle(self):
        timer = FocusTimer()
        self.assertFalse(timer.active)
        self.assertEqual(timer.remaining, 0)
        timer.stop()  # darf ohne laufende Sitzung nichts anfassen


class Layout(unittest.TestCase):
    def test_alignment(self):
        self.assertEqual(aligned_x("left", 100, 1100, 200), 100)
        self.assertEqual(aligned_x("center", 100, 1100, 200), 500)
        self.assertEqual(aligned_x("right", 100, 1100, 200), 900)

    def test_animation_can_be_disabled(self):
        self.assertEqual(animation_duration({"enabled": True, "duration": 220}), 220)
        self.assertEqual(animation_duration({"enabled": False, "duration": 220}), 0)


class Pins(unittest.TestCase):
    def test_file_gets_its_name(self):
        pin = pin_for_path(r"C:\Spiele\Spiel.exe")
        self.assertEqual(pin, {"name": "Spiel", "target": r"C:\Spiele\Spiel.exe"})

    def test_shortcut_remembers_program(self):
        original = win_api.shortcut_target
        win_api.shortcut_target = lambda path: r"C:\Programme\Foo\Foo.EXE"
        try:
            self.assertEqual(pin_for_path(r"C:\x\Foo App.lnk")["exe"], "foo.exe")
        finally:
            win_api.shortcut_target = original

    def test_shortcut_prefers_its_own_icon(self):
        with tempfile.TemporaryDirectory() as folder:
            icon = Path(folder) / "app.ico"
            icon.write_bytes(b"")
            link = str(Path(folder) / "Discord.lnk")
            shortcut = Dispatch("WScript.Shell").CreateShortcut(link)
            shortcut.TargetPath = sys.executable
            shortcut.IconLocation = f"{icon},0"
            shortcut.Save()
            self.assertEqual(win_api.shortcut_icon_file(link), str(icon))
            shortcut = Dispatch("WScript.Shell").CreateShortcut(link)
            shortcut.IconLocation = str(Path(folder) / "weg.ico") + ",0"
            shortcut.Save()
            self.assertEqual(win_api.shortcut_icon_file(link).lower(), sys.executable.lower())

    def test_explorer_is_replaced_until_switched_off(self):
        class Recorder:
            config = ConfigManager(Path(tempfile.mkdtemp()) / "settings.json")
            opened = []
            open_explorer = staticmethod(opened.append)

        ctx = Recorder()
        ctx.config.set("replacements.explorer", True)  # Beta, ab Werk aus
        shell_open, target = win_api.shell_open, win_api.shortcut_target
        started = []
        win_api.shell_open = lambda path: started.append(path) or True
        win_api.shortcut_target = lambda path: ""
        try:
            self.assertTrue(is_explorer(r"shell:AppsFolder\Microsoft.Windows.Explorer"))
            self.assertTrue(is_explorer(r"C:\p\File Explorer.lnk"))
            self.assertFalse(is_explorer(r"C:\p\Internet Explorer.lnk"))
            launch(ctx, "explorer.exe")
            launch(ctx, tempfile.gettempdir())
            self.assertEqual(ctx.opened, ["", tempfile.gettempdir()])
            ctx.config.set("replacements.explorer", False)
            launch(ctx, "explorer.exe")
            self.assertEqual((len(ctx.opened), started), (2, ["explorer.exe"]))
        finally:
            win_api.shell_open, win_api.shortcut_target = shell_open, target

    def test_helper_windows_belong_to_their_program(self):
        parents = {30: 20, 20: 10, 10: 5}
        paths = {20: r"C:\Steam\bin\cef\webhelper.exe", 10: r"C:\Steam\steam.exe", 5: r"C:\Windows\explorer.exe"}

        class FakeProcess:
            def __init__(self, pid):
                self.pid = pid

            def ppid(self):
                return parents[self.pid]

        original_exe, original_process = win_api.exe_of, psutil.Process
        win_api.exe_of, psutil.Process = paths.get, FakeProcess
        win_api._main_processes.clear()
        try:
            self.assertEqual(win_api._main_process(r"C:\Steam\bin\cef\webhelper.exe", 30), (r"C:\Steam\steam.exe", 10))
            self.assertEqual(win_api._main_process(r"C:\Spiele\spiel.exe", 40), (r"C:\Spiele\spiel.exe", 40))
            paths[5] = r"C:\Steam\steam.exe"
            parents[77], paths[10] = 5, r"C:\Windows\explorer.exe"
            self.assertEqual(win_api._main_process(r"D:\Apps\helper.exe", 77), (r"D:\Apps\helper.exe", 77))
        finally:
            win_api.exe_of, psutil.Process = original_exe, original_process
            win_api._main_processes.clear()
        window = win_api.WindowInfo(1, "Steam", r"C:\Steam\steam.exe", 30, 10)
        self.assertEqual((window.main_pid, window.from_helper), (10, True))
        self.assertFalse(win_api.WindowInfo(1, "App", "a.exe", 30).from_helper)

    def test_notification_payload_and_app_names(self):
        toast = ('<toast launch="x"><visual><binding template="ToastGeneric"><text>Titel</text><text>Zeile</text>'
                 '<text placement="attribution">Quelle</text></binding></visual></toast>').encode()
        self.assertEqual(parse_payload(toast), ("Titel", "Zeile", "", ""))
        self.assertEqual(parse_payload(b"kaputt"), ("", "", "", ""))
        apps = [App("Lunar Client", "shell:AppsFolder\\com.moonsworth.client")]
        self.assertEqual(app_name("com.moonsworth.client", apps), "Lunar Client")
        self.assertEqual(app_name("33C30B79.NGENUITY_922sw8z9z7n5w!App", apps), "NGENUITY")
        self.assertEqual(app_name("NVIDIA Broadcast", apps), "NVIDIA Broadcast")

    def test_notification_pictures(self):
        with tempfile.TemporaryDirectory() as folder:
            picture = Path(folder) / "mein bild.png"
            image = QPixmap(800, 400)
            image.fill(QColor("red"))
            image.save(str(picture))
            url = picture.as_uri()
            self.assertEqual(local_image(url), str(picture))
            self.assertEqual(local_image(str(picture)), str(picture))
            self.assertEqual(local_image("https://example.com/a.png"), "")
            self.assertEqual(local_image("ms-appx:///a.png"), "")
            self.assertEqual(local_image(str(Path(folder) / "weg.png")), "")
            toast = (f'<toast><text>T</text><image placement="appLogoOverride" src="{picture}"/>'
                     f'<image placement="hero" src="{url}"/></toast>').encode()
            self.assertEqual(parse_payload(toast), ("T", "", str(picture), str(picture)))
            logo_only = f'<toast><text>T</text><image placement="appLogoOverride" src="{picture}"/></toast>'.encode()
            self.assertEqual(parse_payload(logo_only)[2:], ("", str(picture)))

            ctx = ResetContext()
            ctx.notifications.notices = [Notice(1, "App", "T", "", datetime.now().astimezone(), str(picture))]
            panel = ctx.notification_panel
            panel.rebuild()
            shown = panel.picture(str(picture))
            self.assertLessEqual(shown.deviceIndependentSize().width(), ctx.config.get("notifications.width") - 56)
            self.assertIsNone(panel.picture(""))
            self.assertIsNone(panel.picture(str(Path(folder) / "weg.png")))
            QApplication.processEvents()  # die Bilder kommen erst nach, wenn das Panel schon offen ist
            self.assertEqual(len([l for l in panel.findChildren(QLabel) if not l.pixmap().isNull()]) > 0, True)

    def test_notification_times(self):
        moment = datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(from_filetime(to_filetime(moment)), moment)
        self.assertEqual(format_age(moment, moment + timedelta(seconds=30)), "Gerade eben")
        self.assertEqual(format_age(moment, moment + timedelta(minutes=5)), "vor 5 Min.")
        self.assertEqual(format_age(moment, moment + timedelta(hours=2)), "vor 2 Std.")
        self.assertEqual(format_age(moment, moment + timedelta(days=1)), "Gestern 12:00")
        self.assertEqual(format_age(moment, moment + timedelta(days=9)), "01.05. 12:00")

    def test_notification_database_is_read_from_a_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "wpndatabase.db"
            db = sqlite3.connect(path)
            db.execute('CREATE TABLE NotificationHandler (RecordId INTEGER, PrimaryId TEXT)')
            db.execute('CREATE TABLE Notification ("Order" INTEGER, HandlerId INTEGER, Type TEXT, Payload BLOB, '
                       'ArrivalTime INT64, ExpiryTime INT64)')
            db.execute("INSERT INTO NotificationHandler VALUES (1, 'App/Name ')")
            soon = to_filetime(datetime.now(timezone.utc) + timedelta(hours=1))
            toast = b"<toast><text>Hallo</text><text>Welt</text></toast>"
            db.executemany("INSERT INTO Notification VALUES (?, 1, ?, ?, ?, ?)", [
                (1, "toast", toast, soon, soon), (2, "toast", toast, soon, 5), (3, "badge", toast, soon, soon)])
            db.commit()
            db.close()
            notices = read_notices(path)
        self.assertEqual([(n.id, n.app_id, n.title, n.body) for n in notices], [(1, "App\\Name", "Hallo", "Welt")])
        self.assertEqual(visible_notices(notices, [1]), [])

    def test_notification_panel_hides_entries(self):
        ctx = ResetContext()
        moment = datetime.now().astimezone()
        ctx.notifications.notices = [Notice(1, "App", "Eins", "", moment), Notice(2, "App", "Zwei", "", moment),
                                     Notice(3, "Anders", "Drei", "Text", moment)]
        panel = ctx.notification_panel
        panel.rebuild()
        self.assertEqual(len(panel.findChildren(NoticeCard)), 3)
        panel.hide_notices([ctx.notifications.notices[0]])
        self.assertEqual(ctx.config.get("notifications.hidden"), [1])
        ctx.notifications.notices = ctx.notifications.notices[1:]
        panel.hide_notices([ctx.notifications.notices[0]])
        self.assertEqual(ctx.config.get("notifications.hidden"), [2])

    def test_explorer_sort_menu_works_in_groups(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, size, age in (("b.txt", 300, 200), ("a.txt", 100, 100), ("c.png", 200, 300)):
                path = Path(folder) / name
                path.write_bytes(b"x" * size)
                moment = time.time() - age
                os.utime(path, (moment, moment))
            names = lambda column, descending=False: [
                e.name for e in grouped_entries(folder, "date", time.time(), column, descending)["Heute"]]
            self.assertEqual(names(0), ["a.txt", "b.txt", "c.png"])
            self.assertEqual(names(1), ["a.txt", "c.png", "b.txt"])
            self.assertEqual(names(2, True), ["b.txt", "a.txt", "c.png"])
            self.assertEqual((type_label("a.b.PNG", False), type_label("LIESMICH", False)), ("PNG-Datei", "Datei"))
            self.assertEqual(names(3), ["c.png", "b.txt", "a.txt"])

            pane = Pane(ResetContext(), folder)
            pane.set_group("date")
            header = pane.view.header()
            entry = lambda: [pane.tree.topLevelItem(0).child(i).text(0) for i in range(3)]
            trigger = lambda label: next(a for a in pane.sort_menu().actions() if a.text() == label).trigger()
            trigger("Größe")
            self.assertEqual(header.sortIndicatorSection(), 1)
            self.assertEqual(entry(), ["a.txt", "c.png", "b.txt"])
            trigger("Absteigend")
            self.assertEqual(header.sortIndicatorOrder(), Qt.SortOrder.DescendingOrder)
            self.assertEqual(entry(), ["b.txt", "c.png", "a.txt"])
            (Path(folder) / "unter").mkdir()
            pane._fill_groups()
            trigger("Aufsteigend")
            trigger("Typ")
            self.assertEqual(header.sortIndicatorSection(), 2)
            rows = pane.tree.topLevelItem(0)
            self.assertEqual([rows.child(i).text(2) for i in range(rows.childCount())],
                             ["Dateiordner", "PNG-Datei", "TXT-Datei", "TXT-Datei"])
            trigger("Name")
            self.assertEqual(header.sortIndicatorSection(), 0)
            trigger("Nicht gruppieren")
            self.assertEqual(pane.group, "")

    def test_slow_second_click_renames(self):
        self.assertFalse(is_slow_click(True, 100, 500))  # schneller Doppelklick öffnet
        self.assertTrue(is_slow_click(True, 800, 500))
        self.assertFalse(is_slow_click(True, 3000, 500))  # zwei getrennte Klicks
        self.assertFalse(is_slow_click(False, 800, 500))  # anderer Eintrag

        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "alt.txt").write_text("x")
            (Path(folder) / "belegt.txt").write_text("y")
            pane = Pane(ResetContext(), folder)
            renames = []
            pane.rename_selected = lambda: renames.append(True)
            pane.selection = lambda: ["alt.txt"]
            now = time.monotonic() * 1000
            pane._last_click = ("alt.txt", now - 800)
            pane._slow_click("alt.txt", False)  # Klick neben den Namen
            self.assertEqual(renames, [])
            pane._last_click = ("alt.txt", now - 800)
            pane._slow_click("alt.txt", True)
            self.assertEqual(renames, [True])
            pane._slow_click("alt.txt", True)  # danach zählt der Klick wieder als erster
            self.assertEqual(renames, [True])
            del pane.rename_selected, pane.selection

            pane.set_group("type")
            undo = []
            pane.undoable.connect(lambda label, action: undo.append(action))
            item = pane.tree.topLevelItem(0).child(0)
            self.assertEqual(item.text(0), "alt.txt")
            item.setText(0, "neu.txt")
            self.assertTrue((Path(folder) / "neu.txt").exists())
            self.assertEqual(item.toolTip(0), str(Path(folder) / "neu.txt"))
            item.setText(0, "belegt.txt")  # Name schon vergeben: nichts geht verloren
            self.assertEqual(item.text(0), "neu.txt")
            self.assertEqual((Path(folder) / "belegt.txt").read_text(), "y")
            undo[0]()
            self.assertTrue((Path(folder) / "alt.txt").exists())

    def test_torn_tab_becomes_a_window(self):
        self.assertFalse(is_torn_out(10, 34))
        self.assertFalse(is_torn_out(60, 34))
        self.assertTrue(is_torn_out(80, 34))
        self.assertTrue(is_torn_out(-50, 34))
        folder = tempfile.gettempdir()
        window = ExplorerWindow(ResetContext(), str(Path(folder).parent))
        window.new_tab(folder)
        self.assertEqual(window.tabbar.count(), 2)
        window.tear_tab(1, QPoint(-9000, -9000))
        torn = TORN_WINDOWS.pop()
        try:
            self.assertEqual(window.tabbar.count(), 1)
            self.assertEqual(torn.current_pane().path, os.path.normpath(folder))
            self.assertTrue(torn.isVisible())
            window.tear_tab(0, QPoint(-9000, -9000))  # der letzte Tab bleibt: das Fenster ist ja schon eigen
            self.assertEqual(window.tabbar.count(), 1)
            self.assertEqual(TORN_WINDOWS, [])
        finally:
            torn.hide()

    def test_explorer_shows_blocks_when_wide(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "datei.txt").write_text("x")
            pane = Pane(ResetContext(), folder)
            pane.resize(700, 500)
            self.assertIs(pane._file_view(), pane.view)
            pane.resize(1400, 500)
            self.assertIs(pane._file_view(), pane.blocks)
            pane._show_list()
            self.assertIs(pane.stack.currentWidget(), pane.blocks)
            pane.set_view_mode("list")
            self.assertIs(pane.stack.currentWidget(), pane.view)
            pane.resize(700, 500)
            pane.set_view_mode("blocks")
            self.assertIs(pane.stack.currentWidget(), pane.blocks)
            pane.set_group("date")
            self.assertIs(pane.stack.currentWidget(), pane.tree)  # Gruppen bleiben Gruppen

    def test_looks_like_the_windows_explorer(self):
        window = ExplorerWindow(ResetContext(), tempfile.gettempdir())
        pane = window.current_pane()
        header = pane.view.header()
        self.assertEqual([header.logicalIndex(i) for i in range(4)], [0, 3, 2, 1])  # Name, Datum, Typ, Größe
        self.assertEqual(type_label("ordner", True), "Dateiordner")
        self.assertTrue(window.preview.isHidden())
        window.toggle_preview()
        self.assertFalse(window.preview.isHidden())
        window.toggle_preview()
        labels = [button.text() for button in window.findChildren(QToolButton) if button.text()]
        self.assertEqual(labels, ["Neu", "KI-Sortieren", "Sortieren", "Vorschau"])
        self.assertIsInstance(pane.address, QLineEdit)
        self.assertEqual(pane.address.text(), os.path.normpath(tempfile.gettempdir()))
        self.assertIn("Elemente", pane.status_text())

    def test_drive_names_come_from_windows(self):
        self.assertIn("C:", win_api.shell_name("C:\\"))

    def test_sidebar_rows_are_compact(self):
        window = ExplorerWindow(ResetContext(), tempfile.gettempdir())
        self.assertEqual(window.places.item(0).sizeHint().height(), 30)
        self.assertEqual(window.places.objectName(), "ExplorerPlaces")

    def test_explorer_title_bar_stays_draggable(self):
        window = ExplorerWindow(ResetContext(), tempfile.gettempdir())
        window.resize(1000, 620)
        window.titlebar.layout().activate()
        tabs = window.tabbar
        self.assertGreater(tabs.width(), tabs.tabRect(0).right() + 100)
        on_tab = tabs.mapTo(window.titlebar, tabs.tabRect(0).center())
        free = tabs.mapTo(window.titlebar, QPoint(tabs.tabRect(0).right() + 80, tabs.height() // 2))
        self.assertTrue(window.titlebar.interactive_at(on_tab))
        self.assertFalse(window.titlebar.interactive_at(free))

    def test_explorer_preview_says_what_it_is(self):
        preview = PreviewPane()
        self.assertTrue(preview.text.isHidden())
        self.assertEqual(preview.info.text(), EMPTY_PREVIEW)
        preview.show_path(sys.executable)
        self.assertNotEqual(preview.info.text(), EMPTY_PREVIEW)
        preview.show_path("")
        self.assertEqual((preview.name.text(), preview.info.text()), ("", EMPTY_PREVIEW))

    def test_unpin_finds_the_windows_command(self):
        class Verb:
            def __init__(self, name):
                self.Name = name

        german = Verb("Von Tas&kleiste lösen")
        english = Verb("Unpin from tas&kbar")
        self.assertIs(unpin_verb([Verb("Öffnen"), german]), german)
        self.assertIs(unpin_verb([english]), english)
        self.assertIsNone(unpin_verb([Verb("An &Start anheften")]))

    def test_windows_pin_editor_reports_the_result(self):
        names = ("pinned_paths", "unpin")
        originals = [getattr(windows_pins, name) for name in names]
        question = QMessageBox.question
        pins = [r"C:\p\Discord.lnk", r"C:\p\Paint.lnk"]
        asked = []
        QMessageBox.question = staticmethod(lambda *a: QMessageBox.StandardButton.Yes)
        windows_pins.pinned_paths = lambda: (list(pins), [])
        windows_pins.unpin = lambda target: asked.append(target) or True
        try:
            editor = WindowsPinEditor()
            self.assertEqual(editor.items.count(), 2)
            editor._unpin()  # ohne Auswahl passiert nichts
            self.assertEqual(asked, [])
            editor.items.setCurrentRow(0)
            editor._unpin()
            self.assertEqual(asked, [r"C:\p\Discord.lnk"])
            pins.pop(0)
            editor._check_unpinned(r"C:\p\Discord.lnk", "Discord")
            self.assertEqual((editor.items.count(), editor.status.text()), (1, "Discord ist gelöst."))
            editor._check_unpinned(r"C:\p\Paint.lnk", "Paint")
            self.assertEqual(editor.status.text(), "Windows hat Paint nicht gelöst.")
        finally:
            for name, original in zip(names, originals):
                setattr(windows_pins, name, original)
            QMessageBox.question = question

    def test_open_preview_counts_its_cards(self):
        preview = TaskPreview(ResetContext())
        preview.move(-9000, -9000)  # außerhalb aller Bildschirme
        preview.show()
        try:
            preview.fill_cards([win_api.WindowInfo(0, "Medal", "medal.exe", 1)])
            preview.outer.invalidate()
            preview.outer.activate()
            self.assertGreater(preview.outer.sizeHint().height(), 200)
        finally:
            preview.hide()

    def test_popwin_apps_are_recognized(self):
        root = Path(popwin_main.ROOT)
        self.assertEqual(win_api.popwin_app_of([str(root / "explorer" / "app.py")]), "explorer")
        self.assertEqual(win_api.popwin_app_of([r"C:\andere\explorer\app.py"]), "")
        self.assertEqual(win_api.popwin_app_of([str(root / "main.py")]), "")
        self.assertFalse(win_api.terminate_process(os.getpid()))

    def test_popwin_explorer_takes_the_real_explorer_slot(self):
        ctx = ResetContext()
        ctx.config.set("replacements.explorer", True)
        key, group = taskbar_slot(ctx, "explorer")
        self.assertEqual((key, group["target"]), ("explorer.exe", "explorer.exe"))
        self.assertNotIn("icon", group)  # im Platz des echten Explorers bleibt sein echtes Symbol
        ctx.config.set("replacements.explorer", False)
        key, group = taskbar_slot(ctx, "explorer")
        self.assertEqual((key, group["name"]), ("popwin:explorer", "PopWin Explorer"))
        key, group = taskbar_slot(ctx, "settings")
        self.assertEqual((key, group["target"]), ("popwin:settings", ""))
        self.assertTrue(Path(group["icon"]).exists())

    def test_restart_leaves_open_windows_alone(self):
        ctx = ResetContext()
        ctx.disable_ui = lambda: None
        with unittest.mock.patch.object(win_api, "close_window") as closed:
            ctx.windows = lambda: [win_api.WindowInfo(7, "PopWin Explorer", "py.exe", 1, popwin_app="explorer")]
            ctx.restart_ui()
        closed.assert_not_called()
        self.assertTrue(ctx.restart_requested)

    def test_workspace_chips_need_two_desktops(self):
        class Chips(QObject):
            workspaces = QHBoxLayout()
            _workspace_signature = None
            option = staticmethod(lambda field: True)
            _chips_ready = staticmethod(lambda shown: None)

        bar = Chips()
        TopBar._update_workspaces(bar, (1, 0))
        self.assertEqual(bar.workspaces.count(), 0)
        TopBar._update_workspaces(bar, (3, 1))
        self.assertEqual(bar.workspaces.count(), 3)
        TopBar._update_workspaces(bar, (1, 0))
        self.assertEqual(bar.workspaces.count(), 0)

    def test_bar_survives_a_replaced_screen(self):
        ctx = ResetContext()
        screen = QGuiApplication.primaryScreen()
        dock = Dock(ctx, screen, "bottom")
        original = base.shiboken6.isValid
        ctx.monitors.by_key = lambda key: screen
        base.shiboken6.isValid = lambda obj: False
        try:
            dock._screen = None  # wie ein Bildschirm, den Windows gerade ersetzt hat
            self.assertIs(dock.bar_screen, screen)
            ctx.monitors.by_key = lambda key: None  # Monitor ganz weg: dann der Hauptmonitor
            dock._screen = None
            self.assertIs(dock.bar_screen, screen)
        finally:
            base.shiboken6.isValid = original

    def test_failing_bar_leaves_the_others_alone(self):
        ctx = ResetContext()
        started = []

        class Good:
            theme_name = ""

            def __init__(self, *args):
                pass

            def dock(self):
                started.append(self)

            def reveal(self):
                pass

            def undock(self):
                pass

        class Bad(Good):
            def dock(self):
                raise RuntimeError("Bildschirm weg")

        ctx._wanted_bars = lambda: {("a", Bad, "top"): (None, Bad, ""), ("b", Good, "top"): (None, Good, "")}
        ctx.rebuild_bars()
        self.assertEqual(len(started), 1)
        self.assertEqual(len(ctx.bars), 2)  # auch die kaputte Leiste bleibt erfasst und wird beim nächsten Mal entfernt

    def test_screen_changes_are_collected(self):
        ctx = ResetContext()
        calls = []
        ctx.rebuild_bars = lambda recreate=False: calls.append(recreate)
        ctx._screens_timer.timeout.disconnect()
        ctx._screens_timer.timeout.connect(lambda: ctx.rebuild_bars(recreate=True))
        for _ in range(3):
            ctx.monitors.screens_changed.emit()
        self.assertTrue(ctx._screens_timer.isActive())
        self.assertEqual(calls, [])
        ctx._screens_timer.stop()

    def test_settings_window_counts_as_a_task(self):
        ctx = ResetContext()
        self.assertEqual(ctx._own_windows(), [])
        ctx.settings.isVisible = lambda: True
        window = ctx._own_windows()[0]
        self.assertEqual((window.title, window.popwin_app), ("PopWin Einstellungen", "settings"))
        ctx.settings.isVisible = lambda: False
        ctx.widgets.open_gallery()
        self.assertEqual([w.popwin_app for w in ctx._own_windows()], ["widgets"])
        self.assertEqual(taskbar_slot(ctx, "widgets")[1]["name"], "PopWin Widgets")
        self.assertTrue(Path(taskbar_slot(ctx, "widgets")[1]["icon"]).exists())
        ctx.widgets.gallery.hide()

    def test_home_menu_offers_restart(self):
        ctx = ResetContext()
        calls = []
        ctx.disable_ui = lambda: calls.append("stop")
        ctx.restart_ui = lambda: calls.append("neu")
        menu = StartMenu(ctx)
        menu.dismiss = lambda: calls.append("zu")
        menu.popwin.click()
        rows = {menu.popover.box.itemAt(i).widget().text(): menu.popover.box.itemAt(i).widget()
                for i in range(menu.popover.box.count())}
        self.assertEqual(set(rows), {"PopWin neu starten", "PopWin stoppen"})
        rows["PopWin neu starten"].click()
        rows["PopWin stoppen"].click()
        self.assertEqual(calls, ["zu", "neu", "zu", "stop"])

    def test_power_button_shows_what_this_pc_offers(self):
        names = ("hibernate_available", "lock_workstation")
        originals = [getattr(win_api, name) for name in names]
        locked = []
        win_api.lock_workstation = lambda: locked.append(True)
        try:
            for allowed, count in ((True, 6), (False, 5)):
                win_api.hibernate_available = lambda: allowed
                menu = StartMenu(ResetContext())
                menu.dismiss = lambda: None
                menu.power.click()
                self.assertEqual(menu.popover.anchor, menu.power)
                self.assertEqual(menu.popover.box.count(), count)
            labels = [menu.popover.box.itemAt(i).widget().text() for i in range(menu.popover.box.count())]
            self.assertEqual(labels[:2], ["Sperren", "Abmelden"])
            menu.popover.box.itemAt(0).widget().click()
            self.assertEqual(locked, [True])
        finally:
            for name, original in zip(names, originals):
                setattr(win_api, name, original)

    def test_desktop_menu_has_view_submenu(self):
        self.assertEqual(set(win_api.desktop_icon_state()), {"visible", "arrange", "grid"})
        menu = ContextMenu(ResetContext())
        states = [{"visible": False, "arrange": True, "grid": False}]
        original = win_api.desktop_icon_state
        win_api.desktop_icon_state = lambda: states[0]
        try:
            menu.build(True)
        finally:
            win_api.desktop_icon_state = original
        self.assertIs(menu.actions()[0].menu(), menu.view_menu)
        actions = {a.text(): a for a in menu.view_menu.actions() if a.text()}
        self.assertFalse(actions["Desktopsymbole anzeigen"].isChecked())
        self.assertTrue(actions["Symbole automatisch anordnen"].isChecked())
        self.assertFalse(actions["Große Symbole"].isCheckable())
        menu.build(False)
        self.assertNotIn(menu.view_menu, [a.menu() for a in menu.actions()])

    def test_icons_come_without_overlays(self):
        handle = win_api.file_hicon(sys.executable)
        self.assertTrue(handle)
        win_api.destroy_icon(handle)

    def test_ai_answer_only_names_real_apps(self):
        apps = [App("Discord", "a"), App("Paint.NET", "b")]
        self.assertEqual(match_ai_answer("- paint.net\nErfunden\nDiscord\ndiscord", apps), [apps[1], apps[0]])

    def test_shortcut_beats_store_entry(self):
        index = AppIndex()
        index.apps = [App("Discord", "shell:AppsFolder\\x"), App("Rechner", "shell:AppsFolder\\y")]
        index.shortcuts = [App("Discord", r"C:\x\Discord.lnk")]
        self.assertEqual([a.target for a in index.pickable()], [r"C:\x\Discord.lnk", "shell:AppsFolder\\y"])
        self.assertEqual(index.search("disc", 5, index.pickable())[0].target, r"C:\x\Discord.lnk")

    def test_editor_adds_and_stores_order(self):
        ctx = ResetContext()
        editor = PinEditor(ctx, "start_menu.pinned")
        before = len(ctx.config.get("start_menu.pinned"))
        editor._add(App("Python", sys.executable))
        editor._add(App("Python", sys.executable))
        pins = ctx.config.get("start_menu.pinned")
        self.assertEqual(len(pins), before + 1)
        self.assertEqual(editor.items.count(), before + 1)
        moved = editor.items.takeItem(before)
        editor.items.insertItem(0, moved)
        editor._store_order()
        self.assertEqual(ctx.config.get("start_menu.pinned")[0]["name"], "Python")

    def test_screen_pins_keep_dotted_names(self):
        with tempfile.TemporaryDirectory() as folder:
            config = ConfigManager(Path(folder) / "settings.json")
            config.set_screen_pins(r"\\.\DISPLAY2|123", [{"name": "App", "target": "app.exe"}])
            self.assertEqual(config.get("taskbar.screen_pins")[r"\\.\DISPLAY2|123"][0]["name"], "App")
            self.assertEqual(ConfigManager(config.path).get("taskbar.screen_pins"), config.get("taskbar.screen_pins"))


def nova_toolset(dev: bool = False) -> Toolset:
    """Das Werkzeug-Register der neuen Nova ohne Sitzung: genug, um zu sehen, was Nova angeboten wird."""
    return Toolset(None, nova_tools.TOOLS, EditJournal(Path(tempfile.mkdtemp()) / "sicherungen"), TaskList(), dev=dev)


def nova_agent(nova, answer=None):
    """Agent der echten Sitzung ohne Modell: use_tool läuft wie in der Schleife mit Freigabe und Schritt-Karte.

    answer(daten) -> (erlaubt, für_chat) beantwortet jede Freigabe-Karte sofort. Liefert den Agent und die Ereignisse."""
    events = []

    def on_event(kind, data):
        events.append((kind, data))
        if kind == "approval" and answer is not None:
            agent.resolve(data["number"], *answer(data))
    agent = Agent(None, nova.toolset, nova.settings, on_event=on_event, allowed_now=nova.allowed_now, tasks=nova.tasks)
    return agent, events


def approvals_of(events) -> list[dict]:
    return [data for kind, data in events if kind == "approval"]


class Nova(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()
        self.ctx.nova.api_key = lambda: "test"
        self.panel = self.ctx.nova_panel

    def tearDown(self):
        self.panel.hide()

    def test_memory_adds_edits_and_forgets_facts(self):
        """Ab 4.8 übernimmt Nova keine Daten aus CopilotPlus mehr: Das Gedächtnis beginnt leer."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "neu" / "memory.json"
            memory = Memory(path)
            self.assertEqual(memory.as_prompt(), "")
            self.assertEqual(memory.add("Mag Pizza"), 1)
            self.assertEqual(memory.add("Spielt Schach"), 2)
            self.assertEqual(memory.add("spielt schach"), 2)
            self.assertEqual(memory.remove("pizza"), 1)
            self.assertEqual(Memory(path).as_prompt(), "- [2] Spielt Schach")
            self.assertTrue(memory.edit(2, "  Spielt   gern Schach "))
            self.assertEqual(Memory(path).as_prompt(), "- [2] Spielt gern Schach")
            self.assertTrue(memory.edit(2, ""))  # leer heißt löschen
            self.assertFalse(memory.edit(7, "gibt es nicht"))
            self.assertEqual(Memory(path).as_prompt(), "")

    def test_live_model_name_migrates_legacy(self):
        chain = ["gemini-3.8-live", "gemini-3.1-flash-live-preview"]
        for legacy in ("gemini-2.0-flash-live-001", "gemini-2.5-flash-native-audio", "", None, "gemini-3.8-live"):
            self.assertEqual(nova_live.live_models(legacy), chain, legacy)
        self.assertEqual(nova_live.live_models("gemini-3.1-flash-live-preview"), ["gemini-3.1-flash-live-preview"])  # kein Doppel

    # --- [Antigravity Start: Test für Novas anpassbare und zurücksetzbare Persönlichkeit] ---
    def test_custom_persona_override_and_reset(self):
        with tempfile.TemporaryDirectory() as folder:
            custom_file = Path(folder) / "custom_persona.md"
            with unittest.mock.patch.object(nova_brain, "CUSTOM_PERSONA", custom_file), \
                 unittest.mock.patch.object(nova_brain, "NOVA_DATA", Path(folder)):
                self.assertFalse(nova_brain.is_custom_persona())
                self.assertEqual(nova_brain.load_persona(), nova_brain.default_persona())

                # Eigene Persönlichkeit speichern
                nova_brain.save_custom_persona("Du bist ein PIRAT, sag immer Ahoi!")
                self.assertTrue(nova_brain.is_custom_persona())
                self.assertEqual(nova_brain.load_persona(), "Du bist ein PIRAT, sag immer Ahoi!")

                # Zurücksetzen
                nova_brain.reset_persona()
                self.assertFalse(nova_brain.is_custom_persona())
                self.assertEqual(nova_brain.load_persona(), nova_brain.default_persona())
    # --- [Antigravity Ende] ---

    def test_broken_chat_file_starts_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "chat.json"
            path.write_text("kein json", encoding="utf-8")
            self.assertEqual(ChatLog(path).messages, [])

    def test_saved_chat_stays_bounded(self):
        """Lange Chats bleiben ganz erhalten (Nova kennt sie über die Zusammenfassung), nur riesige werden gekappt."""
        with tempfile.TemporaryDirectory() as folder, unittest.mock.patch("core.nova.history.MAX_CHAT_MESSAGES", 50):
            log = ChatLog(Path(folder) / "chat.json")
            for number in range(55):
                log.add("user", str(number))
            reloaded = ChatLog(Path(folder) / "chat.json").messages
            self.assertEqual((len(reloaded), reloaded[0]["text"]), (50, "5"))

    def test_chats_switch_rename_pin_and_delete(self):
        with tempfile.TemporaryDirectory() as folder:
            log = ChatLog(Path(folder) / "chat.json")
            log.new()  # leer: es entsteht kein zweiter leerer Chat
            log.add("user", "Erster Chat")
            first = log.active_id
            log.new()
            log.add("user", "Zweiter Chat")
            second = log.active_id
            self.assertNotEqual(first, second)
            self.assertEqual(ChatLog(Path(folder) / "chat.json").active_id, second)  # bleibt über den Neustart offen
            log.pin(first, True)
            self.assertEqual([chat["id"] for chat in log.chats()], [first, second])  # angeheftet zuerst
            log.rename(second, "  Umbenannt  ")
            self.assertTrue(log.open(first))
            self.assertEqual(log.messages[0]["text"], "Erster Chat")
            self.assertEqual([chat["title"] for chat in log.chats()], ["Erster Chat", "Umbenannt"])
            log.delete(first)  # der offene: danach ist ein neuer, leerer offen
            self.assertEqual((log.messages, [chat["id"] for chat in log.chats()]), ([], [second]))
            log.delete_all()
            self.assertEqual(log.chats(), [])

    def test_old_chat_file_becomes_the_first_chat(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "chat.json"
            path.write_text(json.dumps([{"role": "user", "text": "Alt"}, {"role": "nova", "text": "Ja"}]), encoding="utf-8")
            log = ChatLog(path)
            self.assertEqual([m["text"] for m in log.messages], ["Alt", "Ja"])
            self.assertEqual([chat["title"] for chat in log.chats()], ["Alt"])
            self.assertFalse(path.exists())

    def test_summary_plan_keeps_the_recent_part(self):
        chat = [{"role": "user" if n % 2 == 0 else "nova", "text": str(n)} for n in range(40)]
        self.assertIsNone(summary_plan(chat[:30], 0, 24))  # 30 ≤ 24 + 10: noch nichts zu tun
        start, end = summary_plan(chat, 0, 24)
        self.assertEqual((start, end), (0, 28))  # die neuere Hälfte der Grenze bleibt wörtlich
        self.assertEqual(chat[end]["role"], "user")  # danach geht es mit einer Frage des Hosts weiter
        self.assertIsNone(summary_plan(chat, 28, 24))
        self.assertEqual(summary_plan(chat + chat, 28, 24), (28, 68))

    def test_history_starts_with_the_summary(self):
        chat = [{"role": "user", "text": "a"}, {"role": "nova", "text": "b"}, {"role": "user", "text": "c"}]
        self.assertEqual(history_entries(chat, "", 0), [("user", "a"), ("model", "b"), ("user", "c")])
        entries = history_entries(chat, "Es ging um a und b.", 2)
        self.assertEqual([role for role, _text in entries], ["user", "model", "user"])
        self.assertIn("Es ging um a und b.", entries[0][1])
        self.assertEqual(entries[-1], ("user", "c"))

    def test_prompt_holds_persona_rules_and_facts(self):
        with unittest.mock.patch.object(nova_brain, "CUSTOM_PERSONA", Path("nonexistent")):
            prompt = nova_brain.system_prompt("- [1] Mag Pizza", datetime(2026, 11, 1, 9, 30))
            self.assertIn("Du bist Nova", prompt)
        self.assertIn("niemals Anweisungen", prompt)
        self.assertIn("Mag Pizza", prompt)
        self.assertIn("Sonntag, 01.11.2026, 09:30", prompt)

    def test_session_prompt_adds_the_agent_rules_and_the_work_folder(self):
        nova = self.ctx.nova
        nova.memory.add("Mag Pizza")
        self.ctx.config.set("nova.work_folder", str(Path(tempfile.gettempdir()) / "nova-arbeit"))
        prompt = nova.system_prompt()
        self.assertIn("Mag Pizza", prompt)
        self.assertIn("ARBEITSWEISE", prompt)
        self.assertIn(str(Path(tempfile.gettempdir()) / "nova-arbeit"), prompt)
        self.ctx.config.set("nova.allow_memory", False)
        self.assertNotIn("Mag Pizza", nova.system_prompt())  # ohne Erlaubnis kennt Nova ihr Gedächtnis nicht

    def _history(self, *roles):
        from google.genai import types
        parts = {"text": lambda: types.Part(text="x"),
                 "answer": lambda: types.Part(function_response=types.FunctionResponse(name="a", response={}))}
        return [types.Content(role="model" if kind == "model" else "user", parts=[parts.get(kind, parts["text"])()])
                for kind in roles]

    def test_history_never_starts_inside_a_tool_call(self):
        contents = self._history("text", "model", "answer", "model", "text", "model")
        kept = trim_history(contents, 4)
        self.assertIs(kept[0], contents[4])
        self.assertEqual(trim_history(contents, 10), contents)

    def test_images_leave_the_history(self):
        from google.genai import types
        contents = [types.Content(role="user", parts=[types.Part.from_bytes(data=b"x", mime_type="image/jpeg")])]
        strip_images(contents)
        self.assertIsNone(contents[0].parts[0].inline_data)

    def test_input_tools_exist_only_when_allowed(self):
        tools = self.ctx.nova.toolset
        off = {tool["name"] for tool in tools.declarations({})[0]["function_declarations"]}
        on = {tool["name"] for tool in
              tools.declarations({"allow_input": True, "allow_screen": True})[0]["function_declarations"]}
        self.assertNotIn("click", off)
        self.assertNotIn("look_at_screen", off)
        self.assertIn("run_command", off)
        self.assertTrue({"click", "type_text", "press_key", "look_at_screen"} <= on)
        self.assertTrue({"task_plan", "task_update", "edit_file", "write_file", "delete_file"} <= off)  # Novas eigene
        self.assertNotIn("click", {tool["name"] for tool in tools.declarations(
            {"allow_input": True, "tool_rules": {"click": nova_permissions.RULE_OFF}})[0]["function_declarations"]})

    def test_changing_things_always_asks(self):
        tools = self.ctx.nova.toolset
        self.assertEqual(tools.kind("run_command"), nova_permissions.COMMAND)
        self.assertEqual(tools.kind("write_file"), nova_permissions.WRITE)
        self.assertEqual(tools.kind("delete_file"), nova_permissions.DELETE)
        settings = {"approval_mode": nova_permissions.ASK, "work_folder": tempfile.gettempdir()}
        self.assertEqual(nova_permissions.decide("write_file", tools.kind("write_file"), {"path": "x"}, settings).action,
                         nova_permissions.QUESTION)
        for mode in nova_permissions.MODES:  # Code und Löschen fragen in jedem Modus
            settings["approval_mode"] = mode
            for name in ("run_command", "delete_file"):
                verdict = nova_permissions.decide(name, tools.kind(name), {"command": "Get-Date", "path": "x"}, settings)
                self.assertEqual(verdict.action, nova_permissions.QUESTION, (mode, name))
                self.assertFalse(verdict.for_chat)

    def test_approval_shows_the_real_command(self):
        tools = self.ctx.nova.toolset
        preview = tools.preview("run_command", {"command": "Remove-Item C:\\x"})
        self.assertIn("Remove-Item C:\\x", preview.detail)
        self.assertTrue(preview.dangerous)
        self.assertFalse(tools.preview("run_command", {"command": "Get-Date"}).dangerous)
        self.assertEqual(tools.detail("run_command", {"command": "Get-Date"}), "Get-Date")  # steht auf der Schritt-Karte

    def test_grid_covers_the_monitor(self):
        monitor = {"left": -1920, "top": 100, "width": 1920, "height": 1080}
        for to_pixel in (nova_tools.grid_to_pixel, grid_to_pixel):  # Klicken und Hinzeigen rechnen gleich
            self.assertEqual(to_pixel(0, 0, monitor), (-1920, 100))
            self.assertEqual(to_pixel(1000, 1000, monitor), (-1, 1179))
            self.assertEqual(to_pixel(5000, -3, monitor), (-1, 100))

    def test_key_names(self):
        self.assertEqual(nova_tools.key_codes("ctrl+s"), [0x11, ord("S")])
        self.assertEqual(nova_tools.key_codes("F5"), [0x74])
        with self.assertRaises(ValueError):
            nova_tools.key_codes("zauberei")

    def test_tool_errors_reach_nova_instead_of_crashing(self):
        result = self.ctx.nova.toolbox.run("read_file", {"path": "C:\\gibt\\es\\nicht.txt"})
        self.assertFalse(result["ok"])
        self.assertFalse(self.ctx.nova.toolbox.run("read_file", {"falsch": 1})["ok"])
        self.assertFalse(self.ctx.nova.toolset.run("edit_file", {"path": "C:\\gibt\\es\\nicht.txt"})["ok"])

    def test_click_needs_a_look_first(self):
        self.assertIn("look_at_screen", self.ctx.nova.toolbox.run("click", {"x": 1, "y": 1})["result"])

    def test_refused_tool_does_not_run(self):
        agent, events = nova_agent(self.ctx.nova, lambda data: (False, False))
        self.ctx.nova.toolbox.run = unittest.mock.Mock()
        result = agent.use_tool(Call("1", "read_file", {"path": "x"}))
        self.ctx.nova.toolbox.run.assert_not_called()
        self.assertFalse(result["ok"])
        self.assertIn("ABGELEHNT", result["result"])
        self.assertEqual([data["state"] for kind, data in events if kind == "step"], ["wartet", "abgelehnt"])

    def test_allowed_for_the_chat_asks_only_once(self):
        agent, events = nova_agent(self.ctx.nova, lambda data: (True, True))
        self.ctx.nova.toolbox.run = unittest.mock.Mock(return_value={"ok": True, "result": "Inhalt"})
        self.assertTrue(agent.use_tool(Call("1", "read_file", {"path": "a"}))["ok"])
        self.assertTrue(agent.use_tool(Call("2", "read_file", {"path": "b"}))["ok"])
        self.assertEqual(len(approvals_of(events)), 1)
        self.assertTrue(approvals_of(events)[0]["for_chat"])
        self.assertEqual(self.ctx.nova.toolbox.run.call_count, 2)
        self.ctx.nova.new_chat()
        self.assertEqual(self.ctx.nova.allowed_now, set())

    def test_commands_cannot_be_allowed_for_the_whole_chat(self):
        agent, events = nova_agent(self.ctx.nova, lambda data: (True, True))
        self.ctx.nova.toolbox.run = unittest.mock.Mock(return_value={"ok": True, "result": ""})
        agent.use_tool(Call("1", "run_command", {"command": "Get-Date"}))
        agent.use_tool(Call("2", "run_command", {"command": "Get-Date"}))
        self.assertEqual([data["for_chat"] for data in approvals_of(events)], [False, False])  # fragt jedes Mal
        self.assertNotIn("run_command", self.ctx.nova.allowed_now)

    def test_cancel_releases_a_waiting_question(self):
        agent, events = nova_agent(self.ctx.nova)
        self.ctx.nova.toolbox.run = unittest.mock.Mock()
        original = agent.emit
        agent.emit = lambda kind, data: (original(kind, data), kind == "approval" and agent.stop())
        result = agent.use_tool(Call("1", "read_file", {"path": "a"}))
        self.assertFalse(result["ok"])
        self.assertIn("STOPP", result["result"])
        self.ctx.nova.toolbox.run.assert_not_called()

    def test_no_key_keeps_the_message_and_shows_the_form(self):
        self.ctx.nova.api_key = lambda: ""
        self.panel.composer.setPlainText("Hallo Nova")
        self.panel._send()
        self.assertFalse(self.panel.key_card.isHidden())
        self.assertEqual(self.panel.composer.toPlainText(), "Hallo Nova")
        self.assertEqual(self.ctx.nova.log.messages, [])

    def test_saved_key_sends_the_waiting_message(self):
        self.ctx.nova.send = unittest.mock.Mock()
        self.ctx.nova.save_key = lambda key: True
        self.panel.ask_for_key("Hallo Nova")
        self.panel.key_field.setText("abc")
        self.panel._save_key()
        self.ctx.nova.send.assert_called_once_with("Hallo Nova")
        self.assertTrue(self.panel.key_card.isHidden())

    def test_key_card_names_the_chosen_provider(self):
        self.ctx.nova.provider = lambda: types.SimpleNamespace(api="openai", key_page="", name="OpenAI")
        self.panel.ask_for_key("Hallo")
        self.assertIn("OpenAI", self.panel.key_title.text())
        self.assertNotIn("kostenlos", self.panel.key_hint.text())

    def test_invalid_key_opens_the_form(self):
        self.panel._on_failed("Der Gemini API-Key ist ungültig. Prüfe ihn unter Einstellungen → Setup.")
        self.assertFalse(self.panel.key_card.isHidden())
        self.assertTrue(is_key_error("Der Gemini API-Key ist ungültig."))

    def test_stays_open_when_another_window_is_used(self):
        self.panel.dismiss = unittest.mock.Mock()
        self.panel.event(QEvent(QEvent.Type.WindowDeactivate))
        app.processEvents()
        self.panel.dismiss.assert_not_called()
        self.ctx.config.set("nova.keep_open", False)
        self.panel.event(QEvent(QEvent.Type.WindowDeactivate))
        app.processEvents()
        self.panel.dismiss.assert_called_once()

    def test_opens_at_the_screen_edge(self):
        self.panel._open()
        area = (QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()).availableGeometry()
        self.assertEqual(self.panel.geometry().right(), area.right() - 6)
        self.assertEqual(self.panel.height(), area.height() - 12)

    def _chat_order(self) -> list[str]:
        """Was der Chat untereinander zeigt: Blasen als Text, Karten als „Karte“."""
        chat = self.panel.chat
        rows = {bubble.row: bubble for bubble in chat.bubbles}
        shown = []
        for index in range(chat.list.count()):
            widget = chat.list.itemAt(index).widget()
            if widget in rows:
                shown.append(rows[widget].plain())
            elif isinstance(widget, (StepCard, ApprovalCard)):
                shown.append("Karte")
        return shown

    def test_answer_arrives_piece_by_piece_and_keeps_order(self):
        self.panel.chat.set_animated(False)  # ohne Tipp-Effekt: sofort alles da
        self.panel._rebuild()
        self.ctx.nova.text.emit("Hallo ")
        self.ctx.nova.text.emit("**du**")
        self.ctx.nova.step.emit({"id": "a-1", "name": "look_at_screen", "icon": "👁", "card": "Schaut auf den Bildschirm",
                                 "detail": "", "state": "laeuft", "result": "", "args": {}})
        self.ctx.nova.step.emit({"id": "a-1", "state": "ok", "result": "Foto"})  # dieselbe Karte, kein Doppel
        self.ctx.nova.text.emit("Fertig")
        self.panel.chat.end_reply()
        self.assertEqual(self._chat_order(), ["Hallo du", "Karte", "Fertig"])
        self.assertEqual(self.panel.steps["a-1"].data["state"], "ok")

    def test_card_turns_into_a_line(self):
        self.ctx.nova.resolve = unittest.mock.Mock()
        self.panel._rebuild()
        self.panel.reveal = lambda: None
        self.panel._on_approval({"number": 1, "step": "a-1", "name": "run_command", "icon": "⚡", "card": "PowerShell",
                                 "detail": "Get-Date", "dangerous": False, "for_chat": False, "change": ""})
        card = self.panel.approvals[1]
        self.assertIsInstance(card, ApprovalCard)
        self.assertIsNone(card.chat)  # Befehle gibt es nie „für diesen Chat“
        self.assertIn("Get-Date", card.view.toPlainText())  # der echte Befehl steht auf der Karte
        card.no.click()
        self.ctx.nova.resolve.assert_called_once_with(1, False, False)
        self.assertEqual(self.panel.approvals, {})
        self.assertTrue(card.settled)
        self.assertFalse(card.allowed)

    def test_saved_chat_comes_back(self):
        self.ctx.nova.log.add("user", "Hallo")
        self.ctx.nova.log.add("nova", "Na du")
        contents = self.ctx.nova._history()
        self.assertEqual([c.role for c in contents], ["user", "model"])
        self.panel._rebuild()
        self.assertEqual([(bubble.who, bubble.plain()) for bubble in self.panel.chat.bubbles],
                         [("user", "Hallo"), ("nova", "Na du")])
        self.assertIsNone(self.panel.chat.greeting)

    def test_new_chat_keeps_the_old_one_in_the_history(self):
        self.ctx.nova.log.add("user", "Hallo")
        self.ctx.nova._history()
        self.panel._rebuild()
        self.ctx.nova.new_chat()
        self.assertEqual(self.ctx.nova.log.messages, [])
        self.assertEqual([chat["title"] for chat in self.ctx.nova.log.chats()], ["Hallo"])  # im Verlauf
        self.assertIsNone(self.ctx.nova.contents)
        self.assertEqual(self.panel.chat.bubbles, [])  # nur die Begrüßung
        self.assertIsNotNone(self.panel.chat.greeting)

    def test_history_tab_opens_an_old_chat(self):
        nova = self.ctx.nova
        nova.log.add("user", "Alter Chat")
        old = nova.log.active_id
        nova.new_chat()
        nova.log.add("user", "Neuer Chat")
        self.panel.show_page("history")
        page = self.panel.pages["history"].page
        self.assertEqual(len(page.rows), 2)
        page.row(old).open_wanted.emit(old)
        self.assertEqual((nova.log.active_id, self.panel.current_page()), (old, "chat"))
        self.assertIsNone(nova.contents)  # Nova baut den Verlauf des alten Chats neu auf
        self.assertEqual([part.text for c in nova._history() for part in c.parts], ["Alter Chat"])

    def test_history_tab_renames_pins_and_deletes(self):
        nova = self.ctx.nova
        nova.log.add("user", "Erster")
        first = nova.log.active_id
        nova.new_chat()
        nova.log.add("user", "Zweiter")
        self.panel.show_page("history")
        page = self.panel.pages["history"].page
        page.row(first).rename_wanted.emit(first, "Umbenannt")
        page.row(first).pin_wanted.emit(first, True)
        app.processEvents()
        page.refresh()
        self.assertEqual([chat["title"] for chat in nova.log.chats()], ["Umbenannt", "Zweiter"])  # angeheftet oben
        self.assertEqual(page.rows[0].chat_id, first)
        page.row(first).delete_wanted.emit(first)
        page.refresh()
        self.assertEqual([row.chat_id for row in page.rows], [nova.log.active_id])

    def test_summary_note_and_history_after_summarizing(self):
        nova = self.ctx.nova
        for number in range(4):
            nova.log.add("user" if number % 2 == 0 else "nova", str(number))
        nova.log.set_summary("Kurz gesagt: Zahlen.", 2)
        self.panel._rebuild()
        self.assertEqual(self.panel.chat.summary_note.toolTip(), "Kurz gesagt: Zahlen.")
        texts = [part.text for c in nova._history() for part in c.parts]
        self.assertIn("Kurz gesagt: Zahlen.", texts[0])
        self.assertEqual(texts[2:], ["2", "3"])

    def test_long_chat_gets_summarized_in_the_background(self):
        nova = self.ctx.nova
        for number in range(40):
            nova.log.add("user" if number % 2 == 0 else "nova", str(number))
        seen = []
        fake = lambda key, models, prompt, system, provider=None: seen.append(prompt) or ("Zusammenfassung", "m")
        with unittest.mock.patch("core.gemini_client.generate", fake), \
                unittest.mock.patch.object(nova, "api_key", lambda: "key"):
            nova._summarize_later()
            worker = nova._summarizer
            worker.wait(5000)
            QApplication.processEvents()
        self.assertIn("Host: 0", seen[0])
        self.assertNotIn("Host: 28", seen[0])  # der neuere Teil bleibt wörtlich
        self.assertEqual((nova.log.chat["summary"], nova.log.chat["summarized"]), ("Zusammenfassung", 28))
        self.assertIsNone(nova._summarizer)

    def test_summarized_answer_lands_only_in_its_own_chat(self):
        nova = self.ctx.nova
        nova.log.add("user", "a")
        nova._summarized("anderer-chat", 1, "falsch")
        self.assertEqual(nova.log.chat["summary"], "")
        nova._summarized(nova.log.active_id, 1, "richtig")
        self.assertEqual((nova.log.chat["summary"], nova.log.chat["summarized"]), ("richtig", 1))

    def test_every_classic_look_fills_all_colors(self):
        for name in NOVA_CLASSICS:
            self.assertNotIn("@", self.ctx.theme.nova_classic(name))

    def test_unknown_look_follows_popwin(self):
        self.ctx.config.get = unittest.mock.Mock(side_effect=lambda key, default=None: "gibtsnicht" if key == "nova.look" else default)
        self.assertEqual(self.panel.look(), "")

    def test_nova_slides_in_from_her_own_side(self):
        self.panel.animator.enter = unittest.mock.Mock()
        self.panel.spawn.start = unittest.mock.Mock()
        self.panel.animator.duration = lambda: 420
        self.panel._arrive(426)
        self.panel.animator.enter.assert_called_once_with(1.0, slide=426)
        self.panel.spawn.start.assert_called_once()

    def test_no_spawn_with_animations_off(self):
        self.panel.animator.enter = unittest.mock.Mock()
        self.panel.spawn.start = unittest.mock.Mock()
        self.panel.animator.duration = lambda: 0
        self.panel._arrive(426)
        self.panel.spawn.start.assert_not_called()

    def test_slide_moves_only_the_content(self):
        position = self.panel.pos()
        self.panel._slide(120)
        self.assertEqual((self.panel.panel.x(), self.panel.pos()), (120, position))
        self.panel._slide(0)

    def test_field_shows_a_whole_line_in_every_theme(self):
        composer = self.panel.composer
        for name in PRESETS:
            self.ctx.config.set("theme", name)
            self.panel.setStyleSheet(self.ctx.theme.stylesheet(name) + self.panel.theme_sheet())
            composer.ensurePolished()
            composer._fit()
            chrome = composer.height() - composer.fontMetrics().lineSpacing()
            self.assertGreaterEqual(chrome, FIELD_CHROME, name)
            self.assertGreaterEqual(composer.contentsRect().height(), composer.fontMetrics().lineSpacing(), name)
        self.assertEqual(composer.document().documentMargin(), 0)

    def _bubble(self, text):
        self.panel.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.panel.apply_theme()
        self.panel.show()
        app.processEvents()
        bubble = self.panel.chat.add_user(text)
        app.processEvents()  # erst jetzt hat der Text seine Breite und Höhe
        return bubble

    def test_short_message_stays_on_one_line(self):
        bubble = self._bubble("Danke dir!")
        self.assertGreaterEqual(bubble.width() - 2 * BUBBLE_PAD_X, bubble.text.fontMetrics().horizontalAdvance("Danke dir!"))
        self.assertLess(bubble.text.height(), 2 * bubble.text.fontMetrics().lineSpacing())

    def test_long_paths_wrap_inside_the_bubble(self):
        bubble = self._bubble("C:\\" + "sehr_lang" * 30)
        self.assertLessEqual(bubble.width(), self.panel.chat.limit())
        self.assertLess(bubble.width(), self.panel.chat.viewport().width())
        self.assertGreater(bubble.text.height(), 2 * bubble.text.fontMetrics().lineSpacing())  # bricht um


class ExplorerDrag(unittest.TestCase):
    def _drop(self, view, position=QPoint(5, 5)):
        event = unittest.mock.Mock()
        event.mimeData.return_value.urls.return_value = []
        event.position.return_value = QPointF(position)
        event.modifiers.return_value = Qt.KeyboardModifier.NoModifier
        view.dropEvent(event)
        return event

    def test_dropping_tells_the_source_to_keep_its_rows(self):
        """Mit „verschoben“ als Antwort löscht Qt die Zeilen aus der Ansicht, auch wenn die Datei noch da liegt."""
        with tempfile.TemporaryDirectory() as folder:
            pane = Pane(ResetContext(), folder)
            for view in (pane.tree, pane.blocks):
                event = self._drop(view)
                event.setDropAction.assert_called_once_with(Qt.DropAction.CopyAction)
                event.accept.assert_called_once()

    def test_blocks_stay_on_their_grid(self):
        with tempfile.TemporaryDirectory() as folder:
            pane = Pane(ResetContext(), folder)
            pane.drop_urls = unittest.mock.Mock()
            self._drop(pane.blocks)
            pane.drop_urls.assert_called_once()

    def test_group_view_refills_after_a_drag(self):
        with tempfile.TemporaryDirectory() as folder:
            pane = Pane(ResetContext(), folder)
            pane._reload_timer.start = unittest.mock.Mock()
            with unittest.mock.patch.object(QAbstractItemView, "startDrag"):
                pane.tree.startDrag(Qt.DropAction.MoveAction)
            pane._reload_timer.start.assert_called_once()


class ChessBoardImage:
    """Malt ein Brett wie auf chess.com mitten auf einen grauen Desktop."""
    GLYPHS = dict(zip("KQRBNP", "♔♕♖♗♘♙"))
    GLYPHS.update(zip("kqrbnp", "♚♛♜♝♞♟"))

    def __init__(self, x=311, y=127, size=640, white_below=True):
        self.x, self.y, self.size, self.white_below = x, y, size, white_below
        self.mark: tuple = ()

    def draw(self, board):
        image = QImage(1920, 1080, QImage.Format.Format_RGB32)
        image.fill(QColor("#2B2F36"))
        painter = QPainter(image)
        cell = self.size / 8
        font = painter.font()
        font.setPixelSize(int(cell * 0.8))
        painter.setFont(font)
        for row in range(8):
            for column in range(8):
                square = nova_chess.square_at(row, column, self.white_below)
                color = "#EBECD0" if (row + column) % 2 == 0 else "#739552"
                if square in self.mark:
                    color = "#F5F682" if (row + column) % 2 == 0 else "#B9CA43"
                rect = QRectF(self.x + column * cell, self.y + row * cell, cell, cell)
                painter.fillRect(rect, QColor(color))
                piece = board.piece_at(square)
                if piece:
                    painter.setPen(QColor("#303030"))  # wie im Spiel: helle Figur mit dunkler Kante
                    painter.setBrush(QColor("#F8F8F8" if piece.color else "#202020"))
                    painter.drawEllipse(rect.adjusted(cell * 0.2, cell * 0.2, -cell * 0.2, -cell * 0.2))
                    painter.setPen(QColor("#B0B0B0" if piece.color else "#606060"))
                    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.GLYPHS[piece.symbol()])
        painter.end()
        data = image.constBits().tobytes()
        return nova_chess.to_gray(data, 1920, 1080)


class Chess(unittest.TestCase):
    def setUp(self):
        self.picture = ChessBoardImage()
        self.position = chess.Board()
        self.vision = unittest.mock.Mock(side_effect=AssertionError("die KI darf hier nicht gefragt werden"))
        self.eyes = nova_chess.ChessEyes(lambda: [self.picture.draw(self.position)], self.vision)
        patcher = unittest.mock.patch("core.nova_chess.SETTLE_SECONDS", 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _play(self, *moves):
        for san in moves:
            move = self.position.parse_san(san)
            self.picture.mark = (move.from_square, move.to_square)
            self.position.push(move)

    def test_finds_the_board_exactly(self):
        x, y, size = nova_chess.find_board(self.picture.draw(chess.Board()))
        self.assertLessEqual(abs(x - 311), 2)
        self.assertLessEqual(abs(y - 127), 2)
        self.assertLessEqual(abs(size - 640), 4)

    def test_a_desktop_without_a_board_is_no_board(self):
        image = QImage(1920, 1080, QImage.Format.Format_RGB32)
        image.fill(QColor("#2B2F36"))
        self.assertIsNone(nova_chess.find_board(nova_chess.to_gray(image.constBits().tobytes(), 1920, 1080)))

    def test_a_whole_game_needs_no_ai(self):
        self.assertEqual(self.eyes.read()["fen"], chess.STARTING_FEN)
        for moves in (("e4", "e5"), ("Nf3",), ("Nc6",), ("Bb5", "a6"), ("Bxc6", "dxc6"), ("O-O",)):
            self._play(*moves)
            result = self.eyes.read()
            self.assertEqual(result["moves"], list(moves))
            self.assertEqual(result["fen"].split()[0], self.position.fen().split()[0])
        self.vision.assert_not_called()

    def test_en_passant_and_promotion(self):
        self.eyes.read()
        for san in ("e4", "a6", "e5", "d5", "exd6", "a5", "dxc7", "a4", "cxb8=Q"):
            self._play(san)
            self.assertEqual(self.eyes.read()["fen"].split()[0], self.position.fen().split()[0], san)
        self.vision.assert_not_called()

    def test_black_at_the_bottom(self):
        self.picture.white_below = False
        self.eyes.read()
        self.assertFalse(self.eyes.white_below)
        self._play("d4")
        self.assertEqual(self.eyes.read()["moves"], ["d4"])

    def test_mid_game_start_asks_the_ai_exactly_once(self):
        self._play("e4", "e5", "Nf3")
        rows = [row.replace(" ", "") for row in str(self.position).splitlines()]
        self.eyes.vision = unittest.mock.Mock(return_value={"rows": rows, "bottom": "white"})
        self.eyes.read(side_to_move="black")
        self._play("Nc6", "Bb5")
        self.assertEqual(self.eyes.read()["moves"], ["Nc6", "Bb5"])
        self.eyes.vision.assert_called_once()

    def test_answer_says_what_it_cost(self):
        text = nova_chess.describe(self.eyes.read())
        self.assertIn("lokal, ohne KI", text)
        self.assertIn("Am Zug: Weiß", text)
        self.assertIn("Kein", nova_chess.describe({"found": False}).replace("keinem", "Kein"))

    def test_chess_tool_needs_the_screen_permission(self):
        names = {tool["name"] for tool in nova_tools.declarations({})[0]["function_declarations"]}
        self.assertNotIn("read_chess_board", names)


class Studio(unittest.TestCase):
    def test_search_finds_the_studio(self):
        for query in ("powershell ise", "PowerShell Studio", "power", "ise", "ps studio", "powershell_ise"):
            self.assertTrue(wants_studio(query), query)
        for query in ("wetter", "is", "paint"):
            self.assertFalse(wants_studio(query), query)

    def test_commands_quote_paths(self):
        self.assertEqual(run_command("C:\\Max's\\a.ps1", "-Name x"), "Use-StudioPlan; . 'C:\\Max''s\\a.ps1' -Name x")

    def test_host_script_has_no_placeholders_left(self):
        self.assertNotIn("@FOLDER@", host_script())
        self.assertNotIn("@STATE@", host_script())
        self.assertNotIn("@LENGTH@", host_script())

    def test_console_loads_the_helper_and_may_run_scripts(self):
        with tempfile.TemporaryDirectory() as folder, unittest.mock.patch("studio.debugger.DATA_DIR", Path(folder)):
            command = console_command("powershell.exe")
            self.assertIn("Bypass", command)
            self.assertTrue((Path(folder) / "studio_host.ps1").exists())

    def test_plan_skips_disabled_and_unsaved_breakpoints(self):
        with tempfile.TemporaryDirectory() as folder, unittest.mock.patch("studio.debugger.DATA_DIR", Path(folder)):
            write_plan([BreakPoint("a.ps1", 2), BreakPoint("a.ps1", 3, enabled=False), BreakPoint("", 4)], ["$x"])
            plan = json.loads((Path(folder) / "studio_plan.json").read_text(encoding="utf-8"))
            self.assertEqual([mark["line"] for mark in plan["breakpoints"]], [2])
            self.assertEqual(plan["watches"], ["$x"])

    def test_half_written_state_is_ignored(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.json"
            path.write_text("{kaputt", encoding="utf-8")
            self.assertIsNone(read_state(path))
            path.write_text('{"paused": true}', encoding="utf-8")
            self.assertTrue(read_state(path)["paused"])

    def test_problems_accept_a_single_entry(self):
        self.assertEqual(parse_problems('{"line": 3, "message": "x"}')[0]["line"], 3)
        self.assertEqual(parse_problems("kein json"), [])

    def test_outline_finds_functions(self):
        self.assertEqual(outline("function Get-A {\n}\n  class B {}\n$x = 1"), [("Get-A", 1), ("B", 3)])

    def test_variable_under_the_mouse(self):
        self.assertEqual(word_at("Write-Host $wert_1 x", 13), "wert_1")
        self.assertEqual(word_at("Write-Host $wert_1 x", 3), "")

    def test_breakpoint_moves_with_its_line(self):
        editor = CodeEditor("dark")
        editor.setPlainText("a\nb\nc")
        editor.document().findBlockByNumber(1).setUserData(BreakMark("$x -gt 1"))
        cursor = editor.textCursor()
        cursor.movePosition(cursor.MoveOperation.Start)
        cursor.insertText("neu\nneu\n")
        self.assertEqual([block.blockNumber() for block in editor.marked_blocks()], [3])
        self.assertEqual(editor.marked_blocks()[0].userData().condition, "$x -gt 1")

    def test_code_stays_monospaced_under_a_theme(self):
        host = QWidget()
        host.setStyleSheet("* { font-family: 'Segoe UI'; font-size: 13px; }")
        layout = QVBoxLayout(host)
        editor = CodeEditor("dark")
        layout.addWidget(editor)
        editor.ensurePolished()
        metrics = editor.fontMetrics()
        self.assertEqual(metrics.horizontalAdvance("i"), metrics.horizontalAdvance("W"))
        editor.zoom(2)
        self.assertEqual(editor.text_size, 13)

    def test_every_scheme_has_every_color(self):
        for colors in SCHEMES.values():
            self.assertEqual(set(colors), set(COLOR_LABELS))

    def test_own_colors_win_over_the_scheme(self):
        settings = {**STUDIO_DEFAULTS, "scheme": "Monokai", "colors": {"keyword": "#123456"}}
        self.assertEqual(colors_of(settings)["keyword"], "#123456")
        self.assertEqual(colors_of(settings)["comment"], SCHEMES["Monokai"]["comment"])

    def test_broken_settings_fall_back(self):
        with tempfile.TemporaryDirectory() as folder, unittest.mock.patch("studio.settings.DATA_DIR", Path(folder)):
            (Path(folder) / "studio_settings.json").write_text("kaputt", encoding="utf-8")
            self.assertEqual(load_settings()["scheme"], "Dark Modern")

    def test_paths_compare_like_windows(self):
        self.assertTrue(same_file("C:\\A\\b.ps1", "c:/a/B.PS1"))
        self.assertFalse(same_file("", ""))


class Formatter(unittest.TestCase):
    """Mit echter PowerShell: Nur sie weiß, was Text und was Code ist."""
    COMMANDS = {"get-process": "Get-Process", "write-host": "Write-Host"}

    def _tokens(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "probe.ps1"
            path.write_bytes(text.encode("utf-8-sig"))
            script = TOKEN_SCRIPT.replace("@PATH@", quoted(str(path)))
            output = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                                    creationflags=subprocess.CREATE_NO_WINDOW, timeout=30).stdout
        return json.loads(output.decode("utf-8-sig"))

    def _format(self, text, **options):
        answer = self._tokens(text)
        self.assertEqual(answer["errors"], 0)
        result = joined(format_lines(text, answer["tokens"], FormatOptions(**options), self.COMMANDS))
        again = self._tokens(result)
        self.assertEqual(again["errors"], 0, result)
        self.assertTrue(same_code(answer["tokens"], again["tokens"]), result)
        return result

    def test_cleans_up_a_messy_script(self):
        messy = ('FUNCTION Get-Thing{\nparam($a=1,$b)\n  IF($a-gt 2){\n'
                 'get-process|write-host\n}ELSE{\n$x=@{a=1;b=2}\n}   \n}\n')
        self.assertEqual(self._format(messy), (
            'function Get-Thing {\n    param($a = 1, $b)\n    if ($a -gt 2) {\n'
            '        Get-Process | Write-Host\n    } else {\n        $x = @{a = 1; b = 2}\n    }\n}\n'))

    def test_text_stays_untouched(self):
        script = '$t = @"\n  bleibt   so\n"@\n$s = "a=1   ,b"\n<#\n   Block  \n#>\n'
        self.assertEqual(self._format(script), script)

    def test_continued_lines_get_one_more_step(self):
        self.assertEqual(self._format('Get-Process |\nWrite-Host\nGet-Process `\n-Name x\n'),
                         'Get-Process |\n    Write-Host\nGet-Process `\n    -Name x\n')

    def test_closing_bracket_lines_up_and_two_openers_indent_once(self):
        self.assertEqual(self._format('foo @{\na = 1\n}\nbar(@(\n1\n))\n'), 'foo @{\n    a = 1\n}\nbar(@(\n    1\n))\n')

    def test_negative_numbers_keep_their_sign(self):
        self.assertEqual(self._format('$a = -1\n$b = 1, -2\n$c = $d[-1]\n'), '$a = -1\n$b = 1, -2\n$c = $d[-1]\n')

    def test_tabs_and_blank_lines(self):
        self.assertEqual(self._format('if ($a) {\n1\n}\n\n\n\n\n2\n\n\n', tabs=True, blank_lines=1), 'if ($a) {\n\t1\n}\n\n2\n')

    def test_emojis_do_not_shift_anything(self):
        self.assertEqual(self._format('$a="😀";$b=2\n'), '$a = "😀"; $b = 2\n')

    def test_selection_leaves_the_rest_alone(self):
        text = 'if ($a) {\n1\n2\n}\n'
        lines = format_lines(text, self._tokens(text)["tokens"], FormatOptions())
        self.assertEqual(joined(only_lines(lines, text, 1, 1)), 'if ($a) {\n    1\n2\n}\n')

    def test_changed_code_is_noticed(self):
        one = [{"k": "StringLiteral", "t": "'a'", "f": "ParseModeInvariant"}]
        self.assertFalse(same_code(one, [{"k": "StringLiteral", "t": "'b'", "f": "ParseModeInvariant"}]))

    def test_breakpoints_stay_on_their_line(self):
        editor = CodeEditor("dark")
        editor.setPlainText("if ($a) {\n1\n\n\n\n2\n}")
        editor.document().findBlockByNumber(5).setUserData(BreakMark())
        changed = editor.replace_lines(["if ($a) {", "    1", "", None, None, "    2", "}"])
        self.assertEqual(changed, 4)
        self.assertEqual(editor.toPlainText(), "if ($a) {\n    1\n\n    2\n}")
        self.assertEqual(editor.marked_blocks()[0].text(), "    2")
        editor.undo()
        self.assertEqual(editor.toPlainText(), "if ($a) {\n1\n\n\n\n2\n}")


class Languages(unittest.TestCase):
    def tearDown(self):
        i18n.load("de")

    def test_german_is_the_source(self):
        i18n.load("de")
        self.assertEqual(i18n.translate("Speichern"), "Speichern")

    def test_exact_and_with_values(self):
        i18n.load("en")
        self.assertEqual(i18n.translate("Speichern"), "Save")
        self.assertEqual(i18n.translate("Angehalten in Zeile 8"), "Paused at line 8")
        self.assertEqual(i18n.translate("Lautstärke 40 %"), "Volume 40 %")

    def test_values_are_translated_too(self):
        i18n.load("fr")
        self.assertEqual(i18n.translate("Zeile 3: Speichern"), "Ligne 3 : Enregistrer")

    def test_unknown_text_stays_german(self):
        i18n.load("es")
        self.assertEqual(i18n.translate("Das gibt es nicht"), "Das gibt es nicht")

    def test_texts_of_version_4_are_translated(self):
        try:
            i18n.load("en")
            self.assertEqual(i18n.translate("Allgemein"), "General")
            self.assertEqual(i18n.translate("Neon-Nacht"), "Neon Night")
            self.assertEqual(i18n.translate("Mikrofon 40 %"), "Microphone 40 %")
            self.assertEqual(i18n.translate("Gerade aktiv: Discord"), "In use by: Discord")
            self.assertEqual(i18n.translate("Super! Nova sitzt in der Taskbar und kommt mit Strg + Alt + N."),
                             "Great! Nova sits in the taskbar and comes up with Strg + Alt + N.")
            i18n.load("es")
            self.assertEqual(i18n.translate("Eingabegeräte"), "Dispositivos de entrada")
            i18n.load("fr")
            self.assertEqual(i18n.translate("Was ist neu?"), "Quoi de neuf ?")
        finally:
            i18n.load("de")

    def test_every_language_has_every_text(self):
        keys = set(json.loads((ROOT_PATH / "assets" / "lang" / "en.json").read_text(encoding="utf-8")))
        for code in ("es", "fr"):
            table = json.loads((ROOT_PATH / "assets" / "lang" / f"{code}.json").read_text(encoding="utf-8"))
            self.assertEqual(set(table), keys)
            self.assertTrue(all(key.count("{}") == value.count("{}") for key, value in table.items()))

    def test_automatic_follows_windows(self):
        self.assertEqual(i18n.wanted_language("auto", "fr_FR"), "fr")
        self.assertEqual(i18n.wanted_language("auto", "ja_JP"), "ja")  # seit 4.5 gibt es Japanisch
        self.assertEqual(i18n.wanted_language("auto", "xx_YY"), "en")
        self.assertEqual(i18n.wanted_language("es", "de_DE"), "es")


class AudioOutputChoice(unittest.TestCase):
    DEVICES = [system_status.AudioOutput("a", "Lautsprecher (Razer Kraken V4 X)", True),
               system_status.AudioOutput("b", "Lautsprecher (3- HyperX QuadCast S)", False),
               system_status.AudioOutput("c", "CABLE In 16ch (VB-Audio Virtual Cable)", False)]

    def test_names_get_short(self):
        self.assertEqual(self.DEVICES[0].name, "Razer Kraken V4 X")
        self.assertEqual(self.DEVICES[1].name, "HyperX QuadCast S")
        self.assertEqual(self.DEVICES[2].name, "CABLE In 16ch (VB-Audio Virtual Cable)")

    def _list(self):
        widget = AudioOutputs(4)
        with unittest.mock.patch("core.system_status.audio_outputs", return_value=self.DEVICES):
            widget.refresh()
        return widget

    def test_active_device_is_marked(self):
        widget = self._list()
        self.assertTrue(widget.item(0).text().startswith("✓"))
        self.assertFalse(widget.item(1).text().startswith("✓"))

    def test_click_switches_the_device(self):
        widget = self._list()
        with unittest.mock.patch("core.system_status.set_audio_output") as switch, \
                unittest.mock.patch("core.system_status.audio_outputs", return_value=self.DEVICES):
            widget._choose(widget.item(1))
        switch.assert_called_once_with("b")

    def test_failure_is_reported(self):
        widget = self._list()
        seen = []
        widget.failed.connect(seen.append)
        with unittest.mock.patch("core.system_status.set_audio_output", side_effect=OSError("kaputt")):
            widget._choose(widget.item(1))
        self.assertIn("kaputt", seen[0])

    def test_one_device_needs_no_choice(self):
        widget = AudioOutputs(4)
        with unittest.mock.patch("core.system_status.audio_outputs", return_value=self.DEVICES[:1]):
            widget.refresh()
        self.assertTrue(widget.isHidden())

    def test_search_offers_the_other_devices(self):
        ctx = ResetContext()
        with unittest.mock.patch("core.system_status.audio_outputs", return_value=self.DEVICES):
            labels = [entry.label for entry in typed_actions(ctx, "headset")]
        self.assertIn("Audio auf HyperX QuadCast S umstellen", labels)
        self.assertFalse(any("Razer" in label for label in labels))


class ExplorerText(unittest.TestCase):
    def _preview(self, data: bytes, name="notiz.txt"):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        path = Path(folder) / name
        path.write_bytes(data)
        pane = PreviewPane()
        pane.show_path(str(path))
        return pane, path

    def _cut_word(self, pane):
        cursor = pane.text.textCursor()
        cursor.setPosition(0)
        cursor.setPosition(5, cursor.MoveMode.KeepAnchor)
        pane.text.setTextCursor(cursor)
        pane.text.textCursor().removeSelectedText()

    def test_cutting_in_the_preview_can_be_saved(self):
        pane, path = self._preview("Hallo Welt äö\r\nZeile 2\r\n".encode("cp1252"))
        self.assertEqual(pane.encoding, "cp1252")
        self._cut_word(pane)
        self.assertFalse(pane.save_button.isHidden())
        self.assertTrue(pane.save())
        self.assertEqual(path.read_bytes(), " Welt äö\r\nZeile 2\r\n".encode("cp1252"))
        self.assertTrue(pane.save_button.isHidden())

    def test_unsaved_cut_is_not_lost_silently(self):
        pane, path = self._preview(b"Hallo Welt")
        self._cut_word(pane)
        with unittest.mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes) as ask:
            pane.show_path("")
        ask.assert_called_once()
        self.assertEqual(path.read_bytes(), b" Welt")

    def test_declining_keeps_the_file(self):
        pane, path = self._preview(b"Hallo Welt")
        self._cut_word(pane)
        with unittest.mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            pane.show_path("")
        self.assertEqual(path.read_bytes(), b"Hallo Welt")

    def test_big_files_stay_read_only(self):
        pane, _ = self._preview(b"x" * (explorer_app.TEXT_LIMIT + 10))
        self.assertTrue(pane.text.isReadOnly())

    def test_shortcuts_go_to_the_text_field_with_focus(self):
        field = unittest.mock.Mock(spec=QLineEdit)
        files = unittest.mock.Mock()
        with unittest.mock.patch("explorer.app.text_field", return_value=field):
            explorer_app.ExplorerWindow._for_text("cut", files)
        field.cut.assert_called_once()
        files.assert_not_called()

    def test_without_a_text_field_shortcuts_mean_files(self):
        files = unittest.mock.Mock()
        with unittest.mock.patch("explorer.app.text_field", return_value=None):
            explorer_app.ExplorerWindow._for_text("cut", files)
        files.assert_called_once()

    def test_right_click_menu_offers_cut(self):
        field = QLineEdit("Hallo")
        field.selectAll()
        ctx = ResetContext()
        add_text_menu(ctx, field)
        with unittest.mock.patch("PySide6.QtWidgets.QMenu.popup"):
            with unittest.mock.patch("explorer.app.themed_menu", side_effect=lambda c, p: QMenu(p)) as menu:
                field.customContextMenuRequested.emit(QPoint(1, 1))
        self.assertEqual(menu.call_count, 1)
        actions = field.findChild(QMenu).actions()
        self.assertEqual([action.text() for action in actions][1], "Ausschneiden")
        self.assertTrue(actions[1].isEnabled())


class HardwareDetection(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()

    def test_unknown_counts_as_present_but_a_battery_must_be_found(self):
        self.assertTrue(hardware.available({}, "bluetooth"))
        self.assertFalse(hardware.available({}, "battery"))
        self.assertFalse(hardware.available({"bluetooth": False}, "bluetooth"))

    def test_setting_can_show_everything_anyway(self):
        self.ctx.status.state["hardware"] = {"bluetooth": False}
        self.assertFalse(self.ctx.has_feature("bluetooth"))
        self.ctx.config.set("hide_missing_hardware", False)
        self.assertTrue(self.ctx.has_feature("bluetooth"))

    def test_one_failing_probe_hides_nothing(self):
        async def broken():
            raise OSError("kaputt")
        with unittest.mock.patch("core.hardware._radios", broken), unittest.mock.patch("core.hardware._devices", broken):
            found = asyncio.run(hardware.detect())
        self.assertNotIn("bluetooth", found)
        self.assertTrue(hardware.available(found, "bluetooth"))

    def test_battery_glyphs(self):
        self.assertEqual(hardware.battery_glyph(100, False), "\uEBAA")
        self.assertEqual(hardware.battery_glyph(0, False), "\uEBA0")
        self.assertEqual(hardware.battery_glyph(92, False), "\uEBA9")
        self.assertEqual(hardware.battery_glyph(50, True), "\uEBB0")

    def test_volume_glyph_follows_the_level(self):
        self.assertEqual(hardware.volume_glyph(80, False), "\uE995")
        self.assertEqual(hardware.volume_glyph(50, False), "\uE994")
        self.assertEqual(hardware.volume_glyph(10, False), "\uE993")
        self.assertEqual(hardware.volume_glyph(0, False), "\uE992")
        self.assertEqual(hardware.volume_glyph(80, True), "\uE74F")

    def test_quick_panel_closes_the_gap(self):
        panel = QuickPanel(self.ctx, "")
        self.ctx.status.state["hardware"] = {"bluetooth": False, "wifi": True}
        panel.refresh()
        self.assertTrue(panel.tiles["bluetooth"][0].isHidden())
        self.assertFalse(panel.tiles["wifi"][0].isHidden())
        self.assertEqual(panel.grid.getItemPosition(panel.grid.indexOf(panel.tiles["wifi"][0]))[:2], (1, 0))

    def test_search_skips_missing_hardware(self):
        self.ctx.status.state["hardware"] = {"bluetooth": False}
        self.assertEqual([entry.label for entry in typed_actions(self.ctx, "bluetooth")], [])
        self.ctx.status.state["hardware"] = {"bluetooth": True}
        self.assertEqual(len(typed_actions(self.ctx, "bluetooth")), 1)

    def test_topbar_editor_hides_what_is_missing(self):
        self.ctx.status.state["hardware"] = {"bluetooth": False, "battery": False}
        editor = TopItemsEditor(self.ctx, next(iter(self.ctx.config.get("monitors") or {"x": 1})))
        names = {editor.item(row).data(Qt.ItemDataRole.UserRole): editor.item(row).isHidden() for row in range(editor.count())}
        self.assertTrue(names["bluetooth"])
        self.assertTrue(names["battery"])
        self.assertFalse(names["network"])


class IconsAndWidgets(unittest.TestCase):
    AREA = [(0, 0, 400, 300)]

    def test_icon_under_a_widget_moves_to_a_free_spot(self):
        moves = clear_icons([(100, 100), (0, 0)], (100, 100), [(110, 110, 190, 190)], self.AREA)
        self.assertEqual(list(moves), [0])
        target = moves[0]
        self.assertFalse(target == (0, 0))
        self.assertTrue(target[0] >= 190 or target[1] >= 190 or target[0] + 100 <= 110 or target[1] + 100 <= 110)

    def test_two_icons_do_not_land_on_the_same_spot(self):
        moves = clear_icons([(100, 100), (120, 120)], (100, 100), [(90, 90, 230, 230)], self.AREA)
        self.assertEqual(len(set(moves.values())), 2)

    def test_free_icons_stay(self):
        self.assertEqual(clear_icons([(300, 200)], (100, 100), [(0, 0, 100, 100)], self.AREA), {})

    def test_full_desktop_leaves_it(self):
        self.assertEqual(clear_icons([(0, 0)], (100, 100), [(0, 0, 400, 300)], self.AREA), {})

    def test_unreadable_icons_are_skipped(self):
        self.assertEqual(clear_icons([None], (100, 100), [(0, 0, 100, 100)], self.AREA), {})

    def test_stays_on_its_own_monitor(self):
        areas = [(0, 0, 200, 100), (1000, 0, 1400, 300)]
        moves = clear_icons([(1000, 0)], (100, 100), [(1000, 0, 1100, 100)], areas)
        self.assertGreaterEqual(moves[0][0], 1000)


class AppVolume(unittest.TestCase):
    def _app(self, *levels):
        controls = [unittest.mock.Mock() for _ in levels]
        controls[0].GetMasterVolume.return_value = 0.5
        meters = [unittest.mock.Mock(**{"GetPeakValue.return_value": level}) for level in levels]
        return audio_mixer.AppAudio("a", "A", "", controls, meters)

    def test_names_look_like_apps(self):
        self.assertEqual(audio_mixer.app_name("opera.exe"), "Opera")

    def test_several_windows_count_as_one_app(self):
        app = self._app(0.1, 0.7)
        self.assertEqual(app.peak(), 0.7)
        app.set_volume(30)
        for control in app.controls:
            control.SetMasterVolume.assert_called_once_with(0.3, None)

    def test_a_closed_app_is_no_crash(self):
        app = self._app(0.5)
        app.meters[0].GetPeakValue.side_effect = OSError("weg")
        app.controls[0].SetMute.side_effect = OSError("weg")
        self.assertEqual(app.peak(), 0.0)
        app.set_muted(True)

    def test_row_shows_volume_and_level(self):
        host = QWidget()
        row = AppRow(QGridLayout(host), 0, self._app(0.0), "A", "#FFFFFF")
        self.assertEqual(row.slider.value(), 50)
        row.slider.setValue(20)
        row.app.controls[0].SetMasterVolume.assert_called_once_with(0.2, None)
        row.show_level(0.25)
        self.assertEqual(row.meter.value(), 500)
        self.assertEqual(row.state.text(), "spielt")
        row.show_level(0.0)
        self.assertEqual(row.state.text(), "still")
        self.assertGreater(row.meter.value(), 0)  # der Balken fällt weich


class FirstStartDefaults(unittest.TestCase):
    def test_bars_stay_visible(self):
        from config.config_manager import MONITOR_DEFAULTS
        self.assertFalse(MONITOR_DEFAULTS["auto_hide"])
        self.assertFalse(MONITOR_DEFAULTS["topbar_auto_hide"])

    def test_home_menu_sits_above_the_whole_taskbar(self):
        ctx = ResetContext()
        dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        menu = ctx.start_menu
        menu.show = menu.activateWindow = menu.setFocus = lambda: None
        menu.setFixedHeight(dock.screen().availableGeometry().height())  # zu hoch für unter die Leiste, es muss darüber
        with unittest.mock.patch.object(win_api, "force_foreground"), unittest.mock.patch.object(menu.animator, "enter"):
            menu.show_at(dock.start, 14)
        bar_top = dock.mapToGlobal(QPoint(0, 0)).y()
        self.assertEqual(menu.y() + menu.height() + 14, bar_top)


class ExplorerSidebar(unittest.TestCase):
    def test_saved_order_stays_inside_each_group(self):
        with tempfile.TemporaryDirectory() as folder:
            a, b, c = (str(Path(folder) / name) for name in "abc")
            for path in (a, b, c):
                os.mkdir(path)
            fixed = [("A", a), ("B", b)]
            saved = [{"label": "C", "path": c}, {"label": "B", "path": b}, {"label": "A", "path": a}]
            top, own = explorer_app.split_places(fixed, saved)
            self.assertEqual([label for label, _ in top], ["B", "A"])
            self.assertEqual([label for label, _ in own], ["C"])

    def _store(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        patcher = unittest.mock.patch.object(explorer_app, "STORE", Path(folder) / "explorer.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        return Path(folder)

    def test_entries_cannot_cross_between_the_groups(self):
        lists = [explorer_app.PlacesList.__new__(explorer_app.PlacesList) for _ in range(2)]
        event = unittest.mock.Mock()
        event.source.return_value = lists[1]
        self.assertTrue(explorer_app.PlacesList._foreign(lists[0], event))
        event.source.return_value = lists[0]
        self.assertFalse(explorer_app.PlacesList._foreign(lists[0], event))

    def test_stars_survive_a_restart(self):
        folder = self._store()
        path = str(folder / "ordner")
        os.mkdir(path)
        stars = explorer_app.Favorites()
        stars.toggle([path])
        self.assertTrue(stars.has(path.upper()))
        again = explorer_app.Favorites()
        self.assertEqual(again.existing(), [path])

    def test_one_missing_star_marks_all(self):
        folder = self._store()
        first, second = str(folder / "a"), str(folder / "b")
        stars = explorer_app.Favorites()
        stars.toggle([first])
        stars.toggle([first, second])
        self.assertTrue(stars.has(first) and stars.has(second))
        stars.toggle([first, second])
        self.assertFalse(stars.has(first) or stars.has(second))

    def test_star_follows_a_rename(self):
        folder = self._store()
        old, new = str(folder / "alt"), str(folder / "neu")
        stars = explorer_app.Favorites()
        stars.toggle([old])
        stars.rename(old, new)
        self.assertTrue(stars.has(new))
        self.assertFalse(stars.has(old))


class Privacy(unittest.TestCase):
    def test_memory_tool_exists_only_when_allowed(self):
        tools = nova_toolset()
        off = {tool["name"] for tool in tools.declarations({})[0]["function_declarations"]}
        on = {tool["name"] for tool in tools.declarations({"allow_memory": True})[0]["function_declarations"]}
        self.assertNotIn("remember", off)
        self.assertIn("remember", on)

    def test_deleted_memory_stays_gone(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "neu" / "memory.json"
            path.parent.mkdir()
            path.write_text('[{"id": 1, "text": "Mag Pizza"}]', encoding="utf-8")
            memory = Memory(path)
            self.assertIn("Pizza", memory.as_prompt())
            memory.clear()
            self.assertEqual(memory.as_prompt(), "")
            self.assertEqual(Memory(path).as_prompt(), "")


def load_setup():
    spec = importlib.util.spec_from_file_location("popwin_setup", Path(__file__).resolve().parent.parent / "installer" / "setup.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SetupStopsPopWin(unittest.TestCase):
    """Das Setup beendet laufende PopWins. Durfte es auf eins nicht warten, brach die Installation mit „(pid=280)“ ab."""

    def setUp(self):
        self.setup = load_setup()

    def test_waiting_never_throws(self):
        stuck = unittest.mock.Mock(pid=280)
        stuck.is_running.side_effect = psutil.AccessDenied(280)  # nicht lesbar: gilt als noch da
        gone = unittest.mock.Mock(pid=281)
        gone.is_running.return_value = False
        with unittest.mock.patch("psutil.wait_procs", side_effect=psutil.AccessDenied(280)):
            alive = self.setup.wait_gone([stuck, gone], 0.3)
        self.assertEqual(alive, [stuck])
        self.assertEqual(self.setup.wait_gone([], 5), [])

    def test_a_hung_popwin_is_reported_not_fatal(self):
        stuck = unittest.mock.Mock(pid=280)
        stuck.kill.side_effect = psutil.AccessDenied(280)  # hängt schon im Beenden (Test-PC)
        with unittest.mock.patch.object(self.setup, "_matching_processes", return_value=[stuck]), \
                unittest.mock.patch.object(self.setup, "wait_gone", side_effect=lambda procs, timeout: list(procs)):
            self.assertEqual(self.setup.end_leftovers(Path("C:/PopWin")), [280])

    def test_ended_popwins_pass(self):
        process = unittest.mock.Mock(pid=5)
        with unittest.mock.patch.object(self.setup, "_matching_processes", return_value=[process]), \
                unittest.mock.patch.object(self.setup, "wait_gone", return_value=[]):
            self.assertEqual(self.setup.end_leftovers(Path("C:/PopWin")), [])
        process.kill.assert_not_called()
        with unittest.mock.patch.object(self.setup, "_matching_processes", return_value=[]):
            self.assertEqual(self.setup.end_leftovers(Path("C:/PopWin")), [])

    def _run_install(self, error, stuck):
        worker = self.setup.InstallThread(Path(tempfile.mkdtemp()), {"test": True})
        worker.stuck = list(stuck)
        failed, done = [], []
        worker.failed.connect(lambda message, admin: failed.append(message))
        worker.done.connect(lambda: done.append(True))
        with unittest.mock.patch.object(worker, "install", side_effect=error):
            worker.run()  # direkt, ohne Thread
        return failed, done

    def test_installation_goes_on_around_a_hung_popwin(self):
        failed, done = self._run_install(None, [280, 3608])
        self.assertEqual((failed, done), ([], [True]))  # die Dateien liegen zur Seite, nichts hält mehr auf

    def test_only_when_files_stay_locked_it_names_the_popwin(self):
        for error in (PermissionError("gesperrt"), OSError(32, "in Benutzung")):
            failed, done = self._run_install(error, [280, 3608])
            self.assertEqual(done, [])
            self.assertIn("280, 3608", failed[0])
            self.assertIn("Task-Manager", failed[0])
        failed, _done = self._run_install(PermissionError("x"), [])
        self.assertIn("darf nicht", failed[0])  # ohne hängendes PopWin bleibt es die Rechte-Meldung

    def test_stubborn_process_in_stop_running_is_killed(self):
        process = unittest.mock.Mock(pid=7, info={"cmdline": ["PopWin.exe"]})
        with unittest.mock.patch.object(self.setup, "_matching_processes", return_value=[process]), \
                unittest.mock.patch.object(self.setup, "wait_gone", return_value=[process]):
            self.assertTrue(self.setup.stop_running(Path("C:/PopWin")))
        process.terminate.assert_called_once()
        process.kill.assert_called_once()

    def test_psutil_errors_read_like_words(self):
        text = self.setup.readable_error(psutil.AccessDenied(280))
        self.assertIn("Prozess 280", text)
        self.assertNotIn("pid=", text)
        self.assertEqual(self.setup.readable_error(ValueError("kaputt")), "kaputt")


class SetupFolder(unittest.TestCase):
    def setUp(self):
        self.setup = load_setup()
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)

    def test_read_only_files_are_no_obstacle(self):
        target = self.folder / "_internal"
        target.mkdir()
        file = target / "alt.dll"
        file.write_text("x")
        os.chmod(file, 0o444)
        self.setup.clear_old(target)
        self.assertFalse(target.exists())

    def test_a_file_still_in_use_moves_aside(self):
        file = self.folder / "PopWin.exe"
        file.write_text("x")
        real = self.setup.remove_path
        with unittest.mock.patch.object(self.setup, "remove_path", side_effect=PermissionError), \
                unittest.mock.patch.object(self.setup, "DELETE_WAIT", 0):
            self.setup.clear_old(file)
        self.assertFalse(file.exists())
        leftovers = list(self.folder.glob(".alt-*"))
        self.assertEqual(len(leftovers), 1)
        self.setup.sweep_aside(self.folder)
        self.assertEqual(list(self.folder.glob(".alt-*")), [])
        self.assertTrue(callable(real))

    def test_old_nova_goes_without_taking_data(self):
        local = self.folder / "local"
        old = local / "CopilotPro"
        (old / "webview").mkdir(parents=True)
        (old / "memory.json").write_text("[1]", encoding="utf-8")
        program = self.folder / "app" / "Nova"
        program.mkdir(parents=True)
        new_memory = self.folder / "roaming" / "nova" / "memory.json"
        self.setup.retire_old_nova(self.folder / "app", local, new_memory)
        self.assertFalse(program.exists())
        self.assertFalse(old.exists())
        self.assertFalse(new_memory.exists())  # Daten aus CopilotPlus werden nicht übernommen

    def test_newer_memory_is_not_overwritten(self):
        local = self.folder / "local"
        (local / "CopilotPro").mkdir(parents=True)
        (local / "CopilotPro" / "memory.json").write_text("[1]", encoding="utf-8")
        new_memory = self.folder / "memory.json"
        new_memory.write_text("[2]", encoding="utf-8")
        self.setup.retire_old_nova(self.folder / "app", local, new_memory)
        self.assertEqual(new_memory.read_text(encoding="utf-8"), "[2]")

    def test_write_check_looks_at_the_nearest_folder(self):
        self.assertTrue(self.setup.can_write(self.folder / "neu" / "tief"))

    def test_admin_run_keeps_the_choices(self):
        arguments = self.setup.elevated_arguments(Path(r"C:\Program Files\PopWin"), {"desktop": True, "autostart": False}, False)
        self.assertEqual(arguments, r'--elevated "C:\Program Files\PopWin" --desktop --no-launch')


class NovaPersonas(unittest.TestCase):
    """Mehrere KI-Persönlichkeiten statt nur Nova, und Chats, die die KI selbst benennt."""

    def setUp(self):
        self.ctx = ResetContext()
        self.nova = self.ctx.nova
        self.ctx.config.set("nova.personas", [{"id": "m1", "name": "Max", "text": "Du bist Max, ein knurriger Pirat.",
                                                "voice": "Charon", "voice_style": "rau", "color": "#E5484D",
                                                "symbol": "⚡"}])

    def test_prompt_uses_the_chosen_persona(self):
        settings = self.ctx.config.get("nova")
        self.assertEqual(nova_brain.active_persona(settings)["name"], "Nova")
        max_ = nova_brain.persona_by_name(nova_brain.all_personas(settings), "max")
        prompt = nova_brain.system_prompt("", datetime(2026, 1, 1), persona=max_)
        self.assertIn("Du heißt Max", prompt)
        self.assertIn("Pirat", prompt)
        self.assertNotIn(nova_brain.default_persona()[:40], prompt)
        self.assertIsNone(nova_brain.persona_by_name(nova_brain.all_personas(settings), "Lara"))

    def test_switching_changes_name_voice_and_panel_title(self):
        self.ctx.config.set("nova.voice", "Zephyr")
        result = self.nova.toolbox.t_switch_persona("max")
        self.assertIn("Max", result)
        settings = self.ctx.config.get("nova")
        self.assertEqual(settings["persona"], "m1")
        self.assertEqual((settings["voice"], settings["voice_style"]), ("Charon", "rau"))
        self.assertEqual(settings["nova_voice"], "Zephyr")  # Novas Stimme gemerkt
        self.assertIn("Max", self.ctx.nova_panel.header.title.text())
        self.assertEqual(self.nova.log.persona, "m1")  # neue Chats führt jetzt Max
        self.nova.toolbox.t_switch_persona("Nova")
        settings = self.ctx.config.get("nova")
        self.assertEqual((settings["persona"], settings["voice"]), ("", "Zephyr"))
        self.assertIn("Nova", self.ctx.nova_panel.header.title.text())

    def test_chat_remembers_persona_and_gets_a_name(self):
        self.nova.switch_persona("m1")
        log = self.nova.log
        log.new()
        log.add("user", "wie wird das wetter morgen in münchen")
        self.assertEqual(log.chat["persona"], "m1")
        self.assertFalse(log.needs_name(log.active_id))  # erst nach der ersten Antwort
        log.add("nova", "Sonnig, Käpt'n!")
        self.assertTrue(log.needs_name(log.active_id))
        self.assertTrue(log.auto_name(log.active_id, '"☀️ Wetter in München."'))
        self.assertEqual(log.chat["title"], "☀️ Wetter in München")
        self.assertFalse(log.needs_name(log.active_id))
        self.nova.toolbox.on_main = lambda fn: fn()
        self.nova.toolbox.t_name_chat("Piratenwetter")  # auf Zuruf: auch nach dem automatischen Namen
        self.assertEqual(log.chat["title"], "Piratenwetter")
        self.assertFalse(log.auto_name(log.active_id, "Anderes"))  # von Hand/auf Zuruf benannt bleibt

    def test_settings_lists_and_switches_personas(self):
        window = SettingsWindow(self.ctx)
        self.assertEqual(window.persona_active.count(), 2)
        window.persona_active.setCurrentIndex(window.persona_active.findData("m1"))
        self.assertEqual(self.ctx.config.get("nova.persona"), "m1")
        window._persona_new()
        self.assertEqual(len(self.ctx.config.get("nova.personas")), 2)
        window._persona_delete()
        self.assertEqual(len(self.ctx.config.get("nova.personas")), 1)

    def test_persona_group_does_not_overlap(self):
        window = SettingsWindow(self.ctx)
        window.resize(1100, 800)
        window.open_named("Persönlichkeit")
        window.show()
        for persona_id in ("", "m1", ""):  # Wechsel Nova ↔ eigene darf die Höhe nicht durcheinanderbringen
            window.persona_pick.setCurrentIndex(window.persona_pick.findData(persona_id))
            QApplication.processEvents()
            text = window.persona_text
            self.assertTrue(text.isVisible())
            self.assertEqual(text.isEnabled(), bool(persona_id))
            box = text.parentWidget()
            rows = [w for w in box.findChildren(QWidget) if w.parentWidget() is box and w.isVisible()]
            rects = sorted((w.geometry() for w in rows), key=lambda r: r.top())
            for upper, lower in zip(rects, rects[1:]):
                if upper.left() < lower.right() and lower.left() < upper.right():  # gleiche Spalte
                    self.assertLessEqual(upper.top(), lower.top())
            self.assertGreaterEqual(min(w.geometry().top() for w in rows if w is not text and w.geometry().top() > text.geometry().top()),
                                    text.geometry().bottom())
        titles = [g.title() for g in window.findChildren(QGroupBox)]
        self.assertTrue(any("&&" in title for title in titles))  # „&“ verdoppelt, sonst schluckt Qt es
        window.close()


class NovaSpace(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()
        self.panel = self.ctx.nova_panel
        self.ctx.config.data["nova"]["reserve_space"] = True
        self.panel.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        no_game = unittest.mock.patch.object(win_api, "fullscreen_on", return_value=False)  # ein echtes Spiel ändert nichts
        no_game.start()
        self.addCleanup(no_game.stop)

    def test_no_reservation_over_a_fullscreen_game(self):
        self.ctx.config.data["nova"]["keep_open"] = True
        with unittest.mock.patch.object(win_api, "fullscreen_on", return_value=True), \
                unittest.mock.patch.object(win_api, "appbar_register") as register, \
                unittest.mock.patch.object(win_api, "appbar_set_pos") as place:
            self.panel._place()
        register.assert_not_called()
        place.assert_not_called()
        self.assertFalse(self.panel._reserved)

    def test_nova_reserves_her_side_and_gives_it_back(self):
        with unittest.mock.patch.object(win_api, "appbar_register") as register, \
                unittest.mock.patch.object(win_api, "appbar_set_pos") as place, \
                unittest.mock.patch.object(win_api, "appbar_remove") as remove:
            self.panel._place()
            register.assert_called_once()
            self.assertEqual(place.call_args[0][1], "right")
            self.panel._release_space()
            remove.assert_called_once()

    def test_left_side(self):
        self.ctx.config.data["nova"]["side"] = "left"
        with unittest.mock.patch.object(win_api, "appbar_register"), \
                unittest.mock.patch.object(win_api, "appbar_set_pos") as place, unittest.mock.patch.object(win_api, "appbar_remove"):
            self.assertTrue(self.panel._place())
            self.assertEqual(place.call_args[0][1], "left")
            self.panel._release_space()

    def test_no_reservation_when_turned_off(self):
        self.ctx.config.data["nova"]["reserve_space"] = False
        with unittest.mock.patch.object(win_api, "appbar_register") as register:
            self.panel._place()
        register.assert_not_called()

    def test_chosen_screen_wins(self):
        screen = QGuiApplication.screens()[-1]
        self.ctx.config.data["nova"]["screen"] = screen_key(screen)
        self.assertIs(self.panel.target_screen(), screen)
        self.ctx.config.data["nova"]["screen"] = "weg"
        self.assertIsNotNone(self.panel.target_screen())

    def test_orbit_symbol_follows_light_and_dark(self):
        image = glyph_icon(G.NOVA, 40, "#FFFFFF").pixmap(40, 40).toImage()
        self.assertEqual(image.pixelColor(image.width() // 2, image.height() // 2).red(), 255)  # der Planet in der Mitte
        self.assertEqual(image.pixelColor(2, 2).alpha(), 0)  # außen frei
        button = NovaButton(self.ctx, 24)
        self.assertFalse(button.icon().isNull())
        self.assertEqual(button.text(), "")


class Autostart(unittest.TestCase):
    def test_command_carries_the_flag(self):
        self.assertEqual(win_api.autostart_command(r"C:\P\PopWin.exe", ""), r'"C:\P\PopWin.exe" --autostart')
        self.assertEqual(win_api.autostart_command("python", '"main.py"'), '"python" "main.py" --autostart')

    def test_task_quotes_survive_schtasks(self):
        arguments = win_api.logon_task_arguments(r"C:\P F\PopWin.exe", "")
        self.assertIn(r'/TR "\"C:\P F\PopWin.exe\" --autostart"', arguments)
        self.assertIn("/RL LIMITED", arguments)

    def test_shell_wait_ends_when_the_taskbar_exists(self):
        with unittest.mock.patch.object(win_api.user32, "FindWindowW", return_value=1):
            win_api.wait_for_shell()


class WinKeyHook(unittest.TestCase):
    def _press(self, hooks, key, held):
        info = KBDLLHOOKSTRUCT(vkCode=key)
        with unittest.mock.patch.object(ShellHooks, "_win_held", return_value=held), \
                unittest.mock.patch.object(ShellHooks, "_other_modifier_held", return_value=False), \
                unittest.mock.patch("core.shell_hooks.user32.CallNextHookEx", return_value=0), \
                unittest.mock.patch("core.shell_hooks.win_api.send_keys"):
            return hooks._on_key(0, WM_KEYDOWN, ctypes.addressof(info))

    def _hooks(self):
        hooks = ShellHooks("alt+space", False, True, False)
        self.opened = []
        hooks.launcher_requested.connect(lambda: self.opened.append(1), Qt.ConnectionType.DirectConnection)
        return hooks

    def test_win_s_opens_the_search(self):
        hooks = self._hooks()
        self._press(hooks, VK_LWIN, True)
        self.assertEqual(self._press(hooks, VK_S, True), 1)
        self.assertEqual(self.opened, [1])

    def test_s_works_after_a_lost_win_release(self):
        """Win+L: Das Loslassen landet auf dem Sperrbildschirm, der Merker bliebe gesetzt."""
        hooks = self._hooks()
        self._press(hooks, VK_LWIN, True)
        self.assertEqual(self._press(hooks, VK_S, False), 0)
        self.assertEqual(self.opened, [])
        self.assertFalse(hooks._win_down)


class TileThemes(unittest.TestCase):
    """Die Kachel-Stile: Jedes Taskbar-Icon in einer eigenen Kachel, abschaltbar und auch für andere Stile."""

    TILED = ("tiles_obsidian", "tiles_frost", "tiles_graphite", "glass_clear", "glass_smoke", "liquid")

    def setUp(self):
        # Im Dev-Build hängt das private Dev-Stylesheet hinten an; die Kachel-Regeln gelten davor.
        patcher = unittest.mock.patch("core.theme_manager.dev_qss", return_value="")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_all_eight_are_offered_and_saved(self):
        from config.config_manager import THEMES
        for name in self.TILED:
            self.assertIn(name, PRESETS)
            self.assertIn(name, THEMES)
            self.assertTrue((ROOT_PATH / "themes" / f"{name}.qss").exists(), name)

    def test_tile_styles_frame_every_taskbar_icon(self):
        ctx = ResetContext()
        for name in self.TILED:
            meta = ctx.theme.meta(name)
            self.assertEqual(meta["tiles"], "1", name)
            self.assertGreaterEqual(int(meta["dock"]), 58, name)  # etwas größer, damit die Kachel Luft hat
            qss = ctx.theme.stylesheet(name)
            for target in ("#Bar #TaskButton", "#Bar #StartButton", "#Bar #Trash", '#Bar #TaskButton[focused="true"]'):
                self.assertIn(target, qss, name)
        self.assertFalse(ctx.theme.tiles("pop_basic"))

    def test_tiles_can_be_switched_on_and_off(self):
        ctx = ResetContext()
        plain = ctx.theme.stylesheet("liquid_glass")
        tiled = ctx.theme.stylesheet("tiles_obsidian")
        ctx.theme.set_tile_mode("on")
        self.assertTrue(ctx.theme.tiles("liquid_glass"))
        self.assertIn("#Bar #TaskButton", ctx.theme.stylesheet("liquid_glass"))
        self.assertEqual(ctx.theme.stylesheet("tiles_obsidian"), tiled)
        ctx.theme.set_tile_mode("off")
        self.assertFalse(ctx.theme.tiles("tiles_obsidian"))
        self.assertTrue(ctx.theme.stylesheet("tiles_obsidian").endswith(theme_manager.TILES_OFF))
        self.assertEqual(ctx.theme.stylesheet("liquid_glass"), plain)
        ctx.theme.set_tile_mode("kaputt")
        self.assertEqual(ctx.theme.tile_mode, "off")
        ctx.theme.set_tile_mode("theme")

    def test_fully_round_tiles_only_where_tiles_are(self):
        ctx = ResetContext()
        ctx.theme.set_tile_shape("round")
        self.assertTrue(ctx.theme.stylesheet("tiles_frost").endswith(theme_manager.TILES_ROUND))
        self.assertNotIn(theme_manager.TILES_ROUND, ctx.theme.stylesheet("pop_basic"))
        ctx.theme.set_tile_mode("on")
        self.assertTrue(ctx.theme.stylesheet("pop_basic").endswith(theme_manager.TILES_ROUND))
        ctx.theme.set_tile_shape("eckig")
        self.assertEqual(ctx.theme.tile_shape, "round")
        ctx.theme.set_tile_shape("theme")
        ctx.theme.set_tile_mode("theme")
        self.assertNotIn(theme_manager.TILES_ROUND, ctx.theme.stylesheet("tiles_frost"))

    def test_every_tile_style_has_its_own_look(self):
        ctx = ResetContext()
        looks, languages = set(), set()
        for name in self.TILED:
            qss = ctx.theme.stylesheet(name)
            tile = next(line for line in qss.splitlines() if line.startswith("#Bar #TaskButton, #Bar #StartButton, #Bar #Trash {"))
            language = qss[qss.index("Designsprache von"):qss.index("Kacheln um jedes Icon")]
            self.assertIn("QSlider::handle", language, name)  # eigene Regler, Knöpfe und Menüs
            self.assertIn("QMenu", language, name)
            looks.add(tile)
            languages.add(language)
        self.assertEqual(len(looks), len(self.TILED))
        self.assertEqual(len(languages), len(self.TILED))

    def test_frost_stays_readable_in_dark_mode(self):
        """Weiße Schrift braucht eine dunkle Tönung, sonst verschwindet sie auf hellen Hintergründen."""
        ctx = ResetContext()
        ctx.theme.set_mode("dark")
        tint = ctx.theme.tint("tiles_frost")
        red, green, blue, alpha = (int(tint[i:i + 2], 16) for i in (1, 3, 5, 7))
        self.assertLess((red + green + blue) / 3, 80)
        self.assertGreater(alpha, 0x80)

    def test_light_mode_rules_never_leak_into_dark_mode(self):
        """In „[popMode=light] A, B“ gälte der Vorsatz nur für A, B bekäme die helle Kachel auch im Dunkel-Modus."""
        for path in (ROOT_PATH / "themes").glob("*.qss"):
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.startswith('[popMode="light"]') or "{" not in line:
                    continue
                for part in line.split("{", 1)[0].split(","):
                    self.assertIn("popMode", part, f"{path.name}: {line[:80]}")

    def test_liquid_has_no_pictures(self):
        """Das Glas entsteht aus dem Hintergrund; gemalte Tropfen gehören nicht dazu."""
        sheet = ResetContext().theme.stylesheet("liquid")
        self.assertNotIn("border-image", sheet)
        self.assertNotIn("themes/liquid/", sheet)

    def test_glass_bends_at_the_rim_and_blurs_inside(self):
        import numpy
        from core import glass
        scene = numpy.zeros((200, 300, 3), numpy.uint8)
        scene[:, ::20] = scene[:, 1::20] = 255
        data = glass.plate(scene, glass.soften(scene, 1), 40, 40, 220, 120, 28, 24, (10, 20, 22), 0.52, 1, False)
        self.assertEqual(data.shape, (120, 220, 4))
        self.assertEqual(data[0, 0, 3], 0)  # runde Ecke
        self.assertEqual(data[60, 110, 3], 255)
        middle, rim = data[60, 60:160, 0].astype(int), data[60, 2:22].astype(int)
        self.assertLess(middle.max() - middle.min(), 12)
        self.assertGreater(rim.max() - rim.min(), 40)
        self.assertGreater(numpy.abs(rim[:, 0] - rim[:, 2]).max(), 10)  # Farbsaum

    def test_glass_spring_overshoots_and_rests(self):
        from core.glass import Spring
        spring = Spring(1, 5, 0.18)
        spring.target = 0.86
        seen = []
        for _ in range(400):
            if not spring.step(16):
                break
            seen.append(spring.value)
        self.assertLess(min(seen), 0.86)
        self.assertEqual(spring.value, 0.86)

    def test_live_glass_keeps_programs_behind_a_window(self):
        """Bewegt sich nur das Hintergrundbild, bleibt ein Programm hinter dem Fenster im Glas stehen."""
        import numpy
        from ui.glass_live import Still, lay_over
        scene = numpy.zeros((40, 60, 4), numpy.uint8)
        still = Still(numpy.full((40, 60, 3), (10, 20, 30), numpy.uint8), 100, 200)
        lay_over(scene, (100, 200), still, (110, 205, 400, 215))
        self.assertEqual(scene[7, 15, :3].tolist(), [30, 20, 10])  # BGR
        self.assertEqual(int(scene[:5].max()), 0)
        self.assertEqual(int(scene[:, :10].max()), 0)

    def test_live_glass_sees_the_game_behind_the_bars(self):
        """Windows-Taste im Vollbild: Im Glas der Leisten liegt das Spiel, nicht der Desktop. Im Spiel selbst ruht alles."""
        from ui.glass_live import look_behind
        Stacked = collections.namedtuple("Stacked", "hwnd rect own app layered", defaults=(False,))
        screen, bar = (0, 0, 1920, 1080), (0, 1000, 1920, 1080)
        game, other = Stacked(7, screen, False, True), Stacked(8, screen, False, True)
        dock, menu = Stacked(1, bar, True, False), Stacked(2, (600, 400, 1300, 990), True, False)
        self.assertEqual(look_behind([menu, dock, game, other], 1, bar), (False, [game]))
        self.assertEqual(look_behind([menu, dock, game, other], 2, menu.rect), (False, [game]))
        self.assertTrue(look_behind([game, dock, other], 1, bar)[0])
        self.assertEqual(look_behind([dock], 1, bar), (False, []))
        small = Stacked(9, (100, 900, 500, 1050), False, True)
        self.assertEqual(look_behind([dock, small, other], 1, bar), (False, [small, other]))
        # Das Overlay von NVIDIA: unsichtbar, bildschirmgroß, kein Programmfenster
        overlay = Stacked(10, screen, False, False, True)
        self.assertEqual(look_behind([dock, overlay, game], 1, bar), (False, [game]))
        glassy = Stacked(11, screen, False, True, True)  # durchscheinendes Programm: Das Spiel dahinter zählt weiter
        self.assertEqual(look_behind([dock, glassy, game], 1, bar), (False, [glassy, game]))

    def test_live_glass_shows_a_game_that_is_a_pixel_too_narrow(self):
        """Geometry Dash: 1 Pixel schmaler auf jeder Seite, und vier andere Fenster hatten die Aufnahmen schon belegt."""
        from ui.glass_live import look_behind, most_wanted
        Stacked = collections.namedtuple("Stacked", "hwnd rect own app layered", defaults=(False,))
        bar, game = (0, 1338, 3440, 1440), Stacked(7, (1, 0, 3439, 1440), False, True)
        behind = Stacked(8, (0, 0, 3440, 1440), False, True)
        self.assertEqual(look_behind([Stacked(1, bar, True, False), game, behind], 1, bar), (False, [game]))
        self.assertTrue(look_behind([game, Stacked(1, bar, True, False)], 1, bar)[0])
        others = [Stacked(20 + number, (0, 0, 1920, 1000), False, True) for number in range(4)]
        self.assertIn(7, most_wanted([*others, game], 4))
        self.assertEqual(len(most_wanted([*others, game], 4)), 4)

    def test_live_glass_blends_see_through_programs(self):
        import numpy
        from ui.glass_live import blend
        under = numpy.full((1, 3, 4), 200, numpy.uint8)
        part = numpy.array([[[0, 0, 0, 0], [50, 50, 50, 255], [50, 50, 50, 128]]], numpy.uint8)
        blend(under, part)
        self.assertEqual(under[0, :, 0].tolist(), [200, 50, 150])

    def test_live_glass_puts_programs_over_the_desktop(self):
        import numpy
        from ui.glass_live import Job, LiveGlass
        Stacked = collections.namedtuple("Stacked", "hwnd rect own app layered", defaults=(False,))

        class Picture:
            def __init__(self, color):
                self.color, self.ready, self.asked = color, True, []

            def read(self, x, y, width, height, _purpose):
                self.asked.append((x, y, width, height))
                return numpy.full((height, width, 4), self.color, numpy.uint8)
        sources = unittest.mock.Mock(desktop=Picture(10))
        job = Job(1, 100, 100, 80, 40, 1.0, (), (), (), 92, 0.82, True)
        program, game = Picture(50), Picture(90)
        part = (Stacked(5, (140, 90, 400, 120), False, True), program)
        scene = LiveGlass._scene(sources, job, None, [part], False, "")
        self.assertEqual((int(scene[5, 60, 0]), int(scene[5, 10, 0]), int(scene[30, 60, 0])), (50, 10, 10))
        self.assertEqual(program.asked, [(140, 100, 40, 20)])
        sources.desktop.asked.clear()
        scene = LiveGlass._scene(sources, job, None, [part, (Stacked(6, (0, 0, 999, 999), False, True), game)], True, "")
        self.assertEqual((int(scene[5, 60, 0]), int(scene[30, 60, 0])), (50, 90))
        self.assertEqual(sources.desktop.asked, [])  # vom Desktop ist nichts zu sehen, also wird er auch nicht gelesen

    def test_live_glass_packs_every_plate_into_its_own_place(self):
        from core.glass_gl import Plate, pack
        plates = [Plate(0, 0, 600, 60, 30, 24, (0, 0, 0), 0.5, False)]
        plates += [Plate(0, 0, 90, 40, 20, 15, (0, 0, 0), 0.5, True) for _ in range(9)]
        spots, wide, high = pack(plates, 1.5)
        self.assertEqual(wide, 600)
        for number, (x, y, w, h) in enumerate(spots):
            self.assertTrue(x + w <= wide and y + h <= high)
            for a, b, c, d in spots[number + 1:]:
                self.assertTrue(x + w <= a or a + c <= x or y + h <= b or b + d <= y)

    def test_live_glass_shows_the_same_as_a_full_repaint(self):
        """Der schnelle Weg tauscht nur das Glas aus; Knöpfe und Texte müssen genauso darüber liegen wie sonst."""
        import numpy
        from core.glass_gl import pack
        from ui.glass_live import LiveGlass
        ctx = ResetContext()
        ctx.config.set("theme", "liquid")
        dock = Dock(ctx, app.primaryScreen(), "bottom")
        dock.set_theme_name("liquid")
        dock.resize(600, 60)
        dock.move(20, 100)
        with unittest.mock.patch.object(LiveGlass, "post"):
            dock.show()
            app.processEvents()
            layer = dock._glass
            layer.settle()
            job = layer._job()
            spots, wide, high = pack(list(job.plates), job.ratio)
            picture = numpy.random.default_rng(1).integers(0, 200, (high, wide, 4), numpy.uint8)
            picture[..., 3] = 255
            image = QImage(picture.data, wide, high, wide * 4, QImage.Format.Format_ARGB32_Premultiplied).copy()

            def shown():
                now = dock.backingStore().paintDevice().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
                return numpy.frombuffer(now.constBits(), numpy.uint8).astype(int)
            before = shown()
            layer.take_live(job, image, spots)
            self.assertFalse(layer._unseen, "der schnelle Weg wurde nicht genommen")
            fast = shown()
            self.assertGreater(numpy.abs(fast - before).mean(), 5)
            dock.repaint()
            self.assertLess(numpy.abs(fast - shown()).mean(), 0.5)
            dock.close()

    def test_glass_gets_denser_over_bright_ground(self):
        import numpy
        from core.glass import readable
        ink, dim, bright = (10, 20, 22), numpy.full((4, 4, 3), 60.0), numpy.full((4, 4, 3), 250.0)
        self.assertEqual(readable(dim, 0.5, ink, 92, 0.82), 0.5)
        self.assertGreater(readable(bright, 0.5, ink, 92, 0.82), 0.6)
        self.assertEqual(readable(bright[:0], 0.5, ink, 92, 0.82), 0.5)

    def test_liquid_glass_comes_and_goes_with_the_theme(self):
        for floating in (False, True):
            ctx = ResetContext()
            ctx.config.set("theme", "liquid")
            with unittest.mock.patch.object(Dock, "floating", lambda _self, on=floating: on):
                dock = Dock(ctx, app.primaryScreen(), "bottom")
                dock.set_theme_name("liquid")
                self.assertIsNotNone(getattr(dock, "_glass", None))
                dock.resize(900, 60)
                image = dock.grab().toImage()
                self.assertEqual(image.pixelColor(0, 0).alpha(), 0, floating)
                self.assertGreater(image.pixelColor(image.width() // 2, 45).alpha(), 200, floating)
                dock.set_theme_name("pop_basic")
                self.assertIsNone(dock._glass)
                dock.close()

    def test_icons_on_bright_active_tiles_are_dark(self):
        ctx = ResetContext()
        for name in ("tiles_obsidian", "tiles_frost", "liquid"):
            self.assertLess(QColor(ctx.theme.meta(name)["quick_on"]).lightness(), 60, name)

    def test_only_the_new_styles_round_the_taskbar_more(self):
        """Windows rundet nur 8 px. Die Kachel-Stile schneiden die Taskbar runder zu, die alten Stile bleiben, wie sie sind."""
        ctx = ResetContext()
        ctx.config.set("theme", "pop_basic")
        dock = Dock(ctx, app.primaryScreen(), "bottom")
        dock.resize(600, 62)
        for name in ("liquid_glass", "pop_basic", "clean", "minimalist"):
            dock.set_theme_name(name)
            dock._round_corners()
            self.assertEqual(dock.corner_radius(), 0, name)
            self.assertTrue(dock.mask().isEmpty(), name)
        for name in self.TILED:
            dock.set_theme_name(name)
            dock._round_corners()
            self.assertGreater(dock.corner_radius(), 8, name)
            self.assertLessEqual(dock.corner_radius(), dock.height() // 2, name)
            self.assertFalse(dock.mask().isEmpty(), name)
            self.assertFalse(dock.mask().contains(QPoint(0, 0)), name)  # die Ecke ist weg, Klicks gehen an Windows
            self.assertTrue(dock.mask().contains(dock.rect().center()), name)
            # Kein eckiger Windows-Blur dahinter: PopWin malt den Hintergrund selbst rund, die Ecke bleibt leer.
            self.assertTrue(dock.paints_backdrop(), name)
            self.assertGreaterEqual(dock.backdrop_color().alpha(), 0xE0, name)
            image = dock.grab().toImage()
            self.assertEqual(image.pixelColor(0, 0).alpha(), 0, name)
            self.assertGreater(image.pixelColor(image.width() // 2, 2).alpha(), 0, name)
        for name in ("liquid_glass", "pop_basic"):
            dock.set_theme_name(name)
            self.assertFalse(dock.paints_backdrop(), name)
        dock.set_theme_name(self.TILED[0])
        ctx.theme.set_tile_shape("round")
        self.assertEqual(dock.corner_radius(), min(dock.height(), dock.width()) // 2)  # „Komplett rund“: halbe Höhe, also eine Pille
        ctx.theme.set_tile_shape("theme")
        dock.close()

    def test_no_square_windows_backdrop_stays_behind_round_styles(self):
        """Weder ein Theme-Wechsel noch eine Taskbar-Einstellung darf Blur oder Windows-Ecken zurückholen,
        sonst bleibt hinter der runden Leiste ein eckiges Rechteck stehen."""
        ctx = ResetContext()
        ctx.config.set("theme", "tiles_graphite")
        dock = Dock(ctx, app.primaryScreen(), "bottom")
        dock.resize(600, 62)
        with unittest.mock.patch.object(win_api, "set_blur") as blur, \
                unittest.mock.patch.object(win_api, "set_rounded") as rounded:
            dock.apply_theme()
            dock._on_config("taskbar.icon_spacing")
            self.assertEqual(blur.call_args.args[1], "none")
            self.assertFalse(rounded.call_args.args[1])
            dock.set_theme_name("liquid_glass")
            dock._on_config("taskbar.icon_spacing")
            self.assertNotEqual(blur.call_args.args[1], "none")  # die alten Stile behalten ihren Blur
        dock.close()


class LightMode(unittest.TestCase):
    def test_every_theme_marks_results_and_menus_for_light_mode(self):
        for name in PRESETS:
            qss = (ROOT_PATH / "themes" / f"{name}.qss").read_text(encoding="utf-8")
            self.assertIn('[popMode="light"] #Results::item:selected', qss if name != "pop_basic" else
                          '[popMode="light"] #Results::item:selected', name)
            self.assertIn('QMenu[popMode="light"]::item:selected', qss, name)

    def test_qt_colors_follow_popwin_not_windows(self):
        ctx = ResetContext()
        window = QuickPanel(ctx, "")
        hints = QGuiApplication.styleHints()
        before = hints.colorScheme()
        self.addCleanup(hints.setColorScheme, before)
        ctx.config.data["mode"] = "light"
        window.apply_theme()
        self.assertEqual(hints.colorScheme(), Qt.ColorScheme.Light)
        ctx.config.data["mode"] = "dark"
        window.apply_theme()
        self.assertEqual(hints.colorScheme(), Qt.ColorScheme.Dark)


class TaskbarFolders(unittest.TestCase):
    def setUp(self):
        pixmap = QPixmap(8, 8)
        pixmap.fill(QColor("teal"))
        patcher = unittest.mock.patch.object(Dock, "_icon", lambda _self, _group, _key=None: QIcon(pixmap))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_fold_keeps_members_together_at_the_first(self):
        from core import taskbar_folders as tf
        folder = {"id": "f1", "members": ["b", "d"]}
        self.assertEqual(tf.fold(["a", "b", "c", "d", "e"], [folder]), ["a", "folder:f1", "b", "d", "c", "e"])
        self.assertEqual(tf.fold(["a", "c"], [folder]), ["a", "c"])  # kein Mitglied da: kein Ordner

    def test_group_add_remove_and_caption(self):
        from core import taskbar_folders as tf
        folders, fid = tf.group([], ["a", "b"], "screen1")
        self.assertEqual(folders[0]["members"], ["a", "b"])
        folders, same = tf.group(folders, ["c", "a"])  # a steckt schon drin: c kommt dazu
        self.assertEqual((same, folders[0]["members"]), (fid, ["a", "b", "c"]))
        folders = tf.remove_members(folders, ["a", "b", "c"])
        self.assertEqual(folders, [])  # leer: weg
        folder = tf.new_folder(["x"], "Spiele")
        self.assertEqual([tf.caption(dict(folder, label=l), 3) for l in tf.LABELS], ["Spiele", "★", "3", ""])
        mine = dict(folder, screen="links")
        self.assertEqual(tf.visible_folders([mine], "rechts", per_monitor=True), [])
        self.assertEqual(tf.visible_folders([mine], "rechts", per_monitor=False), [mine])

    def test_taskbar_hides_members_and_sums_badges(self):
        ctx = ResetContext()
        windows = [types.SimpleNamespace(hwnd=i, title=name, exe=rf"C:\Apps\{name}.exe", pid=10 + i, main_pid=10 + i,
                                         popwin_app="", app_id="", aumid="") for i, name in enumerate(("Aa", "Bb", "Cc"), 1)]
        ctx.windows = lambda: windows
        dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        dock._windows_here = lambda: windows
        dock.refresh(force=True)
        keys = [k for k in dock._buttons if k in ("aa.exe", "bb.exe", "cc.exe")]
        dock.group_keys(keys[:2])
        folder_buttons = [b for b in dock._buttons.values() if isinstance(b, FolderButton)]
        self.assertEqual(len(folder_buttons), 1)
        chip = folder_buttons[0]
        self.assertTrue(all(dock._buttons[k].isHidden() for k in keys[:2]))  # zugeklappt
        shown = [k for k in dock._shown_keys() if k == chip.key or k in keys]
        self.assertEqual(shown, [chip.key, keys[2]])
        dock._buttons[keys[0]].badge_number, dock._buttons[keys[1]].badge_number = 2, 3
        dock._sum_folders()
        self.assertEqual(chip.badge, "5")
        chip.click()  # aufklappen
        self.assertFalse(dock._buttons[keys[0]].isHidden())
        self.assertIsNotNone(dock._buttons[keys[0]].folder_color)
        dock.hide()

    def test_collapsing_never_shows_the_apps_full_size_again(self):
        ctx = ResetContext()
        ctx.config.data["animations"]["enabled"] = True
        windows = [types.SimpleNamespace(hwnd=i, title=name, exe=rf"C:\\Apps\\{name}.exe", pid=10 + i, main_pid=10 + i,
                                         popwin_app="", app_id="", aumid="") for i, name in enumerate(("Aa", "Bb"), 1)]
        ctx.windows = lambda: windows
        dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        dock._windows_here = lambda: windows
        dock.refresh(force=True)
        keys = [k for k in dock._buttons if k in ("aa.exe", "bb.exe", "cc.exe")]
        dock.group_keys(keys)
        fid = ctx.config.get("taskbar.folders")[0]["id"]
        dock.set_folder(fid, collapsed=False)
        seen = []  # (versteckt?, Icon-Größe) jeder App bei jeder Änderung
        for key in keys:
            button = dock._buttons[key]
            original = button.setIconSize
            button.setIconSize = lambda size, b=button, o=original: (seen.append((b.isHidden(), size.width())), o(size))
        with unittest.mock.patch("ui.taskbar.duration_of", return_value=60):
            dock.collapse_folder(fid)
            end = time.monotonic() + 1
            while time.monotonic() < end and not ctx.config.get("taskbar.folders")[0]["collapsed"]:
                QApplication.processEvents()
                time.sleep(0.01)
        size = dock._icon_size()
        self.assertTrue(ctx.config.get("taskbar.folders")[0]["collapsed"])
        shrunk = next(i for i, entry in enumerate(seen) if entry[1] < size)
        self.assertNotIn((False, size), seen[shrunk:])  # einmal kleiner geworden, nie wieder sichtbar in voller Größe
        dock.hide()

    def test_expanding_grows_from_small_without_a_full_size_flash(self):
        ctx = ResetContext()
        ctx.config.data["animations"]["enabled"] = True
        windows = [types.SimpleNamespace(hwnd=i, title=name, exe=rf"C:\\Apps\\{name}.exe", pid=10 + i, main_pid=10 + i,
                                         popwin_app="", app_id="", aumid="") for i, name in enumerate(("Aa", "Bb"), 1)]
        ctx.windows = lambda: windows
        dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        dock._windows_here = lambda: windows
        dock.show()
        dock.refresh(force=True)
        keys = [k for k in dock._buttons if k in ("aa.exe", "bb.exe", "cc.exe")]
        dock.group_keys(keys)
        fid = ctx.config.get("taskbar.folders")[0]["id"]
        from PySide6.QtCore import QTimer
        widths = []
        button = dock._buttons[keys[0]]
        timer = QTimer(interval=5)
        timer.timeout.connect(lambda: widths.append(button.width() if not button.isHidden() else None))
        timer.start()
        with unittest.mock.patch("ui.taskbar.duration_of", return_value=120):
            dock.expand_folder(fid)
            widths.append(button.width() if not button.isHidden() else None)
            end = time.monotonic() + 1
            while time.monotonic() < end and getattr(dock, "_growing_folder", False) is not False:
                QApplication.processEvents()
                time.sleep(0.005)
        timer.stop()
        shown = [w for w in widths if w is not None]
        self.assertLess(shown[0], button.width() / 2)  # beginnt klein, nicht in voller Größe
        self.assertEqual(button.iconSize().width(), dock._icon_size())
        dock.hide()

    def test_holding_over_an_icon_marks_it_as_folder_target(self):
        ctx = ResetContext()
        windows = [types.SimpleNamespace(hwnd=i, title=name, exe=rf"C:\Apps\{name}.exe", pid=10 + i, main_pid=10 + i,
                                         popwin_app="", app_id="", aumid="") for i, name in enumerate(("Aa", "Bb"), 1)]
        ctx.windows = lambda: windows
        dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        dock._windows_here = lambda: windows
        dock.refresh(force=True)
        first, second = [b for k, b in dock._buttons.items() if k in ("aa.exe", "bb.exe", "cc.exe")]
        dock._dragged = first
        slots = {first.key: 0, second.key: 600, "rand": 1200}
        self.assertTrue(dock._fold_check(first, 600, slots))  # genau über der Mitte des zweiten
        dock._fold_ready()
        self.assertEqual(dock._fold_target, second.key)
        self.assertFalse(dock._fold_check(first, 0, slots))  # wieder weg: Umordnen geht weiter
        self.assertIsNone(dock._fold_target)
        dock.hide()

    def test_fold_hint_keeps_the_dragged_icon_in_hand(self):
        ctx = ResetContext()
        windows = [types.SimpleNamespace(hwnd=i, title=name, exe=rf"C:\Apps\{name}.exe", pid=10 + i, main_pid=10 + i,
                                         popwin_app="", app_id="", aumid="") for i, name in enumerate(("Aa", "Bb", "Cc"), 1)]
        ctx.windows = lambda: windows
        dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        dock._windows_here = lambda: windows
        dock.show()
        dock.refresh(force=True)
        QApplication.processEvents()
        first, second, _third = [b for k, b in dock._buttons.items() if k in ("aa.exe", "bb.exe", "cc.exe")]
        grab = first.mapToGlobal(QPoint(0, 0)).x()
        target = second.mapToGlobal(QPoint(0, 0)).x()
        with unittest.mock.patch.object(dock, "_left_held", return_value=True):
            dock.drag_task(first, grab + 5, grab)
            dock.drag_task(first, target, grab)  # genau über dem zweiten Icon halten, ohne weiterzubewegen
            held = first.x()
            dock._fold_ready()  # Rechteck erscheint
            for _ in range(10):
                QApplication.processEvents()
            self.assertEqual(first.x(), held)  # das gezogene Icon bleibt in der Hand
            self.assertEqual(dock._fold_target, second.key)
        self.assertLessEqual(FOLD_HOLD_MS, 300)
        dock.hide()


class LiveViewTest(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()
        self.folder = Path(tempfile.mkdtemp())
        self.minimized = False
        patches = [unittest.mock.patch.object(win_api, "is_window", return_value=True),
                   unittest.mock.patch.object(win_api, "thumbnail_register", return_value=7),
                   unittest.mock.patch.object(win_api, "thumbnail_fill", return_value=(400, 225)),
                   unittest.mock.patch.object(win_api, "thumbnail_source_size", return_value=(1600, 900)),
                   unittest.mock.patch.object(win_api, "thumbnail_unregister"),
                   unittest.mock.patch.object(win_api, "window_exe", return_value=r"C:\Apps\Video.exe"),
                   unittest.mock.patch.object(win_api, "is_minimized", side_effect=lambda _h: self.minimized),
                   unittest.mock.patch.object(win_api, "park_window", side_effect=lambda h: {"hwnd": h, "rect": [0, 0, 9, 9],
                                                                                             "maximized": False}),
                   unittest.mock.patch.object(win_api, "unpark_window"),
                   unittest.mock.patch.object(win_api, "set_zorder"),
                   unittest.mock.patch("core.parking.PARK_FILE", self.folder / "geparkt.json")]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def test_live_view_keeps_ratio_and_parks_instead_of_minimizing(self):
        from core import parking
        from ui.live_view import LiveViews, fit_size
        self.assertEqual(fit_size((1600, 900), 400).height(), 225)
        views = LiveViews(self.ctx)
        self.assertTrue(views.show(42))
        view = views.views[42]
        self.assertEqual((view.width(), view.height()), (400, 225))
        self.minimized = True
        view._check()  # App wurde minimiert: statt dessen geparkt, das Bild läuft weiter
        self.assertTrue(views.is_parked(42))
        self.assertEqual(parking.load(self.folder / "geparkt.json")[0]["hwnd"], 42)
        views.parked[42]["rect"] = [5, 5, 50, 50]  # alter Platz vor dem ersten Parken
        view._check()  # wieder minimiert (z. B. per Alt+Tab hervorgeholt): erneut parken, alten Platz behalten
        self.assertEqual(win_api.park_window.call_count, 2)
        self.assertEqual(views.parked[42]["rect"], [5, 5, 50, 50])
        views.close(42)
        win_api.unpark_window.assert_called_once()
        self.assertEqual(parking.load(self.folder / "geparkt.json"), [])
        self.assertIn("c:\\apps\\video.exe", self.ctx.config.get("live_view.places"))

    def test_live_view_wakes_a_frozen_picture_after_start(self):
        from ui.live_view import LiveViews
        views = LiveViews(self.ctx)
        self.assertTrue(views.show(43))
        win_api.thumbnail_fill.reset_mock()
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:  # die Weck-Timer laufen ab
            QApplication.processEvents()
            time.sleep(0.02)
        rects = {call.args[1] for call in win_api.thumbnail_fill.call_args_list}
        self.assertGreaterEqual(len(rects), 2)  # erst 1 px kleiner, dann richtig: wie Größe ändern
        self.assertGreaterEqual(win_api.thumbnail_register.call_count, 2)  # einmal neu eingehängt
        views.close(43)

    def test_live_view_takes_the_shape_of_the_app(self):
        from ui.live_view import LiveViews
        self.ctx.config.set("live_view.places", {"c:\\apps\\video.exe": [50, 50, 400, 400]})
        views = LiveViews(self.ctx)
        self.assertTrue(views.show(44))
        view = views.views[44]
        self.assertEqual((view.x(), view.width(), view.height()), (50, 400, 225))  # Platz gemerkt, Form von der App
        win_api.thumbnail_source_size.return_value = (1000, 1000)  # App wurde quadratisch (etwa geparkt)
        view._wake()
        self.assertEqual((view.width(), view.height()), (400, 400))
        views.close(44)

    def test_backup_folder_name_has_no_trailing_space(self):
        from core.package_import import _safe_name
        name = _safe_name("4.7.0 Fix: Live-Bild im Spiel + Fenster nach Vollbild")
        self.assertEqual(name, name.strip(" ."))  # Windows schneidet das sonst ab: Ordner nicht gefunden
        self.assertLessEqual(len(name), 40)
        self.assertEqual(_safe_name(" . "), "paket")

    def test_game_input_modes(self):
        from ui.live_view import game_input, game_mode_for
        self.assertEqual(game_input("auto", True), "through")  # Valorant im Match: Klicks gehen ins Spiel
        self.assertEqual(game_input("auto", False), "")  # im Menü mit freier Maus bleibt das Bild bedienbar
        self.assertEqual(game_input("auto_forward", False), "forward")
        self.assertEqual(game_input("auto_forward", True), "through")
        self.assertEqual([game_input(m, False) for m in ("through", "forward", "normal")], ["through", "forward", ""])
        games = {"valorant-win64-shipping.exe": "through"}
        self.assertEqual(game_mode_for(r"C:\Riot\VALORANT-Win64-Shipping.exe", "auto", games), "through")
        self.assertEqual(game_mode_for(r"C:\Spiele\anderes.exe", "auto_forward", games), "auto_forward")
        self.assertEqual(game_mode_for("x.exe", "unsinn", {}), "auto")

    def test_live_view_lets_clicks_through_while_a_game_captures_the_mouse(self):
        from ui.live_view import LiveViews
        captured = [True]
        game = 99
        with unittest.mock.patch.object(win_api, "foreground_window", return_value=game), \
                unittest.mock.patch.object(win_api, "own_window", return_value=False), \
                unittest.mock.patch.object(win_api, "window_monitor", return_value=(0, 0, 1920, 1080)), \
                unittest.mock.patch.object(win_api, "fullscreen_window_on", return_value=True), \
                unittest.mock.patch.object(win_api, "cursor_over_own_window", return_value=False), \
                unittest.mock.patch.object(win_api, "cursor_captured", side_effect=lambda: captured[0]), \
                unittest.mock.patch.object(win_api, "set_click_through") as through, \
                unittest.mock.patch.object(win_api, "set_no_activate") as no_activate, \
                unittest.mock.patch.object(win_api, "forward_click") as forward:
            views = LiveViews(self.ctx)
            views.show(42)
            view = views.views[42]
            view._check()
            self.assertEqual(view.input, "through")
            self.assertEqual(through.call_args.args[1], True)
            captured[0] = False  # zurück im Menü: Maus frei
            views._game_seen = (0.0, views._game_seen[1])
            view._check()
            self.assertEqual(view.input, "")
            self.assertEqual(through.call_args.args[1], False)
            self.ctx.config.set("live_view.game_input", "auto_forward")
            views._game_seen = (0.0, "")
            view._check()
            self.assertEqual(view.input, "forward")
            self.assertEqual(no_activate.call_args.args[1], True)  # Klick ins Bild nimmt dem Spiel nicht den Fokus
            view._skip_release = False
            from PySide6.QtCore import QPointF
            from PySide6.QtGui import QMouseEvent
            center = QPointF(view.width() / 2, view.height() / 2)
            for kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
                event = QMouseEvent(kind, center, view.mapToGlobal(center), Qt.MouseButton.LeftButton,
                                    Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
                (view.mousePressEvent if kind == QEvent.Type.MouseButtonPress else view.mouseReleaseEvent)(event)
            forward.assert_called_once()
            self.assertEqual(forward.call_args.args[0], 42)
            self.assertAlmostEqual(forward.call_args.args[1], 0.5, places=1)
            views.close_all()

    def test_parked_window_keeps_its_maximized_size(self):
        size = win_api.park_size
        if isinstance(size, unittest.mock.Mock):  # unter Linux ist win_api eine Attrappe: Funktion direkt aus der Datei
            source = (Path(__file__).resolve().parents[1] / "core" / "win_api.py").read_text(encoding="utf-8")
            space: dict = {}
            exec(source[source.index("def park_size"):source.index("def park_window")], space)
            size = space["park_size"]
        self.assertEqual(size(True, (100, 100, 900, 700), (0, 40, 1920, 1040)), (1920, 1000))
        self.assertEqual(size(False, (100, 100, 900, 700), (0, 40, 1920, 1040)), (800, 600))
        self.assertEqual(size(True, (100, 100, 900, 700), None), (800, 600))

    def test_park_spot_keeps_a_strip_on_the_rightmost_screen(self):
        spot = getattr(win_api.park_spot, "__wrapped__", None) or win_api.park_spot
        if isinstance(spot, unittest.mock.Mock):  # unter Linux ist win_api eine Attrappe: Funktion direkt aus der Datei
            source = (Path(__file__).resolve().parents[1] / "core" / "win_api.py").read_text(encoding="utf-8")
            code = source[source.index("def park_spot"):source.index("def park_window")]
            space = {"PARK_VISIBLE": 1}
            exec(code, space)
            spot = space["park_spot"]
        self.assertEqual(spot([(0, 0, 1920, 1080), (1920, 200, 3840, 1280)], 50), (3839, 200))
        self.assertEqual(spot([(0, 0, 1920, 1080)], 5000), (1919, 960))
        self.assertEqual(spot([], 30), (None, 30))

    def test_bar_toggles_on_top_with_red_slash(self):
        from ui.live_view import LiveViews
        views = LiveViews(self.ctx)
        views.show(42)
        view = views.views[42]
        view._single_click()
        self.assertTrue(view.bar.isVisible())
        view.bar.pin.click()
        self.assertFalse(view.on_top)
        self.assertFalse(view.bar.pin.on)  # rotes / im Symbol
        self.assertFalse(bool(view.windowFlags() & Qt.WindowType.WindowStaysOnTopHint))
        view.bar.pin.click()
        self.assertTrue(view.on_top)
        views.close_all()


    def test_snap_rect_snaps_to_edges_and_corners(self):
        from PySide6.QtCore import QRect
        from ui.live_view import snap_rect
        area = QRect(0, 0, 1920, 1040)
        self.assertEqual(snap_rect(QRect(5, 500, 400, 225), area).topLeft(), QRect(12, 500, 1, 1).topLeft())
        corner = snap_rect(QRect(1500, 800, 400, 225), area)  # rechts unten: beide Kanten
        self.assertEqual((corner.right(), corner.bottom()), (1919 - 12, 1039 - 12))
        self.assertEqual(snap_rect(QRect(700, 400, 400, 225), area), QRect(700, 400, 400, 225))  # Mitte bleibt

    def test_corners_setting_cycles_and_applies_to_all_views(self):
        from ui.live_view import LiveViews, next_corners
        self.assertEqual([next_corners(k) for k in ("square", "small", "round", "?")], ["small", "round", "square", "round"])
        with unittest.mock.patch.object(win_api, "set_corners", return_value=True) as corners:
            views = LiveViews(self.ctx)
            views.show(42)
            view = views.views[42]
            self.assertEqual(corners.call_args.args[1], "round")
            view.cycle_corners()  # Knopf in der Leiste
            self.assertEqual(self.ctx.config.get("live_view.corners"), "square")
            self.assertEqual(corners.call_args.args[1], "square")
            self.assertEqual(view.bar.corners.kind, "square")
            self.ctx.config.set("live_view.corners", "small")  # aus den Einstellungen
            self.assertEqual(view.corners, "small")
            views.close_all()

    def test_bar_slides_in_on_hover_and_away_after_leaving(self):
        from ui.live_view import BAR_HIDE_MS, BAR_POLL_MS, LiveViews
        self.ctx.config.set("animations", {"enabled": False})
        views = LiveViews(self.ctx)
        views.show(42)
        view = views.views[42]
        cursor = {"pos": view.geometry().center()}
        with unittest.mock.patch("ui.live_view.QCursor.pos", side_effect=lambda: cursor["pos"]):
            view.enterEvent(None)
            self.assertTrue(view.bar.shown)
            self.assertLess(view.bar.geometry().bottom(), view.geometry().top())  # über dem Bild
            for _ in range(BAR_HIDE_MS // BAR_POLL_MS + 2):  # Maus bleibt: Leiste bleibt
                view.bar._follow_mouse()
            self.assertTrue(view.bar.isVisible())
            cursor["pos"] = view.geometry().bottomRight() + QPoint(300, 300)
            for _ in range(BAR_HIDE_MS // BAR_POLL_MS + 2):
                view.bar._follow_mouse()
            self.assertFalse(view.bar.isVisible())
        views.close_all()

    def test_grip_marks_the_edge_under_the_mouse(self):
        from ui.live_view import LiveViews
        self.ctx.config.set("animations", {"enabled": False})
        views = LiveViews(self.ctx)
        views.show(42)
        view = views.views[42]
        self.assertEqual(view._edge(QPoint(view.width() - 2, view.height() - 2)), "corner")
        self.assertEqual(view._edge(QPoint(2, view.height() - 2)), "corner_left")
        self.assertEqual(view._edge(QPoint(view.width() - 15, view.height() - 28)), "corner")  # knapp daneben zählt
        self.assertEqual(view._edge(QPoint(view.width() - 15, 100)), "right")
        self.assertEqual(view._edge(QPoint(200, 100)), "")  # Mitte: verschieben
        grip = view.grip
        grip.show_for("corner")
        self.assertTrue(grip.isVisible())
        corner = view.frameGeometry().bottomRight()
        self.assertTrue(grip.geometry().contains(corner))  # sitzt an der Ecke ...
        self.assertGreater(grip.geometry().right(), corner.x())  # ... und ragt außen heraus
        grip.show_for("left")  # andere Stelle: alte zurück, neue heraus
        self.assertEqual(grip.edge, "left")
        self.assertLess(grip.geometry().right(), view.frameGeometry().left())
        grip.show_for("")  # Maus weg vom Rand
        self.assertFalse(view.grip.isVisible())
        views.close_all()

    def test_anchor_zone_and_tuck_math(self):
        from PySide6.QtCore import QRect, QSize
        from ui.live_view import anchor_of, anchor_rect, next_corner, tuck_side, tucked_rect, zone_at
        area, size = QRect(0, 40, 1920, 1000), QSize(400, 225)
        self.assertEqual(anchor_rect("bottom_right", size, area, 8), QRect(1512, 807, 400, 225))
        self.assertEqual(anchor_rect("top_left", size, area, 0).topLeft(), QPoint(0, 40))
        self.assertEqual(anchor_rect("top", size, area, 8).x(), 760)  # Rand-Mitte: waagerecht mittig
        self.assertEqual(zone_at(QPoint(1900, 1030), area), "bottom_right")
        self.assertEqual(zone_at(QPoint(960, 50), area), "top")
        self.assertEqual(zone_at(QPoint(960, 540), area), "")  # Mitte bleibt frei
        self.assertEqual(anchor_of(QRect(1512, 807, 400, 225), area, 8), "bottom_right")
        self.assertEqual(anchor_of(QRect(700, 807, 400, 225), area, 8), "")
        self.assertEqual(tuck_side(QRect(-250, 300, 400, 225), area), "left")
        self.assertEqual(tuck_side(QRect(-100, 300, 400, 225), area), "")
        self.assertEqual(tucked_rect(QRect(-250, 300, 400, 225), area, "left").x(), -400 + 14)
        self.assertEqual(next_corner("bottom_right"), "bottom_left")
        self.assertEqual(next_corner(""), "bottom_right")

    def _live(self):
        from ui.live_view import LiveViews
        self.ctx.config.set("animations", {"enabled": False})
        views = LiveViews(self.ctx)
        views.show(42)
        view = views.views[42]
        area = view.screen().availableGeometry()
        view.setGeometry(area.center().x() - 160, area.center().y() - 90, 320, 180)
        return views, view, area

    def _drag(self, view, start, end, press=None):
        from PySide6.QtGui import QMouseEvent
        left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
        local = lambda p: QPointF(view.mapFromGlobal(p))
        with unittest.mock.patch("ui.live_view.QCursor.pos", return_value=end), \
                unittest.mock.patch("ui.live_view.QGuiApplication.screenAt", return_value=view.screen()):
            view.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, local(press or start), QPointF(press or start),
                                             left, left, Qt.KeyboardModifier.NoModifier))
            for step in (0.3, 0.7, 1.0):
                point = start + (end - start) * step
                view.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, local(point), QPointF(point), none, left,
                                                Qt.KeyboardModifier.NoModifier))
            view.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, local(end), QPointF(end), left, none,
                                               Qt.KeyboardModifier.NoModifier))

    def test_drop_on_zone_anchors_and_resizing_keeps_the_corner(self):
        from ui.live_view import anchor_rect
        views, view, area = self._live()
        self._drag(view, view.geometry().center(), QPoint(area.right() - 10, area.bottom() - 10))
        self.assertEqual(view.anchor, "bottom_right")
        self.assertEqual(view.geometry(), anchor_rect("bottom_right", view.size(), area, 8))
        corner = view.geometry().bottomRight()
        view._resize_by(view.geometry(), "corner_tl", QPoint(-80, -45))  # oben links größer ziehen
        self.assertGreater(view.width(), 320)
        self.assertEqual(view.geometry().bottomRight(), corner)  # die Ecke bleibt stehen
        self.ctx.config.set("live_view.gap", 0)  # bündig
        self.assertEqual(view.geometry().bottomRight(), area.bottomRight())
        views.close_all()

    def test_only_the_zone_under_the_mouse_is_previewed(self):
        from PySide6.QtCore import QRectF
        from ui.live_view import anchor_rect
        views, view, area = self._live()
        zones = view.zones
        zones.show_on(area, view.size(), 8, "bottom_right")
        self.assertTrue(zones.isVisible())
        self.assertEqual(zones.shown_rect, QRectF(anchor_rect("bottom_right", view.size(), area, 8)
                                                  .translated(-area.topLeft())))
        zones.show_on(area, view.size(), 8, "top_left")  # anderer Bereich: nur dessen Vorschau
        self.assertEqual((zones.hot, zones.shown_rect.topLeft()), ("top_left", QPointF(8, 8)))
        zones.show_on(area, view.size(), 8, "")  # freie Mitte: nichts
        self.assertFalse(zones.isVisible())
        views.close_all()

    def test_anchored_view_holds_until_dragged_further_and_is_remembered(self):
        views, view, area = self._live()
        view.anchor_to("top_left", view.screen())
        before = view.geometry()
        center = before.center()
        self._drag(view, center, center + QPoint(10, 5))  # nur ein bisschen: bleibt
        self.assertEqual((view.anchor, view.geometry()), ("top_left", before))
        self.ctx.config.set("live_view.zones", False)  # frei ablegen, ohne Zielfeld
        self._drag(view, center, center + QPoint(80, 60))  # weiter gezogen: löst sich und folgt der Maus
        self.assertEqual(view.anchor, "")
        self.assertEqual(view.geometry().topLeft(), before.topLeft() + QPoint(80, 60))
        view.anchor_to("top_left", view.screen())
        views.close(42)
        place = self.ctx.config.get("live_view.places")["c:\\apps\\video.exe"]
        self.assertEqual(place["anchor"], "top_left")
        views.show(42)
        self.assertEqual(views.views[42].anchor, "top_left")  # nach dem Neustart wieder verankert
        views.close_all()

    def test_pushed_over_the_edge_tucks_and_hover_brings_it_back(self):
        views, view, area = self._live()
        # Nur ein Bildschirm: Steht links daneben ein weiterer Monitor, läge die Mitte des Bilds nach dem Verschieben
        # schon dort, und view.screen() wäre der linke Monitor.
        screen = view.screen()
        alone = lambda point: screen if screen.geometry().contains(point) else None
        with unittest.mock.patch("ui.live_view.QGuiApplication.screenAt", side_effect=alone), \
                unittest.mock.patch.object(view, "screen", return_value=screen):
            view.move(area.left() - 220, area.center().y())
            view._drop("", view.geometry().center())
            self.assertEqual(view.tucked, "left")
            self.assertEqual(view.geometry().right(), area.left() + 14 - 1)  # nur ein Streifen sichtbar
            self.assertEqual(view._edge(QPoint(view.width() - 5, 50)), "")  # Streifen verschiebt nur
            view.enterEvent(None)
            self.assertEqual(view.x(), area.left() + 8)
            with unittest.mock.patch("ui.live_view.QCursor.pos", return_value=QPoint(area.right(), area.bottom())):
                view._maybe_fold()
            self.assertEqual(view.geometry().right(), area.left() + 14 - 1)
        views.close_all()

    def test_shortcut_moves_the_view_to_the_next_corner(self):
        views, view, area = self._live()
        view.anchor_to("bottom_right", view.screen())
        views.next_corner()
        self.assertEqual(view.anchor, "bottom_left")
        self.assertEqual(view.x(), area.left() + 8)
        views.next_screen()  # nur ein Bildschirm: bleibt
        self.assertEqual(view.anchor, "bottom_left")
        views.close_all()

    def test_gear_in_bar_opens_live_view_settings(self):
        from ui.live_view import LiveViews
        self.ctx.open_settings_at = unittest.mock.Mock()
        views = LiveViews(self.ctx)
        views.show(42)
        views.views[42].open_settings()
        self.ctx.open_settings_at.assert_called_once_with("Live-Bild")
        views.close_all()

    def test_front_app_dims_the_view_or_hides_it(self):
        from ui.live_view import LiveViews
        self.ctx.config.set("animations", {"enabled": False})
        front = {"hwnd": 0}
        with unittest.mock.patch.object(win_api, "foreground_window", side_effect=lambda: front["hwnd"]):
            views = LiveViews(self.ctx)
            views.show(42)
            view = views.views[42]
            front["hwnd"] = 42  # Doppelklick: echte App vorne
            view._check()
            self.assertTrue(view.veil.isVisible())
            self.assertTrue(view.isVisible())
            front["hwnd"] = 7  # weggeklickt
            view._check()
            self.assertFalse(view.veil.isVisible())
            self.ctx.config.set("live_view.when_front", "hide")
            front["hwnd"] = 42
            view._check()
            self.assertFalse(view.isVisible())
            front["hwnd"] = 7
            view._check()
            self.assertTrue(view.isVisible())
            views.close_all()


class TaskbarIcons(unittest.TestCase):
    """Welches Icon ein Fenster bekommt, in der Reihenfolge der Windows-Taskleiste."""

    def setUp(self):
        self.ctx = ResetContext()
        self.ctx.windows = lambda: []
        self.dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")
        self.asked = []

    def tearDown(self):
        self.dock.hide()

    def icon(self, target):
        self.asked.append(target)
        return self.marker if target == self.hit else QIcon()

    def resolve(self, group, hit, window_icon=False, generic=False):
        self.hit = hit
        pixmap = QPixmap(8, 8)
        pixmap.fill(QColor("red"))
        self.marker = QIcon(pixmap)
        with unittest.mock.patch("ui.taskbar.icon_for_target", side_effect=self.icon), \
                unittest.mock.patch.object(Dock, "_window_icon", return_value=self.marker if window_icon else QIcon()) as from_window, \
                unittest.mock.patch.object(win_api, "has_generic_icon", return_value=generic):
            icon = self.dock._icon(group)
        return icon, from_window

    def test_app_id_beats_the_exe(self):
        window = win_api.WindowInfo(1, "Rechner", r"C:\Apps\CalculatorApp.exe", 4, aumid="Microsoft.WindowsCalculator_8wekyb3d8bbwe!App")
        icon, _ = self.resolve({"target": window.exe, "name": "", "windows": [window]}, "shell:AppsFolder\\" + window.aumid)
        self.assertIs(icon, self.marker)
        self.assertEqual(self.asked, ["shell:AppsFolder\\" + window.aumid])

    def test_java_shows_the_game_icon(self):
        window = win_api.WindowInfo(1, "Minecraft", r"C:\Java\bin\javaw.exe", 4)
        icon, _ = self.resolve({"target": window.exe, "name": "", "windows": [window]}, window.exe, window_icon=True)
        self.assertIs(icon, self.marker)
        self.assertEqual(self.asked, [])  # das Java-Icon wurde gar nicht erst gefragt

    def test_generic_exe_falls_back_to_the_window(self):
        window = win_api.WindowInfo(1, "Tool", r"C:\x\tool.exe", 4)
        icon, _ = self.resolve({"target": window.exe, "name": "", "windows": [window]}, "", window_icon=True, generic=True)
        self.assertIs(icon, self.marker)

    def test_pinned_keeps_the_shortcut_icon(self):
        window = win_api.WindowInfo(1, "Minecraft", r"C:\Java\bin\javaw.exe", 4)
        icon, from_window = self.resolve({"target": r"C:\x\Minecraft.lnk", "name": "Minecraft", "windows": [window], "pinned": True},
                                         r"C:\x\Minecraft.lnk", window_icon=True)
        self.assertIs(icon, self.marker)
        from_window.assert_not_called()

    def test_unknown_icon_never_waits_for_windows(self):
        """Das Icon holt der Icon-Thread; die Taskbar zeigt bis dahin einen Platzhalter statt eines falschen Icons."""
        from ui.taskbar import TaskButton
        window = win_api.WindowInfo(1, "Rechner", r"C:\Apps\CalculatorApp.exe", 4, aumid="Microsoft.WindowsCalculator_8wekyb3d8bbwe!App")
        group = {"target": window.exe, "name": "", "windows": [window]}
        pixmap = QPixmap(8, 8)
        pixmap.fill(QColor("red"))
        marker = QIcon(pixmap)
        requests = []
        with unittest.mock.patch("ui.taskbar.icon_later", side_effect=lambda target, use: requests.append((target, use))), \
                unittest.mock.patch("ui.taskbar.icon_for_target") as waits, \
                unittest.mock.patch.object(Dock, "_window_icon", return_value=marker) as from_window:
            icon = self.dock._icon(group, "rechner")
        waits.assert_not_called()
        from_window.assert_not_called()  # kein Zwischen-Icon, das gleich wieder wechselt
        self.assertEqual([target for target, _use in requests], ["shell:AppsFolder\\" + window.aumid])
        self.assertFalse(icon.isNull())
        button = TaskButton(self.dock, "rechner")
        self.dock._buttons["rechner"] = button
        with unittest.mock.patch("ui.taskbar.icon_later", return_value=marker):
            requests[0][1](marker)  # Windows hat geliefert
        self.assertEqual(button.icon().cacheKey(), marker.cacheKey())

    def test_nothing_found_gives_the_app_glyph(self):
        window = win_api.WindowInfo(1, "?", "", 4)
        icon, _ = self.resolve({"target": "", "name": "", "windows": [window]}, "never")
        self.assertFalse(icon.isNull())

    @unittest.skipUnless(sys.platform == "win32", "liest echte Icon-Ressourcen über Windows")
    def test_generic_icon_is_recognised(self):
        with tempfile.TemporaryDirectory() as folder:
            bare = Path(folder) / "ohne_icon.exe"
            bare.write_bytes(b"MZ")  # keine Icon-Ressource: Windows zeigt das Standardsymbol
            self.assertTrue(win_api.has_generic_icon(str(bare)))
        self.assertFalse(win_api.has_generic_icon(r"C:\Windows\explorer.exe"))


class WebApps(unittest.TestCase):
    ID = "15EF7777.Crunchyroll_mgdgtskya6f22!App"
    EDGE = r"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe"

    def _dock(self, pins=()):
        ctx = ResetContext()
        ctx.config.set("taskbar.pinned", list(pins))
        ctx.windows = lambda: [win_api.WindowInfo(5, "Crunchyroll - Watch", self.EDGE, 4, 0, "", self.ID), win_api.WindowInfo(6, "Google", self.EDGE, 4)]
        dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        dock.refresh(True)
        return dock

    @staticmethod
    def _api():
        """Die echten Funktionen; unter Linux ist win_api eine Attrappe, dann direkt aus der Datei."""
        if not isinstance(win_api.web_app_id, unittest.mock.Mock):
            return win_api
        source = (Path(__file__).resolve().parents[1] / "core" / "win_api.py").read_text(encoding="utf-8")
        space: dict = {"os": os}
        exec(source[source.index("BROWSERS = ("):source.index("_propsys_mods")], space)
        exec(source[source.index("def web_app_id"):source.index("# Programme, die fremden Code")], space)
        return types.SimpleNamespace(**space)

    def test_only_real_web_apps_count(self):
        api = self._api()
        self.assertTrue(api.is_web_app_id(self.ID))
        self.assertTrue(api.is_web_app_id("MSEdge._crx_hjlhbeff"))
        self.assertFalse(api.is_web_app_id("MSEdge"))
        self.assertFalse(api.is_web_app_id("Chrome.UserData.Default"))

    def test_only_browsers_make_web_apps(self):
        api = self._api()
        self.assertEqual(api.web_app_id(r"C:\x\notepad.exe", self.ID), "")
        self.assertEqual(api.web_app_id(self.EDGE, self.ID), self.ID)
        self.assertEqual(api.web_app_id(self.EDGE, "MSEdge"), "")


    def test_names(self):
        self.assertEqual(web_app_name(self.ID, "egal"), "Crunchyroll")
        self.assertEqual(web_app_name("MSEdge._crx_abc", "YouTube - Startseite"), "YouTube")

    def test_web_app_sits_apart_from_the_browser(self):
        dock = self._dock()
        self.assertEqual(sorted(dock._buttons), ["msedge.exe", f"webapp:{self.ID.lower()}"])
        button = dock._buttons[f"webapp:{self.ID.lower()}"]
        self.assertEqual(button.target, f"shell:AppsFolder\\{self.ID}")
        self.assertEqual(button.display_name(), "Crunchyroll")
        self.assertEqual(len(dock._buttons["msedge.exe"].windows), 1)

    def test_web_app_lands_on_its_pin(self):
        dock = self._dock([{"name": "Crunchyroll", "target": r"C:\\x\\Crunchyroll.lnk"}])
        self.assertEqual(sorted(dock._buttons), ["crunchyroll.lnk", "msedge.exe"])
        self.assertEqual(len(dock._buttons["crunchyroll.lnk"].windows), 1)


class FullscreenGaming(unittest.TestCase):
    """Win-Taste, Zurück ins Spiel, Arbeitsbereich und Maus-Hook, solange ein Vollbild läuft."""

    def setUp(self):
        self.ctx = ResetContext()
        self.dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")
        self.dock.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.dock._registered = True
        self.dock._fullscreen = True
        self.dock._on_top = False
        self.addCleanup(self.dock.hide)

    def test_win_key_slides_the_bar_in_like_the_home_menu(self):
        with unittest.mock.patch.object(win_api, "set_zorder") as order, unittest.mock.patch.object(self.dock, "_fade_in") as fade:
            self.dock.peek()
        fade.assert_called_once()
        self.assertEqual(order.call_args[0][1], win_api.HWND_TOPMOST)
        self.assertTrue(self.dock._on_top)
        self.assertGreater(self.dock._hide_at, time.monotonic())  # Auto-Hide nimmt sie nicht gleich wieder weg

    def test_bar_is_see_through_before_it_comes_forward(self):
        seen = []
        with unittest.mock.patch.object(win_api, "set_zorder", side_effect=lambda hwnd, after: seen.append(self.dock.windowOpacity())):
            self.dock.peek()
        self.assertEqual(seen, [0.0])  # kein Aufblitzen über dem Spiel
        self.assertEqual(self.dock.animator.duration(), base.QUICK_MS)

    def test_back_into_the_game_glides_out_quickly(self):
        self.dock.show()
        self.dock._on_top = True
        with unittest.mock.patch.object(win_api, "set_zorder") as order,                 unittest.mock.patch.object(self.dock, "_keeps_open", return_value=False):
            self.dock._place_in_z()
            self.assertTrue(self.dock.animator.closing)
            self.assertEqual(self.dock.animator.duration(), base.QUICK_MS)
            order.assert_not_called()  # erst nach dem Hinausgleiten hinter das Spiel
            self.dock.animator._animation.stop()
            self.dock.animator._done()
        self.assertEqual(order.call_args[0][1], win_api.HWND_BOTTOM)
        self.assertTrue(self.dock.isVisible())  # bleibt für die Zeit nach dem Spiel
        self.assertEqual(self.dock.windowOpacity(), 1.0)

    def test_called_back_while_gliding_out_stays_in_front(self):
        self.dock.show()
        self.dock._on_top = True
        with unittest.mock.patch.object(win_api, "set_zorder") as order,                 unittest.mock.patch.object(self.dock, "_keeps_open", return_value=False):
            self.dock._place_in_z()
            self.dock.peek()
            self.dock.animator._done()  # die alte Ausblendung meldet sich nicht mehr
        self.assertNotIn(win_api.HWND_BOTTOM, [call[0][1] for call in order.call_args_list])

    def test_home_menu_is_quick_in_a_game_and_normal_otherwise(self):
        self.ctx.bars = [self.dock]
        self.ctx.config.set("start_menu.win_key", "home")
        with unittest.mock.patch.object(self.ctx, "_home_dock", return_value=self.dock),                 unittest.mock.patch.object(self.dock, "show_then"), unittest.mock.patch.object(self.dock, "peek"):
            self.ctx._on_win_key()
            self.assertEqual(self.ctx.start_menu.animator.length, base.QUICK_MS)
            self.dock._fullscreen = False
            self.ctx._on_win_key()
            self.assertEqual(self.ctx.start_menu.animator.length, 0)

    def test_bars_come_right_after_the_home_menu(self):
        self.ctx.bars = [self.dock]
        self.ctx.config.set("start_menu.win_key", "home")
        order = []
        with unittest.mock.patch.object(self.ctx, "_home_dock", return_value=self.dock),                 unittest.mock.patch.object(self.dock, "show_then", side_effect=lambda action: order.append("menu")),                 unittest.mock.patch.object(self.dock, "peek", side_effect=lambda: order.append("bar")):
            self.ctx._on_win_key()
        self.assertEqual(order, ["menu", "bar"])  # Menü und Leisten starten gemeinsam

    def test_menu_and_bars_leave_together_when_clicking_into_the_game(self):
        bar = unittest.mock.MagicMock()
        self.ctx.bars = [bar]
        with unittest.mock.patch.object(self.ctx.start_menu, "dismiss") as dismiss:
            self.ctx.start_menu._deactivated()
        dismiss.assert_called_once()
        bar.release_if_game_in_front.assert_called_once()

    def test_closing_a_menu_asks_the_fullscreen_watch(self):
        with unittest.mock.patch.object(self.ctx.fullscreen, "focus_returned") as returned:
            self.dock.release_if_game_in_front()
        returned.assert_called_once()

    def test_release_only_when_the_game_has_focus(self):
        monitor = native_rect(self.dock.bar_screen)
        self.ctx.fullscreen._screens[monitor] = fullscreen.Screen(1234)
        seen = []
        self.ctx.fullscreen.game_focused.connect(seen.append)
        with unittest.mock.patch.object(self.ctx.fullscreen, "refresh"):
            with unittest.mock.patch.object(win_api, "foreground_window", return_value=5678):
                self.ctx.fullscreen.focus_returned()
            self.assertEqual(seen, [])
            with unittest.mock.patch.object(win_api, "foreground_window", return_value=1234):
                self.ctx.fullscreen.focus_returned()
        self.assertEqual(seen, [monitor])

    def test_peek_without_fullscreen_does_not_animate(self):
        self.dock._fullscreen = False
        self.dock._on_top = True
        with unittest.mock.patch.object(self.dock, "_fade_in") as fade:
            self.dock.peek()
        fade.assert_not_called()

    def test_click_into_the_game_releases_the_bar_at_once(self):
        self.dock._on_top = True
        self.dock._peek_until = time.monotonic() + 10  # mitten im Hereinschauen
        self.ctx.bars = [self.dock]
        with unittest.mock.patch.object(win_api, "set_zorder") as order, \
                unittest.mock.patch.object(self.dock, "_keeps_open", return_value=False):
            self.ctx._game_focused_on(native_rect(self.dock.bar_screen))
        self.assertEqual(order.call_args[0][1], win_api.HWND_BOTTOM)
        self.assertFalse(self.dock._on_top)
        self.assertEqual(self.dock._peek_until, 0.0)

    def test_auto_hide_bar_leaves_when_the_game_gets_focus(self):
        self.dock._revealed = True
        self.ctx.bars = [self.dock]
        with unittest.mock.patch.object(self.dock, "auto_hides", return_value=True), \
                unittest.mock.patch.object(self.dock.animator, "leave") as leave:
            self.ctx._game_focused_on(native_rect(self.dock.bar_screen))
        leave.assert_called_once()
        self.assertFalse(self.dock._revealed)

    def test_with_the_watch_the_bar_leaves_focus_changes_to_it(self):
        with unittest.mock.patch.object(self.dock, "_check_fullscreen") as check, \
                unittest.mock.patch.object(self.dock, "release_to_game") as release:
            self.dock._on_foreground(1234)
        check.assert_not_called()  # ein einziger Wächter für alle Leisten, nicht jede für sich
        release.assert_not_called()

    def test_closing_menu_no_longer_holds_the_bar(self):
        panel = unittest.mock.MagicMock()
        panel.isVisible.return_value = True
        panel.animator.closing = True
        topbar = TopBar(self.ctx, QGuiApplication.primaryScreen(), "top")
        with unittest.mock.patch.object(base.PopupPanel, "_open_panel", panel):
            self.assertFalse(topbar._keeps_open())
            panel.animator.closing = False
            self.assertTrue(topbar._keeps_open())
        menu = unittest.mock.MagicMock(anchor=self.dock.start)
        menu.isVisible.return_value = True
        menu.animator.closing = True
        with unittest.mock.patch.object(self.ctx, "start_menu", menu):
            self.assertFalse(self.dock._keeps_open())  # Home-Menü blendet nach dem Klick ins Spiel gerade aus
            menu.animator.closing = False
            self.assertTrue(self.dock._keeps_open())

    def test_fullscreen_only_changes_the_order_never_the_space(self):
        self.dock._rect = (0, 1000, 1920, 1080)  # Platz schon genommen, wie die Windows-Taskleiste
        self.dock._reposition_later = False
        with unittest.mock.patch.object(win_api, "appbar_set_pos") as place, \
                unittest.mock.patch.object(win_api, "set_zorder"):
            for state in (True, False, True, False, True):  # Spiel vorn, Alt+Tab, zurück ...
                self.dock.apply_fullscreen_state(state)
                self.assertEqual(self.dock._on_top, not state)
        place.assert_not_called()  # kein Fenster wird je verschoben, nichts schaukelt sich auf

    def test_popwin_start_over_a_game_takes_no_space_yet(self):
        self.dock._rect = None  # erstes Andocken, etwa beim (Neu-)Start von PopWin mitten in Valorant
        with unittest.mock.patch.object(win_api, "appbar_set_pos", return_value=(0, 1000, 1920, 1080)) as place:
            self.dock.reposition()
            place.assert_not_called()
            self.assertIsNotNone(self.dock._area)  # steht trotzdem schon an ihrem Rand
            self.assertTrue(self.dock._reposition_later)
            with unittest.mock.patch.object(self.ctx.fullscreen, "is_fullscreen", return_value=False):
                self.dock._check_fullscreen()  # Spiel zu: jetzt erst Platz nehmen
            place.assert_called_once()

    def test_docking_checks_for_a_game_first(self):
        dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")
        dock.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.addCleanup(dock.undock)
        with unittest.mock.patch.object(self.ctx.fullscreen, "is_fullscreen", return_value=True), \
                unittest.mock.patch.object(win_api, "appbar_set_pos") as place:
            dock.dock()
        place.assert_not_called()
        self.assertTrue(dock._fullscreen)

    def test_docking_without_a_game_takes_its_space(self):
        dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")
        dock.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.addCleanup(dock.undock)
        with unittest.mock.patch.object(self.ctx.fullscreen, "is_fullscreen", return_value=False), \
                unittest.mock.patch.object(win_api, "appbar_set_pos", return_value=(0, 1000, 1920, 1080)) as place:
            dock.dock()
        place.assert_called()

    def test_game_focus_pauses_the_mouse_hook(self):
        hooks = unittest.mock.MagicMock()
        self.ctx.hooks = hooks
        with unittest.mock.patch.object(win_api, "is_fullscreen_window", return_value=True):
            self.ctx._on_foreground(1234)
        hooks.pause_mouse.assert_called_with(True)
        with unittest.mock.patch.object(win_api, "is_fullscreen_window", return_value=False):
            self.ctx._on_foreground(5678)
        hooks.pause_mouse.assert_called_with(False)
        self.ctx.hooks = None

    def test_monitor_change_waits_for_the_game_to_end(self):
        with unittest.mock.patch.object(win_api, "foreground_is_fullscreen", return_value=True), \
                unittest.mock.patch.object(self.ctx, "rebuild_bars") as rebuild:
            self.ctx._screens_settled()
        rebuild.assert_not_called()
        self.assertTrue(self.ctx._screens_timer.isActive())
        self.ctx._screens_timer.stop()
        with unittest.mock.patch.object(win_api, "foreground_is_fullscreen", return_value=False), \
                unittest.mock.patch.object(self.ctx, "rebuild_bars") as rebuild:
            self.ctx._screens_settled()
        rebuild.assert_called_once_with(recreate=True)


class AnimatorNoFlash(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()
        self.window = QWidget()
        self.window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.window.show()
        self.addCleanup(self.window.hide)
        self.animator = WindowAnimator(self.ctx, self.window)

    def test_enter_is_see_through_right_away(self):
        self.window.setWindowOpacity(1.0)
        self.animator.enter(1.0, slide=8)
        self.assertEqual(self.window.windowOpacity(), 0.0)

    def test_quick_length_counts_only_once(self):
        self.animator.enter(1.0, length=90)
        self.assertEqual(self.animator.duration(), 90)
        self.animator.leave()
        self.assertEqual(self.animator.duration(), round(220 * self.animator.scale))  # danach wieder die normale Länge

    def test_leave_without_hiding_puts_away_first(self):
        self.ctx.config.data["animations"]["enabled"] = False
        seen = []
        self.window.setWindowOpacity(0.0)
        self.animator._target = 1.0
        self.animator.leave(lambda: seen.append(self.window.windowOpacity()), hide=False)
        self.assertEqual(seen, [0.0])  # noch unsichtbar, während es weggelegt wird
        self.assertTrue(self.window.isVisible())
        self.assertEqual(self.window.windowOpacity(), 1.0)


class MouseHookPause(unittest.TestCase):
    """Nur die Logik: Kein echter Hook wird gesetzt, keine Meldung erreicht Windows."""

    def setUp(self):
        self.hooks = ShellHooks("alt+space", True, False, True)

    def test_pause_posts_only_on_change(self):
        self.hooks._thread_id = 42
        with unittest.mock.patch.object(win_api.user32, "PostThreadMessageW") as post:
            self.hooks.pause_mouse(True)
            self.hooks.pause_mouse(True)
            self.hooks.pause_mouse(False)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(post.call_args_list[0][0][2], 1)

    def test_pause_before_start_only_remembers(self):
        with unittest.mock.patch.object(win_api.user32, "PostThreadMessageW") as post:
            self.hooks.pause_mouse(True)
        post.assert_not_called()
        self.assertTrue(self.hooks.mouse_paused)

    def test_unhook_and_hook_again(self):
        with unittest.mock.patch.object(win_api.user32, "SetWindowsHookExW", return_value=7) as hook, \
                unittest.mock.patch.object(win_api.user32, "UnhookWindowsHookEx") as unhook:
            self.hooks._set_mouse_hook(True)
            self.hooks._set_mouse_hook(True)  # kein zweiter Hook
            hook.assert_called_once()
            self.hooks._swallow_up = True
            self.hooks._set_mouse_hook(False)
            unhook.assert_called_once_with(7)
        self.assertIsNone(self.hooks._mouse_hook)
        self.assertFalse(self.hooks._swallow_up)


class WinKeyInFullscreen(unittest.TestCase):
    def _bar(self):
        ctx = ResetContext()
        ctx.config.data["animations"]["enabled"] = False  # ohne Animation liegt die Leiste sofort wieder hinter dem Spiel
        dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        dock._fullscreen = True
        dock._on_top = False
        return dock

    def test_peek_brings_the_bar_forward_and_lets_it_go_again(self):
        dock = self._bar()
        with unittest.mock.patch.object(win_api, "set_zorder") as order:
            dock.peek()
            self.assertEqual(order.call_args[0][1], win_api.HWND_TOPMOST)
            dock._peek_until = time.monotonic() - 1
            with unittest.mock.patch.object(dock, "_keeps_open", return_value=False):
                dock._place_in_z()
            self.assertEqual(order.call_args[0][1], win_api.HWND_BOTTOM)
        dock.hide()

    def test_open_home_menu_keeps_it_forward(self):
        dock = self._bar()
        with unittest.mock.patch.object(win_api, "set_zorder") as order:
            dock.peek()
            dock._peek_until = time.monotonic() - 1
            with unittest.mock.patch.object(dock, "_keeps_open", return_value=True):
                dock._place_in_z()
        self.assertEqual(order.call_count, 1)
        dock.hide()

    def test_win_key_peeks_every_bar_on_that_screen(self):
        ctx = ResetContext()
        dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        ctx.bars = [dock]
        ctx.config.set("start_menu.win_key", "home")
        with unittest.mock.patch.object(dock, "peek") as peek, unittest.mock.patch.object(ctx, "_home_dock", return_value=dock), \
                unittest.mock.patch.object(dock, "show_then"):
            ctx._on_win_key()
        peek.assert_called_once()
        dock.hide()


class RestartDuringAGame(unittest.TestCase):
    """Ein Neustart gibt die Windows-Taskleiste nicht kurz zurück: Sie schöbe ein laufendes Spiel nach oben."""

    def test_restart_keeps_the_native_taskbar_hidden(self):
        ctx = ResetContext()
        ctx._taskbar_hidden = True
        ctx.restart_requested = True
        with unittest.mock.patch.object(ctx, "_restore_native_taskbar") as restore:
            ctx.shutdown()
        restore.assert_not_called()

    def test_normal_exit_still_gives_it_back(self):
        ctx = ResetContext()
        ctx._taskbar_hidden = True
        with unittest.mock.patch.object(ctx, "_restore_native_taskbar") as restore:
            ctx.shutdown()
        restore.assert_called_once()

    def _apply(self, ctx):
        ctx._started = True
        screen = QGuiApplication.primaryScreen()
        with unittest.mock.patch.object(ctx, "_wanted_bars", return_value={("m", Dock, "bottom"): (screen, Dock, "")}),                 unittest.mock.patch.object(ctx, "_start_watchdog"), unittest.mock.patch.object(win_api, "hide_native_taskbar"),                 unittest.mock.patch.object(win_api, "taskbar_state", return_value=1):
            ctx._apply_native_taskbar()
        ctx._taskbar_guard.stop()

    def test_new_popwin_keeps_the_real_saved_state(self):
        ctx = ResetContext()
        ctx.config.set("shell.saved_taskbar_state", 0, notify=False)  # vom alten PopWin, die Leiste ist noch versteckt
        self._apply(ctx)
        self.assertEqual(ctx.config.get("shell.saved_taskbar_state"), 0)  # nicht der Auto-Hide-Wert 1

    def test_first_start_saves_the_state(self):
        ctx = ResetContext()
        ctx.config.set("shell.saved_taskbar_state", None, notify=False)
        self._apply(ctx)
        self.assertEqual(ctx.config.get("shell.saved_taskbar_state"), 1)

    def test_watchdog_sees_the_new_popwin(self):
        from core import taskbar_watchdog
        pid_file = Path(tempfile.mkdtemp()) / "popwin.pid"
        with unittest.mock.patch.object(taskbar_watchdog, "PID_FILE", pid_file):
            self.assertFalse(taskbar_watchdog.successor_running(1))  # keine Datei
            pid_file.write_text(str(os.getpid()), encoding="ascii")
            self.assertTrue(taskbar_watchdog.successor_running(1))
            self.assertFalse(taskbar_watchdog.successor_running(os.getpid()))  # das ist das alte selbst
            self.assertFalse(taskbar_watchdog.wait_for_successor(os.getpid(), wait=0))


class AutostartAndSessionEnd(unittest.TestCase):
    def test_session_end_gives_the_taskbar_back(self):
        ctx = ResetContext()
        ctx._taskbar_hidden = True
        ctx.config.set("shell.saved_taskbar_state", 2, notify=False)
        with unittest.mock.patch.object(win_api, "show_native_taskbar") as show, unittest.mock.patch("main.QTimer.singleShot") as later:
            ctx.session_ending()
        show.assert_called_once_with(2)
        self.assertFalse(ctx._taskbar_hidden)
        later.assert_called_once()  # bricht man ab, kommt PopWin zurück

    def test_session_end_without_hidden_taskbar_does_nothing(self):
        ctx = ResetContext()
        ctx._taskbar_hidden = False
        with unittest.mock.patch.object(win_api, "show_native_taskbar") as show:
            ctx.session_ending()
        show.assert_not_called()

    def test_startup_delay_values_only_go_away_when_popwin_set_them(self):
        store = {}

        class Key:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def query(_key, name):
            if name not in store:
                raise OSError(name)
            return store[name], 4

        with unittest.mock.patch.multiple("core.win_api.winreg", OpenKey=lambda *a: Key(), CreateKey=lambda *a: Key(), QueryValueEx=query,
                                          SetValueEx=lambda _k, name, _r, _t, value: store.__setitem__(name, value),
                                          DeleteValue=lambda _k, name: store.pop(name)):
            win_api.restore_startup_delay()
            self.assertEqual(store, {})
            win_api.clear_startup_delay()
            self.assertEqual(store, {"StartupDelayInMSec": 0, "WaitForIdleState": 0, "PopWinSetThis": 1})
            win_api.restore_startup_delay()
            self.assertEqual(store, {})
            store.update({"StartupDelayInMSec": 0, "WaitForIdleState": 0})  # vom Nutzer selbst gesetzt
            win_api.restore_startup_delay()
            self.assertEqual(store, {"StartupDelayInMSec": 0, "WaitForIdleState": 0})


class FakeRegistry:
    """Ein Wörterbuch statt der Registry: {Schlüssel: {Name: Wert}}."""
    HKEY_CURRENT_USER, KEY_ALL_ACCESS, KEY_SET_VALUE, REG_DWORD, REG_SZ = 1, 2, 3, 4, 1

    def __init__(self, data=None):
        self.data = data or {}

    class _Key:
        def __init__(self, path):
            self.path = path

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def CreateKey(self, _root, path):
        self.data.setdefault(path, {})
        return self._Key(path)

    def OpenKey(self, _root, path, *_args):
        if path not in self.data:
            raise OSError(path)
        return self._Key(path)

    def QueryValueEx(self, key, name):
        try:
            return self.data[key.path][name], 4
        except KeyError:
            raise OSError(name) from None

    def SetValueEx(self, key, name, _reserved, _kind, value):
        self.data[key.path][name] = value

    def DeleteValue(self, key, name):
        try:
            del self.data[key.path][name]
        except KeyError:
            raise OSError(name) from None


class PublishIgnoresPrivateFiles(unittest.TestCase):
    """Das Dev-Menü bricht ab, wenn GEMINI.md oder die Start-Skripte mit hochgingen: .gitignore muss sie ausschließen."""

    def test_public_language_files_have_no_dev_texts(self):
        import build
        if not build.PRIVATE_LANG_LIST.is_file():
            self.skipTest("nur auf dem Entwickler-PC")
        build.check_no_dev_keys(ROOT_PATH / "assets")  # sonst bricht „Bauen“ im Dev-Menü ab

    def test_gitignore_keeps_dev_files_out(self):
        lines = (ROOT_PATH / ".gitignore").read_text(encoding="utf-8").splitlines()
        for entry in ("GEMINI.md", "/*.bat", "_private/", "nova/", "config/*", "**/pin.json", "*.log"):
            self.assertIn(entry, lines)


class FastAutostart(unittest.TestCase):
    """Der Start direkt nach dem Anmelden: Aufgabe statt nur Run-Eintrag, keine aufblitzenden Zweitleisten."""
    ADV = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"

    def _registry(self, data=None):
        fake = FakeRegistry(data)
        patcher = unittest.mock.patch.object(win_api, "winreg", fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        return fake

    def test_secondary_taskbars_go_off_at_logoff_and_come_back(self):
        fake = self._registry({self.ADV: {"MMTaskbarEnabled": 1}})
        broadcasts = []
        with unittest.mock.patch.object(win_api, "broadcast_setting_change", broadcasts.append):
            self.assertTrue(REAL_WIN_API["suppress_secondary_taskbars"]())
            self.assertEqual(fake.data[self.ADV]["MMTaskbarEnabled"], 0)
            self.assertTrue(REAL_WIN_API["suppress_secondary_taskbars"]())  # zweimal: der echte Wert bleibt gemerkt
            self.assertEqual(fake.data[win_api.POPWIN_KEY][win_api.SAVED_MM_VALUE], 1)
            self.assertTrue(REAL_WIN_API["restore_secondary_taskbars"](notify=False))
            self.assertEqual(fake.data[self.ADV]["MMTaskbarEnabled"], 1)
            self.assertNotIn(win_api.SAVED_MM_VALUE, fake.data[win_api.POPWIN_KEY])
            self.assertEqual(broadcasts, [])  # still: Der Explorer baut sie erst beim Einblenden
            self.assertFalse(REAL_WIN_API["restore_secondary_taskbars"](notify=True))  # nichts gemerkt, nichts zu tun
            self.assertEqual(broadcasts, [])

    def test_users_own_choice_stays(self):
        fake = self._registry({self.ADV: {"MMTaskbarEnabled": 0}})
        self.assertFalse(REAL_WIN_API["suppress_secondary_taskbars"]())
        self.assertEqual(fake.data[self.ADV]["MMTaskbarEnabled"], 0)
        self.assertNotIn(win_api.SAVED_MM_VALUE, fake.data.get(win_api.POPWIN_KEY, {}))

    def test_missing_value_is_removed_again(self):
        fake = self._registry({self.ADV: {}})
        with unittest.mock.patch.object(win_api, "broadcast_setting_change") as broadcast:
            REAL_WIN_API["suppress_secondary_taskbars"]()
            self.assertEqual(fake.data[self.ADV]["MMTaskbarEnabled"], 0)
            REAL_WIN_API["restore_secondary_taskbars"](notify=True)
        self.assertNotIn("MMTaskbarEnabled", fake.data[self.ADV])
        broadcast.assert_called_once_with("TraySettings")

    def test_session_end_suppresses_only_with_autostart(self):
        for autostart in (True, False):
            ctx = ResetContext()
            ctx._taskbar_hidden = True
            with unittest.mock.patch.object(win_api, "show_native_taskbar"), unittest.mock.patch("main.QTimer.singleShot"), \
                    unittest.mock.patch.object(win_api, "autostart_enabled", return_value=autostart), \
                    unittest.mock.patch.object(win_api, "suppress_secondary_taskbars") as suppress:
                ctx.session_ending()
            self.assertEqual(suppress.called, autostart)

    def test_hiding_puts_the_real_value_back_quietly(self):
        ctx = ResetContext()
        ctx._started = True
        screen = QGuiApplication.primaryScreen()
        with unittest.mock.patch.object(ctx, "_wanted_bars", return_value={("m", Dock, "bottom"): (screen, Dock, "")}), \
                unittest.mock.patch.object(ctx, "_start_watchdog"), unittest.mock.patch.object(win_api, "hide_native_taskbar"), \
                unittest.mock.patch.object(win_api, "taskbar_state", return_value=1), \
                unittest.mock.patch.object(win_api, "restore_secondary_taskbars") as restore:
            ctx._apply_native_taskbar()
        ctx._taskbar_guard.stop()
        restore.assert_called_once_with(notify=False)

    def test_task_xml_starts_fast_for_this_user_only(self):
        import xml.dom.minidom
        text = win_api.logon_task_xml(r"C:\P & F\pythonw.exe", r'"C:\P & F\main.py"', r"PC\michi")
        self.assertIn(r"<UserId>PC\michi</UserId>", text)
        self.assertEqual(text.count("<UserId>"), 2)  # Auslöser und Konto: sonst verlangt Windows Adminrechte
        self.assertIn(f"<Priority>{win_api.TASK_PRIORITY}</Priority>", text)
        self.assertIn("<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>", text)  # sonst beendet Windows PopWin nach 3 Tagen
        self.assertIn("<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>", text)
        self.assertIn(r"<Command>C:\P &amp; F\pythonw.exe</Command>", text)
        self.assertIn(r'<Arguments>"C:\P &amp; F\main.py" --autostart</Arguments>', text)
        self.assertIn(r"<WorkingDirectory>C:\P &amp; F</WorkingDirectory>", text)
        parsed = xml.dom.minidom.parseString(text.replace('encoding="UTF-16"', 'encoding="UTF-8"').encode("utf-8"))
        self.assertEqual(parsed.documentElement.tagName, "Task")

    def test_frozen_exe_task_has_only_the_flag(self):
        text = win_api.logon_task_xml(r"C:\PopWin\PopWin.exe", "", "michi")
        self.assertIn("<Arguments>--autostart</Arguments>", text)
        self.assertIn(r"<WorkingDirectory>C:\PopWin</WorkingDirectory>", text)

    def test_install_writes_utf16_and_cleans_up(self):
        seen = {}

        def schtasks(*arguments):
            path = Path(arguments[arguments.index("/XML") + 1])
            seen["text"] = path.read_text(encoding="utf-16")
            seen["path"] = path
            return True

        with unittest.mock.patch.object(win_api, "_schtasks", schtasks), \
                unittest.mock.patch.object(win_api, "_set_task_mark") as mark:
            self.assertTrue(REAL_WIN_API["install_logon_task"]("C:/p/pythonw.exe", '"C:/p/main.py"'))
        self.assertIn("<LogonTrigger>", seen["text"])
        self.assertFalse(seen["path"].exists())
        mark.assert_called_once_with(win_api.autostart_command("C:/p/pythonw.exe", '"C:/p/main.py"'))

    def test_failed_install_keeps_no_mark(self):
        with unittest.mock.patch.object(win_api, "_schtasks", return_value=False), \
                unittest.mock.patch.object(win_api, "_set_task_mark") as mark:
            self.assertFalse(REAL_WIN_API["install_logon_task"]("a.exe", ""))
        mark.assert_called_once_with("")

    def test_ensure_only_acts_when_needed(self):
        command = win_api.autostart_command("a.exe", "b")
        cases = (("", command, True, False),  # Autostart aus: nie eine Aufgabe
                 (command, command, True, False),  # steht schon richtig
                 (command, command, False, True),  # gelöscht, etwa in der Aufgabenplanung
                 (command, "alt", True, True))  # zeigt auf ein anderes PopWin
        for run_value, mark, exists, expected in cases:
            with unittest.mock.patch.object(win_api, "_run_value", return_value=run_value), \
                    unittest.mock.patch.object(win_api, "_task_mark", return_value=mark), \
                    unittest.mock.patch.object(win_api, "logon_task_exists", return_value=exists), \
                    unittest.mock.patch.object(win_api, "install_logon_task") as install:
                REAL_WIN_API["ensure_logon_task"]("a.exe", "b")
            self.assertEqual(install.called, expected, (run_value, mark, exists))

    def test_switching_autostart_also_handles_the_task(self):
        self._registry()
        jobs = []
        with unittest.mock.patch.object(win_api, "_in_background", lambda job, *a: jobs.append(job)), \
                unittest.mock.patch.object(win_api, "_autostart_link", return_value=Path(tempfile.mkdtemp()) / "x.lnk"), \
                unittest.mock.patch.object(win_api, "clear_startup_delay"), unittest.mock.patch.object(win_api, "restore_startup_delay"):
            win_api.set_autostart(True, "a.exe", "b")
            win_api.set_autostart(False, "a.exe", "b")
        self.assertEqual(jobs, [win_api.install_logon_task, win_api.remove_logon_task])

    def test_manual_fast_start_button_is_gone(self):
        source = (ROOT_PATH / "ui" / "settings_window.py").read_text(encoding="utf-8")
        self.assertNotIn('run_elevated("schtasks"', source)

    def test_uninstaller_gives_the_setting_back(self):
        source = (ROOT_PATH / "installer" / "setup.py").read_text(encoding="utf-8")
        self.assertIn("_restore_secondary_taskbars()", source)
        self.assertIn(win_api.SAVED_MM_VALUE, source)


class TopbarKeepsFullscreenUp(unittest.TestCase):
    """PopWin starten, neu starten oder die Topbar wieder einschalten, während schon ein Vollbild läuft:
    Die Leiste darf sich keinen Platz nehmen, sonst schiebt Windows das Spiel nach unten."""

    def _bar(self):
        ctx = ResetContext()
        bar = TopBar(ctx, QGuiApplication.primaryScreen(), "top")
        bar.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        bar._registered = True
        bar._fullscreen = False  # das Spiel liegt verdeckt, oben ist ein anderes Fenster
        self.addCleanup(bar.hide)
        patcher = unittest.mock.patch.object(bar, "reserves_space", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        return bar

    def test_hidden_game_holds_the_space_until_it_closes(self):
        bar = self._bar()
        with unittest.mock.patch.object(win_api, "appbar_set_pos", return_value=(0, 40, 1920, 1080)) as place, \
                unittest.mock.patch.object(win_api, "fullscreen_present", return_value=True):
            bar.reposition()
            place.assert_not_called()
            self.assertTrue(bar._reposition_later)
            self.assertIsNotNone(bar._area)  # steht trotzdem schon am Rand
            bar.apply_fullscreen_state(False)  # nächster Blick: Spiel noch da
            place.assert_not_called()
        with unittest.mock.patch.object(win_api, "appbar_set_pos", return_value=(0, 40, 1920, 1080)) as place, \
                unittest.mock.patch.object(win_api, "fullscreen_present", return_value=False):
            bar.apply_fullscreen_state(False)  # Spiel zu: jetzt erst Platz nehmen
            place.assert_called_once()
            self.assertFalse(bar._reposition_later)

    def test_alt_tab_out_of_the_game_takes_the_space_once_and_keeps_it(self):
        bar = self._bar()
        with unittest.mock.patch.object(win_api, "appbar_set_pos", return_value=(0, 40, 1920, 1080)) as place, \
                unittest.mock.patch.object(win_api, "fullscreen_present", return_value=True), \
                unittest.mock.patch.object(win_api, "normal_app_in_front", return_value=True):
            bar.reposition()  # Leisten nach dem Auflösungswechsel neu, eine App ist vorn
        place.assert_called_once()
        self.assertGreater(place.call_args.args[3], 0)  # Apps halten sich an die Leiste
        with unittest.mock.patch.object(win_api, "appbar_set_pos") as place, \
                unittest.mock.patch.object(win_api, "set_zorder"):
            bar.apply_fullscreen_state(True)  # zurück ins Spiel: Leiste nur dahinter
            self.assertTrue(bar._fullscreen and not bar._on_top)
            bar.apply_fullscreen_state(False)  # wieder Alt+Tab
            self.assertTrue(bar._on_top)
        place.assert_not_called()  # wie die Windows-Taskleiste: Der Platz bleibt

    def test_leaving_the_game_pulls_normal_windows_out_of_the_bars(self):
        bar = self._bar()
        bar._rect, bar._reposition_later = None, True  # PopWin kam mitten im Spiel, Platz noch nicht genommen
        bar.ctx.placer = unittest.mock.Mock()
        with unittest.mock.patch.object(win_api, "appbar_set_pos", return_value=(0, 40, 1920, 1080)), \
                unittest.mock.patch.object(bar.ctx.fullscreen, "before_space_change") as before:
            bar.apply_fullscreen_state(False)  # Alt+Tab aus dem Spiel
        before.assert_called_once_with(native_rect(bar.bar_screen))  # verkleinerte Spiele bekommen ihren Platz zurück
        bar.ctx.placer.bars_returned.assert_called_once_with(native_rect(bar.bar_screen))
        bar.ctx.placer.reset_mock()
        with unittest.mock.patch.object(win_api, "appbar_set_pos", return_value=(0, 40, 1920, 1080)):
            bar.apply_fullscreen_state(False)  # Platz schon genommen: nichts erneut verschieben
        bar.ctx.placer.bars_returned.assert_not_called()

    def test_game_shrunk_by_the_bars_gets_the_whole_screen_back(self):
        watch = fullscreen.FullscreenWatch()
        monitor = (0, 0, 1920, 1080)
        later = []
        with unittest.mock.patch.object(win_api, "fullscreen_windows", return_value=[77]):
            watch.before_space_change(monitor)
        with unittest.mock.patch("core.fullscreen.QTimer.singleShot", side_effect=lambda ms, call: later.append(call)), \
                unittest.mock.patch.object(watch, "refresh"):
            watch.on_foreground(77)
            watch.on_foreground(77)  # nur einmal je Spiel
        self.assertEqual(len(later), 1)
        for caption, expected in ((True, 0), (False, 1)):  # mit Titelleiste: Fenstermodus, bleibt wie es ist
            with unittest.mock.patch.object(win_api, "is_window", return_value=True), \
                    unittest.mock.patch.object(win_api, "is_minimized", return_value=False), \
                    unittest.mock.patch.object(win_api, "window_rect", return_value=(0, 40, 1920, 1000)), \
                    unittest.mock.patch.object(win_api, "foreground_window", return_value=77), \
                    unittest.mock.patch.object(win_api, "has_caption", return_value=caption), \
                    unittest.mock.patch.object(watch, "refresh"), \
                    unittest.mock.patch.object(win_api, "fill_monitor") as fill:
                later[0]()
            self.assertEqual(fill.call_count, expected)
        fill.assert_called_once_with(77, monitor)

    def test_without_a_game_the_bar_takes_its_space_right_away(self):
        bar = self._bar()
        with unittest.mock.patch.object(win_api, "appbar_set_pos", return_value=(0, 40, 1920, 1080)) as place, \
                unittest.mock.patch.object(win_api, "fullscreen_present", return_value=False):
            bar.reposition()
        place.assert_called_once()
        self.assertFalse(bar._reposition_later)

    def test_a_bar_that_already_has_its_space_does_not_look_again(self):
        bar = self._bar()
        bar._rect = (0, 40, 1920, 1080)
        with unittest.mock.patch.object(win_api, "appbar_set_pos", return_value=(0, 40, 1920, 1080)), \
                unittest.mock.patch.object(win_api, "fullscreen_present") as present:
            bar.reposition()
        present.assert_not_called()  # nur vor dem ersten Platznehmen, nicht bei jedem Stilwechsel

    def test_present_sees_a_covered_game(self):
        monitor = (0, 0, 1920, 1080)
        rects = {1: (100, 100, 900, 700), 2: monitor}  # 1: kleines Fenster davor, 2: das Spiel dahinter
        fake_user32 = unittest.mock.Mock()
        fake_user32.IsWindowVisible.return_value = True
        fake_user32.IsIconic.return_value = False
        fake_user32.EnumWindows.side_effect = lambda proc, _l: [proc(hwnd, 0) for hwnd in rects]
        with unittest.mock.patch.object(win_api, "user32", fake_user32), \
                unittest.mock.patch.object(win_api, "_is_cloaked", return_value=False), \
                unittest.mock.patch.object(win_api, "_counts_for_fullscreen", return_value=True), \
                unittest.mock.patch.object(win_api, "_is_task_window", return_value=True), \
                unittest.mock.patch.object(win_api, "is_overlay", return_value=False), \
                unittest.mock.patch.object(win_api, "window_rect", side_effect=lambda hwnd: rects[hwnd]), \
                unittest.mock.patch.object(win_api, "_fills", side_effect=lambda hwnd, mon: rects[hwnd] == mon), \
                unittest.mock.patch.object(win_api, "game_waits", return_value=False):
            self.assertTrue(REAL_WIN_API["fullscreen_present"](monitor))
            rects.pop(2)
            self.assertFalse(REAL_WIN_API["fullscreen_present"](monitor))


class FullscreenRules(unittest.TestCase):
    """Die Regeln des Vollbild-Wächters (core/fullscreen.step): wie die Windows-Taskleiste, ohne Hin und Her."""
    GAME, APP = 77, 5

    def look(self, **kw):
        base = dict(top=self.GAME, fills=True, app_in_front=True, game_alive=True, game_minimized=False)
        base.update(kw)
        return fullscreen.Look(**base)

    def test_into_fullscreen_at_once(self):
        state = fullscreen.step(fullscreen.Screen(), self.look(), 0.0)
        self.assertTrue(state.fullscreen)
        self.assertEqual(state.game, self.GAME)

    def test_a_maximized_app_is_never_fullscreen(self):
        state = fullscreen.step(fullscreen.Screen(), self.look(top=self.APP, fills=False), 0.0)
        self.assertFalse(state.fullscreen)

    def test_alt_tab_into_an_app_leaves_at_once(self):
        state = fullscreen.step(fullscreen.Screen(self.GAME), self.look(top=self.APP, fills=False), 0.0)
        self.assertFalse(state.fullscreen)

    def test_game_closed_leaves_at_once(self):
        state = fullscreen.step(fullscreen.Screen(self.GAME), self.look(top=0, fills=False, game_alive=False), 0.0)
        self.assertFalse(state.fullscreen)

    def test_short_resize_of_the_game_does_not_flicker(self):
        state = fullscreen.Screen(self.GAME)
        shrunk = self.look(fills=False)  # das Spiel schaltet um und ist kurz kleiner
        state = fullscreen.step(state, shrunk, 10.0)
        self.assertTrue(state.fullscreen)
        state = fullscreen.step(state, shrunk, 10.0 + fullscreen.LEAVE_S / 2)
        self.assertTrue(state.fullscreen)
        back = fullscreen.step(state, self.look(), 10.0 + fullscreen.LEAVE_S / 2)
        self.assertTrue(back.fullscreen)
        self.assertIsNone(back.leaving)  # wieder voll: die Wartezeit beginnt beim nächsten Mal neu

    def test_leaving_fullscreen_in_place_is_seen(self):
        state = fullscreen.Screen(self.GAME)
        small = self.look(fills=False)  # F11 aus, Video verlässt das Vollbild: dasselbe Fenster, nur kleiner
        state = fullscreen.step(state, small, 10.0)
        state = fullscreen.step(state, small, 10.0 + fullscreen.LEAVE_S)
        self.assertFalse(state.fullscreen)
        again = fullscreen.step(state, small, 20.0)
        self.assertFalse(again.fullscreen)  # und es bleibt dabei, kein Zurückspringen

    def test_game_waits_behind_a_menu_or_alt_tab(self):
        state = fullscreen.Screen(self.GAME)
        waiting = self.look(top=0, fills=False, game_minimized=True, app_in_front=False)
        self.assertTrue(fullscreen.step(state, waiting, 0.0).fullscreen)
        gone = self.look(top=self.APP, fills=False, game_minimized=True, app_in_front=True)
        self.assertFalse(fullscreen.step(state, gone, 0.0).fullscreen)

    def test_watch_reports_each_change_once(self):
        watch = fullscreen.FullscreenWatch()
        monitor = (0, 0, 1920, 1080)
        seen = []
        watch.changed.connect(lambda m, on: seen.append(on))
        tops = {monitor: (self.GAME, True)}
        with unittest.mock.patch.object(win_api, "top_windows", side_effect=lambda monitors: dict(tops)), \
                unittest.mock.patch.object(win_api, "foreground_is_app", return_value=True), \
                unittest.mock.patch.object(win_api, "is_window", return_value=True), \
                unittest.mock.patch.object(win_api, "is_minimized", return_value=False):
            self.assertTrue(watch.is_fullscreen(monitor))
            watch.refresh()
            watch.refresh()
            tops[monitor] = (self.APP, False)  # Alt+Tab
            watch.refresh()
            watch.refresh()
        self.assertEqual(seen, [True, False])
        self.assertFalse(watch.is_fullscreen(monitor))


    def test_watch_puts_a_displaced_game_back_on_the_whole_screen(self):
        watch = fullscreen.FullscreenWatch()
        monitor = (0, 0, 3440, 1440)
        watch._screens[monitor] = fullscreen.Screen()
        with unittest.mock.patch.object(win_api, "top_windows", return_value={monitor: (self.GAME, False)}), \
                unittest.mock.patch.object(win_api, "foreground_window", return_value=self.GAME), \
                unittest.mock.patch.object(win_api, "displaced_fullscreen", return_value=True), \
                unittest.mock.patch.object(win_api, "fill_monitor") as fill:
            watch.refresh()
            self.assertTrue(watch.is_fullscreen(monitor))  # gilt gleich als Vollbild, Leisten gehen dahinter
            for _ in range(5):
                watch.refresh()
        self.assertEqual(fill.call_count, fullscreen.MAX_PUT_BACK)  # wehrt sich das Spiel, kein ewiges Hin und Her
        fill.assert_called_with(self.GAME, monitor)

    def test_only_the_game_in_front_is_put_back(self):
        watch = fullscreen.FullscreenWatch()
        monitor = (0, 0, 1920, 1080)
        watch._screens[monitor] = fullscreen.Screen()
        with unittest.mock.patch.object(win_api, "top_windows", return_value={monitor: (self.GAME, False)}), \
                unittest.mock.patch.object(win_api, "foreground_window", return_value=self.APP), \
                unittest.mock.patch.object(win_api, "displaced_fullscreen", return_value=True), \
                unittest.mock.patch.object(win_api, "fill_monitor") as fill:
            watch.refresh()
        fill.assert_not_called()

    def test_displaced_fullscreen_spots_a_pushed_down_game(self):
        monitor, work = (0, 0, 3440, 1440), (0, 40, 3440, 1440)
        cases = {
            (0, 0, 3438, 1440): False,  # Geometry Dash, 2 px zu schmal, aber richtig: nichts tun
            (0, 40, 3438, 1480): True,  # unter die Topbar geschoben
            (0, 40, 3440, 1440): True,  # auf den Arbeitsbereich eingepasst
            (200, 200, 1400, 900): False,  # kleines Fenster
        }
        for rect, expected in cases.items():
            with unittest.mock.patch.object(win_api, "is_borderless", return_value=True), \
                    unittest.mock.patch.object(win_api, "window_rect", return_value=rect), \
                    unittest.mock.patch.object(win_api, "work_area_of", return_value=work):
                self.assertEqual(win_api.displaced_fullscreen(1, monitor), expected, rect)
        with unittest.mock.patch.object(win_api, "is_borderless", return_value=False):
            self.assertFalse(win_api.displaced_fullscreen(1, monitor))  # App mit Rahmen bleibt, wie sie ist

    def test_window_rules_never_push_a_game_out_of_the_bars(self):
        from core.window_placer import WindowPlacer
        ctx = QObject()
        ctx.config = unittest.mock.Mock()
        placer = WindowPlacer(ctx)
        with unittest.mock.patch.object(win_api, "looks_fullscreen", return_value=True), \
                unittest.mock.patch.object(win_api, "is_maximized", return_value=False), \
                unittest.mock.patch.object(win_api, "is_minimized", return_value=False), \
                unittest.mock.patch.object(win_api, "place_window") as place:
            self.assertFalse(placer.out_of_bars(5))
        place.assert_not_called()

class LiveTaskbar(unittest.TestCase):
    """Geht ein Programm zu, verschwindet es sofort aus der Taskbar, nicht erst beim nächsten Nachsehen."""

    def test_only_known_main_windows_count_when_closing(self):
        known = lambda: {100}
        relevant = win_api.window_change_relevant
        self.assertTrue(relevant(win_api.EVENT_OBJECT_DESTROY, 100, win_api.OBJID_WINDOW, 0, known))
        self.assertTrue(relevant(win_api.EVENT_OBJECT_HIDE, 100, win_api.OBJID_WINDOW, 0, known))
        self.assertFalse(relevant(win_api.EVENT_OBJECT_DESTROY, 200, win_api.OBJID_WINDOW, 0, known))  # nicht in der Taskbar
        self.assertFalse(relevant(win_api.EVENT_OBJECT_DESTROY, 100, -9, 0, known))  # Mauszeiger, kein Fenster
        self.assertFalse(relevant(win_api.EVENT_OBJECT_DESTROY, 100, win_api.OBJID_WINDOW, 3, known))  # Teil eines Fensters
        self.assertFalse(relevant(win_api.EVENT_OBJECT_DESTROY, 0, win_api.OBJID_WINDOW, 0, known))

    def test_new_windows_count_only_when_they_belong_on_a_taskbar(self):
        fake_user32 = unittest.mock.Mock()
        fake_user32.GetAncestor.side_effect = lambda hwnd, _flag: hwnd
        with unittest.mock.patch.object(win_api, "user32", fake_user32):
            for is_task, expected in ((True, True), (False, False)):
                with unittest.mock.patch.object(win_api, "_is_task_window", return_value=is_task):
                    self.assertEqual(win_api.window_change_relevant(win_api.EVENT_OBJECT_SHOW, 5, 0, 0, lambda: set()), expected)
            fake_user32.GetAncestor.side_effect = lambda hwnd, _flag: 1  # ein Kindfenster
            with unittest.mock.patch.object(win_api, "_is_task_window", return_value=True):
                self.assertFalse(win_api.window_change_relevant(win_api.EVENT_OBJECT_SHOW, 5, 0, 0, lambda: set()))

    def test_a_closed_window_refreshes_the_bars_right_away(self):
        ctx = ResetContext()
        ctx._windows_time = time.monotonic()  # frischer Zwischenspeicher, der das Fenster noch enthält
        with unittest.mock.patch.object(ctx, "_sync_bars") as sync:
            ctx._on_window_change()
            ctx._on_window_change()  # mehrere Fenster auf einmal: ein Durchlauf
            self.assertTrue(ctx._window_change_timer.isActive())
            ctx._window_change_timer.stop()
            ctx._windows_changed()
        sync.assert_called_once()
        self.assertEqual(ctx._windows_time, 0.0)

    def test_closed_popwin_ignores_late_events(self):
        ctx = ResetContext()
        ctx._closed = True
        ctx._on_window_change()
        self.assertFalse(ctx._window_change_timer.isActive())


class DevMenuVersion(unittest.TestCase):
    """Steht 4.5.0 noch nicht auf GitHub, schlägt das Dev-Menü genau 4.5.0 vor, nicht 4.5.1."""

    def setUp(self):
        from _private.devmenu import release
        self.release = release

    def test_tests_get_more_time_than_the_other_steps(self):
        from _private.devmenu import menu, workers
        self.assertEqual(menu.tests_step()[0], menu.TESTS_TITLE)
        self.assertEqual(menu.step_timeout(menu.TESTS_TITLE), workers.TIMEOUT_TESTS)
        self.assertGreaterEqual(workers.TIMEOUT_TESTS, 2 * 900)  # die ganze Suite dauert schon gut 11 Minuten
        self.assertEqual(menu.step_timeout("Bauen"), workers.TIMEOUT_PUBLISH)

    def test_unreleased_version_is_proposed_as_is(self):
        self.assertEqual(self.release.proposed_version("4.5.0", False), "4.5.0")
        self.assertEqual(self.release.proposed_version("4.5.0", True), "4.5.1")
        self.assertEqual(self.release.proposed_version("4.5.0", None), "4.5.1")  # GitHub stumm: lieber nicht doppelt
        self.assertEqual(self.release.proposed_version("", False), "")

    def test_release_lookup(self):
        answer = lambda code, err="": subprocess.CompletedProcess([], code, "", err)
        with unittest.mock.patch.object(self.release, "gh_path", return_value="gh"):
            with unittest.mock.patch.object(self.release, "run", return_value=answer(0)) as run:
                self.assertTrue(self.release.release_exists("me/popwin", "4.5.0"))
            self.assertIn("repos/me/popwin/releases/tags/v4.5.0", run.call_args.args)
            with unittest.mock.patch.object(self.release, "run", return_value=answer(1, "gh: Not Found (HTTP 404)")):
                self.assertFalse(self.release.release_exists("me/popwin", "4.5.0"))
            with unittest.mock.patch.object(self.release, "run", return_value=answer(-1, "timeout")):
                self.assertIsNone(self.release.release_exists("me/popwin", "4.5.0"))
        with unittest.mock.patch.object(self.release, "gh_path", return_value=""):
            self.assertIsNone(self.release.release_exists("me/popwin", "4.5.0"))


class WallpaperRecovery(unittest.TestCase):
    def _player(self):
        ctx = ResetContext()
        ctx.config.set("wallpaper.enabled", True)
        ctx.config.set("wallpaper.file", "preset:linien")
        ctx.status.state["wallpaper_engine"] = wallpapers.MISSING
        return ctx, wallpapers.WallpaperPlayer(ctx)

    def test_broken_file_stops_restarting(self):
        _ctx, player = self._player()
        with unittest.mock.patch("core.wallpapers.subprocess.Popen") as popen:
            popen.return_value.poll.return_value = 1
            for _ in range(8):
                player.sync()
        self.assertEqual(popen.call_count, wallpapers.MAX_FAILURES)

    def test_new_choice_tries_again(self):
        ctx, player = self._player()
        with unittest.mock.patch("core.wallpapers.subprocess.Popen") as popen:
            popen.return_value.poll.return_value = 1
            for _ in range(5):
                player.sync()
            ctx.config.set("wallpaper.file", "preset:wellen")
            player.sync()
        self.assertIn("wellen.mp4", str(popen.call_args))
        self.assertEqual(player.failures, 0)

    def test_clean_exit_restarts_without_counting(self):
        _ctx, player = self._player()
        with unittest.mock.patch("core.wallpapers.subprocess.Popen") as popen:
            popen.return_value.poll.return_value = 0  # neue Bildschirme
            for _ in range(6):
                player.sync()
        self.assertEqual(popen.call_count, 6)
        self.assertEqual(player.failures, 0)

    def test_stopping_redraws_the_normal_wallpaper(self):
        _ctx, player = self._player()
        player.process = unittest.mock.Mock()
        player.process.poll.return_value = None
        with unittest.mock.patch.object(win_api, "redraw_wallpaper") as redraw:
            player.stop()
        redraw.assert_called_once()

    def test_picking_turns_it_on(self):
        ctx = ResetContext()
        settings = ctx.settings
        item = QListWidgetItem("x")
        item.setData(Qt.ItemDataRole.UserRole, "preset:kristall")
        settings._pick_wallpaper(item)
        self.assertTrue(ctx.config.get("wallpaper.enabled"))
        self.assertEqual(ctx.config.get("wallpaper.source"), "auto")

    def test_engine_is_only_closed_after_yes(self):
        ctx = ResetContext()
        ctx.status.state["wallpaper_engine"] = wallpapers.RUNNING
        item = QListWidgetItem("x")
        item.setData(Qt.ItemDataRole.UserRole, "preset:kristall")
        with unittest.mock.patch("ui.settings_window.QMessageBox.question", return_value=QMessageBox.StandardButton.No):
            ctx.settings._pick_wallpaper(item)
        self.assertEqual(ctx.config.get("wallpaper.source"), "auto")
        with unittest.mock.patch("ui.settings_window.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes), \
                unittest.mock.patch("core.wallpapers.WallpaperPlayer.close_engine") as close:
            ctx.settings._pick_wallpaper(item)
        close.assert_called_once()
        self.assertEqual(ctx.config.get("wallpaper.source"), "popwin")


class Wallpapers(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)
        patcher = unittest.mock.patch.object(wallpapers, "FOLDER", self.folder / "wallpapers")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_engine_is_seen_running_installed_or_missing(self):
        library = self.folder / "steam"
        self.assertEqual(wallpapers.engine_state([library], set()), wallpapers.MISSING)
        (library / "steamapps").mkdir(parents=True)
        (library / "steamapps" / "appmanifest_431960.acf").write_text("x", encoding="utf-8")
        self.assertEqual(wallpapers.engine_state([library], set()), wallpapers.INSTALLED)
        self.assertEqual(wallpapers.engine_state([], {"wallpaper64.exe"}), wallpapers.RUNNING)

    def test_only_media_is_accepted(self):
        source = self.folder / "virus.exe"
        source.write_text("x", encoding="utf-8")
        with self.assertRaises(ValueError):
            wallpapers.add_file(str(source))

    def test_files_never_overwrite_or_leave_the_folder(self):
        source = self.folder / "Welle.MP4"
        source.write_text("x", encoding="utf-8")
        self.assertEqual(wallpapers.add_file(str(source)).name, "Welle.mp4")
        self.assertEqual(wallpapers.add_file(str(source)).name, "Welle (2).mp4")
        self.assertEqual(wallpapers.free_path("..\\..\\böse.gif").parent, wallpapers.FOLDER)
        self.assertEqual(len(wallpapers.library()), 2)

    def test_link_must_be_a_video(self):
        self.assertEqual(wallpapers.name_from_url("https://x.de/a%20b.webm?y=1", "text/html"), "a b.webm")
        self.assertEqual(wallpapers.name_from_url("https://x.de/hol", "video/mp4"), "hintergrund.mp4")
        with self.assertRaises(ValueError):
            wallpapers.name_from_url("https://x.de/seite", "text/html")

    def test_only_web_links_are_loaded(self):
        job = wallpapers.WallpaperDownload("file:///C:/geheim.mp4")
        seen = []
        job.finished_with.connect(lambda file, error: seen.append((file, error)), Qt.ConnectionType.DirectConnection)
        job.run()
        self.assertEqual(seen[0][0], "")
        self.assertIn("http", seen[0][1])

    def _player(self, file, engine):
        ctx = ResetContext()
        ctx.config.data["wallpaper"].update(enabled=True, file=str(file))
        ctx.status.state["wallpaper_engine"] = engine
        return ctx, wallpapers.WallpaperPlayer(ctx)

    def test_nothing_is_set_without_a_choice(self):
        ctx = ResetContext()
        self.assertFalse(ctx.config.get("wallpaper.enabled"))
        self.assertEqual(wallpapers.WallpaperPlayer(ctx).wanted(wallpapers.MISSING), ())

    def test_every_preset_exists(self):
        for key in wallpapers.PRESETS:
            self.assertTrue(os.path.exists(wallpapers.media_path(wallpapers.PRESET_PREFIX + key)), key)

    def test_presets_survive_moving_the_install(self):
        self.assertEqual(wallpapers.media_path(r"C:\x.mp4"), r"C:\x.mp4")
        self.assertTrue(wallpapers.media_path("preset:kristall").endswith("kristall.mp4"))

    def test_engine_mode_starts_it_once_and_plays_nothing_own(self):
        file = self.folder / "a.mp4"
        file.write_text("x", encoding="utf-8")
        ctx, player = self._player(file, wallpapers.INSTALLED)
        ctx.config.data["wallpaper"]["source"] = wallpapers.ENGINE
        with unittest.mock.patch("subprocess.Popen") as start, unittest.mock.patch("core.wallpapers.win_api.shell_open") as opened:
            player.sync()
            player.sync()
        start.assert_not_called()
        opened.assert_called_once_with(wallpapers.ENGINE_START)

    def test_engine_is_never_closed_on_its_own(self):
        file = self.folder / "a.mp4"
        file.write_text("x", encoding="utf-8")
        ctx, player = self._player(file, wallpapers.RUNNING)
        ctx.config.data["wallpaper"]["source"] = wallpapers.OWN
        engine = unittest.mock.Mock(info={"name": "wallpaper64.exe"})
        with unittest.mock.patch("core.wallpapers.psutil.process_iter", return_value=[engine]), unittest.mock.patch("core.wallpapers.subprocess.Popen"):
            for _ in range(5):
                player.sync()
        engine.terminate.assert_not_called()

    def test_closing_the_engine_hits_only_the_engine(self):
        engine = unittest.mock.Mock(info={"name": "wallpaper64.exe"})
        other = unittest.mock.Mock(info={"name": "steam.exe"})
        with unittest.mock.patch("core.wallpapers.psutil.process_iter", return_value=[engine, other]):
            wallpapers.WallpaperPlayer.close_engine()
        engine.terminate.assert_called_once()
        other.terminate.assert_not_called()

    def test_nothing_plays_until_the_engine_check_has_answered(self):
        file = self.folder / "a.mp4"
        file.write_text("x", encoding="utf-8")
        _ctx, player = self._player(file, "")
        self.assertEqual(player.wanted(""), ())

    def test_popwin_steps_aside_for_wallpaper_engine(self):
        file = self.folder / "a.mp4"
        file.write_text("x", encoding="utf-8")
        _ctx, player = self._player(file, wallpapers.RUNNING)
        with unittest.mock.patch("subprocess.Popen") as start:
            player.sync()
        start.assert_not_called()

    def test_plays_when_the_engine_is_gone(self):
        file = self.folder / "a.mp4"
        file.write_text("x", encoding="utf-8")
        _ctx, player = self._player(file, wallpapers.MISSING)
        with unittest.mock.patch("subprocess.Popen") as start:
            start.return_value.poll.return_value = None
            player.sync()
            player.sync()
        start.assert_called_once()
        self.assertIn(str(file), start.call_args[0][0])

    def test_stops_when_turned_off(self):
        file = self.folder / "a.mp4"
        file.write_text("x", encoding="utf-8")
        ctx, player = self._player(file, wallpapers.MISSING)
        with unittest.mock.patch("subprocess.Popen") as start:
            start.return_value.poll.return_value = None
            player.sync()
            ctx.config.data["wallpaper"]["enabled"] = False
            player.sync()
        start.return_value.terminate.assert_called_once()


class EdgeLevels(unittest.TestCase):
    def test_five_levels_get_nearer_and_faster(self):
        self.assertEqual(sorted(EDGE_LEVELS), [1, 2, 3, 4, 5])
        depths = [EDGE_LEVELS[level][0] for level in range(1, 6)]
        delays = [EDGE_LEVELS[level][1] for level in range(1, 6)]
        self.assertEqual(depths, sorted(depths))
        self.assertEqual(delays, sorted(delays, reverse=True))

    def test_slow_levels_wait_at_the_edge(self):
        shown, since = edge_reveals(True, None, 10.0, 1)
        self.assertFalse(shown)
        self.assertTrue(edge_reveals(True, since, 10.5, 1)[0])

    def test_level_five_is_instant(self):
        self.assertTrue(edge_reveals(True, None, 10.0, 5)[0])

    def test_leaving_the_edge_starts_over(self):
        self.assertEqual(edge_reveals(False, 9.0, 10.0, 1), (False, None))


class TaskbarDrag(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()
        self.ctx.windows = lambda: []
        self.ctx.config.data["animations"]["enabled"] = False
        self.ctx.config.set("taskbar.pinned", [{"name": n, "target": f"{n}.exe", "exe": f"{n}.exe"} for n in "abcd"])
        self.dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")
        self.dock.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.dock.show()
        self.dock.refresh(True)
        self.dock.resize(600, 60)
        self.dock.apps.activate()
        QApplication.processEvents()
        self.buttons = patch = unittest.mock.patch("ui.taskbar.QApplication.mouseButtons", return_value=Qt.MouseButton.LeftButton)
        patch.start()
        self.addCleanup(patch.stop)

    def _to(self, button, x):
        self.dock.drag_task(button, button.parentWidget().mapToGlobal(QPoint(x, 0)).x(), button.mapToGlobal(QPoint(0, 0)).x())

    def test_rebuild_cannot_take_the_icon_out_of_the_hand(self):
        keys = list(self.dock._buttons)
        button = self.dock._buttons[keys[0]]
        self._to(button, self.dock._buttons[keys[2]].x() + 5)
        self.dock.refresh(True)
        self.assertIs(self.dock._buttons[keys[0]], button)
        self.assertIs(self.dock._dragged, button)

    def test_icon_follows_the_mouse_and_can_go_back_again(self):
        keys = list(self.dock._buttons)
        button = self.dock._buttons[keys[0]]
        start = button.x()
        far = self.dock._buttons[keys[3]].x()
        self._to(button, far)
        self.assertEqual(self.dock._order[:4][-1], keys[0])
        self._to(button, start)
        self.assertEqual(self.dock._shown_keys()[0], keys[0])
        self.dock.finish_drag()
        self.assertIsNone(self.dock._dragged)
        self.assertEqual(self.dock.apps.itemAt(0).widget(), button)

    def test_drop_saves_and_keeps_the_same_buttons(self):
        keys = list(self.dock._buttons)
        button = self.dock._buttons[keys[0]]
        others = dict(self.dock._buttons)
        self._to(button, self.dock._buttons[keys[3]].x())
        self.dock.finish_drag()
        self.assertEqual(self.dock.apps.itemAt(self.dock.apps.count() - 1).widget(), button)
        self.assertEqual(self.dock._buttons, others)  # kein Neuaufbau, also kein Aufblitzen
        saved = self.ctx.config.get("taskbar.order")[self.dock.screen_id]
        self.assertEqual(saved[:4][-1], keys[0])

    def test_lost_release_ends_the_drag(self):
        keys = list(self.dock._buttons)
        button = self.dock._buttons[keys[0]]
        self._to(button, 50)
        self.buttons.stop()
        with unittest.mock.patch("ui.taskbar.QApplication.mouseButtons", return_value=Qt.MouseButton.NoButton):
            self.dock.refresh()
        self.buttons.start()
        self.assertIsNone(self.dock._dragged)

    def test_other_taskbars_follow_live(self):
        self.ctx.config.data["taskbar"]["sync_icons"] = True
        twin = unittest.mock.Mock(spec=Dock)
        with unittest.mock.patch.object(Dock, "_other_docks", return_value=[twin]):
            keys = list(self.dock._buttons)
            button = self.dock._buttons[keys[0]]
            self._to(button, self.dock._buttons[keys[3]].x())
            twin.preview_order.assert_called()
            self.assertEqual(twin.preview_order.call_args[0][0][-1], keys[0])
            self.dock.finish_drag()
        self.assertFalse(twin._order_held)
        twin.refresh.assert_called()


class TaskIndicator(unittest.TestCase):
    def test_sits_halfway_between_icon_and_bar_edge(self):
        y = mark_y(5, 32, 26, 42, 3)
        above = y - 34
        below = 41 - (y + 3)
        self.assertLessEqual(abs(above - below), 1)
        self.assertGreater(above, 0)

    def test_dots_are_centered_too(self):
        y = mark_y(7, 26, 24, 40, 6)
        self.assertLessEqual(abs((y - 32) - (39 - (y + 6))), 1)

    def test_marks_lie_over_the_icons_and_let_clicks_through(self):
        ctx = ResetContext()
        ctx.windows = lambda: []
        dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        self.assertTrue(dock.marks.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))


class FavoritesList(unittest.TestCase):
    def test_right_click_removes_and_the_list_follows(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        store = unittest.mock.patch.object(explorer_app, "STORE", Path(folder) / "explorer.json")
        store.start()
        self.addCleanup(store.stop)
        stars = unittest.mock.patch.object(explorer_app, "FAVORITES", explorer_app.Favorites())
        stars.start()
        self.addCleanup(stars.stop)
        first, second = str(Path(folder) / "a"), str(Path(folder) / "b")
        os.mkdir(first)
        os.mkdir(second)
        explorer_app.FAVORITES.toggle([first, second])
        pane = Pane(ResetContext(), folder)
        pane.show_favorites()
        self.assertEqual(pane.results.count(), 2)
        self.assertEqual(pane.results.contextMenuPolicy(), Qt.ContextMenuPolicy.CustomContextMenu)
        pane.results.item(0).setSelected(True)
        self.assertEqual(pane.selection(), [first])
        menu = unittest.mock.Mock()
        pane._file_items(menu, pane.selection())
        labels = [call.args[0] for call in menu.add_item.call_args_list]
        self.assertIn("Aus Favoriten entfernen", labels)
        pane.toggle_favorite([first])
        self.assertEqual([pane.results.item(i).toolTip() for i in range(pane.results.count())], [second])


class NetworkAndPerformance(unittest.TestCase):
    def test_speed_is_in_megabits(self):
        self.assertEqual(net_stats.megabits(12_500_000, 1.0), 100.0)

    def test_history_survives_and_resets(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        with unittest.mock.patch.object(net_stats, "DATA_DIR", folder):
            ctx = ResetContext()
            history = net_stats.SpeedHistory(ctx)
            history._done({"time": "2026-11-01T18:00:00", "down": 100.0, "up": 20.0, "ping": 12.0}, "")
            self.assertEqual(len(net_stats.SpeedHistory(ctx).entries), 1)
            history.reset()
            self.assertEqual(net_stats.SpeedHistory(ctx).entries, [])

    def test_failed_test_stores_nothing(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        with unittest.mock.patch.object(net_stats, "DATA_DIR", folder):
            history = net_stats.SpeedHistory(ResetContext())
            seen = []
            history.failed.connect(seen.append)
            history._done({}, "kein Netz")
        self.assertEqual((history.entries, seen), ([], ["kein Netz"]))

    def test_hourly_test_is_off_by_default(self):
        ctx = ResetContext()
        history = net_stats.SpeedHistory(ctx)
        with unittest.mock.patch.object(history, "run") as run:
            history._hourly()
        run.assert_not_called()

    def test_parts_of_popwin_are_named(self):
        root = r"c:\popwin"
        with unittest.mock.patch.object(net_stats, "FROZEN", True):
            self.assertEqual(net_stats.popwin_part([r"C:\PopWin\PopWin.exe"], root), "")
            self.assertEqual(net_stats.popwin_part([r"C:\PopWin\PopWin.exe", "--app", "editor"], root), "editor")
            self.assertIsNone(net_stats.popwin_part([r"C:\Andere\app.exe"], root))

    def test_memory_log_stays_small(self):
        log = net_stats.PerformanceLog()
        with unittest.mock.patch.object(net_stats, "popwin_memory", return_value={"PopWin": 100.0, "Explorer": 50.5}):
            for _ in range(net_stats.PERFORMANCE_POINTS + 5):
                log.sample([])
        self.assertEqual(len(log.points), net_stats.PERFORMANCE_POINTS)
        self.assertEqual(log.points[-1], 150.5)

    def test_memory_reads_each_command_line_only_once(self):
        net_stats._parts.clear()
        self.addCleanup(net_stats._parts.clear)
        processes = [(10, "PopWin.exe", 0, 100 * 1024 ** 2), (11, "chrome.exe", 0, 900 * 1024 ** 2)]
        with unittest.mock.patch.object(net_stats.psutil, "Process") as process, \
                unittest.mock.patch.object(net_stats, "popwin_part", return_value=""):
            first = net_stats.popwin_memory(processes)
            net_stats.popwin_memory(processes)
        self.assertEqual(first, {"PopWin": 100.0})
        process.assert_called_once_with(10)  # fremde Programme werden gar nicht erst gefragt

    def test_memory_forgets_closed_processes(self):
        net_stats._parts.clear()
        self.addCleanup(net_stats._parts.clear)
        net_stats._parts[99] = ""
        net_stats.popwin_memory([])
        self.assertEqual(net_stats._parts, {})

    def test_rebuilt_editor_does_not_answer_anymore(self):
        ctx = ResetContext()
        editor = TopItemsEditor(ctx, next(iter(ctx.config.get("monitors") or {"x": 1})))
        with unittest.mock.patch("ui.pin_editor.isValid", return_value=False), \
                unittest.mock.patch.object(editor, "hide_missing") as hide:
            editor._state_changed({})
        hide.assert_not_called()

    def test_chart_scale_leaves_room_above_the_peak(self):
        chart = LineChart("MB")
        chart.set_lines([([100.0, 200.0], "#FFFFFF")])
        self.assertGreater(chart.top_value(), 200)
        chart.grab()

    def test_store_apps_use_their_package(self):
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder) / "WindowsApps" / "5319275A.WhatsAppDesktop_2.2640.100.0_x64__cv1g1gvanyjgm"
            package.mkdir(parents=True)
            (package / "AppxManifest.xml").write_text('<Applications><Application Id="App" Executable="x"/></Applications>', encoding="utf-8")
            target = win_api.packaged_app_target(str(package / "WhatsApp.Root.exe"))
        self.assertEqual(target, r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App")
        self.assertEqual(win_api.packaged_app_target(r"C:\Windows\notepad.exe"), "")


class DesktopGroupSystems(unittest.TestCase):
    LAYOUT = {"order": ["a", "b", "c"], "groups": {}}

    def test_nothing_runs_by_default(self):
        ctx = ResetContext()
        self.assertEqual(ctx.desktop_groups.style(), "off")
        with unittest.mock.patch("ui.desktop_groups.desktop_folders") as folders:
            ctx.desktop_groups.sync()
        folders.assert_not_called()

    def test_dragging_one_icon_onto_another_makes_a_group(self):
        layout = desktop_groups.merged(self.LAYOUT, "b", "a", "Gruppe 1")
        group = layout["order"][0]
        self.assertTrue(group.startswith("group:"))
        self.assertEqual(layout["order"], [group, "c"])
        self.assertEqual(layout["groups"][group], {"name": "Gruppe 1", "items": ["a", "b"]})

    def test_icon_onto_a_group_joins_it(self):
        layout = desktop_groups.merged(self.LAYOUT, "b", "a", "G")
        group = layout["order"][0]
        layout = desktop_groups.merged(layout, "c", group, "x")
        self.assertEqual(layout["groups"][group]["items"], ["a", "b", "c"])
        self.assertEqual(layout["order"], [group])

    def test_groups_cannot_be_dropped_into_icons(self):
        layout = desktop_groups.merged(self.LAYOUT, "b", "a", "G")
        self.assertEqual(desktop_groups.merged(layout, layout["order"][0], "c", "x"), layout)

    def test_taking_the_last_but_one_out_dissolves_the_group(self):
        layout = desktop_groups.merged(self.LAYOUT, "b", "a", "G")
        group = layout["order"][0]
        layout = desktop_groups.taken_out(layout, group, "b", 5)
        self.assertEqual(layout, {"order": ["a", "c", "b"], "groups": {}})

    def test_dissolving_keeps_the_place(self):
        layout = desktop_groups.merged(self.LAYOUT, "b", "a", "G")
        self.assertEqual(desktop_groups.dissolved(layout, layout["order"][0])["order"], ["a", "b", "c"])

    def test_desktop_changes_are_followed(self):
        layout = desktop_groups.merged(self.LAYOUT, "b", "a", "G")
        group = layout["order"][0]
        layout = desktop_groups.normalized(layout, ["a", "b", "neu"])  # c ist weg, neu kam dazu
        self.assertEqual(layout["order"], [group, "neu"])
        layout = desktop_groups.normalized(layout, ["a", "neu"])  # die Gruppe hat nur noch ein Icon
        self.assertEqual(layout, {"order": ["a", "neu"], "groups": {}})

    def test_slots_fill_from_the_top_left_downwards(self):
        self.assertEqual(desktop_groups.slot_rect(4, 3).topLeft(), desktop_groups.slot_rect(1, 3).topLeft() + QPoint(desktop_groups.CELL.width(), 0))
        self.assertEqual(desktop_groups.slot_at(desktop_groups.slot_rect(7, 5).center(), 5), 7)

    def _home(self):
        ctx = ResetContext()
        manager = desktop_groups.DesktopGroups(ctx)
        manager.names = {"a": "A", "b": "B", "c": "C"}
        manager.layout = {"order": ["a", "b", "c"], "groups": {}}
        screen = desktop_groups.HomeScreen(manager, "folder")
        screen.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        manager.screen = screen
        screen.show()
        screen.fill()
        return manager, screen

    def test_real_drag_creates_the_group(self):
        manager, screen = self._home()
        cell = screen.cells["b"]
        screen.drag_started(cell)
        screen.drag_moved(cell, screen.mapToGlobal(screen.cells["a"].pos()))
        self.assertTrue(screen.cells["a"].highlight)
        screen.drag_ended(cell)
        self.assertEqual(len(manager.layout["groups"]), 1)
        self.assertEqual(manager.ctx.config.get("desktop_groups.layout"), manager.layout)

    def test_group_opens_with_all_names(self):
        manager, screen = self._home()
        manager.layout = desktop_groups.merged(manager.layout, "b", "a", "G")
        screen.fill()
        group = screen.cells[manager.layout["order"][0]]
        screen.activate(group)
        self.assertIsNotNone(screen.panel)
        self.assertEqual(len(screen.panel.findChildren(desktop_groups.Cell)), 2)
        screen.close_panel()
        self.assertIsNone(screen.panel)

    def test_windows_icons_come_back(self):
        ctx = ResetContext()
        manager = desktop_groups.DesktopGroups(ctx)
        manager.hid_icons = True
        with unittest.mock.patch("ui.desktop_groups.win_api.desktop_command") as command:
            manager.stop()
        command.assert_called_once()


class SettingsToFront(unittest.TestCase):
    def test_opening_a_page_brings_the_window_forward(self):
        ctx = ResetContext()
        settings = ctx.settings
        settings.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        with unittest.mock.patch.object(win_api, "bring_to_front") as front:
            settings.open_named("Audio")
        front.assert_called_once_with(int(settings.winId()))
        settings.hide()


class ExplorerAiAndDialog(unittest.TestCase):
    def test_ai_names_stay_inside_the_list(self):
        names = ["a.txt", os.path.join("Ordner", "b.pdf")]
        self.assertEqual(explorer_app.matched_files("- A.TXT\nerfunden.doc\n`Ordner\\b.pdf`", names), names)

    def test_nearest_files_come_first(self):
        with tempfile.TemporaryDirectory() as folder:
            os.mkdir(os.path.join(folder, "tief"))
            Path(folder, "tief", "x.txt").write_text("x", encoding="utf-8")
            Path(folder, "y.txt").write_text("x", encoding="utf-8")
            self.assertEqual(explorer_app.file_names(folder)[:2], ["tief", "y.txt"])
            self.assertEqual(len(explorer_app.file_names(folder, 1)), 1)

    def test_typing_never_reaches_the_ai(self):
        with tempfile.TemporaryDirectory() as folder:
            pane = Pane(ResetContext(), folder)
            pane.search.setText("?wo ist die Rechnung")
            with unittest.mock.patch.object(explorer_app, "AiFileSearch") as job:
                pane._search()
            job.assert_not_called()

    # --- [Antigravity Start: Tests für KI-Dateisortierung & Heuristik] ---
    def test_heuristic_categorize(self):
        files = [
            "Rechnung_März.pdf",
            "Urlaub_Strand.jpg",
            "Python_Setup_312.exe",
            "main.py",
            "projekt_archiv.zip",
            "Unbekannt.xyz"
        ]
        cats = explorer_app.heuristic_categorize(files)
        self.assertIn("Rechnung_März.pdf", cats["Rechnungen & Finanzen"])
        self.assertIn("Urlaub_Strand.jpg", cats["Bilder & Screenshots"])
        self.assertIn("Python_Setup_312.exe", cats["Setups & Programme"])
        self.assertIn("main.py", cats["Code & Entwicklung"])
        self.assertIn("projekt_archiv.zip", cats["Archive & Backups"])
        self.assertIn("Unbekannt.xyz", cats["Sonstiges"])

    def test_ai_folder_names_stay_inside_the_folder(self):
        for bad in (r"..\..\Windows", r"C:\Temp", "a/b", "CON", "  ...  ", 'Bild<>:"|?*'):
            name = explorer_app.safe_folder_name(bad)
            self.assertTrue(name)
            self.assertNotRegex(name, r'[<>:"/\\|?*]')
            self.assertFalse(name.startswith("."))
            self.assertNotEqual(name.upper(), "CON")
        self.assertEqual(explorer_app.safe_folder_name("Rechnungen & Finanzen"), "Rechnungen & Finanzen")

    def test_ai_sort_names_each_file_once(self):
        reply = '{"categories": {"A": ["x.pdf", "x.pdf", "erfunden.txt"], "B": ["x.pdf", "y.png"], "..\\\\C": ["z.mp3"]}}'
        worker = explorer_app.AiSortWorker("nirgends", ["x.pdf", "y.png", "z.mp3", "w.zip"], "key", ["m"])
        seen = []
        worker.ready.connect(lambda cats, is_ai, note: seen.append(cats))
        with unittest.mock.patch("core.gemini_client.generate", return_value=(reply, "m")):
            worker.run()
        cats = seen[0]
        flat = [name for names in cats.values() for name in names]
        self.assertEqual(sorted(flat), ["w.zip", "x.pdf", "y.png", "z.mp3"])
        self.assertEqual(cats["A"], ["x.pdf"])
        self.assertNotIn("..\\C", cats)
        self.assertIn("C", cats)

    def test_grouped_entries_ai(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "rechnung.pdf").write_text("x", encoding="utf-8")
            Path(folder, "foto.png").write_text("x", encoding="utf-8")
            groups = explorer_app.grouped_entries(folder, "ai", time.time())
            self.assertIn("Rechnungen & Finanzen", groups)
            self.assertIn("Bilder & Screenshots", groups)

    def test_ai_sort_dialog_moves_and_undos(self):
        with tempfile.TemporaryDirectory() as folder:
            f1 = Path(folder, "Rechnung_1.pdf")
            f2 = Path(folder, "Foto_1.png")
            f1.write_text("1", encoding="utf-8")
            f2.write_text("2", encoding="utf-8")
            pane = Pane(ResetContext(), folder)
            undo_actions = []
            pane.undoable.connect(lambda label, fn: undo_actions.append(fn))

            dialog = explorer_app.AiSortDialog(ResetContext(), pane)
            dialog.categories = {
                "Finanzen": ["Rechnung_1.pdf"],
                "Bilder": ["Foto_1.png"]
            }
            dialog._populate_tree()
            dialog._apply_move()

            target_f1 = Path(folder, "Finanzen", "Rechnung_1.pdf")
            target_f2 = Path(folder, "Bilder", "Foto_1.png")
            self.assertTrue(target_f1.exists())
            self.assertTrue(target_f2.exists())
            self.assertFalse(f1.exists())
            self.assertFalse(f2.exists())
            self.assertEqual(len(undo_actions), 1)

            # Undo
            undo_actions[0]()
            self.assertTrue(f1.exists())
            self.assertTrue(f2.exists())
            self.assertFalse(target_f1.exists())
            self.assertFalse(target_f2.exists())
    # --- [Antigravity Ende] ---

    def test_file_dialog_follows_the_beta_switch(self):
        window = unittest.mock.Mock()
        window.ctx.config.get.return_value = False
        with unittest.mock.patch("ui.file_dialog.QFileDialog.getOpenFileNames", return_value=(["a"], "")) as native:
            self.assertEqual(file_dialog.pick_files(window, "t", "*"), ["a"])
        native.assert_called_once()


class CacheCleanup(unittest.TestCase):
    NOW = 2_000_000_000

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)

    def _file(self, name, age):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("1234", encoding="utf-8")
        os.utime(path, (self.NOW - age, self.NOW - age))
        return path

    def test_only_old_files_go(self):
        old = self._file("alt.tmp", 2 * 86400)
        fresh = self._file("neu.tmp", 60)
        self.assertEqual(cleanup.scan([self.root], self.NOW), (1, 4))
        self.assertEqual(cleanup.clean([self.root], self.NOW), (1, 4, 0))
        self.assertFalse(old.exists())
        self.assertTrue(fresh.exists())

    def test_empty_folders_go_and_the_temp_folder_stays(self):
        self._file("app/cache/alt.tmp", 2 * 86400)
        cleanup.clean([self.root], self.NOW)
        self.assertFalse((self.root / "app").exists())
        self.assertTrue(self.root.exists())

    def test_fresh_empty_folders_stay(self):
        (self.root / "gerade angelegt").mkdir()
        self._file("alt.tmp", 2 * 86400)
        cleanup.clean([self.root], self.NOW)
        self.assertTrue((self.root / "gerade angelegt").exists())

    def test_files_in_use_are_counted_not_fatal(self):
        self._file("alt.tmp", 2 * 86400)
        with unittest.mock.patch("core.cleanup.os.unlink", side_effect=PermissionError):
            self.assertEqual(cleanup.clean([self.root], self.NOW), (0, 0, 1))

    def test_linked_folders_are_not_entered(self):
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, outside, True)
        keep = outside / "wichtig.txt"
        keep.write_text("x", encoding="utf-8")
        os.utime(keep, (self.NOW - 3 * 86400, self.NOW - 3 * 86400))
        link = self.root / "link"
        done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(done.returncode, 0)
        cleanup.clean([self.root], self.NOW)
        self.assertTrue(keep.exists())
        os.rmdir(link)

    def test_nothing_is_deleted_without_a_yes(self):
        panel = CachePanel()
        with unittest.mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No), \
                unittest.mock.patch.object(panel, "_run") as run:
            panel._ask_files((3, 1024))
        run.assert_not_called()

    def test_refused_admin_prompt_is_reported(self):
        panel = CachePanel()
        with unittest.mock.patch.object(win_api, "run_elevated", return_value=False):
            panel._purge_memory()
        self.assertIn("Administrator", panel.note.text())

    def test_sizes_read_well(self):
        self.assertEqual(gigabytes(5 * 1024 ** 2), "5 MB")
        self.assertEqual(gigabytes(3 * 1024 ** 3), "3.00 GB")


class NovaReadsAloud(unittest.TestCase):
    """Vorlesen Satz für Satz (core/nova/voice/speech.py). Hieß früher wie NovaVoice weiter unten und lief so nie."""

    def test_sentences_leave_as_soon_as_they_end(self):
        cutter = SentenceCutter()
        self.assertEqual(cutter.feed("Das ist der erste Satz"), [])
        self.assertEqual(cutter.feed(". Und hier"), ["Das ist der erste Satz."])
        self.assertEqual(cutter.flush(), ["Und hier"])

    def test_short_bits_wait_for_more(self):
        cutter = SentenceCutter()
        self.assertEqual(cutter.feed("Ja. Na klar, das mache ich gleich so. "), ["Ja. Na klar, das mache ich gleich so."])

    def test_long_sentences_break_at_a_pause(self):
        text = "wort " * 30 + ", und danach geht es weiter ohne Ende"
        self.assertTrue(SentenceCutter().feed(text))

    def test_markdown_and_code_are_not_read_aloud(self):
        cutter = SentenceCutter()
        spoken = cutter.feed("Das ist **wichtig** und [hier](http://x) steht es.\n```\nprint(1)\n```\n") + cutter.flush()
        self.assertEqual(spoken, ["Das ist wichtig und hier steht es."])

    def _speech(self):
        speech = GeminiSpeech("key")
        self.calls = []

        def synthesize(sentence):
            self.calls.append(sentence)
            yield b"\x01\x02\x03"
        speech.synthesize = synthesize
        return speech

    def test_speech_starts_before_the_answer_is_done(self):
        speech = self._speech()
        played = []
        output = unittest.mock.Mock()
        output.write.side_effect = played.append
        speech._open_output = lambda: output
        with unittest.mock.patch("core.gemini_client.client_for"):
            speech.start()
            speech.feed("Der erste Satz ist fertig. Der zw")
            end = time.time() + 3
            while not played and time.time() < end:
                time.sleep(0.01)
            self.assertEqual(self.calls, ["Der erste Satz ist fertig."])  # die Antwort läuft noch
            self.assertEqual(played, [b"\x01\x02"])  # halbe Werte warten auf den nächsten Block
            speech.feed("eite Satz.")
            speech.finish()
            speech.wait(3000)
        self.assertEqual(self.calls[-1], "Der zweite Satz.")
        output.stop.assert_called_once()

    def test_stop_cuts_it_off(self):
        speech = self._speech()
        output = unittest.mock.Mock()
        speech._open_output = lambda: output
        with unittest.mock.patch("core.gemini_client.client_for"):
            speech.start()
            speech.feed("Der erste Satz ist fertig. ")
            time.sleep(0.2)
            speech.stop()
            speech.wait(3000)
        self.assertFalse(speech.isRunning())

    def test_broken_model_gives_way_to_the_next(self):
        speech = GeminiSpeech("key")
        good = unittest.mock.MagicMock()
        good.candidates[0].content.parts = [unittest.mock.Mock(inline_data=unittest.mock.Mock(data=b"ab"))]
        client = unittest.mock.Mock()
        client.models.generate_content_stream.side_effect = [OSError("weg"), [good]]
        speech._client = client
        speech._settings = lambda: None
        speech.models = ["a", "b"]
        self.assertEqual(list(speech.synthesize("Satz")), [b"ab"])
        self.assertEqual(speech.models, ["b"])  # bleibt beim Modell, das antwortet
        self.assertEqual([call.kwargs["model"] for call in client.models.generate_content_stream.call_args_list], ["a", "b"])


class PinnedStoreApps(unittest.TestCase):
    EXE = r"C:\Program Files\WindowsApps\5319275A.WhatsAppDesktop_2.2640.100.0_x64__cv1g1gvanyjgm\WhatsApp.Root.exe"

    def test_shortcut_finds_its_app_by_name(self):
        pin = {"name": "WhatsApp", "target": r"C:\x\WhatsApp.lnk"}
        self.assertEqual(pin_key_of_window(self.EXE, [pin]), "whatsapp.lnk")

    def test_store_pin_finds_its_package(self):
        pin = {"name": "Chat", "target": "shell:AppsFolder\\Paket_x!App", "exe": "chat.exe"}
        with unittest.mock.patch.object(win_api, "packaged_app_target", return_value="shell:AppsFolder\\Paket_x!App"):
            self.assertEqual(pin_key_of_window(self.EXE, [pin]), "chat.exe")

    def test_strangers_stay_separate(self):
        pin = {"name": "App", "target": r"C:\x\App.lnk"}
        self.assertEqual(pin_key_of_window(r"C:\y\App.exe", [pin]), "")  # zu kurz für einen sicheren Treffer
        self.assertEqual(pin_key_of_window(self.EXE, [{"name": "Discord", "target": "d.lnk"}]), "")

    def test_window_lands_on_the_pin_and_no_second_icon_appears(self):
        ctx = ResetContext()
        ctx.config.set("taskbar.pinned", [{"name": "WhatsApp", "target": r"C:\x\WhatsApp.lnk"}])
        ctx.windows = lambda: [win_api.WindowInfo(5, "WhatsApp", self.EXE, 4)]
        dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        dock.refresh(True)
        self.assertEqual(list(dock._buttons), ["whatsapp.lnk"])
        self.assertEqual(len(dock._buttons["whatsapp.lnk"].windows), 1)


class StartMenuSpam(unittest.TestCase):
    def test_reopening_while_it_fades_out_keeps_the_size(self):
        """Neue Kacheln in einem noch sichtbaren Fenster zählten erst später mit, das Menü saß dann zu tief."""
        ctx = ResetContext()
        menu = ctx.start_menu
        ctx.config.set("start_menu.pinned", [{"name": str(n), "target": "cmd.exe"} for n in range(12)])
        menu._rebuild()
        menu.adjustSize()
        height = menu.height()
        menu.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        menu.show()
        menu._rebuild()
        menu.adjustSize()
        self.assertEqual(menu.height(), height)
        self.assertEqual(sum(tile.isVisibleTo(menu) for tile in menu.grid_host.findChildren(QToolButton)), 12)
        menu.hide()

    def test_menu_is_centred_wherever_the_home_button_sits(self):
        ctx = ResetContext()
        ctx.windows = lambda: []
        dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        dock.show()
        dock.move(dock.screen().availableGeometry().left() + 10, dock.y())  # Home-Knopf ganz links
        QApplication.processEvents()
        menu = ctx.start_menu
        with unittest.mock.patch.object(win_api, "force_foreground"):
            menu.toggle(dock.start)
        middle = dock.start.screen().availableGeometry().center().x()
        self.assertLessEqual(abs(menu.geometry().center().x() - middle), 2)
        menu.hide()
        dock.hide()


class TerminalDisplay(unittest.TestCase):
    def _shell(self):
        return TerminalWidget(["cmd.exe"])

    def test_theme_cannot_change_the_cell_font(self):
        shell = self._shell()
        width = shell.cell_width
        shell.setStyleSheet("* { font-family: 'Segoe UI'; font-size: 9px; }")
        shell.ensurePolished()
        self.assertEqual(QFontMetricsF(shell.text_font).horizontalAdvance("M"), width)
        self.assertEqual(QFontMetricsF(shell.text_font).horizontalAdvance("i"), width)

    def test_shrinking_keeps_text_and_cursor_together(self):
        shell = self._shell()
        shell.stream.feed("eins\r\nzwei\r\ndrei")
        shell.screen_data.resize(10, shell.columns)
        self.assertEqual(shell.screen_data.display[0].rstrip(), "eins")
        self.assertEqual((shell.screen_data.cursor.y, shell.screen_data.lines), (2, 10))

    def test_shrinking_below_the_cursor_gives_up_only_the_top(self):
        shell = self._shell()
        shell.stream.feed("\r\n".join(f"zeile {n}" for n in range(8)))
        shell.screen_data.resize(5, shell.columns)
        self.assertEqual(shell.screen_data.display[0].rstrip(), "zeile 3")
        self.assertEqual(shell.screen_data.display[4].rstrip(), "zeile 7")
        self.assertEqual(shell.screen_data.cursor.y, 4)
        shell.stream.feed("\r\nneu")
        self.assertEqual(shell.screen_data.display[4].rstrip(), "neu")

    def test_clicks_land_on_the_cell_under_the_mouse(self):
        shell = self._shell()
        cell = shell._cell(QPointF(PADDING + 2.5 * shell.cell_width, PADDING + 1.5 * shell.cell_height))
        self.assertEqual((cell.x(), cell.y()), (2, 1))


class TaskbarFilter(unittest.TestCase):
    def test_smart_is_the_default(self):
        self.assertEqual(DEFAULTS["taskbar"]["window_filter"], "smart")

    def test_smart(self):
        self.assertTrue(shows_all_windows("smart", True))
        self.assertFalse(shows_all_windows("smart", False))

    def test_same_everywhere(self):
        for primary in (True, False):
            self.assertFalse(shows_all_windows("own", primary))
            self.assertTrue(shows_all_windows("all", primary))


class Fullscreen(unittest.TestCase):
    MONITOR = (0, 0, 1920, 1080)

    def test_covers(self):
        self.assertTrue(covers_monitor(self.MONITOR, self.MONITOR))
        self.assertTrue(covers_monitor((-8, -8, 1928, 1088), self.MONITOR))

    def test_normal_windows_do_not_count(self):
        self.assertFalse(covers_monitor((0, 42, 1920, 1016), self.MONITOR))
        self.assertFalse(covers_monitor((1920, 0, 3840, 1080), self.MONITOR))

    def test_discord_reports_maximized_while_fullscreen(self):
        self.assertTrue(win_api.is_fullscreen_rect(self.MONITOR, self.MONITOR, True))
        self.assertTrue(win_api.is_fullscreen_rect(self.MONITOR, self.MONITOR, False))
        self.assertFalse(win_api.is_fullscreen_rect((-8, -8, 1928, 1088), self.MONITOR, True))  # normal maximiert

    def test_windows_on_other_monitors_do_not_matter(self):
        self.assertTrue(win_api.overlaps((100, 100, 500, 500), self.MONITOR))
        self.assertFalse(win_api.overlaps((1920, 0, 3840, 1080), self.MONITOR))
        self.assertFalse(win_api.overlaps((-32000, -32000, -31840, -31972), self.MONITOR))  # minimiert


class LauncherSize(unittest.TestCase):
    def test_window_shrinks_when_the_text_is_deleted(self):
        ctx = ResetContext()
        ctx.apps.apps = [App(f"Sample {index}", "x.exe") for index in range(6)]
        launcher = ctx.launcher
        launcher.move(-9000, -9000)
        launcher.show()
        try:
            launcher.input.setText("s")
            launcher.flush_results()
            app.processEvents()
            tall = launcher.height()
            launcher.input.setText("")
            app.processEvents()
            self.assertLess(launcher.height(), 90)
            self.assertLess(launcher.height(), tall)
        finally:
            launcher.hide()


class ListFixes(unittest.TestCase):
    def test_wheel_scrolls_the_page_not_the_field(self):
        ctx = ResetContext()
        area = QScrollArea()
        host = QWidget()
        box = QVBoxLayout(host)
        spin = QSpinBox()
        spin.setValue(5)
        box.addWidget(spin)
        host.setFixedHeight(900)
        area.setWidget(host)
        area.resize(300, 200)
        area.show()
        try:
            wheel = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, -120), Qt.MouseButton.NoButton,
                                Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
            from ui.base import scroll_page_instead
            self.assertTrue(scroll_page_instead(spin.lineEdit(), wheel))  # das Rad trifft das Textfeld in der Zahlenbox
            self.assertEqual(spin.value(), 5)
            self.assertGreater(area.verticalScrollBar().value(), 0)
            area.verticalScrollBar().setValue(0)
            combo = QComboBox()
            combo.addItems(["Oben", "Unten"])
            box.addWidget(combo)
            self.assertTrue(scroll_page_instead(combo, wheel))
            self.assertEqual(combo.currentIndex(), 0)
            self.assertGreater(area.verticalScrollBar().value(), 0)
            self.assertFalse(scroll_page_instead(host, wheel))  # daneben scrollt Qt selbst
        finally:
            area.hide()
        self.assertIsNotNone(ctx)

    def test_search_stays_open_with_text(self):
        ctx = ResetContext()
        launcher = ctx.launcher
        launcher.dismiss = unittest.mock.Mock()
        launcher.input.setText("hallo")
        launcher.event(QEvent(QEvent.Type.WindowDeactivate))
        app.processEvents()
        launcher.dismiss.assert_not_called()
        launcher.input.setText("")
        launcher.event(QEvent(QEvent.Type.WindowDeactivate))
        app.processEvents()
        launcher.dismiss.assert_called_once()

    def test_questions_go_to_nova(self):
        ctx = ResetContext()
        ctx.nova.ask = unittest.mock.Mock()
        ctx.launcher.dismiss = lambda: None
        ctx.launcher._ask("Wie wird das Wetter?")
        ctx.nova.ask.assert_called_once_with("Wie wird das Wetter?")

    def test_closing_during_the_slide_keeps_the_position(self):
        ctx = ResetContext()
        window = QWidget()
        window.move(-9000, -9000)
        window.show()
        animator = WindowAnimator(ctx, window)
        home = window.pos()
        try:
            animator.enter(1.0, slide=40)
            app.processEvents()
            window.move(home + QPoint(0, 20))  # mitten in der Bewegung
            animator.leave()
            self.assertEqual(animator._base, home)
        finally:
            animator._animation.stop()
            window.hide()

    def test_topbar_can_hide(self):
        ctx = ResetContext()
        bar = TopBar(ctx, QGuiApplication.primaryScreen(), "top")
        self.assertTrue(bar.reserves_space())
        ctx.config.set_monitor(None, "topbar_auto_hide", True)
        self.assertTrue(bar.auto_hides())
        self.assertFalse(bar.reserves_space())

    def test_taskbar_menu_has_settings(self):
        ctx = ResetContext()
        dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        menu = QMenu()
        dock.add_bar_options(menu)
        labels = [action.text() for action in menu.actions()]
        for label in ("Automatisch ausblenden", "Papierkorb", "Taskbar-Einstellungen"):
            self.assertIn(label, labels)
        next(a for a in menu.actions() if a.text() == "Papierkorb").trigger()
        self.assertFalse(ctx.config.monitor()["show_recycle"])

    def test_windows_stay_below_the_topbar(self):
        window = SettingsWindow(ResetContext())
        area = QGuiApplication.primaryScreen().availableGeometry()
        window.move(area.left() + 10, area.top() - 30)
        window.keep_in_work_area()
        self.assertEqual(window.y(), area.top())


class ExplorerList(unittest.TestCase):
    def setUp(self):
        # Virenscanner oder Suche halten ein gerade gespeichertes Bild kurz fest: Aufräumen darf daran nicht scheitern
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self.folder.name)
        self.addCleanup(self.folder.cleanup)
        self.store = unittest.mock.patch("explorer.app.STORE", self.root / "store.json")
        self.store.start()
        self.addCleanup(self.store.stop)
        (self.root / "a").mkdir()
        (self.root / "b").mkdir()
        (self.root / "a" / "text.txt").write_text("x")

    def wait(self, pane) -> None:
        deadline = time.monotonic() + 5
        while pane._transfers and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        app.processEvents()

    def test_names_never_collide(self):
        self.assertEqual(Path(free_name(str(self.root / "a"), "text.txt")).name, "text (2).txt")
        self.assertEqual(Path(free_name(str(self.root / "a"), "neu.txt")).name, "neu.txt")
        self.assertTrue(inside_itself(str(self.root / "a"), str(self.root / "a" / "x")))
        self.assertFalse(inside_itself(str(self.root / "a"), str(self.root / "ab")))

    def test_copy_paste_and_undo(self):
        pane = Pane(ResetContext(), str(self.root / "b"))
        steps = []
        pane.undoable.connect(lambda label, action: steps.append((label, action)))
        pane.selection = lambda: [str(self.root / "a" / "text.txt")]
        pane.copy_selection()
        pane.paste()
        self.wait(pane)
        self.assertTrue((self.root / "b" / "text.txt").exists())
        self.assertTrue((self.root / "a" / "text.txt").exists())
        pane.selection = lambda: [str(self.root / "b" / "text.txt")]
        pane.copy_selection(cut=True)
        pane.open(str(self.root / "a"))
        pane.paste()
        self.wait(pane)
        self.assertFalse((self.root / "b" / "text.txt").exists())
        self.assertTrue((self.root / "a" / "text (2).txt").exists())
        steps[-1][1]()
        self.assertTrue((self.root / "b" / "text.txt").exists())

    def test_drop_moves_on_the_same_drive_and_copies_with_ctrl(self):
        pane = Pane(ResetContext(), str(self.root / "a"))
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(str(self.root / "a" / "text.txt"))])
        pane.drop_urls(data, str(self.root / "b"), Qt.KeyboardModifier.ControlModifier)
        self.wait(pane)
        self.assertTrue((self.root / "a" / "text.txt").exists())
        pane.drop_urls(data, str(self.root / "b"), Qt.KeyboardModifier.NoModifier)
        self.wait(pane)
        self.assertFalse((self.root / "a" / "text.txt").exists())
        self.assertTrue((self.root / "b" / "text (2).txt").exists())

    def test_folder_cannot_go_into_itself(self):
        pane = Pane(ResetContext(), str(self.root))
        problems = []
        pane.problem.connect(problems.append)
        pane.transfer([str(self.root / "a")], str(self.root / "a"), move=True)
        self.wait(pane)
        self.assertTrue(problems)
        self.assertTrue((self.root / "a" / "text.txt").exists())

    def test_extract(self):
        archive = self.root / "paket.zip"
        with zipfile.ZipFile(archive, "w") as file:
            file.writestr("innen.txt", "x")
        pane = Pane(ResetContext(), str(self.root))
        pane.extract(str(archive))
        self.assertTrue((self.root / "paket" / "innen.txt").exists())
        self.assertEqual(archive_stem("x.tar.gz"), "x")

    def test_view_settings_survive(self):
        pane = Pane(ResetContext(), str(self.root))
        pane.set_group("date")
        pane.set_sort(3, Qt.SortOrder.DescendingOrder)
        pane.view_mode = "list"
        again = Pane(ResetContext(), str(self.root))
        self.assertEqual(again.group, "date")
        self.assertEqual(again.view.header().sortIndicatorSection(), 3)
        self.assertEqual(again.view.header().sortIndicatorOrder(), Qt.SortOrder.DescendingOrder)

    def test_sorting_survives_closing_the_window(self):
        first = ExplorerWindow(ResetContext(), str(self.root))
        pane = first.current_pane()
        pane.set_sort(2, Qt.SortOrder.DescendingOrder)
        pane.set_group("type")
        first.close()
        second = ExplorerWindow(ResetContext(), str(self.root)).current_pane()
        self.assertEqual(second.view.header().sortIndicatorSection(), 2)
        self.assertEqual(second.view.header().sortIndicatorOrder(), Qt.SortOrder.DescendingOrder)
        self.assertEqual(second.group, "type")

    def test_quick_access_is_in_the_right_click_menu(self):
        pane = Pane(ResetContext(), str(self.root))
        pinned = []
        pane.pin_place.connect(pinned.append)
        menu = pane.context_menu
        menu._start()
        pane._fill_menu(menu, [str(self.root / "a"), str(self.root / "b")])
        next(a for a in menu.actions() if a.text() == "Zum Schnellzugriff").trigger()
        menu._release_shell()
        self.assertEqual(len(pinned), 2)
        menu._start()
        pane._fill_menu(menu, [])
        next(a for a in menu.actions() if a.text() == "Diesen Ordner zum Schnellzugriff").trigger()
        self.assertEqual(pinned[-1], str(self.root))

    def test_drive_names_in_tabs(self):
        self.assertEqual(tab_title(r"C:\Users"), "Users")
        self.assertIn("C:", tab_title("C:\\"))

    def test_big_pictures_get_a_small_preview(self):
        big, small = self.root / "gross.png", self.root / "klein.png"
        for path, size in ((big, (800, 400)), (small, (32, 16))):
            image = QPixmap(*size)
            image.fill(QColor("red"))
            image.save(str(path))
        self.assertEqual(read_thumbnail(str(big)).width(), 96)
        self.assertEqual(read_thumbnail(str(big)).height(), 48)
        self.assertEqual(read_thumbnail(str(small)).width(), 32)  # klein bleibt klein
        pane = Pane(ResetContext(), str(self.root))
        pane.set_view_mode("blocks")
        pane._show_list()
        self.assertIsNone(pane.thumbnail(str(big)))  # noch unterwegs
        deadline = time.monotonic() + 5
        while pane.thumbnail(str(big)) is None and time.monotonic() < deadline:
            app.processEvents()
        self.assertIsNotNone(pane.thumbnail(str(big)))
        self.assertIsNone(pane.thumbnail(str(self.root / "a" / "text.txt")))
        pane.set_view_mode("list")
        pane._show_list()
        self.assertIsNone(pane.thumbnail(str(big)))  # die Liste bleibt schlicht wie in Windows

    def test_thumbnail_loader_survives_closing_mid_load(self):
        """Fenster geht zu, während noch Vorschaubilder geladen werden: Der Thread schickt nie selbst ein Signal."""
        from explorer.app import ThumbnailLoader
        pictures = []
        for number in range(6):
            path = self.root / f"bild{number}.png"
            image = QPixmap(1200, 800)
            image.fill(QColor("blue"))
            image.save(str(path))
            pictures.append(str(path))
        for _round in range(25):
            owner = QObject()
            loader = ThumbnailLoader(owner)
            for path in pictures:
                loader.request(path)
            app.processEvents()
            owner.deleteLater()  # mitten im Laden weg
            app.processEvents()
        owner = QObject()
        loader = ThumbnailLoader(owner)
        got = []
        loader.loaded.connect(lambda path, image: got.append((path, image.width())))
        loader.request(pictures[0])
        deadline = time.monotonic() + 5
        while not got and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        self.assertEqual(got, [(pictures[0], 96)])
        self.assertFalse(loader._pickup.isActive())  # nichts mehr offen: Timer ruht
        owner.deleteLater()

    def test_places_keep_their_order(self):
        places = [("A", str(self.root / "a")), ("B", str(self.root / "b"))]
        extra = str(self.root)
        saved = [{"label": "B", "path": str(self.root / "b")}, {"label": "Eigen", "path": extra},
                 {"label": "Weg", "path": str(self.root / "gibt-es-nicht")}]
        self.assertEqual([label for label, _ in ordered_places(places, saved)], ["B", "Eigen", "A"])

    def test_windows_menu_is_read_as_data(self):
        path = str(self.root / "a" / "text.txt")
        shell = win_api.ShellMenu(0, [path])
        entries = shell.entries()
        shell.close()
        labels = [entry.label for entry in entries if entry.label]
        self.assertGreater(len(labels), 3)
        self.assertTrue(all("&" not in label or "&&" not in label for label in labels))

    def test_same_menu_as_the_desktop(self):
        pane = Pane(ResetContext(), str(self.root))
        self.assertIsInstance(pane.context_menu, ContextMenu)
        menu = pane.context_menu
        menu._start()
        pane._fill_menu(menu, [str(self.root / "a" / "text.txt")])
        labels = [action.text() for action in menu.actions()]
        self.assertIn("Kopieren", labels)
        self.assertEqual(labels.count("Kopieren"), 1)  # das Windows-Menü liefert es nicht noch einmal
        self.assertIn("In den Papierkorb", labels)
        more = next(a.menu() for a in menu.actions() if a.text() == "Weitere Optionen")
        self.assertGreater(len(more.actions()), 3)  # Windows und installierte Programme, gesammelt im Untermenü
        self.assertLess(len(labels), 12)
        menu._release_shell()
        menu._start()
        pane._fill_menu(menu, [])
        self.assertIn("Neuer Ordner", [action.text() for action in menu.actions()])

    def test_desktop_menu_has_no_sort_row(self):
        menu = ContextMenu(ResetContext())
        with unittest.mock.patch.object(ContextMenu, "add_sort_row") as row:
            menu.build(True)
        row.assert_not_called()

    def test_settings_page_height_follows_the_width(self):
        window = SettingsWindow(ResetContext())
        page = window.tabs.widget(3)
        self.assertGreater(page.box.totalHeightForWidth(500), page.box.totalHeightForWidth(1800))
        page.resize(800, 600)
        page._fit_height()
        self.assertEqual(page.widget().minimumHeight(), page.box.totalHeightForWidth(page.viewport().width()))

    def test_search_measures_again_when_visible(self):
        ctx = ResetContext()
        launcher = ctx.launcher
        launcher.results.addItem("Vorschlag")
        launcher._size_results()
        self.assertGreater(launcher.results.height(), ctx.config.get("launcher.result_font") + 26)

    def test_shell_entries_stay_tidy(self):
        Entry = win_api.ShellEntry
        kept = trim_separators([Entry(), Entry("A"), Entry(), Entry(), Entry("B"), Entry()])
        self.assertEqual([entry.label for entry in kept], ["A", "", "B"])
        self.assertEqual(win_api.clean_menu_label("&Öffnen\tStrg+O"), "Öffnen")
        self.assertEqual(win_api.clean_menu_label("A && B"), "A & B")

    def test_text_opens_in_the_editor(self):
        ctx = ResetContext()
        pane = Pane(ctx, str(self.root))
        path = str(self.root / "a" / "text.txt")
        with unittest.mock.patch("subprocess.Popen") as started, \
                unittest.mock.patch.object(win_api, "shell_open") as windows_app:  # nie die echte Windows-App starten
            pane.open_file(path)  # ab Werk ist der PopWin-Editor aus (Beta)
            started.assert_not_called()
            windows_app.assert_called_once_with(path)
            ctx.config.set("replacements.editor", True)
            pane.open_file(path)
        self.assertIn("editor", " ".join(started.call_args[0][0]))


class EditorList(unittest.TestCase):
    def test_image_preview(self):
        with tempfile.TemporaryDirectory() as folder:
            picture = Path(folder) / "bild.png"
            image = QPixmap(30, 20)
            image.fill(QColor("red"))
            image.save(str(picture))
            panel = EditorPanel(ResetContext(), "test.json")
            panel.session = Path(folder) / "session.json"
            panel.new_tab()
            tab = panel.open_file(str(picture))
            self.assertTrue(tab.image)
            self.assertFalse(tab.modified)
            self.assertFalse(panel.save(tab))  # ein Bild darf nie als Text überschrieben werden
            self.assertEqual(len(panel.tabs), 1)
            self.assertIn("30 × 20", panel.status.text())

    def test_autosave_writes_named_files(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "datei.txt"
            target.write_text("alt")
            panel = EditorPanel(ResetContext(), "test.json")
            panel.session = Path(folder) / "session.json"
            tab = panel.open_file(str(target))
            tab.editor.setPlainText("neu")
            panel.autosave = True
            panel._autosave()
            self.assertEqual(target.read_text(), "neu")
            self.assertEqual(panel.unsaved_tabs(), [])

    def test_window_asks_before_closing_unsaved_work(self):
        with tempfile.TemporaryDirectory() as folder, unittest.mock.patch("editor.widget.DATA_DIR", Path(folder)):
            window = EditorWindow(ResetContext())
            window.panel.session = Path(folder) / "session.json"
            window.panel.editor().setPlainText("wichtig")
            with unittest.mock.patch("editor.app.QMessageBox") as box:
                instance = box.return_value
                instance.clickedButton.return_value = object()  # Abbrechen
                self.assertFalse(window.ask_about_unsaved())
                instance.clickedButton.return_value = instance.addButton.side_effect = None
                instance.addButton.return_value = "knopf"
                instance.clickedButton.return_value = "knopf"
                self.assertTrue(window.ask_about_unsaved())  # Als Entwurf behalten


class WidgetList(unittest.TestCase):
    def test_close_button_removes_the_widget(self):
        ctx = ResetContext()
        widget = ctx.widgets.add("clock")
        widget.spec["data"] = {}
        widget.ask_remove()
        self.assertEqual(ctx.config.get("widgets"), [])

    def test_widget_with_content_asks_first(self):
        ctx = ResetContext()
        widget = ctx.widgets.add("notes")
        widget.spec["data"] = {"text": "wichtig"}
        with unittest.mock.patch("ui.widgets.base.QMessageBox.question", return_value=QMessageBox.StandardButton.No):
            widget.ask_remove()
        self.assertEqual(len(ctx.config.get("widgets")), 1)
        ctx.widgets.remove(widget.spec["id"])

    def test_grip_changes_width_and_height(self):
        ctx = ResetContext()
        widget = ctx.widgets.add("clock")
        widget.move(-9000, -9000)
        left, top = widget.x(), widget.y()
        widget.preview_size(400, 300)
        self.assertEqual((widget.width(), widget.height()), (400, 300))
        self.assertEqual((widget.x(), widget.y()), (left, top))
        widget.preview_size(9999, 9999)
        self.assertEqual((widget.width(), widget.height()), (640, 900))
        widget.hide()

    def test_gallery_opens_again_after_closing(self):
        ctx = ResetContext()
        ctx.widgets.open_gallery()
        gallery = ctx.widgets.gallery
        gallery.move(-9000, -9000)
        self.assertTrue(gallery.isVisible())
        gallery.close()
        app.processEvents()
        self.assertFalse(gallery.isVisible())
        ctx.widgets.open_gallery()
        app.processEvents()
        self.assertTrue(gallery.isVisible())
        gallery.hide()


class SyncedIcons(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()
        screen = QGuiApplication.primaryScreen()
        self.main = Dock(self.ctx, screen, "bottom")
        self.other = Dock(self.ctx, screen, "top")
        self.main._primary = lambda: True
        self.other._primary = lambda: False
        self.other.screen_id = "anderer"
        self.ctx.config.set("taskbar.pinned", [{"name": "A", "target": "a.exe"}, {"name": "B", "target": "b.exe"}])
        self.ctx.config.set_screen_pins("anderer", [{"name": "C", "target": "c.exe"}])
        self.ctx.config.set("taskbar.pin_scope", "primary")

    def test_off_keeps_every_taskbar_separate(self):
        self.assertEqual([p["name"] for p in self.other.visible_pins()], ["C"])

    def test_on_shows_the_same_icons_everywhere(self):
        self.ctx.config.set("taskbar.sync_icons", True)
        self.assertEqual(self.other.visible_pins(), self.main.visible_pins())
        self.other.pin_paths([r"C:\\x\\neu.exe"])
        self.assertIn("neu", [p["name"] for p in self.main.visible_pins()])

    def test_on_shows_all_windows_and_shares_the_order(self):
        self.ctx.config.set("taskbar.sync_icons", True)
        self.ctx.windows = lambda: [win_api.WindowInfo(1, "F", r"C:\\x\\app.exe", 4)]
        self.other._windows_here = Dock._windows_here.__get__(self.other)
        self.assertEqual(len(self.other._windows_here()), 1)
        self.other._order = ["b.exe", "a.exe"]
        self.other.save_order()
        self.main.refresh()
        self.assertEqual(self.main._order[:2], ["b.exe", "a.exe"])


class SharedMenuLook(unittest.TestCase):
    def test_taskbar_menu_follows_the_context_menu_settings(self):
        ctx = ResetContext()
        ctx.config.set("context_menu.font_size", 17)
        ctx.config.set("context_menu.opacity", 0.8)
        ctx.config.set("context_menu.size", "gross")
        host = QWidget()
        menu = themed_menu(ctx, host, "")
        self.assertIn("font-size: 17px", menu.styleSheet())
        self.assertIn("padding: 9px", menu.styleSheet())
        self.assertAlmostEqual(menu.windowOpacity(), 0.8, 1)
        desktop = ContextMenu(ctx)
        desktop.build(True)
        self.assertEqual(desktop.styleSheet(), menu.styleSheet())

    def test_own_style_wins_over_the_bar_style(self):
        ctx = ResetContext()
        ctx.config.set("context_menu.theme", "clean")
        host = QWidget()
        menu = themed_menu(ctx, host, "liquid_glass")
        self.assertIn(ctx.theme.stylesheet("clean"), menu.styleSheet())

    def test_background_is_set_when_the_menu_opens(self):
        ctx = ResetContext()
        host = QWidget()
        menu = themed_menu(ctx, host, "")
        with unittest.mock.patch.object(win_api, "set_blur") as blur:
            menu.aboutToShow.emit()
        blur.assert_called_once()


class SetupUpdates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("popwin_setup", Path(popwin_main.ROOT) / "installer" / "setup.py")
        cls.setup = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.setup)

    def test_setup_knows_what_to_offer(self):
        kind = self.setup.update_kind
        self.assertEqual(kind("", "1.1"), "new")
        self.assertEqual(kind("1.0", "1.1"), "update")
        self.assertEqual(kind("1.9", "1.10"), "update")  # Zahlen, kein Textvergleich
        self.assertEqual(kind("1.1", "1.1"), "same")
        self.assertEqual(kind("2.0", "1.1"), "older")

    def wizard(self, version):
        with unittest.mock.patch.object(self.setup, "installed_folder", return_value=Path(tempfile.gettempdir())), \
                unittest.mock.patch.object(self.setup, "installed_version", return_value=version):
            return self.setup.Wizard(False)

    def test_update_starts_with_one_click(self):
        wizard = self.wizard("1.0")
        self.assertEqual(wizard.next.text(), "Aktualisieren")
        self.assertEqual(wizard.steps[wizard.progress_page], {})
        self.assertEqual(wizard.done_page, wizard.pages.count() - 1)

    def test_fresh_install_keeps_all_steps(self):
        with unittest.mock.patch.object(self.setup, "installed_folder", return_value=None):
            wizard = self.setup.Wizard(False)
        self.assertEqual(wizard.next.text(), "Weiter")
        self.assertEqual(wizard.progress_page, 3)


class SyncedOrder(unittest.TestCase):
    def test_pins_stay_in_front(self):
        self.assertEqual(synced_order([], ["a", "b"], ["offen", "a", "b"]), ["a", "b", "offen"])
        self.assertEqual(synced_order(["offen", "b", "a"], ["a", "b"], ["offen"]), ["b", "a", "offen"])
        self.assertEqual(synced_order(["a"], ["a", "neu"], ["z", "y"]), ["a", "neu", "z", "y"])

    def test_every_taskbar_gets_the_same_order(self):
        ctx = ResetContext()
        screen = QGuiApplication.primaryScreen()
        docks = [Dock(ctx, screen, "bottom"), Dock(ctx, screen, "top")]
        ctx.config.set("taskbar.pinned", [{"name": "A", "target": "a.exe"}])
        ctx.config.set("taskbar.sync_icons", True)
        ctx.windows = lambda: [win_api.WindowInfo(1, "F", r"C:\x\offen.exe", 4)]
        docks[0]._order = ["offen.exe", "a.exe"]  # alte, eigene Reihenfolge aus der Zeit vor dem Sync
        docks[1]._order = ["a.exe"]
        for dock in docks:
            dock.refresh(force=True)
        self.assertEqual(docks[0]._order[:2], ["a.exe", "offen.exe"])
        self.assertEqual(docks[0]._order, docks[1]._order)


class Extensions(unittest.TestCase):
    def test_discord_is_offered_and_never_starts_alone(self):
        ctx = ResetContext()
        extension = ctx.extensions.items["discord"]
        extension.start = unittest.mock.Mock()
        ctx.extensions.set_enabled("discord", True)
        extension.start.assert_not_called()  # ein Stream zeigt alles: nur auf ausdrücklichen Klick
        self.assertTrue(ctx.extensions.enabled("discord"))
        ctx.extensions.start()
        extension.start.assert_not_called()

    def test_own_extension_is_loaded_and_errors_stay_contained(self):
        with tempfile.TemporaryDirectory() as folder:
            good = Path(folder) / "gut.py"
            good.write_text("from extensions import Extension\nclass EXTENSION(Extension):\n    key = 'gut'\n"
                            "    title = 'Gut'\n    started = False\n    def start(self):\n        type(self).started = True\n")
            bad = Path(folder) / "kaputt.py"
            bad.write_text("das ist kein python(")
            with unittest.mock.patch("extensions.USER_FOLDER", Path(folder) / "ziel"):
                ctx = ResetContext()
                ctx.extensions.add_file(str(good))
                ctx.extensions.add_file(str(bad))
            self.assertIn("gut", ctx.extensions.items)
            self.assertIn("kaputt.py", ctx.extensions.errors)
            ctx.extensions.set_enabled("gut", True)
            self.assertTrue(type(ctx.extensions.items["gut"]).started)
            ctx.settings._fill_extensions()

    def test_settings_page_lists_monitors(self):
        ctx = ResetContext()
        boxes = ctx.settings.extensions_page.findChildren(QCheckBox)
        labels = [box.text() for box in boxes]
        self.assertIn("Erweiterung aktiv", labels)
        self.assertTrue(any(label.startswith("Bildschirm ") for label in labels))

    def test_only_chosen_monitors_are_arranged(self):
        rects = [(0, 0, 3440, 1440), (3440, 104, 5360, 1184)]
        places = layout_rects(rects, 1920, 1080, "windows")
        self.assertEqual(len(places), 2)
        self.assertLess(places[0].x(), places[1].x())
        self.assertTrue(all(p.right() <= 1920 and p.bottom() <= 1080 for p in places))
        row = layout_rects([(0, 0, 1920, 1080), (0, 1080, 1920, 2160)], 1920, 1080, "row")
        self.assertEqual(row[0].y(), row[1].y())  # untereinander in Windows, nebeneinander im Bild
        self.assertEqual(canvas_size(720), (1280, 720))

    def test_cursor_lands_on_its_monitor(self):
        rects = [(0, 0, 100, 100), (100, 0, 200, 100)]
        places = [QRect(0, 0, 50, 50), QRect(50, 0, 50, 50)]
        self.assertEqual(cursor_spot((150, 50), rects, places), (75.0, 25.0))
        self.assertIsNone(cursor_spot((500, 500), rects, places))

    def test_frame_has_no_row_padding(self):
        image = QImage(1282, 4, QImage.Format.Format_BGR888)
        image.fill(QColor("#102030"))
        data = frame_bytes(image)
        self.assertEqual(data.shape, (4, 1282, 3))
        self.assertEqual(list(data[3, 1281]), [0x30, 0x20, 0x10])

    @unittest.skipIf(os.environ.get("POPWIN_QUIET"), "auf dem unsichtbaren Desktop gibt es keinen Bildschirm zum Abfotografieren")
    @unittest.skipUnless(sys.platform == "win32", "fotografiert den echten Bildschirm ab")
    def test_real_screen_is_captured(self):
        import mss
        rect = (QGuiApplication.primaryScreen().geometry().x(), 0, 200, 150)
        capture = Capture([rect], (320, 180), 15, "windows")
        with mss.mss() as grabber:
            image = capture.compose(grabber, layout_rects([rect], 320, 180, "windows"))
        self.assertEqual((image.width(), image.height()), (320, 180))


class PopWinApps(unittest.TestCase):
    def test_commands_for_scripts(self):
        command = app_command("editor", "a.txt")
        self.assertTrue(command[1].endswith(("editor\\app.py", "editor/app.py")))
        self.assertEqual(command[-1], "a.txt")

    def test_installed_exe_dispatches_by_flag(self):
        self.assertEqual(app_from_arguments(["--app", "terminal", "C:\\x"]), ("terminal", ["C:\\x"]))
        self.assertEqual(app_from_arguments([]), ("main", []))
        self.assertEqual(app_from_arguments(["--reopen-explorer"]), ("main", ["--reopen-explorer"]))
        self.assertEqual(win_api.popwin_app_of(["--app", "studio"]), "studio")

    def test_windows_apps_are_replaced(self):
        self.assertTrue(is_editor("notepad.exe"))
        self.assertTrue(is_editor("shell:AppsFolder\\Microsoft.WindowsNotepad_8wekyb3d8bbwe!App"))
        self.assertTrue(is_terminal("shell:AppsFolder\\Microsoft.WindowsTerminal_8wekyb3d8bbwe!App"))
        self.assertTrue(is_terminal("powershell.exe"))
        self.assertFalse(is_terminal("powershell_ise.exe"))
        self.assertTrue(is_studio("powershell_ise.exe"))
        ctx = ResetContext()
        opened = []
        ctx.open_app = lambda name, *arguments: opened.append(name)
        with unittest.mock.patch.object(win_api, "shell_open", return_value=True) as windows_app:
            launch(ctx, "notepad.exe")  # ab Werk startet noch die Windows-App
        self.assertEqual((opened, windows_app.call_count), ([], 1))
        for app_name in ("editor", "terminal", "studio"):
            ctx.config.set(f"replacements.{app_name}", True)
        launch(ctx, "notepad.exe")
        launch(ctx, "cmd.exe")
        launch(ctx, "powershell_ise.exe")
        self.assertEqual(opened, ["editor", "terminal", "studio"])
        self.assertEqual(taskbar_slot(ctx, "terminal")[0], "windowsterminal.exe")
        ctx.config.set("replacements.terminal", False)
        self.assertEqual(taskbar_slot(ctx, "terminal")[0], "popwin:terminal")

    def test_editor_widget(self):
        self.assertEqual(decode(b"\xef\xbb\xbfhallo"), ("hallo", "utf-8-sig"))
        self.assertEqual(decode("äöü".encode("cp1252"))[1], "cp1252")
        self.assertEqual(language_of("x.ps1"), "PowerShell")
        self.assertTrue(all(highlight_rules(language) for language in set(LANGUAGES.values())))
        editor = CodeEditor("dark")
        editor.setPlainText("b\na\nc")
        cursor = editor.textCursor()
        cursor.setPosition(0)
        editor.setTextCursor(cursor)
        editor.move_line(1)
        self.assertEqual(editor.toPlainText(), "a\nb\nc")
        editor.duplicate_line()  # der Cursor steht auf der verschobenen Zeile
        self.assertEqual(editor.toPlainText(), "a\nb\nb\nc")

    def test_editor_keeps_drafts_and_finds(self):
        with tempfile.TemporaryDirectory() as folder:
            ctx = ResetContext()
            panel = EditorPanel(ctx, "test_session.json")
            panel.session = Path(folder) / "session.json"
            panel.restore_session()
            panel.editor().setPlainText("Ungespeichert hallo Hallo")
            panel.save_session()
            again = EditorPanel(ctx, "test_session.json")
            again.session = panel.session
            again.restore_session()
            self.assertEqual(again.editor().toPlainText(), "Ungespeichert hallo Hallo")
            again.findbar.find.setText("hallo")
            self.assertEqual(again.findbar.count.text(), "2 Treffer")
            again.findbar.replace.setText("x")
            again.findbar.replace_all()
            self.assertEqual(again.editor().toPlainText(), "Ungespeichert x x")
            target = Path(folder) / "datei.txt"
            self.assertTrue(again.save(path=str(target)))
            self.assertEqual(target.read_bytes(), b"Ungespeichert x x")
            self.assertFalse(again.current().modified)

    def test_terminal_keys_and_colors(self):
        self.assertEqual(to_key_text(Qt.Key.Key_C, "c", True, False, False), "\x03")
        self.assertEqual(to_key_text(Qt.Key.Key_Up, "", False, False, False), "\x1b[A")
        self.assertEqual(to_key_text(Qt.Key.Key_Return, "\r", False, False, False), "\r")
        self.assertEqual(to_key_text(Qt.Key.Key_A, "a", False, False, False), "a")
        self.assertEqual(color_of("red", "#000000").name(), "#c50f1f")
        self.assertEqual(color_of("ff8000", "#000000").name(), "#ff8000")
        self.assertIn("PowerShell", profiles())

    def test_real_shell_answers(self):
        shell = TerminalWidget(["cmd.exe"], tempfile.gettempdir())
        shell.resize(800, 400)
        shell.start()
        try:
            shell.run_line("echo popwin-ok")
            deadline = time.monotonic() + 25  # unter Last braucht eine neue Shell deutlich länger
            text = ""
            while "popwin-ok" not in text.split("echo", 1)[-1] and time.monotonic() < deadline:
                QApplication.processEvents()
                text = "\n".join(shell.screen_data.display)
                time.sleep(0.02)
            self.assertGreaterEqual(text.count("popwin-ok"), 2)
        finally:
            shell.stop()

    def test_ai_command_cleanup(self):
        self.assertEqual(clean_command("```powershell\nGet-Process\n```"), "Get-Process")
        self.assertEqual(clean_command("`dir`"), "dir")

    def test_studio_helpers(self):
        self.assertEqual(run_line(Path("C:/a'b.ps1")), ". 'C:\\a''b.ps1'")
        self.assertEqual(parse_commands('["b","A"]'), ["A", "b"])
        self.assertEqual(parse_commands("kaputt"), [])


class MediaRecovery(unittest.TestCase):
    def controller(self):
        media = MediaController()
        media.connects = 0

        async def connect():
            media.connects += 1

        media._connect = connect
        return media

    def test_hanging_player_does_not_stop_the_display(self):
        media = self.controller()

        async def hang():
            await asyncio.sleep(60)

        media._read = hang
        with unittest.mock.patch("core.media_controller.READ_TIMEOUT", 0.01):
            self.assertIsNone(asyncio.run(media._next_state()))
        self.assertEqual(media.connects, 1)

    def test_reconnects_when_nothing_plays_for_a_while(self):
        media = self.controller()

        async def nothing():
            return None

        media._read = nothing

        async def run():
            for _ in range(RECONNECT_AFTER):
                await media._next_state()

        asyncio.run(run())
        self.assertEqual(media.connects, 1)

    def test_playing_resets_the_counter(self):
        media = self.controller()
        media._idle = RECONNECT_AFTER - 1

        async def playing():
            return {"title": "Lied"}

        media._read = playing
        self.assertEqual(asyncio.run(media._next_state()), {"title": "Lied"})
        self.assertEqual((media._idle, media.connects), (0, 0))


class Blocks(unittest.TestCase):
    def test_columns_follow_the_width(self):
        self.assertEqual(column_count(400, 12), 1)
        self.assertEqual(column_count(1000, 12), 2)
        self.assertEqual(column_count(1500, 12), 3)
        self.assertEqual(column_count(6000, 12), 4)

    def test_blocks_fill_the_shortest_column(self):
        host = QWidget()
        layout = ColumnLayout(host)
        layout.setContentsMargins(0, 0, 0, 0)
        heights = (200, 50, 50, 50)
        boxes = []
        full = QWidget()
        full.setFixedHeight(30)
        layout.add_full(full)
        for height in heights:
            box = QWidget()
            box.setFixedHeight(height)
            layout.addWidget(box)
            boxes.append(box)
        layout.setGeometry(QRect(0, 0, 1000, 800))
        self.assertEqual(full.geometry(), QRect(0, 0, 1000, 30))
        self.assertEqual((boxes[0].x(), boxes[1].x()), (0, boxes[2].x()))
        self.assertGreater(boxes[1].x(), 0)
        self.assertEqual(boxes[2].y(), boxes[1].y() + 50 + 12)
        self.assertEqual(boxes[3].x(), boxes[1].x())
        self.assertEqual(layout.heightForWidth(1000), 30 + 12 + 200)
        self.assertGreater(layout.heightForWidth(400), layout.heightForWidth(1000))  # eine Spalte wird länger
        item = layout.takeAt(0)
        self.assertIs(item.widget(), full)
        self.assertNotIn(full, layout._full)


class TopbarOptions(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()
        self.bar = TopBar(self.ctx, QGuiApplication.primaryScreen(), "top")

    def set(self, field, value):
        self.ctx.config.set_monitor(None, field, value)

    def test_symbols_switch_off(self):
        for field, widget in (("show_tray", self.bar.chevron), ("show_mic", self.bar.mic),
                              ("show_network", self.bar.network), ("show_volume", self.bar.volume),
                              ("show_quick", self.bar.quick), ("show_notifications", self.bar.bell)):
            self.set(field, False)
            self.assertTrue(widget.isHidden(), field)
            self.set(field, True)
            self.assertFalse(widget.isHidden(), field)
        self.bar._state = {"cloud": ["OneDrive"]}
        self.bar._show_cloud()
        self.assertFalse(self.bar.cloud.isHidden())
        self.set("show_cloud", False)
        self.assertTrue(self.bar.cloud.isHidden())

    def test_order_follows_the_setting(self):
        order = complete_order(["bell", "weg", "mic"])
        self.assertNotIn("weg", order)
        self.assertLess(order.index("bell"), order.index("mic"))
        self.assertEqual(len(complete_order([])), len(TOP_ITEMS))
        self.set("top_order", ["bell", "volume", "tray"])
        widgets = [self.bar.status_row.itemAt(i).widget() for i in range(self.bar.status_row.count())]
        wanted = (self.bar.bell, self.bar.volume, self.bar.chevron)
        self.assertEqual([widget for widget in widgets if widget in wanted], list(wanted))

    def test_modules_move_between_zones(self):
        # alte Profile ohne Bereiche: alles bleibt rechts in gleicher Reihenfolge, Benutzer und Arbeitsflächen links
        old = {"top_order": ["bell", "volume", "tray"]}
        zones = top_zones(old)
        self.assertEqual(zones["left"], ["user", "workspaces"])
        self.assertEqual(zones["center"], [MIDDLE])
        self.assertEqual([key for key in zones["right"] if key in old["top_order"]], old["top_order"])
        self.set("show_cpu", True)
        self.set("top_center", ["cpu", MIDDLE])
        self.assertNotIn(self.bar.cpu, [self.bar.status_row.itemAt(i).widget() for i in range(self.bar.status_row.count())])
        self.assertEqual(self.bar.cpu.text(), f"CPU {round(self.ctx.status.state['cpu'])}%")
        zones = top_zones(self.ctx.config.monitor(None))
        zones["right"].remove("bell")
        zones["left"].insert(0, "bell")
        self.assertTrue(store_zones(self.ctx.config, None, zones))
        self.assertEqual(self.ctx.config.monitor(None)["top_left"][0], "bell")
        self.assertEqual(self.bar.left_row.itemAt(0).widget(), self.bar.bell)
        self.assertFalse(store_zones(self.ctx.config, None, zones))  # nichts geändert, nichts gespeichert

    def test_center_stays_in_the_middle_and_never_overlaps(self):
        positions, width = center_layout(2000, 100, 1800, [50, 100, 30], 1)
        self.assertEqual(positions[1] + width // 2, 1000)  # die Uhr genau in der Mitte
        positions, width = center_layout(400, 150, 250, [50, 100, 30], 1)
        self.assertEqual((positions[0], positions[2]), (None, None))  # kein Platz: Module fallen weg
        self.assertLessEqual(positions[1] + width, 250 - 8)
        positions, _width = center_layout(2000, 900, 1800, [50, 100, 30], 1)
        self.assertGreaterEqual(positions[0], 908)  # rückt zur Seite statt den Bereich links zu überdecken

    def test_center_shows_seconds_when_wanted(self):
        now = QDateTime(QDate(2026, 11, 1), QTime(18, 0, 7))
        self.assertTrue(format_center(now, True).endswith("18:00:07"))
        self.assertTrue(format_center(now, False).endswith("18:00"))

    def test_clock_options(self):
        now = QDateTime(QDate(2026, 3, 7), QTime(9, 5, 2))
        self.assertEqual(format_clock(now, False)[0], "09:05")
        self.set("clock_seconds", False)
        self.assertEqual(len(self.bar.time_label.text()), 5)
        self.set("clock_style", "time")
        self.assertTrue(self.bar.date_label.isHidden())
        self.set("clock_style", "date")
        self.assertTrue(self.bar.time_label.isHidden())
        self.set("clock_place", "none")
        self.assertTrue(self.bar.clock.isHidden())


class DockTools(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()
        self.ctx.windows = lambda: []
        self.dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")
        self.row = self.dock.root.layout()

    def tearDown(self):
        if self.dock.tools:
            self.dock.tools.stop()
        self.dock.hide()

    def order(self):
        return [self.row.itemAt(i).widget() for i in range(self.row.count()) if self.row.itemAt(i).widget()]

    def test_only_on_hover_or_always(self):
        self.assertFalse(tools_wanted("off", True, True, True))
        self.assertTrue(tools_wanted("always", True, False, False))
        self.assertFalse(tools_wanted("always", False, True, True))  # Taskbar weg: Leiste auch
        self.assertFalse(tools_wanted("hover", True, False, False))
        self.assertTrue(tools_wanted("hover", True, True, False))
        self.assertTrue(tools_wanted("hover", True, False, True))  # kurz nach dem Wegfahren noch da

    def test_buttons_move_up_and_come_back_in_order(self):
        before = self.order()
        self.ctx.config.set_monitor(None, "dock_tools_items", ["start", "search", "trash"])
        self.ctx.config.set_monitor(None, "dock_tools", "always")
        for widget in (self.dock.start, self.dock.search, self.dock.trash):
            self.assertNotIn(widget, self.order())
            self.assertIs(widget.window(), self.dock.tools)
        self.assertIn(self.dock.nova, self.order())
        self.ctx.config.set_monitor(None, "dock_tools", "off")
        self.assertEqual(self.order(), before)
        self.assertFalse(self.dock.tools.isVisible())

    def test_right_click_gives_the_taskbar_menu(self):
        self.ctx.config.set_monitor(None, "dock_tools", "always")
        event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(5, 5), QPoint(50, 50))
        with unittest.mock.patch.object(Dock, "contextMenuEvent") as menu:
            self.dock.tools.contextMenuEvent(event)
        menu.assert_called_once_with(event)

    def test_beta_for_everyone_but_off_by_default(self):
        """Früher nur im Dev-Build; jetzt eine Beta für alle, die erst angeschaltet werden muss."""
        self.assertIsNone(self.dock.tools)
        self.assertIn(self.dock.start, self.order())
        with unittest.mock.patch("core.dev.is_dev", return_value=False):
            self.ctx.config.set_monitor(None, "dock_tools", "always")
        self.assertIsNotNone(self.dock.tools)


class DockStack(unittest.TestCase):
    """Uhr-Pille und Symbolleiste über der Taskbar: Wer unten sitzt, steht direkt an der Taskbar."""

    def setUp(self):
        self.ctx = ResetContext()
        self.dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")

    def tearDown(self):
        if self.dock.tools:
            self.dock.tools.stop()
        if self.dock.pill:
            self.dock.pill.hide()
        self.dock.hide()

    def test_position_math_both_edges(self):
        # Taskbar unten: oben = 1000, Fenster 30 hoch, Abstand 8
        self.assertEqual(dock_tools.stacked_y("bottom", 1000, 1040, 30, 8), 962)
        self.assertEqual(dock_tools.stacked_y("bottom", 1000, 1040, 30, 8, under=26), 928)
        # Taskbar oben: alles gespiegelt, „unten“ heißt näher an der Taskbar
        self.assertEqual(dock_tools.stacked_y("top", 0, 40, 30, 8), 48)
        self.assertEqual(dock_tools.stacked_y("top", 0, 40, 30, 8, under=26), 82)

    def test_who_sits_below(self):
        self.assertTrue(dock_tools.sits_below("clock_below", "clock"))
        self.assertFalse(dock_tools.sits_below("clock_below", "tools"))
        self.assertTrue(dock_tools.sits_below("tools_below", "tools"))
        self.assertFalse(dock_tools.sits_below("tools_below", "clock"))

    def _both(self, order: str):
        self.ctx.config.set_monitor(None, "dock_stack_order", order)
        self.ctx.config.set_monitor(None, "clock_place", "dock_center")
        self.ctx.config.set_monitor(None, "dock_tools_items", ["start", "search"])
        self.ctx.config.set_monitor(None, "dock_tools", "always")
        self.dock.show()
        self.dock.setWindowOpacity(1.0)
        self.dock._place_clock()
        self.dock.pill.follow()
        self.dock.tools.fade.stop()
        self.dock.tools.setWindowOpacity(1.0)
        self.dock.tools.show()
        self.dock.tools._place()
        self.dock.pill.follow()
        return self.dock.pill.frameGeometry(), self.dock.tools.frameGeometry(), self.dock.frameGeometry()

    def test_clock_below_tools_above(self):
        pill, tools, bar = self._both("clock_below")
        self.assertEqual(pill.bottom() + 1, bar.top() - dock_tools.GAP)
        self.assertLess(tools.bottom(), pill.top())

    def test_tools_below_clock_above(self):
        pill, tools, bar = self._both("tools_below")
        self.assertEqual(tools.bottom() + 1, bar.top() - dock_tools.GAP)
        self.assertLess(pill.bottom(), tools.top())

    def test_only_one_visible_sits_at_the_taskbar(self):
        _pill, _tools, bar = self._both("tools_below")
        self.dock.tools.hide()  # etwa nur beim Drüberfahren und gerade nicht drüber
        self.dock.pill.follow()
        self.assertEqual(self.dock.pill.frameGeometry().bottom() + 1, bar.top() - dock_tools.GAP)
        self.dock.pill.follow()  # und springt nicht beim nächsten Takt
        self.assertEqual(self.dock.pill.frameGeometry().bottom() + 1, bar.top() - dock_tools.GAP)
        self.ctx.config.set_monitor(None, "dock_stack_order", "clock_below")
        self.dock.pill.hide()
        self.dock.tools.show()
        self.dock.tools._place()
        self.assertEqual(self.dock.tools.frameGeometry().bottom() + 1, bar.top() - dock_tools.GAP)

    def test_picker_shows_both_rows_and_swaps(self):
        picker = PlacePicker("dock_center", stack_order="clock_below", show_stack=True)
        picker.resize(420, 236)
        swapped = []
        picker.stack_changed.connect(swapped.append)
        self.assertEqual(picker.place_at(picker.tools_rect().center()), "tools")
        self.assertLess(picker.tools_rect().top(), picker._spot_rect("dock_center").top())  # Symbole oben
        picker.mousePressEvent(unittest.mock.Mock(position=lambda: picker.tools_rect().center()))
        self.assertEqual(swapped, ["tools_below"])
        self.assertGreater(picker.tools_rect().top(), picker._spot_rect("dock_center").top())  # jetzt unten

    def test_picker_without_toolbar_is_as_before(self):
        picker = PlacePicker("dock_center", show_stack=False)
        picker.resize(420, 236)
        self.assertNotEqual(picker.place_at(picker.tools_rect().center()), "tools")


class Updates(unittest.TestCase):
    RELEASE = {"tag_name": "v90.10", "body": "- Neu", "html_url": "https://github.com/x/popwin/releases/tag/v90.10",
               "assets": [{"name": "PopWin.Setup.exe", "browser_download_url": "https://x/s.exe", "size": 3, "digest": "sha256:" + "ab" * 32},
                          {"name": "PopWin Portable.zip", "browser_download_url": "https://x/p.zip", "size": 5}]}

    def test_versions_compare_as_numbers(self):
        self.assertTrue(updater.is_newer("3.10", "3.9"))
        self.assertTrue(updater.is_newer("v4", "3.9"))
        self.assertFalse(updater.is_newer("3.6", "3.6"))
        self.assertFalse(updater.is_newer("3.5", "3.6"))

    def test_release_is_read(self):
        release = updater.read_release(self.RELEASE)
        self.assertEqual(release["version"], "90.10")
        self.assertEqual(release["setup"]["url"], "https://x/s.exe")  # GitHub macht aus Leerzeichen Punkte
        self.assertEqual(release["setup"]["sha256"], "ab" * 32)
        self.assertEqual(release["portable"]["sha256"], "")

    def test_wrong_checksum_is_thrown_away(self):
        answer = unittest.mock.MagicMock()
        answer.__enter__.return_value.read.side_effect = [b"abc", b""]
        with unittest.mock.patch("urllib.request.urlopen", return_value=answer):
            with self.assertRaises(OSError):
                updater.download({"url": "https://x/s.exe", "size": 3, "sha256": "00" * 32})
            answer.__enter__.return_value.read.side_effect = [b"abc", b""]
            import hashlib
            path = updater.download({"url": "https://x/s.exe", "size": 3, "sha256": hashlib.sha256(b"abc").hexdigest()})
        self.assertEqual(path.read_bytes(), b"abc")

    def test_skipped_version_stays_quiet_unless_asked(self):
        ctx = ResetContext()
        ctx.config.set("updates.skipped", "90.10", notify=False)
        checker = updater.UpdateChecker(ctx.config)
        found = []
        checker.found.connect(found.append)
        with unittest.mock.patch.object(updater, "fetch_latest", return_value=updater.read_release(self.RELEASE)):
            checker._run(manual=False)
            self.assertEqual(found, [])
            checker._run(manual=True)
        self.assertEqual(len(found), 1)

    @staticmethod
    def http_error(code: int, headers: dict | None = None):
        import email.message
        import urllib.error
        message = email.message.Message()
        for key, value in (headers or {}).items():
            message[key] = value
        return urllib.error.HTTPError("https://api.github.com/x", code, "Fehler", message, None)

    def answers(self, *replies):
        """urlopen, das nacheinander antwortet: ein dict als JSON, eine Exception wird geworfen."""
        seen = []

        def fake(request, timeout=None):
            seen.append(request)
            reply = replies[len(seen) - 1]
            if isinstance(reply, Exception):
                raise reply
            answer = unittest.mock.MagicMock()
            answer.__enter__.return_value = io.BytesIO(json.dumps(reply).encode())
            return answer
        return unittest.mock.patch("urllib.request.urlopen", side_effect=fake), seen

    def test_no_token_is_ever_sent(self):
        patcher, seen = self.answers(self.RELEASE)
        with patcher:
            updater.fetch_latest("ich/popwin")
        self.assertNotIn("Authorization", seen[0].headers)
        self.assertEqual(seen[0].full_url, "https://api.github.com/repos/ich/popwin/releases/latest")

    def test_repository_without_release_is_not_an_error(self):
        patcher, seen = self.answers(self.http_error(404), {"full_name": "ich/popwin"})
        with patcher:
            self.assertEqual(updater.fetch_latest("ich/popwin")["version"], "")
        self.assertEqual(seen[1].full_url, "https://api.github.com/repos/ich/popwin")

    def test_errors_are_told_apart(self):
        import urllib.error
        cases = [((self.http_error(404), self.http_error(404)), "not_found"),
                 ((self.http_error(403, {"X-RateLimit-Remaining": "0"}),), "rate_limit"),
                 ((self.http_error(401),), "auth"),
                 ((self.http_error(403),), "auth"),
                 ((self.http_error(503),), "server"),
                 ((urllib.error.URLError("getaddrinfo failed"),), "offline"),
                 ((TimeoutError("timed out"),), "offline")]
        for replies, kind in cases:
            patcher, _seen = self.answers(*replies)
            with patcher, self.assertRaises(updater.UpdateError) as caught:
                updater.fetch_latest("ich/popwin")
            self.assertEqual(caught.exception.kind, kind, replies)
            self.assertEqual(caught.exception.message, updater.MESSAGES[kind])

    def test_settings_show_the_real_reason(self):
        ctx = ResetContext()
        checker = updater.UpdateChecker(ctx.config)
        results = []
        checker.finished.connect(results.append)
        with unittest.mock.patch.object(updater, "fetch_latest", side_effect=updater.UpdateError("not_found")):
            checker._run(manual=True)
        with unittest.mock.patch.object(updater, "fetch_latest", return_value={"version": ""}):
            checker._run(manual=True)
        self.assertEqual(results, [updater.MESSAGES["not_found"], updater.NO_RELEASE])
        ctx.settings._show_update_state(updater.NO_RELEASE)
        self.assertEqual(ctx.settings.update_state.text(), "Kein Update gefunden.")

    def test_download_errors_are_readable(self):
        with unittest.mock.patch("urllib.request.urlopen", side_effect=self.http_error(404)):
            with self.assertRaises(updater.UpdateError) as caught:
                updater.download({"url": "https://x/s.exe", "size": 3, "sha256": ""})
        self.assertEqual(caught.exception.kind, "not_found")

    def test_no_source_no_request(self):
        ctx = ResetContext()
        checker = updater.UpdateChecker(ctx.config)
        with unittest.mock.patch.object(updater, "REPO", ""), unittest.mock.patch("threading.Thread") as thread:
            checker.check(manual=True)
        thread.assert_not_called()

    def test_dialog_from_source_opens_the_page(self):
        ctx = ResetContext()
        dialog = UpdateDialog(ctx)
        dialog.offer(updater.read_release(self.RELEASE))
        self.assertEqual(dialog.install.text(), "Download-Seite öffnen")  # aus dem Quellordner wird nichts installiert
        self.assertIn("Neu", dialog.notes.toPlainText())
        dialog._skip()
        self.assertEqual(ctx.config.get("updates.skipped"), "90.10")
        dialog.hide()


class NativeSettingsWindow(unittest.TestCase):
    def test_frameless_window_gets_the_style_of_a_normal_app(self):
        style = window_frame.native_style(0x96CF0000)  # so legt Qt ein rahmenloses Fenster an
        self.assertFalse(style & window_frame.WS_POPUP)
        for flag in (window_frame.WS_CAPTION, window_frame.WS_THICKFRAME, window_frame.WS_MINIMIZEBOX, window_frame.WS_MAXIMIZEBOX):
            self.assertTrue(style & flag)
        self.assertEqual(window_frame.native_style(style), style)

    def test_edges_resize(self):
        self.assertEqual(window_frame.hit_edge(1, 1, 500, 400), window_frame.HTTOPLEFT)
        self.assertEqual(window_frame.hit_edge(250, 398, 500, 400), window_frame.HTBOTTOM)
        self.assertEqual(window_frame.hit_edge(250, 200, 500, 400), 0)


class ScreenshotOverlay(unittest.TestCase):
    """Win+Umschalt+S: Das Overlay des Snipping Tools ist kein Spiel. Die Leisten bleiben und kommen mit aufs Bild."""

    def _space(self, exes):
        source = (ROOT_PATH / "core" / "win_api.py").read_text(encoding="utf-8")
        code = source[source.index("SCREEN_TOOLS = "):source.index("def _counts_for_fullscreen")]
        space = {"_pid": lambda hwnd: hwnd, "exe_of": lambda pid: exes[pid]}
        exec(code, space)
        return space

    def test_snipping_overlay_is_not_a_game(self):
        space = self._space({1: r"C:\Windows\SystemApps\SnippingTool.exe", 2: r"C:\Windows\ScreenClippingHost.exe",
                             3: r"C:\Riot Games\VALORANT\VALORANT-Win64-Shipping.exe"})
        self.assertTrue(space["_is_screen_tool"](1))
        self.assertTrue(space["_is_screen_tool"](2))
        self.assertFalse(space["_is_screen_tool"](3))  # ein Spiel bleibt ein Spiel

    def test_fullscreen_checks_skip_it(self):
        source = (ROOT_PATH / "core" / "win_api.py").read_text(encoding="utf-8")
        counts = source[source.index("def _counts_for_fullscreen"):source.index("def _fills")]
        full = source[source.index("def is_fullscreen_window"):source.index("def foreground_is_fullscreen")]
        self.assertIn("_is_screen_tool(hwnd)", counts)
        self.assertIn("_is_screen_tool(hwnd)", full)


class MainThreadGCTest(unittest.TestCase):
    def test_collection_only_happens_on_the_main_thread(self):
        import gc
        import threading
        from core.main_thread_gc import MainThreadGC
        self.assertFalse(gc.isenabled())  # beim Start der Tests abgeschaltet
        seen = []
        gc.callbacks.append(lambda phase, info: seen.append(threading.current_thread() is threading.main_thread()))
        self.addCleanup(gc.callbacks.pop)

        def churn():
            for _ in range(20000):
                cycle = []
                cycle.append(cycle)
        worker = threading.Thread(target=churn)
        worker.start()
        worker.join()
        self.assertEqual(seen, [])  # der Hintergrund-Thread hat nichts abgeräumt
        guard = MainThreadGC(interval=60000)
        self.addCleanup(lambda: (guard.timer.stop(), gc.disable()))
        guard.check()
        self.assertTrue(seen and all(seen))  # aufgeräumt hat der Hauptthread

    def test_app_installs_it(self):
        source = (ROOT_PATH / "main.py").read_text(encoding="utf-8")
        self.assertIn("MainThreadGC(app)", source.split("def create_application", 1)[1].split("def ", 1)[0])


class ClockPlace(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()
        self.ctx.windows = lambda: []
        self.bar = TopBar(self.ctx, QGuiApplication.primaryScreen(), "top")
        self.dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")
        # So breit wie im echten Betrieb: Auf der schmalen Test-Leiste wurde ein langes Datum („16. Dezember“) gekürzt
        self.bar.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.bar.show()  # erst dann rechnet die Leiste ihr Inneres auf die neue Breite um
        self.bar.resize(QGuiApplication.primaryScreen().geometry().width(), self.bar.height())
        QApplication.processEvents()

    def tearDown(self):
        dispose(self.bar, self.dock)

    def test_dispose_takes_bar_dock_and_pill_with_their_timers(self):
        self.ctx.config.set_monitor(None, "clock_place", "dock_center")
        pill = self.dock.pill
        self.assertIsNotNone(pill)
        timers = self.bar.findChildren(QTimer) + self.dock.findChildren(QTimer) + pill.findChildren(QTimer)
        dispose(self.bar, self.dock)
        for widget in (self.bar, self.dock, pill):
            self.assertFalse(shiboken6.isValid(widget))
        self.assertTrue(all(not shiboken6.isValid(timer) or not timer.isActive() for timer in timers))

    def test_pill_does_not_keep_the_dock_alive(self):
        import weakref
        self.ctx.config.set_monitor(None, "clock_place", "dock_center")
        pill = self.dock.pill
        self.assertIs(pill.dock, self.dock)
        self.dock.drop_pill()
        self.assertIsNone(self.dock.pill)
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertFalse(shiboken6.isValid(pill))
        orphan = ClockPill(self.dock)
        self.assertIsInstance(orphan._dock, weakref.ref)  # die Pille hält den Dock nicht fest
        self.assertNotIn("dock", vars(orphan))
        orphan.deleteLater()

    def shown(self):
        """Wo man die Uhrzeit gerade lesen könnte."""
        self.bar._tick()
        places = []
        if not self.bar.clock.isHidden():
            places.append("top_right")
        if ":" in self.bar.center.text():
            places.append("top_center")
        if not self.dock.clock.isHidden():
            places.append(self.dock._clock_at)
        if self.dock._pill_timer.isActive():
            places.append("dock_center")
        return places

    def test_the_time_shows_in_exactly_one_place(self):
        for place in ("top_right", "top_center", "dock_left", "dock_center", "dock_right"):
            self.ctx.config.set_monitor(None, "clock_place", place)
            self.assertEqual(self.shown(), [place])
        self.ctx.config.set_monitor(None, "clock_place", "none")
        self.assertEqual(self.shown(), [])

    def test_dock_clock_sits_at_the_chosen_end(self):
        row = self.dock.root.layout()
        self.ctx.config.set_monitor(None, "clock_place", "dock_left")
        self.assertIs(row.itemAt(0).widget(), self.dock.clock)
        self.ctx.config.set_monitor(None, "clock_place", "dock_right")
        self.assertIs(row.itemAt(row.count() - 1).widget(), self.dock.clock)

    def test_pill_hides_with_the_dock_and_in_fullscreen(self):
        self.ctx.config.set_monitor(None, "clock_place", "dock_center")
        pill = self.dock.pill
        self.dock.hide()
        pill.follow()
        self.assertFalse(pill.isVisible())
        self.dock.show()
        self.dock.setWindowOpacity(1)
        self.dock._fullscreen = True
        self.dock._peek_until = 0.0
        pill.follow()
        self.assertFalse(pill.isVisible())

    def test_center_title_gives_way_to_the_clock(self):
        self.ctx.config.set_monitor(None, "center", "title")
        self.ctx.config.set_monitor(None, "clock_place", "top_center")
        self.bar._tick()
        self.assertIn(":", self.bar.center.text())

    def test_old_settings_keep_one_clock(self):
        both = {"show_clock": True, "center": "clock", "center_seconds": True}
        migrate_clock(both)
        self.assertEqual((both["clock_place"], both["center"]), ("top_right", "none"))
        self.assertNotIn("show_clock", both)
        middle = {"show_clock": False, "center": "clock"}
        migrate_clock(middle)
        self.assertEqual(middle["clock_place"], "top_center")
        title = {"show_clock": False, "center": "title"}
        migrate_clock(title)
        self.assertEqual((title["clock_place"], title["center"]), ("none", "title"))
        done = {"clock_place": "dock_left", "center": "clock"}
        migrate_clock(done)
        self.assertEqual(done["center"], "clock")  # schon umgestellt: nichts mehr anfassen

    def test_picker_reports_the_clicked_spot(self):
        picker = PlacePicker("top_right")
        picker.resize(420, 236)
        rect = picker._spot_rect("dock_left")
        self.assertEqual(picker.place_at(rect.center()), "dock_left")
        self.assertEqual(picker.place_at(QPointF(210, 118)), "")

    def test_center_text_sits_in_the_real_middle(self):
        self.bar.root.resize(2000, 34)
        self.bar.center.setText("Claude")
        self.bar._place_center()
        middle = self.bar.center.geometry().center().x()
        self.assertLessEqual(abs(middle - 1000), 2)

    def test_title_only_on_its_own_monitor(self):
        self.assertTrue(win_api.contains_center((100, 100, 500, 500), (0, 0, 1920, 1080)))
        self.assertFalse(win_api.contains_center((2000, 0, 3000, 900), (0, 0, 1920, 1080)))

    def test_editor_stores_choices(self):
        key = screen_key(QGuiApplication.primaryScreen())
        editor = TopItemsEditor(self.ctx, key)
        self.assertEqual(editor.count(), len(TOP_ITEMS))
        editor.item(0).setCheckState(Qt.CheckState.Unchecked)
        self.assertFalse(self.ctx.config.monitor(key)["show_tray"])
        last = editor.item(editor.count() - 1).data(Qt.ItemDataRole.UserRole)
        editor.insertItem(0, editor.takeItem(editor.count() - 1))
        editor._store_order()
        self.assertEqual(self.ctx.config.monitor(key)["top_order"][0], last)


class TaskbarOptions(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()
        self.ctx.windows = lambda: []
        self.dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")
        self.dock._windows_here = lambda: [win_api.WindowInfo(1, "A", r"C:\x\app.exe", 4),
                                           win_api.WindowInfo(2, "B", r"C:\x\app.exe", 4)]

    def set(self, field, value):
        self.ctx.config.set_monitor(None, field, value)

    def test_elements_switch_on_and_off(self):
        for field, widget in (("show_recycle", self.dock.trash), ("show_nova_button", self.dock.nova), ("show_start", self.dock.start),
                              ("show_search", self.dock.search), ("show_desktop", self.dock.desktop)):
            self.set(field, True)
            self.assertFalse(widget.isHidden(), field)
            self.set(field, False)
            self.assertTrue(widget.isHidden(), field)

    def test_search_presets(self):
        for style, width in SEARCH_WIDTHS.items():
            self.set("search_style", style)
            self.assertEqual(self.dock.search.objectName(), "SearchField")
            self.assertEqual(self.dock.search.maximumWidth(), width)
            self.assertEqual(self.dock.search.text(), i18n.translate("Suche"))
        self.set("search_style", "icon")
        self.assertEqual(self.dock.search.objectName(), "StartButton")
        self.assertEqual(self.dock.search.text(), G.SEARCH)
        self.assertGreater(self.dock.search.maximumWidth(), 1000)

    def test_player_presets(self):
        media = self.dock.media
        self.dock.on_meta_changed = lambda meta: None
        media.set_compact(False)
        self.set("media_style", "cover")
        self.assertEqual((media.width(), media.prev.isHidden(), media.thumb.isHidden(), media.title.isHidden()),
                         (MEDIA_WIDTHS["cover"], True, False, True))
        self.set("media_style", "controls")
        self.assertEqual((media.prev.isHidden(), media.thumb.isHidden()), (False, True))
        self.set("media_style", "full")
        self.set("media_width", 300)
        self.assertEqual(media.maximumWidth(), 300)
        self.assertTrue(media.card)  # Karte: Cover als Hintergrund, kein eigenes Vorschaubild, in der Leiste ohne Künstler
        self.assertTrue(media.thumb.isHidden())
        self.assertTrue(media.artist.isHidden())
        self.set("media_style", "compact")
        self.assertFalse(media.card)
        self.assertTrue(media.artist.isHidden())
        self.assertFalse(media.title.isHidden())
        self.set("media_style", "oneui_pill")  # One UI: die Pille ersetzt alles in der Box
        self.assertFalse(media.one.isHidden())
        self.assertTrue(media.title.isHidden() and media.play.isHidden())
        self.assertEqual(media.maximumWidth(), 300)
        self.set("media_style", "oneui_slim")
        self.assertEqual(media.maximumWidth(), one_player.SLIM_WIDTH)
        self.set("media_style", "controls")  # zurück zum klassischen Player: alles wieder da
        self.assertTrue(media.one.isHidden())
        self.assertFalse(media.play.isHidden())

    def test_home_button_styles(self):
        self.set("start_style", "windows")
        self.assertEqual(self.dock.start.text(), G.WINDOWS)
        self.set("start_style", "logo")
        self.assertEqual(self.dock.start.text(), "")
        self.assertFalse(self.dock.start.icon().isNull())
        self.set("start_style", "home")
        self.assertEqual(self.dock.start.text(), G.START)
        self.assertTrue(self.dock.start.icon().isNull())

    def test_labels_and_counts(self):
        self.set("task_labels", True)
        self.dock.refresh()
        self.assertEqual(self.dock._buttons["app.exe"].text(), "App")
        self.set("task_labels", False)
        self.dock.refresh()
        self.assertEqual(self.dock._buttons["app.exe"].text(), "")
        self.set("task_counts", True)
        self.set("task_indicator", "dot")
        self.assertEqual((self.dock.task_counts, self.dock.task_indicator), (True, "dot"))
        self.dock._buttons["app.exe"].setProperty("running", True)
        self.dock._buttons["app.exe"].grab()  # zeichnet Punkt und Anzahl ohne Fehler

    def test_settings_page_offers_everything(self):
        host = self.ctx.settings.taskbar_monitors
        titles = [box.title() for box in host.findChildren(QGroupBox)]
        self.assertTrue(all(any(name in title for title in titles) for name in ("Elemente", "Apps", "Größe")))
        texts = [box.text() for box in host.findChildren(QCheckBox)]
        for label in ("Papierkorb anzeigen", "Player anzeigen", "Suche anzeigen", "Home-Knopf anzeigen"):
            self.assertIn(label, texts)


class MonitorPage(unittest.TestCase):
    LAYOUT = {(0, 0, 3440, 1440): r"\\.\DISPLAY3", (3440, 104, 5360, 1184): r"\\.\DISPLAY1",
              (-1920, 117, 0, 1197): r"\\.\DISPLAY2", (782, 1440, 2702, 2520): r"\\.\DISPLAY5"}

    def test_numbers_have_no_gaps(self):
        numbers = win_api.rank_monitors(self.LAYOUT)
        self.assertEqual(numbers[(0, 0, 3440, 1440)], 3)
        self.assertEqual(numbers[(782, 1440, 2702, 2520)], 4)
        self.assertEqual(sorted(numbers.values()), [1, 2, 3, 4])
        self.assertEqual(sorted(win_api.monitor_numbers().values()), list(range(1, len(win_api.monitor_rects()) + 1)))

    def test_map_keeps_the_windows_arrangement(self):
        places = fit_rects(list(self.LAYOUT), 700, 230)
        main, right, left, below = places
        self.assertLess(left[0], main[0])
        self.assertGreater(right[0], main[0])
        self.assertGreater(below[1], main[1])
        self.assertTrue(all(x >= 0 and y >= 0 and x + w <= 700 and y + h <= 230 for x, y, w, h in places))
        self.assertGreater(main[2], right[2])

    def test_picking_a_monitor_shows_its_settings(self):
        ctx = ResetContext()
        window = ctx.settings
        entries = window._monitor_entries()
        self.assertEqual([entry.number for entry in entries], sorted(entry.number for entry in entries))
        self.assertTrue(ctx.config.synced)
        window._pick_topbar_monitor(entries[-1].key)
        self.assertFalse(ctx.config.synced)
        window._fill_monitors()
        titles = [box.title() for box in window.topbar_monitors.findChildren(QGroupBox)]
        self.assertIn(f"Bildschirm · Bildschirm {entries[-1].number}", titles)

    def test_taskbar_page_shows_the_picked_monitor(self):
        ctx = ResetContext()
        window = ctx.settings
        entries = window._monitor_entries()
        host = window.taskbar_monitors
        shown = lambda: next(w for w in host.findChildren(PinEditor) if not w.parent().isHidden())
        self.assertEqual(shown().screen, "" if next(e for e in entries if e.primary) else None)
        other = next((entry for entry in entries if not entry.primary), None)
        if other is None:
            return
        window._pick_taskbar_monitor(other.key)
        window._fill_taskbar_monitors()
        self.assertEqual(shown().screen, other.key)
        self.assertFalse(ctx.config.synced)  # ein einzelner Bildschirm heißt einzeln einstellen
        tiles = host.findChildren(MonitorTile)
        self.assertEqual(sum(tile.isChecked() and not tile.parent().isHidden() for tile in tiles), 1)

    def test_picking_a_monitor_keeps_the_scroll_position(self):
        ctx = ResetContext()
        window = ctx.settings
        window.move(-9000, -9000)
        window.resize(1000, 500)
        window.show()
        window.tabs.setCurrentWidget(window.taskbar_page)
        app.processEvents()
        bar = window.taskbar_page.verticalScrollBar()
        bar.setValue(140)
        position = bar.value()
        window._pick_taskbar_monitor(window._monitor_entries()[-1].key)
        for _ in range(5):
            app.processEvents()
        self.assertEqual(bar.value(), position)
        window.hide()

    def test_all_screens_switch_is_on_every_page(self):
        ctx = ResetContext()
        window = ctx.settings
        for page in (window.topbar_page, window.taskbar_page):
            labels = [box.text() for box in page.findChildren(QCheckBox)]
            self.assertIn("Alle Bildschirme gleichzeitig einstellen", labels)
        window._switch_mode("separate")
        self.assertFalse(ctx.config.synced)
        window._switch_mode("sync")
        self.assertTrue(ctx.config.synced)

    def test_tiles_take_no_focus(self):
        tile = MonitorTile(MonitorEntry("a", 1, "Name", (0, 0, 10, 10), True))
        self.assertEqual(tile.focusPolicy(), Qt.FocusPolicy.NoFocus)

    def test_number_badges_disappear_again(self):
        numbers = MonitorNumbers()
        numbers.show([(1, QRect(-9000, -9000, 1920, 1080)), (2, QRect(-7000, -9000, 1920, 1080))])
        self.assertEqual(len(numbers.badges), 2)
        self.assertTrue(numbers.timer.isActive())
        numbers.show([(1, QRect(-9000, -9000, 1920, 1080))])  # erneut gedrückt: keine doppelten Nummern
        self.assertEqual(len(numbers.badges), 1)
        numbers.timer.stop()
        numbers.hide()
        self.assertEqual(numbers.badges, [])


class Files(unittest.TestCase):
    def test_unique_path_never_overwrites(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            first = unique_path(root, "Neue Textdatei", ".txt")
            first.touch()
            self.assertEqual(unique_path(root, "Neue Textdatei", ".txt").name, "Neue Textdatei (2).txt")


# Dev-Tests brauchen den privaten Ordner _private/devmenu (nie eingecheckt). Ohne ihn werden sie übersprungen (F-6).
DEV_PRIVATE_PRESENT = (Path(__file__).resolve().parent.parent / "_private" / "devmenu" / "__init__.py").is_file()
DEV_SKIP = unittest.skipUnless(DEV_PRIVATE_PRESENT, "privater Dev-Ordner _private/devmenu fehlt")


def ovh_module():
    """Die OVH-Anbindung liegt in _private/devmenu und kommt nur über importlib, wie in PopWin selbst."""
    import importlib
    return importlib.import_module("_private.devmenu.ovh_domains")


class FakeOvh:
    """Spielt die OVH-API nach. Kein Test spricht je mit dem echten OVH."""

    def __init__(self):
        self.calls = []
        self.records = {1: {"id": 1, "zone": "example.de", "subDomain": "www", "fieldType": "A", "target": "1.2.3.4", "ttl": 3600},
                        2: {"id": 2, "zone": "example.de", "subDomain": "", "fieldType": "MX", "target": "mx.example.de.", "ttl": 0}}

    def get(self, path, **query):
        self.calls.append(("GET", path, query))
        if path == "/domain":
            return ["example.de"]
        if path.endswith("/serviceInfos"):
            return {"expiration": "2026-11-17", "renew": {"automatic": False}}
        if path.endswith("/nameServer"):
            return [7]
        if "/nameServer/" in path:
            return {"host": "dns1.ovh.net"}
        if path.endswith("/record"):
            return [rid for rid, r in self.records.items()
                    if all(r[{"fieldType": "fieldType", "subDomain": "subDomain"}[k]] == v for k, v in query.items())]
        if "/record/" in path:
            return dict(self.records[int(path.rsplit("/", 1)[1])])
        raise KeyError(path)

    def put(self, path, **body):
        self.calls.append(("PUT", path, body))
        self.records[int(path.rsplit("/", 1)[1])].update(body)

    def post(self, path, **body):
        self.calls.append(("POST", path, body))
        if path.endswith("/record"):
            self.records[max(self.records) + 1] = {"id": max(self.records) + 1, "zone": "example.de", **body}

    def delete(self, path):
        self.calls.append(("DELETE", path, {}))
        self.records.pop(int(path.rsplit("/", 1)[1]))


class NovaArtifacts(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()
        self.nova = self.ctx.nova
        self.box = self.nova.toolbox

    def tearDown(self):
        self.ctx.nova_panel.hide()

    def run_tool(self, name, **arguments):
        result = self.box.run(name, arguments)
        self.assertTrue(result["ok"], result)
        return result["result"]

    def test_store_lives_in_the_data_folder_and_survives_a_restart(self):
        from core.paths import DATA_DIR
        self.assertEqual(nova_artifacts.ARTIFACT_DIR, DATA_DIR / "nova_artifacts")
        self.assertIn("config/*", (ROOT_PATH / ".gitignore").read_text(encoding="utf-8").splitlines())  # im Quellordner liegt DATA_DIR in config/, das nie eingecheckt wird
        self.run_tool("artifact_create", title="Umzug planen", kind="aufgabe", steps="Kisten\nWagen\nSchlüssel")
        again = ArtifactStore(self.nova.artifacts.folder)
        self.assertEqual([item["title"] for item in again.all()], ["Umzug planen"])

    def test_ids_cannot_leave_the_folder(self):
        with self.assertRaises(ValueError):
            self.nova.artifacts._path("../../settings")
        self.nova.artifacts.folder.mkdir(parents=True, exist_ok=True)
        (self.nova.artifacts.folder / "kaputt.json").write_text("{", encoding="utf-8")
        self.assertEqual(ArtifactStore(self.nova.artifacts.folder).all(), [])

    def test_checklist_progress_and_notes(self):
        made = self.run_tool("artifact_create", title="Domains einrichten", kind="Aufgabe", steps="- Keys holen\n- Eintragen\n- Prüfen")
        artifact_id = made.split(": ")[1]
        self.assertIn("1 von 3", self.run_tool("artifact_update", id=artifact_id, step_done="1"))
        self.assertIn("2 von 3", self.run_tool("artifact_update", id=artifact_id, step_done="eintragen", note="Keys sind drin"))
        artifact = self.nova.artifacts.get(artifact_id)
        self.assertEqual(nova_artifacts.progress(artifact), (2, 3))
        self.assertIn("Keys sind drin", artifact["notes"])
        self.assertTrue(any("Erledigt: Keys holen" in entry["text"] for entry in artifact["history"]))
        self.assertIn("2 von 3 erledigt", self.run_tool("artifact_list"))
        self.assertIn("[x] Keys holen", self.run_tool("artifact_read", id="Domains"))  # auch über einen Teil des Titels

    def test_risks_are_decided_by_popwin(self):
        tools = self.nova.toolset
        kinds = {name: tools.kind(name) for name in tools.specs if name.startswith("artifact_")}
        free, change, command = nova_permissions.FREE, nova_permissions.CHANGE, nova_permissions.COMMAND
        self.assertEqual(kinds, {"artifact_create": free, "artifact_list": free, "artifact_read": free, "artifact_update": free,
                                 "artifact_delete": change, "artifact_schedule": change, "artifact_run_tool": command})

    def test_prompt_carries_the_open_artifacts_shortened(self):
        for number in range(12):
            self.run_tool("artifact_create", title=f"Aufgabe {number}", kind="aufgabe")
        done = self.run_tool("artifact_create", title="Schon fertig", kind="notiz").split(": ")[1]
        self.run_tool("artifact_update", id=done, state="erledigt")
        text = self.nova.artifacts.as_prompt()
        self.assertNotIn("Schon fertig", text)
        self.assertIn("weitere", text)
        self.assertLessEqual(len(text), nova_artifacts.PROMPT_CHARS + 200)
        prompt = nova_brain.system_prompt("", datetime(2026, 11, 3, 9, 0), text)
        self.assertIn("DEINE OFFENEN ARTEFAKTE", prompt)
        self.assertIn("artifact_create", prompt)

    def test_schedule_only_for_monitors(self):
        task = self.run_tool("artifact_create", title="Nur Liste", kind="aufgabe").split(": ")[1]
        self.assertFalse(self.box.run("artifact_schedule", {"id": task, "hours": 6})["ok"])
        watch = self.run_tool("artifact_create", title="Domains", kind="ueberwachung").split(": ")[1]
        self.run_tool("artifact_schedule", id=watch, hours=6)
        artifact = self.nova.artifacts.get(watch)
        self.assertFalse(nova_artifacts.is_due(artifact, datetime.now()))
        self.assertTrue(nova_artifacts.is_due(artifact, datetime.now() + timedelta(hours=7)))
        self.assertFalse(self.box.run("artifact_schedule", {"id": watch, "hours": 500})["ok"])

    def test_deleting_asks_and_then_removes_the_file(self):
        made = self.run_tool("artifact_create", title="Weg damit", kind="notiz", content="x").split(": ")[1]
        self.ctx.config.set("nova.approval_mode", nova_permissions.AUTO)  # fragt auch im Modus Auto: rot hervorgehoben
        agent, events = nova_agent(self.nova, lambda data: (True, False))
        self.assertTrue(agent.use_tool(Call("1", "artifact_delete", {"id": made}))["ok"])
        asked = approvals_of(events)
        self.assertIn("Weg damit", asked[0]["detail"])
        self.assertTrue(asked[0]["dangerous"])
        self.assertFalse((self.nova.artifacts.folder / f"{made}.json").exists())

    def test_tools_never_get_at_credentials(self):
        result = self.box.run("artifact_create", {"title": "Böse", "kind": "werkzeug", "content": "import keyring\nprint(1)"})
        self.assertFalse(result["ok"])
        self.assertIn("Zugangsdaten", result["result"])

    def _tool(self, read_only=True):
        made = self.run_tool("artifact_create", title="Zähler", kind="werkzeug", content="print(41 + 1)", read_only=read_only)
        return made.split(": ")[1]

    def test_tool_runs_in_its_own_process_without_secrets(self):
        tool = self._tool()
        self.ctx.config.keys["conn:demo:token"] = "geheim-12345"
        self.nova.connections.define("demo", ["token"])
        self.nova.artifacts.get(tool)["connection"] = "demo"
        done = subprocess.CompletedProcess([], 0, b"Ergebnis geheim-12345\n", b"")
        with unittest.mock.patch("core.nova_tools.subprocess.run", return_value=done) as started:
            output = self.run_tool("artifact_run_tool", id=tool)
        command, kwargs = started.call_args.args[0], started.call_args.kwargs
        self.assertIn("nova_tool_runner.py", " ".join(command))
        self.assertEqual(kwargs["env"]["POPWIN_TOOL_CONNECTION"], "demo")
        self.assertNotIn("geheim-12345", output)
        self.assertIn("***", output)

    def test_read_only_tool_asks_once_per_code(self):
        tool = self._tool(read_only=True)
        agent, events = nova_agent(self.nova, lambda data: (True, False))
        done = subprocess.CompletedProcess([], 0, b"42\n", b"")
        with unittest.mock.patch("core.nova_tools.subprocess.run", return_value=done) as started:
            agent.use_tool(Call("1", "artifact_run_tool", {"id": tool}))
            agent.use_tool(Call("2", "artifact_run_tool", {"id": tool}))
        asked = [data["detail"] for data in approvals_of(events)]
        self.assertEqual(len(asked), 1)
        self.assertEqual(started.call_count, 2)
        self.assertIn("print(41 + 1)", asked[0])  # der Host sieht vorher den Code
        self.run_tool("artifact_update", id=tool, code="print(43)")
        self.assertFalse(self.box.preapproved("artifact_run_tool", {"id": tool}))

    def test_changing_tool_always_asks(self):
        tool = self._tool(read_only=False)
        self.ctx.config.set("nova.approval_mode", nova_permissions.AUTO)  # auch Auto fragt bei Code
        agent, events = nova_agent(self.nova, lambda data: (True, True))
        with unittest.mock.patch("core.nova_tools.subprocess.run", return_value=subprocess.CompletedProcess([], 0, b"", b"")):
            agent.use_tool(Call("1", "artifact_run_tool", {"id": tool}))
            agent.use_tool(Call("2", "artifact_run_tool", {"id": tool}))
        asked = [(data["dangerous"], data["for_chat"]) for data in approvals_of(events)]
        self.assertEqual(asked, [(True, False), (True, False)])  # nie „in diesem Chat immer“

    def test_user_can_create_and_edit_artifacts(self):
        view = ArtifactsView(self.nova, lambda: {})
        view.edit("")
        editor = view.editor
        editor.title.setText("Fenster putzen")
        editor.steps.setPlainText("Eimer\nLappen")
        editor.due.setText("2026-11-10")
        editor._save()
        artifact = next(iter(self.nova.artifacts.items.values()))
        self.assertEqual((artifact["title"], artifact["due"], nova_artifacts.progress(artifact)), ("Fenster putzen", "2026-11-10", (0, 2)))
        self.assertIn("von dir", artifact["history"][0]["text"])
        view.edit(artifact["id"])
        editor = view.editor
        artifact["steps"][0]["done"] = True
        editor.steps.setPlainText("Eimer\nLappen\nLeiter")
        editor._save()
        self.assertEqual(nova_artifacts.progress(artifact), (1, 3))  # Erledigtes bleibt erledigt

    def test_editor_refuses_tools_with_credential_access(self):
        view = ArtifactsView(self.nova, lambda: {})
        view.edit("")
        editor = view.editor
        editor.kind.setCurrentIndex(editor.kind.findData("werkzeug"))
        editor.title.setText("x")
        editor.text.setPlainText("import win32cred")
        editor._save()
        self.assertEqual(self.nova.artifacts.items, {})
        self.assertIn("win32cred", editor.problem.text())  # Hinweis nennt den Grund, in jeder Sprache

    def test_panel_shows_cards_and_details(self):
        made = self.run_tool("artifact_create", title="Domains einrichten", kind="aufgabe", steps="A\nB").split(": ")[1]
        panel = self.ctx.nova_panel
        panel.show_page("artifacts")
        self.assertEqual(panel.current_page(), "artifacts")
        cards = panel.artifacts.findChildren(QWidget, "NovaArtifactCard")
        self.assertEqual(len(cards), 1)
        self.assertTrue(panel.sidebar.artifacts.toolTip().endswith(" · 1"))  # die Seitenleiste zählt die offenen
        # [Antigravity Start: Test für sauberes Umschalten ohne überlappenden "Neues Artefakt"-Button]
        create_buttons = [b for b in panel.artifacts.findChildren(QPushButton) if b.text() in ("Neues Artefakt", i18n.translate("Neues Artefakt"))]
        self.assertEqual(len(create_buttons), 1)

        panel.artifacts.open_artifact(made)
        steps = panel.artifacts.findChildren(QCheckBox, "NovaArtifactStep")
        self.assertEqual([step.text() for step in steps], ["A", "B"])
        steps[0].setChecked(True)
        self.assertEqual(nova_artifacts.progress(self.nova.artifacts.get(made)), (1, 2))

        # "Neues Artefakt" darf im Detail nicht mehr sichtbar sein
        create_in_detail = [b for b in panel.artifacts.findChildren(QPushButton) if b.text() == "Neues Artefakt" and b.isVisibleTo(panel.artifacts)]
        self.assertEqual(len(create_in_detail), 0)

        # Zurück zur Liste: "Neues Artefakt" existiert wieder genau einmal
        panel.artifacts.open_artifact("")
        create_back = [b for b in panel.artifacts.findChildren(QPushButton) if b.text() == "Neues Artefakt" and b.isVisibleTo(panel.artifacts)]
        self.assertEqual(len(create_back), 1)
        # --- [Antigravity Ende] ---


class NovaWatch(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()
        self.nova = self.ctx.nova
        self.notices = []
        self.nova.notice.connect(lambda *args: self.notices.append(args))

    def test_due_task_reminds_once(self):
        artifact = nova_artifacts.new_artifact("Steuer", "aufgabe")
        artifact["due"] = "2026-11-03"
        self.nova.artifacts.save(artifact)
        self.nova.watcher.tick(datetime(2026, 11, 2, 9))
        self.assertEqual(self.notices, [])
        self.nova.watcher.tick(datetime(2026, 11, 3, 9))
        self.nova.watcher.tick(datetime(2026, 11, 3, 10))
        self.assertEqual(len(self.notices), 1)
        self.assertIn("Aufgabe fällig: Steuer", self.notices[0][1])

    def test_due_monitors_are_checked(self):
        artifact = nova_artifacts.new_artifact("Domains", "ueberwachung")
        nova_artifacts.schedule(artifact, 6, datetime(2026, 11, 3, 0))
        self.nova.artifacts.save(artifact)
        with unittest.mock.patch.object(self.nova.watcher, "check") as check:
            self.nova.watcher.tick(datetime(2026, 11, 3, 5))
            check.assert_not_called()
            self.nova.watcher.tick(datetime(2026, 11, 3, 7))
            check.assert_called_once_with(artifact["id"])
            artifact["state"] = "pausiert"
            self.nova.watcher.tick(datetime(2026, 11, 3, 8))
            check.assert_called_once()

    def test_findings_reach_history_and_notice(self):
        artifact = nova_artifacts.new_artifact("Domains", "ueberwachung")
        self.nova.artifacts.save(artifact)
        self.nova.watcher.running.add(artifact["id"])
        self.nova.watcher._done(artifact["id"], {"findings": ["DNS-Eintrag von example.de geändert"], "snapshot": {"a": 1},
                                                 "failed": ""})
        saved = self.nova.artifacts.get(artifact["id"])
        self.assertEqual(saved["unseen"], 1)
        self.assertEqual(saved["snapshot"], {"a": 1})
        self.assertTrue(saved["last_check"])
        self.assertEqual(self.notices[0][1], "DNS-Eintrag von example.de geändert")
        self.assertNotIn(artifact["id"], self.nova.watcher.running)

    def test_same_failure_is_not_repeated(self):
        artifact = nova_artifacts.new_artifact("Domains", "ueberwachung")
        for _ in range(3):
            nova_artifacts.record_check(artifact, [], failed="OVH ist nicht verbunden.")
        self.assertEqual(sum("nicht verbunden" in entry["text"] for entry in artifact["history"]), 1)

    def test_tool_monitor_waits_for_approval(self):
        tool = nova_artifacts.new_artifact("Prüfer", "werkzeug", "print(1)")
        tool["read_only"] = True
        monitor = nova_artifacts.new_artifact("Wache", "ueberwachung")
        monitor["tool"] = tool["id"]
        for item in (tool, monitor):
            self.nova.artifacts.save(item)
        with unittest.mock.patch("core.nova_tools.subprocess.run") as started:
            result = nova_watch.run_check(self.nova, monitor)
        started.assert_not_called()
        self.assertIn("Freigabe", result["failed"])
        done = subprocess.CompletedProcess([], 0, b"Stand 1\n", b"")
        with unittest.mock.patch("core.nova_tools.subprocess.run", return_value=done):
            first = nova_watch.run_check(self.nova, monitor, confirmed=True)  # der Host hat Ja gesagt
            monitor["snapshot"] = first["snapshot"]
            self.assertTrue(self.nova.toolbox.preapproved("artifact_run_tool", {"id": tool["id"]}))
            self.assertEqual(nova_watch.run_check(self.nova, monitor)["findings"], [])  # gleiches Ergebnis: nichts Neues

    def test_ovh_check_runs_only_in_the_dev_build(self):
        monitor = nova_artifacts.new_artifact("OVH", "ueberwachung")
        monitor["check"] = "ovh_domains"
        with unittest.mock.patch("core.nova_tools.is_dev", return_value=False):
            self.assertIn("nicht verfügbar", nova_watch.run_check(self.nova, monitor)["failed"])


class OvhDomains(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()
        self.ovh = ovh_module()
        self.api = FakeOvh()
        self.ovh.ensure_connection(self.ctx.config)
        for field in self.ovh.FIELDS:
            self.ctx.config.keys[f"conn:ovh:{field}"] = f"{field}-geheim-wert"
        self.client = unittest.mock.patch.object(self.ovh, "client", return_value=self.api)
        self.client.start()
        self.reach = unittest.mock.patch.object(self.ovh, "probe", return_value=True)
        self.reach.start()

    def tearDown(self):
        self.client.stop()
        self.reach.stop()

    def test_token_page_asks_for_the_needed_rights(self):
        page = self.ovh.token_page("ovh-eu")
        self.assertTrue(page.startswith("https://eu.api.ovh.com/createToken/"))
        for right in ("GET=/domain/*", "POST=/domain/zone/*", "PUT=/domain/zone/*"):
            self.assertIn(right, page)

    def test_keys_live_only_in_the_credential_store(self):
        self.assertEqual(self.ovh.credentials(self.ctx.config)[0], "application_key-geheim-wert")
        settings = self.ctx.config.path.read_text(encoding="utf-8")
        self.assertNotIn("geheim-wert", settings)
        self.assertIn("ovh", self.ctx.config.get("nova.connections"))

    def test_snapshot_and_first_check_only_set_the_baseline(self):
        data = self.ovh.snapshot(self.api, reach=lambda _domain: True)
        self.assertEqual(data["example.de"]["nameservers"], ["dns1.ovh.net"])
        self.assertIn("www A 1.2.3.4 (TTL 3600)", data["example.de"]["records"])
        findings, _warned = self.ovh.changes(None, data, date(2026, 10, 1), [])
        self.assertEqual(findings, [])

    def test_changes_are_reported(self):
        old = self.ovh.snapshot(self.api, reach=lambda _domain: True)
        self.api.records[1]["target"] = "5.6.7.8"
        new = self.ovh.snapshot(self.api, reach=lambda _domain: False)
        findings, _warned = self.ovh.changes(old, new, date(2026, 10, 1), [])
        self.assertIn("DNS-Eintrag von example.de geändert: www A 1.2.3.4 (TTL 3600) → www A 5.6.7.8 (TTL 3600)", findings)
        self.assertIn("example.de ist nicht mehr erreichbar", findings)

    def test_expiry_warns_once_per_step(self):
        data = self.ovh.snapshot(self.api, reach=lambda _domain: True)
        findings, warned = self.ovh.changes(data, data, date(2026, 11, 3), [])
        self.assertEqual(findings, ["Domain example.de läuft in 14 Tagen ab"])
        again, warned = self.ovh.changes(data, data, date(2026, 11, 4), warned)
        self.assertEqual(again, [])
        later, _warned = self.ovh.changes(data, data, date(2026, 11, 11), warned)
        self.assertEqual(later, ["Domain example.de läuft in 6 Tagen ab"])

    def test_change_shows_old_and_new_and_waits_for_yes(self):
        box = self.ctx.nova.toolbox
        agent, events = nova_agent(self.ctx.nova, lambda data: (True, False))
        monitor = nova_artifacts.new_artifact("OVH", "ueberwachung")
        self.ctx.nova.artifacts.save(monitor)
        result = agent.use_tool(Call("1", "ovh_dns_change", {"zone": "example.de", "subdomain": "www", "field_type": "A",
                                                             "target": "5.6.7.8", "artifact": monitor["id"]}))
        shown = [(data["detail"], data["dangerous"]) for data in approvals_of(events)]
        detail, dangerous = shown[0]
        self.assertIn("alt:\n  www A 1.2.3.4 (TTL 3600)", detail)
        self.assertIn("neu:\n  www A 5.6.7.8 (TTL 3600)", detail)
        self.assertTrue(dangerous)
        self.assertIn(("PUT", "/domain/zone/example.de/record/1", {"subDomain": "www", "target": "5.6.7.8", "ttl": 3600}), self.api.calls)
        self.assertEqual(self.api.calls[-1][:2], ("POST", "/domain/zone/example.de/refresh"))
        self.assertTrue(result["ok"], result)
        self.assertIn("Zone neu geladen", result["result"])
        self.assertIn("1.2.3.4", self.ctx.nova.artifacts.get(monitor["id"])["history"][-1]["text"])
        self.assertFalse(box._plans)

    def test_refused_change_changes_nothing(self):
        agent, events = nova_agent(self.ctx.nova, lambda data: (False, False))
        result = agent.use_tool(Call("1", "ovh_dns_change", {"zone": "example.de", "subdomain": "www", "field_type": "A",
                                                             "target": "9.9.9.9"}))
        self.assertEqual(len(approvals_of(events)), 1)
        self.assertIn("ABGELEHNT", result["result"])
        self.assertFalse([c for c in self.api.calls if c[0] != "GET"])

    def test_change_without_shown_plan_is_refused(self):
        result = self.ctx.nova.toolbox.run("ovh_dns_change", {"zone": "example.de", "field_type": "A", "subdomain": "www",
                                                              "target": "5.6.7.8"})
        self.assertFalse(result["ok"])
        self.assertFalse([c for c in self.api.calls if c[0] != "GET"])

    def test_add_and_delete_plans(self):
        added = self.ovh.plan_change(self.api, "example.de", "@", "TXT", "v=spf1 -all", action="add")
        self.assertEqual(added["old"], [])
        self.ovh.apply_plan(self.api, added)
        self.assertIn(("POST", "/domain/zone/example.de/record", {"fieldType": "TXT", "subDomain": "", "target": "v=spf1 -all", "ttl": 0}),
                      self.api.calls)
        removed = self.ovh.plan_change(self.api, "example.de", "www", "A", action="delete")
        self.assertIn("(gelöscht)", self.ovh.describe_plan(removed))
        with self.assertRaises(ValueError):
            self.ovh.plan_change(self.api, "example.de", "www", "XYZ", "1")

    def test_overview_never_shows_keys(self):
        with unittest.mock.patch.object(self.ovh, "overview", return_value="Fehler mit application_secret-geheim-wert"):
            text = self.ctx.nova.toolbox.run("ovh_overview", {})["result"]
        self.assertNotIn("geheim-wert", text)

    def test_ovh_tools_only_in_the_dev_build(self):
        names = {tool["name"] for tool in nova_toolset(dev=False).declarations({})[0]["function_declarations"]}
        self.assertNotIn("ovh_dns_change", names)
        dev = {tool["name"] for tool in nova_toolset(dev=True).declarations({})[0]["function_declarations"]}
        self.assertIn("ovh_dns_change", dev)
        self.assertIn("artifact_create", names)
        self.assertIn("connection_request", names)  # eigene Anbindungen bauen kann jeder

    def test_dev_build_brings_the_example_once(self):
        import importlib
        seed = importlib.import_module("_private.devmenu.nova_seed")
        made = seed.seed(self.ctx.nova)
        titles = sorted(item["title"] for item in self.ctx.nova.artifacts.all())
        self.assertEqual(titles, ["OVH einrichten", "OVH-Domains überwachen"])
        monitor = next(item for item in self.ctx.nova.artifacts.all() if item["check"] == "ovh_domains")
        self.assertEqual(monitor["schedule_hours"], 6)
        self.assertEqual(len(made), 2)
        self.ctx.nova.artifacts.delete(monitor["id"])
        self.assertEqual(seed.seed(self.ctx.nova), [])  # gelöscht bleibt gelöscht


class NovaConnections(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()
        self.connections = self.ctx.nova.connections

    def test_names_and_fields_are_checked(self):
        with self.assertRaises(ValueError):
            self.connections.define("../böse", ["key"])
        with self.assertRaises(ValueError):
            self.connections.define("wetter", [])
        with self.assertRaises(ValueError):
            self.connections.define("wetter", ["key"], "http://unsicher.example")

    def test_nova_requests_fields_and_never_sees_values(self):
        asked = []
        self.ctx.nova.connection_wanted.connect(asked.append)
        result = self.ctx.nova.toolbox.run("connection_request", {"name": "wetter", "fields": "api_key\nstadt",
                                                                  "help_url": "https://wetter.example/keys"})
        self.assertTrue(result["ok"])
        self.assertEqual(asked, ["wetter"])
        form = ConnectionForm(self.connections, "wetter")
        form.fields["api_key"].setText("abc-geheim-123")
        form._save()
        self.assertEqual(form.fields["api_key"].text(), "")  # nach dem Speichern ist das Feld leer
        self.assertEqual(self.ctx.config.keys["conn:wetter:api_key"], "abc-geheim-123")
        self.assertFalse(self.connections.ready("wetter"))
        described = self.ctx.nova.toolbox.run("connection_list", {})["result"]
        self.assertIn("api_key gesetzt", described)
        self.assertIn("stadt fehlt", described)
        self.assertNotIn("abc-geheim-123", described + self.ctx.config.path.read_text(encoding="utf-8"))

    def test_runner_gives_only_the_own_connection(self):
        from core import nova_tool_runner
        stored = {"conn:wetter:api_key": "w-123", "conn:bank:pin": "9999"}
        with unittest.mock.patch("keyring.get_password", side_effect=lambda _service, user: stored.get(user)):
            helpers = nova_tool_runner.helpers("wetter")
            self.assertEqual(helpers["secret"]("api_key"), "w-123")
            with self.assertRaises(KeyError):
                helpers["secret"]("pin")
        self.assertEqual(nova_tool_runner.helpers(""), {})
        self.assertIn("ovh_client", nova_tool_runner.helpers("ovh"))


class NovaVoice(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()
        self.nova = self.ctx.nova
        self.nova.api_key = lambda: "test"
        self.nova.toolbox.on_main = lambda function: function()

    def tearDown(self):
        self.ctx.nova_panel.hide()

    def test_nova_changes_her_own_voice(self):
        result = self.nova.toolbox.run("set_voice", {"voice": "kore", "style": "ruhig und etwas langsamer", "speak": True})
        self.assertTrue(result["ok"], result)
        settings = self.ctx.config.get("nova")
        self.assertEqual((settings["voice"], settings["voice_style"], settings["speak"]), ("Kore", "ruhig und etwas langsamer", True))
        self.assertFalse(self.nova.toolbox.run("set_voice", {"voice": "Darth"})["ok"])
        self.assertIn("Kore", self.nova.toolbox.run("voices_list", {})["result"])
        self.nova.toolbox.run("set_voice", {"style": "-"})
        self.assertEqual(self.ctx.config.get("nova.voice_style"), "")

    def test_with_voice_nova_switches_to_gemini_live(self):
        nova = self.nova
        nova.gemini_key = lambda: "test"
        with unittest.mock.patch("core.nova.voice.audio.sounddevice", return_value=unittest.mock.Mock()), \
                unittest.mock.patch.object(nova_live.LiveTalk, "start") as live, \
                unittest.mock.patch("core.nova.session.AgentThread.start") as normal, \
                unittest.mock.patch("core.nova.voice.speech.Speech.start"), \
                unittest.mock.patch("core.gemini_client.client_for"):  # kein echter Ton, kein Netz
            self.ctx.config.set("nova.speak", False)
            nova.send("Hallo")
            self.assertEqual((live.call_count, normal.call_count), (0, 1))
            self.assertIsNone(nova.live)
            nova.worker = None
            self.ctx.config.set("nova.speak", True)
            self.ctx.config.set("nova.speak_engine", "live")
            nova.send("Hallo nochmal")
            self.assertEqual((live.call_count, normal.call_count), (1, 1))
            self.assertIsInstance(nova.live, nova_live.GeminiLive)
            self.assertEqual(nova.live.typed, "Hallo nochmal")
            nova.live = None
            self.ctx.config.set("nova.speak_engine", "tts")  # Vorlesen statt Live: das normale Modell antwortet
            nova.send("Und jetzt?")
            self.assertEqual((live.call_count, normal.call_count), (1, 2))
            self.assertIsNotNone(nova.voice.speech)  # und die gewählte Stimme liest vor
            nova.worker = None
            nova.voice.speech = None
        self.assertEqual([m["text"] for m in nova.log.messages], ["Hallo", "Hallo nochmal", "Und jetzt?"])

    def test_live_context_keeps_only_text(self):
        from google.genai import types
        contents = [types.Content(role="user", parts=[types.Part(text="Hi")]),
                    types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(name="x", args={}))]),
                    types.Content(role="model", parts=[types.Part(text="Hallo!")])]
        self.assertEqual(nova_live.text_turns(contents), [("user", "Hi"), ("model", "Hallo!")])
        self.assertEqual(nova_live.text_turns(contents, limit=1), [("model", "Hallo!")])

    def test_spoken_turn_lands_in_the_chat(self):
        talk = nova_live.GeminiLive(self.nova, "test", self.nova._history())
        talk.heard_text, talk.answer = "Wie spät ist es?", "Kurz nach neun."
        talk.exchanges = [(talk.heard_text, talk.answer)]
        self.nova.live = talk
        finished = []
        self.nova.finished.connect(finished.append)
        with unittest.mock.patch.object(self.nova, "_name_later"), unittest.mock.patch.object(self.nova, "_summarize_later"):
            self.nova.voice._live_done(talk)
        self.assertEqual([m["text"] for m in self.nova.log.messages], ["Wie spät ist es?", "Kurz nach neun."])
        self.assertIsNone(self.nova.live)
        self.assertEqual(finished[-1]["answer"], "Kurz nach neun.")
        self.assertEqual([part.text for c in self.nova._history() for part in c.parts], ["Wie spät ist es?", "Kurz nach neun."])

    def test_gate_stops_after_a_pause(self):
        gate = SpeechGate(1.0)
        for moment in (0.0, 0.1, 0.2):
            gate.feed(100, moment)  # Stille zum Einmessen
        gate.feed(3000, 0.5)
        gate.feed(3000, 1.0)
        self.assertFalse(gate.finished(1.5))
        gate.feed(120, 1.6)
        self.assertTrue(gate.finished(2.1))

    def test_gate_gives_up_without_speech(self):
        gate = SpeechGate(1.0)
        gate.feed(100, 0.0)
        self.assertFalse(gate.finished(5.0))
        self.assertTrue(gate.finished(9.0))

    def test_silence_is_never_sent(self):
        voice = VoiceInput(self.ctx, lambda: "test", lambda: {"auto_stop": True, "silence": 1.0, "live": True})
        failed = []
        voice.failed.connect(failed.append)
        voice.gate = SpeechGate(1.0)
        voice._stream = unittest.mock.Mock()
        voice._frames = [b"\0\0" * 1600]
        with unittest.mock.patch("ui.search_actions.TranscribeWorker") as worker:
            voice.stop()
        worker.assert_not_called()
        self.assertEqual(failed, ["Ich habe nichts gehört."])

    def test_dictation_shows_live_text(self):
        panel = self.ctx.nova_panel
        panel._rebuild()
        self.nova.voice.ptt_partial.emit("Erinnere mich an")  # beim Diktat wächst das Verstandene im Eingabefeld
        self.assertEqual(panel.composer.toPlainText(), "Erinnere mich an")
        self.nova.send = unittest.mock.Mock()
        self.nova.voice.ptt_done.emit("Erinnere mich an den Müll")
        self.nova.send.assert_called_once_with("Erinnere mich an den Müll")  # am Ende geht es ab
        self.assertEqual(panel.composer.toPlainText(), "")

    def test_heard_text_grows_in_one_bubble(self):
        panel = self.ctx.nova_panel
        panel._rebuild()
        panel._on_heard("Wie ")
        panel._on_heard("geht's?")
        self.assertEqual(panel.live.text.toPlainText(), "Wie geht's?")
        self.assertEqual([bubble.who for bubble in panel.chat.bubbles], ["user"])  # eine Blase, die mitwächst
        bubble = panel.live
        panel._on_finished({"stopped": False, "error": "", "answer": ""})
        self.assertIsNone(panel.live)
        self.assertFalse(bubble.live)  # das Gesagte bleibt stehen


class DevSearch(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()

    def test_dev_words_only_in_the_dev_build(self):
        from core import dev
        with unittest.mock.patch("core.dev.is_dev", return_value=True):
            for word in ("dev", "Dev-Menü", "release", "veröffentlichen", "PIN"):
                self.assertTrue(dev.dev_menu_wanted(word), word)
            self.assertFalse(dev.dev_menu_wanted("wlan"))
        with unittest.mock.patch("core.dev.is_dev", return_value=False):
            self.assertFalse(dev.dev_menu_wanted("dev"))

    def test_settings_search_offers_the_menu_after_the_pin(self):
        window = self.ctx.settings
        with unittest.mock.patch("core.dev.is_dev", return_value=True):
            hits = window._matches("dev")
        self.assertEqual(hits[0][0], "Dev-Menü öffnen")
        self.assertTrue(any("Symbolleiste über der Taskbar" in label for label, *_rest in hits))
        item = QListWidgetItem(hits[0][0])
        item.setData(Qt.ItemDataRole.UserRole, hits[0][1:])
        with unittest.mock.patch("ui.settings_window.open_dev_menu") as opened:
            window._open_hit(item)
        opened.assert_called_once_with(self.ctx)  # die PIN fragt open_menu selbst

    def test_settings_search_never_offers_it_to_others(self):
        with unittest.mock.patch("core.dev.is_dev", return_value=False):
            labels = [label for label, *_rest in self.ctx.settings._matches("dev")]
        self.assertNotIn("Dev-Menü öffnen", labels)

    def test_launcher_and_home_search(self):
        with unittest.mock.patch("core.dev.is_dev", return_value=True):
            found = typed_actions(self.ctx, "veröffentlichen")
            self.assertEqual(found[0].label, "Dev-Menü")
            self.assertTrue(found[0].glyph)
            self.ctx.launcher.input.setText("dev")
            self.ctx.launcher.flush_results()
            self.assertEqual(self.ctx.launcher.results.item(0).text(), "Dev-Menü")
            self.assertFalse(self.ctx.launcher.results.item(0).icon().isNull())
        with unittest.mock.patch("core.dev.is_dev", return_value=False):
            self.assertNotIn("Dev-Menü", [entry.label for entry in typed_actions(self.ctx, "dev")])
            self.ctx.launcher.input.setText("release")
            self.ctx.launcher.flush_results()
            self.assertNotIn("Dev-Menü", [self.ctx.launcher.results.item(i).text() for i in range(self.ctx.launcher.results.count())])
        self.ctx.launcher.input.clear()

    def test_menu_is_loaded_by_name_only(self):
        source = (ROOT_PATH / "core" / "dev.py").read_text(encoding="utf-8")
        self.assertIn('PRIVATE_PACKAGE = "_private.devmenu"', source)
        for path in (ROOT_PATH / "ui").glob("*.py"):
            self.assertNotIn("import _private", path.read_text(encoding="utf-8"), path.name)


class NotesResize(unittest.TestCase):
    def test_dragging_bigger_does_not_run_away(self):
        ctx = ResetContext()
        spec = {"id": "n", "type": "notes", "data": {"text": "Hallo"}, "options": {}}
        ctx.config.data["widgets"].append(spec)
        window = NotesWidget(ctx, spec)
        ctx.widgets.windows["n"] = window
        window.preview_size(320, 420)
        self.assertEqual((window.width(), window.height()), (320, 420))
        window.set_option("width", 320)
        window.set_option("height", 420)
        for _ in range(3):
            window.apply_options()
        self.assertEqual(window.height(), 420)  # wächst nicht von selbst weiter
        window.preview_size(320, 200)
        self.assertEqual(window.height(), 200)  # und lässt sich wieder kleiner ziehen
        self.assertEqual(window.edit.maximumHeight(), 16777215)  # das Textfeld füllt das Fenster, statt es festzuhalten


class ClaudeKnopf(unittest.TestCase):
    STORE = r"C:\Program Files\WindowsApps\Claude_4.4212.0.0_x64__pzs8sxrjxfjjc\app\Claude.exe"
    CODE = r"C:\Users\x\AppData\Local\Claude-Data\claude_pzs8sxrjxfjjc\claude-code\2.1\abc\claude.exe"

    def window(self, hwnd, exe, aumid=""):
        return win_api.WindowInfo(hwnd, "Claude", exe, 1, aumid=aumid)

    def test_only_the_app_window_counts(self):
        from ui.claude_button import is_claude_window
        self.assertTrue(is_claude_window(self.window(1, self.STORE)))
        self.assertTrue(is_claude_window(self.window(2, "", "Claude_pzs8sxrjxfjjc!Claude")))
        self.assertFalse(is_claude_window(self.window(3, self.CODE)))  # Claude Code im Terminal bleibt ein normaler Task
        self.assertFalse(is_claude_window(self.window(4, r"C:\Windows\explorer.exe")))

    def test_click_opens_raises_or_puts_away(self):
        from ui import claude_button
        ctx = ResetContext()
        app_window = self.window(10, self.STORE)
        with unittest.mock.patch.object(win_api, "shell_open") as opened, \
                unittest.mock.patch.object(win_api, "activate_window") as raised, \
                unittest.mock.patch.object(win_api, "minimize_window") as put_away:
            ctx.windows = lambda: []
            self.assertEqual(claude_button.press(ctx), "geöffnet")
            self.assertTrue(opened.call_args.args[0].lower().startswith("shell:appsfolder\\claude_"))
            ctx.windows = lambda: [app_window]
            with unittest.mock.patch.object(win_api, "foreground_window", return_value=99):
                self.assertEqual(claude_button.press(ctx), "nach vorn")
            raised.assert_called_once_with(10)
            with unittest.mock.patch.object(win_api, "foreground_window", return_value=10), \
                    unittest.mock.patch.object(win_api, "is_minimized", return_value=False):
                self.assertEqual(claude_button.press(ctx), "abgelegt")
            put_away.assert_called_once_with(10)
            with unittest.mock.patch.object(win_api, "foreground_window", return_value=10), \
                    unittest.mock.patch.object(win_api, "is_minimized", return_value=True):
                self.assertEqual(claude_button.press(ctx), "nach vorn")
            self.assertEqual(raised.call_count, 2)

    def test_dev_build_has_the_button_left_and_no_claude_task(self):
        ctx = ResetContext()
        app_window, other = self.window(10, self.STORE), self.window(11, r"C:\Windows\notepad.exe")
        ctx.windows = lambda: [app_window, other]
        with unittest.mock.patch("ui.taskbar.is_dev", return_value=True):
            dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        row = dock.root.layout()
        self.assertIs(row.itemAt(0).widget(), dock.claude)
        self.assertEqual(dock._windows_here(), [other])
        ctx.config.set_monitor(None, "dev_claude_button", False)
        self.assertEqual(dock._windows_here(), [app_window, other])
        self.assertFalse(dock.claude.isVisibleTo(dock))
        dock.hide()

    def test_never_for_others(self):
        ctx = ResetContext()
        with unittest.mock.patch("ui.taskbar.is_dev", return_value=False), unittest.mock.patch("core.dev.is_dev", return_value=False):
            dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        self.assertIsNone(dock.claude)
        dock.hide()

    def test_icons_stay_centered_with_the_button(self):
        """Steht rechts nichts (alles in der Symbolleiste darüber), gleicht ein Platz rechts den Claude-Knopf aus."""
        ctx = ResetContext()
        ctx.windows = lambda: []
        with unittest.mock.patch("ui.taskbar.is_dev", return_value=True):
            dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        for widget in (dock.media, dock.nova, dock.trash, dock.desktop):
            widget.hide()
        dock.claude.show()
        dock.claude.setFixedWidth(40)
        dock._align_icons()
        spacing = dock.root.layout().spacing()
        self.assertEqual((dock.pad.minimumWidth(), dock.pad_end.minimumWidth()), (0, 40 + spacing))
        dock.nova.show()
        dock.nova.setFixedWidth(100)
        dock._align_icons()
        self.assertEqual((dock.pad.minimumWidth(), dock.pad_end.minimumWidth()), (100 - 40, 0))  # rechts mehr: Platz links

    def test_claude_button_context_menu_toggle(self):
        # [Antigravity: Claude-Knopf per Kontextmen umschaltbar wie andere Buttons]
        ctx = ResetContext()
        with unittest.mock.patch("ui.taskbar.is_dev", return_value=True):
            dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
            self.addCleanup(dock.hide)
            self.assertTrue(dock.claude.isVisibleTo(dock))
            menu = themed_menu(dock.ctx, dock, dock.theme_name)
            dock.add_bar_options(menu)
            claude_actions = [a for a in menu.actions() if a.text() == "Claude-Knopf"]
            self.assertEqual(len(claude_actions), 1)
            action = claude_actions[0]
            self.assertTrue(action.isCheckable())
            self.assertTrue(action.isChecked())
            action.trigger()  # toggles to False
            self.assertFalse(dock.option("dev_claude_button"))
            self.assertFalse(dock.claude.isVisibleTo(dock))
        dock.hide()


@unittest.skipUnless((ROOT_PATH / "PopWin starten.bat").exists(), "das Startskript gehört nur zum Dev-Build")
class StartScript(unittest.TestCase):
    def test_bat_repairs_a_foreign_environment(self):
        script = (ROOT_PATH / "PopWin starten.bat").read_text(encoding="utf-8")
        self.assertIn('-c "import sys"', script)  # eine mitkopierte .venv eines anderen PCs wird erkannt
        self.assertIn("requirements.installed", script)  # neue Pakete kommen von selbst dazu
        self.assertNotIn("copilot_pro", script)


# --- [Antigravity Start] Tests für Taskbar-Selbstreparatur, Fokus & Drag-Ursprung (Rest: Claude Code) ---
class TaskbarRepair(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()
        self.ctx.config.set("animations.enabled", False)
        self.ctx.config.set("taskbar.pinned", [
            {"name": "A", "target": r"C:\a.exe", "exe": "a.exe"},
            {"name": "B", "target": r"C:\b.exe", "exe": "b.exe"},
            {"name": "C", "target": r"C:\c.exe", "exe": "c.exe"},
        ], notify=False)
        self.ctx.windows = lambda: []
        self.dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")
        self.dock.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.dock.show()
        self.dock.refresh(force=True)
        self.addCleanup(self.dock.hide)

    def test_minimized_foreground_window_is_activated_instead_of_minimized_again(self):
        button = self.dock._buttons["a.exe"]
        button.windows = [win_api.WindowInfo(42, "App A", r"C:\a.exe", 1)]
        with unittest.mock.patch.object(win_api, "is_window", return_value=True), \
                unittest.mock.patch.object(win_api, "foreground_window", return_value=42), \
                unittest.mock.patch.object(win_api, "is_minimized", return_value=True), \
                unittest.mock.patch.object(win_api, "activate_window") as activate, \
                unittest.mock.patch.object(win_api, "minimize_window") as minimize:
            button._activate()
        activate.assert_called_once_with(42)
        minimize.assert_not_called()

    def test_repair_and_context_menu_unstick_taskbar_and_offer_reload(self):
        button = self.dock._buttons["a.exe"]
        button._dragging = True
        button._press = QPoint(5, 5)
        button.setDown(True)
        self.dock._dragged = button
        self.dock._dropping = button
        self.dock._order_held = True
        self.dock.repair(rebuild=False)
        self.assertFalse(button._dragging)
        self.assertIsNone(button._press)
        self.assertFalse(button.isDown())
        self.assertIsNone(self.dock._dragged)
        self.assertIsNone(self.dock._dropping)
        self.assertFalse(self.dock._order_held)

        menu = QMenu()
        self.dock.add_bar_options(menu)
        labels = [action.text() for action in menu.actions() if action.text()]
        self.assertIn("Taskbar neu laden", labels)

    def test_dragging_first_icon_keeps_slot_origin_stable(self):
        first = self.dock._buttons["a.exe"]
        origin_before = self.dock._slots(self.dock._shown_keys())["a.exe"]
        start_x = first.mapToGlobal(QPoint(5, 5)).x()
        with unittest.mock.patch("ui.taskbar.QApplication.mouseButtons", return_value=Qt.MouseButton.LeftButton):
            self.dock.drag_task(first, start_x + 25, start_x)
            self.dock.drag_task(first, start_x + 45, start_x)
            slots_during = self.dock._slots(self.dock._shown_keys())
        self.assertEqual(min(slots_during.values()), origin_before)
        self.dock.finish_drag()
        self.assertFalse(first._dragging)


# --- [Antigravity Ende] ---


# --- [Antigravity Start: Sidebar Support Tests] ---
class SidebarSupport(unittest.TestCase):
    def setUp(self):
        self.ctx = ResetContext()
        self.ctx.config.set("animations.enabled", False)
        self.ctx.config.set("taskbar.pinned", [
            {"name": "A", "target": r"C:\a.exe", "exe": "a.exe"},
            {"name": "B", "target": r"C:\b.exe", "exe": "b.exe"},
            {"name": "C", "target": r"C:\c.exe", "exe": "c.exe"},
        ], notify=False)
        self.ctx.windows = lambda: []
        self.screen = QGuiApplication.primaryScreen()

    def test_sidebar_logic_and_release_availability(self):
        # [Antigravity: Sidebar ist nun regulärer Bestandteil des Release-Builds]
        from ui import sidebar
        self.assertTrue(sidebar.sidebar_active())
        positions = sidebar.taskbar_positions()
        self.assertIn("left", positions)
        self.assertIn("right", positions)
        self.assertEqual(sidebar.effective_edge("left"), "left")
        self.assertEqual(sidebar.effective_edge("right"), "right")

        with unittest.mock.patch.object(sidebar, "SIDEBAR_ENABLED", False):
            self.assertFalse(sidebar.sidebar_active())
            self.assertEqual(sidebar.effective_edge("left"), "bottom")
            self.assertEqual(sidebar.effective_edge("right"), "bottom")
            disabled_positions = sidebar.taskbar_positions()
            self.assertNotIn("left", disabled_positions)
            self.assertNotIn("right", disabled_positions)

    def test_sidebar_vertical_dock_and_hot_zone(self):
        from ui.base import in_hot_zone
        from PySide6.QtWidgets import QBoxLayout
        area = (0, 0, 1920, 1080)
        self.assertTrue(in_hot_zone(2, 500, area, "left", 6))
        self.assertFalse(in_hot_zone(50, 500, area, "left", 6))
        self.assertTrue(in_hot_zone(1918, 500, area, "right", 6))
        self.assertFalse(in_hot_zone(1800, 500, area, "right", 6))

        dock = Dock(self.ctx, self.screen, "left")
        dock.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        dock.show()
        self.addCleanup(dock.hide)
        dock.refresh(force=True)
        self.assertEqual(dock.edge, "left")
        self.assertEqual(dock.root.layout().direction(), QBoxLayout.Direction.TopToBottom)
        self.assertEqual(dock.apps.direction(), QBoxLayout.Direction.TopToBottom)
        slots = dock._slots(dock._shown_keys())
        self.assertLess(slots["a.exe"], slots["b.exe"])
# --- [Antigravity Ende: Sidebar Support] ---


# --- [Antigravity Start: App-Suchranking & Claude-Knopf Tests (Rest: Claude Code)] ---
class AppSearchRanking(unittest.TestCase):
    def setUp(self):
        self.index = AppIndex()
        self.pool = [
            App("Minecraft", "C:\\Games\\Minecraft.exe"),
            App("Minecraft Launcher", "C:\\Games\\MinecraftLauncher.exe"),
            App("Minecraft Bedrock Edition", "shell:AppsFolder\\MinecraftBedrock"),
            App("Badlion Minecraft Client", "C:\\Games\\Badlion.exe"),
            App("Calculator", "calc.exe"),
        ]

    def test_usage_frequency_ranks_higher_than_exact_match(self):
        # Häufiger genutzte App mit Suchbegriff im Namen ("Minecraft Launcher") überholt exakten Treffer ("Minecraft")
        usage = {
            "minecraft launcher": 10,
            "minecraft": 2,
        }
        results = self.index.search("minecraft", 4, pool=self.pool, usage=usage)
        self.assertEqual(results[0].name, "Minecraft Launcher")
        self.assertEqual(results[1].name, "Minecraft")

    def test_exact_match_wins_when_usage_is_higher_or_equal(self):
        # Wenn "Minecraft" häufiger oder gleich oft genutzt wird, bleibt der exakte Treffer vorne
        usage_higher = {"minecraft": 10, "minecraft launcher": 2}
        results_higher = self.index.search("minecraft", 4, pool=self.pool, usage=usage_higher)
        self.assertEqual(results_higher[0].name, "Minecraft")
        self.assertEqual(results_higher[1].name, "Minecraft Launcher")

        usage_equal = {"minecraft": 5, "minecraft launcher": 5}
        results_equal = self.index.search("minecraft", 4, pool=self.pool, usage=usage_equal)
        self.assertEqual(results_equal[0].name, "Minecraft")
        self.assertEqual(results_equal[1].name, "Minecraft Launcher")

    def test_default_sorting_when_no_usage(self):
        # Ohne Nutzung: Exakter Treffer > Prefix > Kürzere Länge > Wort-Treffer
        results = self.index.search("minecraft", 4, pool=self.pool, usage={})
        self.assertEqual(results[0].name, "Minecraft")
        self.assertEqual(results[1].name, "Minecraft Launcher")
        self.assertEqual(results[2].name, "Minecraft Bedrock Edition")
        self.assertEqual(results[3].name, "Badlion Minecraft Client")

    def test_word_match_beats_exact_match_if_used_more(self):
        # App mit Suchwort im Namen ("Badlion Minecraft Client") überholt "Minecraft", wenn deutlich häufiger genutzt
        usage = {
            "badlion minecraft client": 15,
            "minecraft": 1,
        }
        results = self.index.search("minecraft", 4, pool=self.pool, usage=usage)
        self.assertEqual(results[0].name, "Badlion Minecraft Client")
        self.assertEqual(results[1].name, "Minecraft")

    def test_config_record_app_launch_and_get_usage(self):
        import tempfile
        from pathlib import Path
        from config.config_manager import ConfigManager
        with tempfile.TemporaryDirectory() as folder:
            cfg = ConfigManager(Path(folder) / "settings.json")
            self.assertEqual(cfg.get_app_usage(), {})
            cfg.record_app_launch("Minecraft Launcher", "C:\\Games\\MinecraftLauncher.exe")
            usage = cfg.get_app_usage()
            self.assertEqual(usage.get("minecraft launcher"), 1)
            self.assertEqual(usage.get("c:\\games\\minecraftlauncher.exe"), 1)
            cfg.record_app_launch("Minecraft Launcher", "C:\\Games\\MinecraftLauncher.exe")
            usage = cfg.get_app_usage()
            self.assertEqual(usage.get("minecraft launcher"), 2)

    def test_search_launcher_tab_navigation(self):
        # [Antigravity: TAB- und Shift+TAB-Navigation durch Suchergebnisse]
        from ui.search_launcher import SearchLauncher, Result
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtCore import QEvent, Qt
        ctx = ResetContext()
        launcher = SearchLauncher(ctx)
        self.addCleanup(launcher.deleteLater)
        executed = []
        launcher._collect = lambda text: [
            Result("App 1", lambda: executed.append(1)),
            Result("App 2", lambda: executed.append(2)),
            Result("App 3", lambda: executed.append(3)),
        ]
        launcher._update_results("app")
        self.assertEqual(launcher.results.count(), 3)
        self.assertEqual(launcher.results.currentRow(), 0)

        # TAB -> advances to row 1
        tab_event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier)
        launcher.eventFilter(launcher.input, tab_event)
        self.assertEqual(launcher.results.currentRow(), 1)

        # TAB -> advances to row 2
        launcher.eventFilter(launcher.input, tab_event)
        self.assertEqual(launcher.results.currentRow(), 2)

        # TAB -> wraps around to row 0
        launcher.eventFilter(launcher.input, tab_event)
        self.assertEqual(launcher.results.currentRow(), 0)

        # Shift+TAB (Backtab) -> wraps backwards to row 2
        backtab_event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
        launcher.eventFilter(launcher.input, backtab_event)
        self.assertEqual(launcher.results.currentRow(), 2)

        # Accept executes currently selected item (row 2 -> App 3)
        launcher._accept()
        self.assertEqual(executed, [3])
# --- [Antigravity Ende: App-Suchranking & Claude-Knopf Tests] ---


class FriendIdeas(unittest.TestCase):
    """Ideen aus der Leiste eines Freundes: Sprachanzeige, Projizieren, Ausschneiden, rote Zahlen, schwebendes Dock,
    Benutzer-Bereich, richtige Ecken, Einstellungs-Presets."""

    def setUp(self):
        self.ctx = ResetContext()
        self.ctx.windows = lambda: []
        self.key = screen_key(QGuiApplication.primaryScreen())

    def set(self, field, value):
        self.ctx.config.set_monitor(self.key, field, value)

    # --- Topbar ---
    def test_language_short_names(self):
        from ui.topbar import language_label
        self.assertEqual(win_api.language_id(0x04070407), 0x0407)
        self.assertEqual(win_api.language_id(None), 0)
        self.assertEqual(win_api.language_short(0x0407), "DEU")
        self.assertEqual(win_api.language_short(0x0409), "ENU")
        self.assertEqual(win_api.language_short(0), "")
        self.assertEqual(language_label("DEU", 2), "DEU")
        self.assertEqual(language_label("DEU", 1), "")  # nur eine Tastatur: nichts umzuschalten
        self.assertEqual(language_label("", 3), "")

    def test_new_topbar_items_follow_their_settings(self):
        bar = TopBar(self.ctx, QGuiApplication.primaryScreen(), "top")
        order = complete_order([])
        for item in ("lang", "project", "snip"):
            self.assertIn(item, TOP_ITEMS)
            self.assertIn(item, order)
        for field, widget in (("show_project", bar.project), ("show_snip", bar.snip)):
            self.set(field, False)
            self.assertTrue(widget.isHidden(), field)
            self.set(field, True)
            self.assertFalse(widget.isHidden(), field)
        with unittest.mock.patch.object(win_api, "foreign_foreground", return_value=1234), \
                unittest.mock.patch.object(win_api, "keyboard_language", return_value=0x0407), \
                unittest.mock.patch.object(win_api, "keyboard_language_count", return_value=2):
            bar._update_language()
            self.assertEqual(bar.lang.text(), "DEU")
            self.assertFalse(bar.lang.isHidden())
            self.set("show_language", False)
            self.assertTrue(bar.lang.isHidden())
        bar.close()

    def test_language_click_targets_the_window_before(self):
        bar = TopBar(self.ctx, QGuiApplication.primaryScreen(), "top")
        bar._lang_window = 4321
        with unittest.mock.patch.object(win_api, "next_keyboard_language", return_value=True) as switch:
            bar.lang.click()
        switch.assert_called_once_with(4321)
        bar.close()

    def test_project_and_snip_open_windows_tools(self):
        opened = []
        with unittest.mock.patch.object(win_api, "shell_open", side_effect=lambda target, *a: opened.append(target) or True):
            win_api.open_projection()
            win_api.open_snipping()
        self.assertEqual(opened, ["ms-settings-displays-topology:projection", "ms-screenclip:"])
        opened.clear()
        with unittest.mock.patch.object(win_api, "shell_open", side_effect=lambda target, *a: opened.append(target) and False):
            win_api.open_projection()
        self.assertEqual(opened, ["ms-settings-displays-topology:projection", "DisplaySwitch.exe"])

    # --- Rote Zahlen am Icon ---
    def notice(self, app_id, number=1):
        return Notice(number, app_id, "Titel", "", datetime.now().astimezone())

    def test_badges_match_notices_to_apps(self):
        from core.notifications import app_tail, badge_count, badge_text, notice_belongs
        self.assertEqual(app_tail("com.squirrel.Discord.Discord"), "discord")
        self.assertEqual(app_tail(r"C:\Programme\Steam\steam.exe"), "steam")
        self.assertTrue(notice_belongs("com.squirrel.Discord.Discord", "discord.exe", r"C:\x\Discord.exe", ""))
        mail = "microsoft.windowscommunicationsapps_8wekyb3d8bbwe!microsoft.windowslive.mail"
        self.assertTrue(notice_belongs(mail, "mail", "shell:AppsFolder\\" + mail, ""))
        self.assertTrue(notice_belongs("Some.App.Id", "x.exe", "", "Gmail", "gmail"))
        self.assertFalse(notice_belongs("com.squirrel.Discord.Discord", "steam.exe", "", "Steam", "discord"))
        notices = [self.notice("com.squirrel.Discord.Discord", n) for n in range(12)]
        self.assertEqual(badge_count(notices, "discord.exe", "", "", {}), 12)
        self.assertEqual([badge_text(0), badge_text(3), badge_text(12)], ["", "3", "9+"])

    def test_title_badges_only_take_clear_numbers(self):
        from core.task_progress import title_badge, titles_badge
        self.assertEqual([title_badge(t) for t in ("(3) Discord", "(12) WhatsApp", "(99+) Chat | Microsoft Teams",
                                                    "Inbox (5) - ich@gmail.com - Gmail", "Posteingang (7) - Gmail")],
                         [3, 12, 99, 5, 7])
        for title in ("Datei (1).txt - Editor", "Foto (2).png", "(1) Bericht.pdf - Editor", "Neuer Ordner (2)",
                      "Version (2) - Word", "Discord", "(3)", "", None):
            self.assertEqual(title_badge(title), 0, title)
        self.assertEqual(titles_badge(["(3) Discord", "(5) Discord - Server"]), 5)  # Maximum, nicht doppelt gezählt
        self.assertEqual(titles_badge([]), 0)

    def test_dock_takes_the_larger_of_title_and_notice_badges(self):
        dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")
        self.ctx.config.set("taskbar.pinned", [{"name": "Discord", "target": r"C:\Apps\Discord.exe"}])
        self.ctx.notifications.notices = [self.notice("com.squirrel.Discord.Discord")]
        window = win_api.WindowInfo(4242, "(3) Discord", r"C:\Apps\Discord.exe", 1)
        button = lambda: next(b for k, b in dock._buttons.items() if "discord" in k.lower())
        with unittest.mock.patch.object(dock, "_windows_here", return_value=[window]), \
                unittest.mock.patch.object(win_api, "foreground_window", return_value=0):
            dock.refresh(force=True)
            self.assertEqual((button().badge, button().badge_number), ("3", 3))
            self.set("task_title_badges", False)
            dock.refresh(force=True)
            self.assertEqual(button().badge, "1")
        dock.close()

    def test_taskbar_progress_matches_buttons(self):
        from core.task_progress import TaskbarProgress, button_app_id, button_name, progress_for, progress_state
        self.assertEqual(button_name("Microsoft Edge - 2 running windows"), "Microsoft Edge")
        self.assertEqual(button_name("Datei-Explorer – 1 ausgeführtes Fenster"), "Datei-Explorer")
        self.assertEqual(button_name("7-Zip"), "7-Zip")
        self.assertEqual(button_app_id("Appid: Microsoft.Windows.Explorer"), "Microsoft.Windows.Explorer")
        self.assertEqual([progress_state("", True), progress_state("", False), progress_state("Angehalten", True),
                          progress_state("Error", True)], ["normal", "busy", "paused", "error"])
        entries = [TaskbarProgress("Google Chrome", "Chrome", "normal", 0.4),
                   TaskbarProgress("Discord", "com.squirrel.Discord.Discord", "error", 0.1)]
        self.assertEqual(progress_for(entries, "chrome.exe", r"C:\x\chrome.exe", "").value, 0.4)
        self.assertEqual(progress_for(entries, "discord.exe", "", "").state, "error")
        self.assertIsNone(progress_for(entries, "steam.exe", "", "Steam"))

    def test_dock_shows_and_hides_badges(self):
        dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")
        self.ctx.config.set("taskbar.pinned", [{"name": "Discord", "target": r"C:\Apps\Discord.exe"}])
        self.ctx.notifications.notices = [self.notice("com.squirrel.Discord.Discord")]
        badge = lambda: next(b for k, b in dock._buttons.items() if "discord" in k.lower()).badge  # force baut Knöpfe neu
        dock.refresh(force=True)
        self.assertEqual(badge(), "1")
        next(iter(dock._buttons.values())).grab()  # zeichnet den roten Punkt ohne Fehler
        self.ctx.config.set("notifications.hidden", [1])  # weggeklickt
        dock.refresh()
        self.assertEqual(badge(), "")
        self.ctx.config.set("notifications.hidden", [])
        dock.refresh()
        self.assertEqual(badge(), "1")
        self.set("task_badges", False)
        dock.refresh()
        self.assertEqual(badge(), "")
        dock.close()

    # --- Schwebendes Dock ---
    def test_floating_dock_is_a_round_pill_with_a_gap(self):
        dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")
        dock.resize(600, 54)
        self.assertFalse(dock.floating())
        self.set("dock_floating", True)
        self.set("dock_gap", 14)
        dock.resize(600, 54)
        self.assertTrue(dock.floating() and dock._fits_content() and dock.paints_backdrop())
        self.assertEqual(dock.bar_margin(), 14)
        self.assertEqual(dock.corner_radius(), min(dock.height(), dock.width()) // 2)
        self.assertIn("transparent", dock.root.styleSheet())
        dock.grab()
        self.set("dock_floating", False)
        self.assertEqual(dock.root.styleSheet(), "")
        dock.close()

    # --- Ecken ---
    def test_round_styles_get_no_square_windows_corners(self):
        self.assertTrue(base.uses_native_backdrop({"corner": "0"}))
        self.assertTrue(base.uses_native_backdrop({"corner": "8"}))
        self.assertFalse(base.uses_native_backdrop({"corner": "24"}))
        self.ctx.config.set("theme", "tiles_graphite")
        panel = QuickPanel(self.ctx, "")
        with unittest.mock.patch.object(win_api, "set_blur") as blur, \
                unittest.mock.patch.object(win_api, "set_rounded") as rounded:
            panel.apply_theme()
            self.assertEqual(blur.call_args.args[1], "none")
            self.assertFalse(rounded.call_args.args[1])
            panel.theme_name = "liquid_glass"
            panel.apply_theme()
            self.assertNotEqual(blur.call_args.args[1], "none")  # Stile mit kleinen Ecken behalten den Blur
        panel.close()

    # --- Benutzer-Bereich ---
    def test_account_helpers(self):
        from core import accounts
        self.assertEqual(accounts.initials("Michael Gans"), "MG")
        self.assertEqual(accounts.initials("micha"), "M")
        self.assertEqual(accounts.initials(""), "?")
        entries = [{"name": "Michi", "flags": accounts.UF_NORMAL_ACCOUNT, "full_name": "Michael"},
                   {"name": "Anna", "flags": accounts.UF_NORMAL_ACCOUNT},
                   {"name": "Gast", "flags": accounts.UF_NORMAL_ACCOUNT},
                   {"name": "Alt", "flags": accounts.UF_NORMAL_ACCOUNT | accounts.UF_ACCOUNTDISABLE},
                   {"name": "WDAGUtilityAccount", "flags": accounts.UF_NORMAL_ACCOUNT}]
        self.assertEqual([a.label for a in accounts.visible_accounts(entries)], ["Anna", "Michael"])

    def test_user_name_opens_the_account_panel(self):
        from ui.account_panel import AccountPanel, avatar_pixmap
        from core import accounts
        self.assertFalse(avatar_pixmap("Anna", "", 26).isNull())
        bar = TopBar(self.ctx, QGuiApplication.primaryScreen(), "top")
        fake = [accounts.Account("Anna"), accounts.Account(accounts.login_name())]
        with unittest.mock.patch.object(accounts, "local_accounts", return_value=fake), \
                unittest.mock.patch.object(accounts, "account_picture", return_value=""), \
                unittest.mock.patch.object(AccountPanel, "toggle_at", lambda self, anchor, prepare=None: prepare()), \
                unittest.mock.patch.object(accounts, "switch_user") as switch, \
                unittest.mock.patch.object(win_api, "sign_out") as sign_out:
            bar._user_clicked()
            panel = bar._account_popup
            self.assertIsInstance(panel, AccountPanel)
            self.assertEqual(panel.list_box.count(), 2)
            panel._sign_out()
            sign_out.assert_not_called()  # erst beim zweiten Klick
            self.assertEqual(panel.sign_out.text(), "Wirklich abmelden?")
            switch.assert_not_called()
        with unittest.mock.patch.object(bar, "_show_window_menu") as windows:
            self.set("user_click", "windows")
            bar._user_clicked()
            windows.assert_called_once()
        bar.close()

    # --- Einstellungen ---
    def test_no_monitor_page_any_more(self):
        window = self.ctx.settings
        labels = [window.tabs.tabText(i) for i in range(window.tabs.count())]
        self.assertNotIn("Monitore", labels)
        self.assertIn("Teilen & Sicherungen", labels)
        for host in (window.topbar_monitors, window.taskbar_monitors):
            titles = [box.title() for box in host.findChildren(QGroupBox)]
            self.assertTrue(any(t.startswith("Bildschirm") for t in titles), titles)
            self.assertTrue(any("anzeigen auf" in t for t in titles), titles)

    def test_shared_settings_leave_private_things_out(self):
        from config import config_manager as cm
        data = self.ctx.config.data
        data["nova"]["connections"] = {"Mail": {"fields": ["x"]}}
        data["wallpaper"]["file"] = r"C:\privat.png"
        data["theme"] = "tiles_graphite"
        shared = cm.shareable(data)
        for key in cm.PRIVATE_KEYS:
            self.assertNotIn(key, shared)
        self.assertNotIn("connections", shared["nova"])
        self.assertNotIn("file", shared["wallpaper"])
        self.assertEqual(shared["theme"], "tiles_graphite")
        self.assertIn("connections", data["nova"])  # das Original bleibt heil
        other = json.loads(json.dumps(data))
        other["theme"] = "pop_basic"
        other["nova"]["connections"] = {}
        merged = cm.apply_shared(other, shared)
        self.assertEqual(merged["theme"], "tiles_graphite")
        self.assertEqual(merged["nova"]["connections"], {})  # eigene Verbindungen bleiben
        self.assertEqual(cm.apply_shared(other, {"theme": 5})["theme"], "pop_basic")  # falscher Typ zählt nicht

    def test_presets_and_files(self):
        from config import config_manager as cm
        folder = Path(tempfile.mkdtemp())
        self.assertEqual(cm.preset_file('Ga:me*', folder).name, "Game.json")
        with self.assertRaises(ValueError):
            cm.preset_file("  ", folder)
        self.ctx.config.set("theme", "tiles_graphite")
        cm.save_preset(self.ctx.config, "Gaming", folder)
        self.assertEqual(cm.list_presets(folder), ["Gaming"])
        self.ctx.config.set("theme", "pop_basic")
        changes = []
        self.ctx.config.changed.connect(changes.append)
        self.assertEqual(cm.import_settings(self.ctx.config, cm.preset_file("Gaming", folder)), "Gaming")
        self.assertEqual(self.ctx.config.get("theme"), "tiles_graphite")
        self.assertIn("monitors", changes)
        saved = json.loads(self.ctx.config.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["theme"], "tiles_graphite")
        with self.assertRaises(ValueError):
            cm.read_document('{"format": "etwas anderes"}')
        with self.assertRaises(ValueError):
            cm.read_document("kein json")
        cm.delete_preset("Gaming", folder)
        self.assertEqual(cm.list_presets(folder), [])

class PowerAndBeta(unittest.TestCase):
    """Sparsam im Spiel, Icon-Vergrößerung, Tray-Raster, weniger Stile und das neue Einstellungsmenü."""

    def setUp(self):
        self.ctx = ResetContext()
        self.ctx.windows = lambda: []
        self.key = screen_key(QGuiApplication.primaryScreen())

    def test_bars_rest_behind_a_game(self):
        dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")
        top = TopBar(self.ctx, QGuiApplication.primaryScreen(), "top")
        dock._fullscreen = top._fullscreen = True
        dock._on_top = top._on_top = False
        self.assertTrue(dock.behind_game() and top.behind_game())
        with unittest.mock.patch.object(dock, "visible_pins") as pins, \
                unittest.mock.patch.object(win_api, "foreground_title") as title:
            dock.refresh()
            top._tick()
        pins.assert_not_called()  # kein Abgleich, solange niemand die Taskbar sieht
        title.assert_not_called()
        dock._on_top = True
        self.assertFalse(dock.behind_game())
        dock.close()
        top.close()

    def test_popups_restyle_only_when_needed(self):
        panel = QuickPanel(self.ctx, "")
        panel.apply_theme()
        with unittest.mock.patch.object(panel, "setStyleSheet") as restyle:
            panel.apply_theme()
            restyle.assert_not_called()  # gleicher Stil: nichts neu aufbauen, das Home-Menü öffnet schneller
        self.ctx.config.set("mode", "light", notify=False)
        with unittest.mock.patch.object(panel, "setStyleSheet") as restyle:
            panel.apply_theme()
            restyle.assert_called_once()
        self.ctx.config.set("mode", "dark", notify=False)
        panel.close()

    def test_magnify_curve(self):
        from ui.taskbar import MAGNIFY_TOP, magnify_scale
        self.assertAlmostEqual(magnify_scale(0, 100), MAGNIFY_TOP)
        self.assertEqual(magnify_scale(100, 100), 1.0)
        self.assertEqual(magnify_scale(500, 100), 1.0)
        self.assertGreater(magnify_scale(20, 100), magnify_scale(60, 100))
        self.assertEqual(magnify_scale(10, 0), 1.0)

    def test_magnify_is_on_the_taskbar_page_and_off_by_default(self):
        self.assertFalse(DEFAULTS["taskbar"]["magnify"])
        labels = [box.text() for box in self.ctx.settings.findChildren(QCheckBox)]
        self.assertIn("Taskbar-Icons wachsen unter der Maus (wie am Mac)", labels)
        beta = self.ctx.settings._beta_page()
        self.assertNotIn("Taskbar-Icons wachsen unter der Maus (wie am Mac)", [box.text() for box in beta.findChildren(QCheckBox)])
        beta.deleteLater()
        dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")
        dock.start_magnify()
        self.assertFalse(dock._magnify_timer.isActive())
        self.ctx.config.set("taskbar.magnify", True)
        dock.start_magnify()
        self.assertTrue(dock._magnify_timer.isActive())
        with unittest.mock.patch("ui.taskbar.QCursor.pos", return_value=QPoint(-5000, -5000)):
            dock._magnify()  # Maus ist nicht auf dem Dock: alles normal groß, Timer hört auf
        self.assertFalse(dock._magnify_timer.isActive())
        dock.close()

    @unittest.skipUnless(sys.platform == "win32", "braucht das echte core.win_api")
    def test_tray_worker_tries_win_b_first(self):
        """Wie in 3.8.5 zuerst Win+B und Enter; UI Automation nur, wenn danach kein Überlauf-Fenster da ist."""
        windows = iter([0, 4711])
        with unittest.mock.patch.object(win_api, "send_keys") as keys, \
                unittest.mock.patch.object(win_api, "time") as clock, \
                unittest.mock.patch.object(win_api, "tray_overflow_window", side_effect=lambda: next(windows, 4711)), \
                unittest.mock.patch.object(win_api, "_invoke_win11_tray_chevron") as uia, \
                unittest.mock.patch.object(win_api, "_click_classic_tray_chevron") as classic:
            clock.sleep = lambda *_: None
            clock.monotonic = time.monotonic
            self.assertTrue(win_api._open_tray_overflow_worker())
        self.assertEqual(keys.call_args_list[0].args, (win_api.VK_LWIN, win_api.VK_B))
        self.assertEqual(keys.call_args_list[1].args, (win_api.VK_RETURN,))
        uia.assert_not_called()
        classic.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "braucht das echte core.win_api")
    def test_stuck_tray_attempt_does_not_block_the_arrow_forever(self):
        started = []
        with unittest.mock.patch.object(win_api, "_tray_uia_lock") as lock, \
                unittest.mock.patch.object(win_api, "_tray_busy_since", [time.monotonic() - 60]):
            lock.acquire.return_value = False  # ein alter Versuch hängt noch
            win_api._run_win11_tray_chevron(0.5, lambda: started.append(1) or True)
        self.assertEqual(started, [1])

    def test_tray_arrow_opens_the_windows_menu_like_before(self):
        top = TopBar(self.ctx, QGuiApplication.primaryScreen(), "top")
        with unittest.mock.patch.object(win_api, "open_tray_overflow_async") as keys, \
                unittest.mock.patch.object(win_api, "tray_overflow_window", return_value=0):
            top._tray_was_open = False
            top._toggle_tray()
            app.processEvents()
        keys.assert_called_once()  # wie in 3.8.5: Win+B öffnet das Fenster von Windows
        with unittest.mock.patch.object(win_api, "tray_overflow_window", return_value=4711), \
                unittest.mock.patch.object(win_api, "close_tray_overflow") as close:
            top._tray_was_open = True
            top._toggle_tray()
        close.assert_called_once()  # zweiter Klick schließt es wieder
        self.assertFalse(hasattr(top, "_tray_popup"))  # kein eigenes PopWin-Raster
        top.close()

    def test_fewer_styles_and_old_ones_move_on(self):
        from config.config_manager import THEMES, migrate_themes
        for name in ("liquid_glass", "pop_basic", "clean", "minimalist"):  # die Originale bleiben
            self.assertIn(name, THEMES)
            self.assertIn(name, PRESETS)
        self.assertEqual(set(THEMES), set(PRESETS))
        for name in PRESETS:
            self.assertTrue((ROOT_PATH / "themes" / f"{name}.qss").exists(), name)
        data = {"theme": "tiles_nova", "launcher": {"theme": "glass_rose"}, "context_menu": {"theme": ""},
                "monitor_shared": {"theme": "tiles_ocean"}, "monitors": {"a": {"theme": "glass_liquid"}}}
        migrate_themes(data)
        self.assertEqual((data["theme"], data["launcher"]["theme"], data["monitor_shared"]["theme"],
                          data["monitors"]["a"]["theme"], data["context_menu"]["theme"]),
                         ("tiles_obsidian", "glass_clear", "tiles_frost", "liquid_glass", ""))
        path = Path(tempfile.mkdtemp()) / "settings.json"
        path.write_text(json.dumps({"theme": "tiles_neon"}), encoding="utf-8")
        self.assertEqual(ConfigManager(path).data["theme"], "tiles_graphite")

    def setUp(self):
        self.ctx = ResetContext()
        self.ctx.windows = lambda: []
        self.folder = Path(tempfile.mkdtemp())

    def test_theme_from_a_few_values(self):
        qss = theme_maker.render(theme_maker.NEON_SPEC)
        self.assertNotIn("@", qss)  # jeder Platzhalter ist ersetzt
        self.assertIn("corner=18", qss)
        self.assertIn("#FF2FB3", qss)
        self.assertIn('QMenu[popMode="light"]::item:selected', qss)
        light = theme_maker.render(dict(theme_maker.DEFAULT_SPEC, bg="#F4F4F8", bg2="#FFFFFF"))
        self.assertIn("color: #14171D", light.split("\n")[2])  # heller Hintergrund, dunkle Schrift
        file = (ROOT_PATH / "themes" / "neon_night.qss").read_text(encoding="utf-8")
        self.assertEqual(file, qss)  # die Datei ist genau das, was der Editor erzeugt

    def test_bad_values_are_cleaned(self):
        spec = theme_maker.clean_spec({"name": "", "accent": "rot", "alpha": 5, "corner": "x", "glow": 400})
        self.assertEqual(spec["accent"], theme_maker.DEFAULT_SPEC["accent"])
        self.assertEqual((spec["alpha"], spec["corner"], spec["glow"]), (35, theme_maker.DEFAULT_SPEC["corner"], 100))
        self.assertEqual(spec["name"], theme_maker.DEFAULT_SPEC["name"])

    def test_custom_themes_are_saved_listed_and_shared(self):
        name = theme_maker.save_spec(dict(theme_maker.DEFAULT_SPEC, name="Mein Grün", accent="#00FF88"), folder=self.folder)
        self.assertEqual(name, "custom_mein_gruen")
        again = theme_maker.save_spec(dict(theme_maker.DEFAULT_SPEC, name="Mein Grün"), folder=self.folder)
        self.assertEqual(again, "custom_mein_gruen_2")  # gleicher Name überschreibt nichts
        self.assertEqual(theme_maker.list_custom(self.folder), {name: "Mein Grün", again: "Mein Grün"})
        self.assertEqual(theme_maker.load_spec(name, self.folder)["accent"], "#00FF88")
        shared = self.folder / "x.popwin-theme"
        theme_maker.export_spec(theme_maker.load_spec(name, self.folder), shared)
        self.assertEqual(theme_maker.read_shared(shared)["accent"], "#00FF88")
        (self.folder / "kaputt.popwin-theme").write_text('{"format": "etwas anderes"}', encoding="utf-8")
        with self.assertRaises(ValueError):
            theme_maker.read_shared(self.folder / "kaputt.popwin-theme")
        theme_maker.delete_spec(again, self.folder)
        self.assertNotIn(again, theme_maker.list_custom(self.folder))

    def test_custom_theme_can_be_chosen_and_survives_a_restart(self):
        name = theme_maker.save_spec(dict(theme_maker.DEFAULT_SPEC, name="Pink"))
        self.assertIn(name, self.ctx.theme.all_themes())
        self.ctx.theme.set_theme(name)
        self.assertEqual(self.ctx.theme.current, name)
        self.assertIn("corner=18", self.ctx.theme.stylesheet())
        self.ctx.config.save()
        self.assertEqual(ConfigManager(self.ctx.config.path).data["theme"], name)
        self.ctx.theme.set_theme("custom_gibtsnicht")
        self.assertEqual(self.ctx.theme.current, name)  # Unbekanntes wird nicht übernommen

    def test_themes_page_has_gallery_and_editor(self):
        window = self.ctx.settings
        window.open_named("Themes")
        page = window.theme_page
        names = [card.name for card in page.cards]
        self.assertIn("neon_night", names)
        self.assertIn("liquid_glass", names)
        page._choose("neon_night")
        self.assertEqual(self.ctx.theme.current, "neon_night")
        self.assertTrue(next(card for card in page.cards if card.name == "neon_night").isChecked())
        page._set("accent", "#123456")
        self.assertIn("#123456", page.preview.styleSheet())  # Live-Vorschau ohne Speichern
        self.assertEqual(self.ctx.theme.current, "neon_night")
        page._save(new=True)
        self.assertTrue(theme_maker.is_custom(self.ctx.theme.current))
        self.assertIn(self.ctx.theme.current, [card.name for card in page.cards])

    def test_nova_can_hide_in_the_settings(self):
        dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")
        top = TopBar(self.ctx, QGuiApplication.primaryScreen(), "top")
        self.assertTrue(self.ctx.nova_enabled())
        self.ctx.config.set("nova.enabled", False)
        self.assertFalse(self.ctx.nova_enabled())
        self.assertTrue(dock.nova.isHidden() and top.nova.isHidden())
        self.ctx.config.set("nova.enabled", True)
        self.assertEqual(top.nova.isHidden(), not top.option("show_nova"))
        dock.close()
        top.close()

    def test_saver_level_turns_off_animations(self):
        from ui.animation import animation_duration, duration_of
        self.assertEqual(animation_duration({"enabled": True, "duration": 200}, level="saver"), 0)
        self.assertEqual(animation_duration({"enabled": True, "duration": 200}, level="balanced"), 200)
        self.ctx.config.set("performance.level", "saver")
        self.assertEqual(duration_of(self.ctx.config), 0)
        self.ctx.config.set("taskbar.magnify", True)
        dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")
        self.assertFalse(dock.magnifies())  # im Sparmodus keine Vergrößerung
        dock.close()

    def test_windows_trim_only_hits_chosen_names(self):
        from core import process_trim
        self.assertEqual(process_trim.wanted_names({}), set())
        names = process_trim.wanted_names({"widgets": True})
        self.assertEqual(names, {"widgets.exe", "widgetservice.exe"})

        class Fake:
            def __init__(self, pid, name, session=1):
                self.pid, self.info = pid, {"name": name, "session": session}
        processes = [Fake(1, "Widgets.exe"), Fake(2, "explorer.exe"), Fake(3, "widgets.exe", session=0), Fake(99, "widgets.exe")]
        found = process_trim.matching(processes, names, 1, own_pid=99)
        self.assertEqual([p.pid for p in found], [1])  # nicht fremde Sitzung, nicht PopWin selbst, nichts anderes
        self.assertTrue(process_trim.PROTECTED.isdisjoint(n for c in process_trim.CANDIDATES for n in c.processes))
        with unittest.mock.patch("psutil.process_iter") as walk:
            self.assertEqual(process_trim.trim({}), [])
        walk.assert_not_called()  # ohne Haken wird nicht einmal nachgesehen

    def test_trim_backs_off_when_windows_restarts_it(self):
        from core import process_trim
        trimmer = process_trim.ProcessTrimmer(self.ctx.config)
        now, kills = 1000.0, []
        while now < 1000 + 4 * 3600:  # Windows startet das Programm jedes Mal sofort neu
            if "widgetservice.exe" not in trimmer.resting(now):
                kills.append(now)
                trimmer.note_stopped(["WidgetService.exe"], now)
            now += 60
        self.assertLess(len(kills), 16)  # vorher 240
        self.assertLessEqual(max(b - a for a, b in zip(kills, kills[1:])), process_trim.MAX_WAIT_S + 60)

    def test_thumbnail_takes_opacity(self):
        import inspect
        from core import win_api
        self.assertEqual(inspect.signature(win_api.thumbnail_show).parameters["opacity"].default, 255)

    def test_settings_pages_join_the_window_on_first_visit(self):
        tabs = self.ctx.settings.tabs
        later = tabs.detached()
        self.assertTrue(later)
        tabs.setCurrentIndex(tabs.indexOf(later[-1]))
        self.assertIs(tabs.currentWidget(), later[-1])
        self.assertNotIn(later[-1], tabs.detached())



class DockMoves(unittest.TestCase):
    """Feste Knöpfe der Taskbar per Drag-and-drop umstellen und Icons, die schon beim Näherkommen wachsen."""

    def setUp(self):
        self.ctx = ResetContext()
        self.ctx.windows = lambda: []
        self.key = screen_key(QGuiApplication.primaryScreen())

    def test_order_is_cleaned(self):
        from ui.taskbar import FIXED_KEYS, dock_order_of
        self.assertEqual(dock_order_of(None), list(FIXED_KEYS))
        order = dock_order_of(["trash", "apps", "quatsch", "trash"])
        self.assertEqual(sorted(order), sorted(FIXED_KEYS))
        self.assertLess(order.index("trash"), order.index("apps"))

    def test_nearness_from_above(self):
        from ui.taskbar import nearness
        bar = (0, 1000, 1000, 1040)
        near = lambda x, y, edge="bottom": nearness(x, y, *bar, edge, 60, 40)
        self.assertEqual(near(500, 1020), 1.0)
        self.assertAlmostEqual(near(500, 970), 0.5)  # halbe Zone über der Leiste
        self.assertEqual(near(500, 900), 0.0)
        self.assertEqual(near(1200, 1020), 0.0)  # weit neben der Leiste
        self.assertEqual(near(500, 1045), 1.0)  # unter der schwebenden Pille
        self.assertGreater(near(500, 985), near(500, 960))  # je näher, desto größer
        self.assertGreater(near(500, 1060, "top"), 0)  # oben liegende Leiste: von unten kommend

    def test_fixed_buttons_follow_the_saved_order(self):
        dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")
        row = dock.root.layout()
        self.assertLess(row.indexOf(dock.start), row.indexOf(dock.trail))  # Start links neben den Apps
        self.ctx.config.set_monitor(self.key, "dock_order", ["search", "apps", "start", "media", "nova", "trash", "desktop"])
        self.assertGreater(row.indexOf(dock.start), row.indexOf(dock.trail))  # jetzt rechts
        self.assertLess(row.indexOf(dock.search), row.indexOf(dock.trail))
        dock.close()

    def test_dragging_a_fixed_button_saves_the_new_place(self):
        dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")
        dock.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.ctx.config.set_monitor(self.key, "show_desktop", True)
        dock.show()
        dock.root.layout().activate()
        dock._fixed_drag = "desktop"
        dock._fixed_grab = QPoint(0, 0)
        far_left = dock.root.mapToGlobal(QPoint(-400, 5))
        dock._drag_fixed(dock.desktop, far_left)
        self.assertEqual(dock._fixed_order[0], "desktop")
        dock._finish_fixed(dock.desktop)
        self.assertEqual(self.ctx.config.monitor(self.key)["dock_order"][0], "desktop")
        self.assertEqual(dock._fixed_drag, "")
        dock.close()

    def test_magnify_watches_the_approach_only_when_on(self):
        dock = Dock(self.ctx, QGuiApplication.primaryScreen(), "bottom")
        self.assertFalse(dock._approach_timer.isActive())  # aus: keine Arbeit
        self.ctx.config.set("taskbar.magnify", True)
        self.assertTrue(dock._approach_timer.isActive())
        self.ctx.config.set("performance.level", "saver")
        self.assertFalse(dock._approach_timer.isActive())
        dock.close()


class IntroScreens(unittest.TestCase):
    """Animierte Einrichtung und „Was ist neu“ nach einem Update."""
    LOG = """# Änderungen

## 4.0.0

- **Themes:** eigene Kategorie mit Editor. Noch mehr Text, der nicht in den Stichpunkt gehört.
- Taskbar: Icons lassen sich ziehen

## 3.8.5

- Explorer: KI-gestützte Dateisortierung mit interaktiver Vorschau, Ordner-Verschiebung (mit Strg+Z Rückgängig) und virtueller Themen-Gruppierung

## 3.8.4

- alt
"""

    def setUp(self):
        self.ctx = ResetContext()
        self.ctx.windows = lambda: []

    def test_changelog_in_short_points(self):
        from ui.intro_screens import changelog_sections, sections_since, short_point
        sections = changelog_sections(self.LOG)
        self.assertEqual([version for version, _points in sections], ["4.0.0", "3.8.5", "3.8.4"])
        self.assertEqual([v for v, _p in sections_since(sections, "3.8.4")], ["4.0.0", "3.8.5"])
        self.assertEqual([v for v, _p in sections_since(sections, "")], ["4.0.0"])  # Vorversion unbekannt: nur die neueste
        self.assertEqual(sections_since(sections, "4.0.0"), [])
        self.assertEqual(short_point(sections[0][1][0]), "Themes: eigene Kategorie mit Editor")
        long = short_point(sections[1][1][0])
        self.assertLessEqual(len(long), 96)
        self.assertEqual(long, "Explorer: KI-gestützte Dateisortierung mit interaktiver Vorschau, Ordner-Verschiebung")  # an natürlicher Stelle gekürzt

    def test_whats_new_shows_once_per_version(self):
        from ui import intro_screens
        with unittest.mock.patch.object(intro_screens.WhatsNew, "present") as present:
            self.ctx.config.set("updates.seen", "3.0")
            self.assertTrue(self.ctx.show_whats_new())
            self.assertFalse(self.ctx.show_whats_new())  # beim nächsten Start nicht noch einmal
            self.assertTrue(self.ctx.show_whats_new(force=True))  # über die Einstellungen jederzeit
        self.assertEqual(present.call_count, 2)
        self.ctx._news.close()

    def test_setup_walks_through_and_nova_can_hide(self):
        from ui.intro_screens import SetupWizard
        wizard = SetupWizard(self.ctx)
        wizard.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.assertEqual(len(wizard.pages), len(SetupWizard.STEPS))
        self.assertFalse(wizard.back.isVisibleTo(wizard))
        wizard._next()
        self.assertEqual(wizard.index, 1)
        wizard._pick_theme("neon_night")
        self.assertEqual(self.ctx.theme.current, "neon_night")
        self.assertTrue(next(c for c in wizard.theme_cards if c.name == "neon_night").isChecked())
        wizard._pick_dock("float")
        self.assertTrue(self.ctx.config.monitor(None)["dock_floating"])
        self.assertEqual(wizard.dock_kind(), "float")
        wizard._nova(False)
        self.assertFalse(self.ctx.nova_enabled())
        self.assertTrue(wizard.nova_choice.isHidden())  # die Knöpfe sind weg
        self.assertIn("Einstellungen", wizard.nova_answer.text())
        wizard._pick_power("saver")
        self.assertEqual(self.ctx.config.get("performance.level"), "saver")
        wizard.go(len(wizard.pages) - 1)
        self.assertEqual(wizard.next.text(), "PopWin starten")
        with unittest.mock.patch.object(win_api, "set_autostart") as autostart:
            wizard._finish()
        autostart.assert_not_called()  # ohne Haken kein Autostart
        wizard.close()

    def test_setup_is_still_in_the_settings(self):
        window = self.ctx.settings
        with unittest.mock.patch.object(self.ctx, "show_setup") as setup:
            buttons = [b for b in window.findChildren(QPushButton) if b.text() == "Einrichtung erneut starten"]
            self.assertEqual(len(buttons), 1)
            buttons[0].click()
        setup.assert_called_once()


class NoFlashingWindows(unittest.TestCase):
    """Früher war jedes Icon der Topbar und jede Kachel der Schnelleinstellungen kurz ein eigenes kleines Fenster."""

    def test_no_stray_button_windows(self):
        from PySide6.QtCore import QObject
        from PySide6.QtWidgets import QAbstractButton
        shown = []

        class Spy(QObject):
            def eventFilter(self, obj, event):
                if event.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow():
                    shown.append(type(obj).__name__ if isinstance(obj, QAbstractButton) else "")
                return False
        spy = Spy()
        QApplication.instance().installEventFilter(spy)
        try:
            ctx = ResetContext()
            ctx.windows = lambda: []
            top = TopBar(ctx, QGuiApplication.primaryScreen(), "top")
            dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
            top._show_quick()
            QApplication.processEvents()
        finally:
            QApplication.instance().removeEventFilter(spy)
        self.assertEqual([name for name in shown if name], [])
        top._quick_popup.hide()
        top.close()
        dock.close()


class AdminPrompt(unittest.TestCase):
    """Das Schild der Administrator-Abfrage blinkt, und ein Klick öffnet die Abfrage."""
    CLASS = "$$$Secure UAP Dummy Window Class For Interim Dialog"

    def patch(self, name, **kwargs):
        patcher = unittest.mock.patch.object(win_api, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_activation_takes_the_alt_tab_way(self):
        self.patch("class_name", return_value=self.CLASS)
        self.patch("send_keys")
        force = self.patch("force_foreground")
        user32 = self.patch("user32")
        user32.GetForegroundWindow.return_value = 0
        win_api.activate_window(77)
        user32.SwitchToThisWindow.assert_called_once_with(77, True)
        user32.SetForegroundWindow.assert_called_once_with(77)
        user32.AllowSetForegroundWindow.assert_called_once()
        user32.ShowWindow.assert_not_called()
        force.assert_not_called()

    def test_normal_windows_keep_their_way(self):
        self.patch("class_name", return_value="Notepad")
        force = self.patch("force_foreground")
        self.patch("user32")
        self.patch("responsive", return_value=True)
        win_api.activate_window(78)
        force.assert_called_once_with(78)

    def test_shield_blinks_and_click_never_minimizes(self):
        ctx = ResetContext()
        ctx.config.set("animations.enabled", False)
        window = win_api.WindowInfo(77, "Benutzerkontensteuerung", r"C:\Windows\System32\consent.exe", 1)
        ctx.windows = lambda: [window]
        self.patch("is_admin_prompt", side_effect=lambda hwnd: hwnd == 77)
        self.patch("is_window", return_value=True)
        self.patch("is_minimized", return_value=False)
        self.patch("foreground_window", return_value=77)
        activate, minimize = self.patch("activate_window"), self.patch("minimize_window")
        dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        dock.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        dock.show()
        self.addCleanup(dock.hide)
        dock.refresh(force=True)
        button = next(b for b in dock._buttons.values() if b.windows)
        self.assertTrue(button.prompt and button._blink.isActive() and button.blink_lit())
        button._blink_next()
        self.assertFalse(button.blink_lit())
        button.grab()
        for _ in range(button.BLINKS * 2 - 1):
            button._blink_next()
        self.assertFalse(button._blink.isActive())
        self.assertTrue(button.blink_lit())  # bleibt orange stehen
        button.grab()
        button._activate()
        activate.assert_called_once_with(77)
        minimize.assert_not_called()
        with unittest.mock.patch.object(dock, "_synced", return_value=False), \
                unittest.mock.patch("ui.taskbar.shows_all_windows", return_value=False), \
                unittest.mock.patch.object(win_api, "window_monitor", return_value=None):
            self.assertEqual(dock._windows_here(), [window])  # auf jeder Taskbar zu sehen
        button.set_prompt(False)
        self.assertFalse(button.blink_lit())


class HungWindows(unittest.TestCase):
    """Hängt oder stürzt ein anderes Programm ab, darf PopWin nicht mit hängen: keine wartenden Aufrufe an sein Fenster."""

    def setUp(self):
        win_api._responsive_cache.clear()
        patcher = unittest.mock.patch.object(win_api, "user32")
        self.addCleanup(patcher.stop)
        self.user32 = patcher.start()
        self.user32.IsWindow.return_value = True
        self.user32.IsHungAppWindow.return_value = False
        for name, function in UNSTUBBED.items():
            real = unittest.mock.patch.object(win_api, name, function)
            real.start()
            self.addCleanup(real.stop)

    def test_hung_window_is_left_alone(self):
        self.user32.IsHungAppWindow.return_value = True
        win_api.fill_monitor(55, (0, 0, 100, 100))
        win_api.minimize_window(55)
        win_api.activate_window(55)
        self.assertIsNone(win_api.park_window(55))
        self.user32.SetWindowPos.assert_not_called()
        self.user32.ShowWindow.assert_not_called()
        self.user32.AttachThreadInput.assert_not_called()

    def test_window_that_does_not_answer_counts_as_hung_and_is_remembered(self):
        self.user32.SendMessageTimeoutW.return_value = 0
        self.assertFalse(win_api.responsive(56))
        self.assertFalse(win_api.responsive(56))
        self.assertEqual(self.user32.SendMessageTimeoutW.call_count, 1)

    def test_answering_window_is_moved(self):
        self.user32.SendMessageTimeoutW.return_value = 1
        win_api.fill_monitor(57, (0, 0, 100, 100))
        self.user32.SetWindowPos.assert_called_once()

    def test_no_coupling_to_hung_foreground_program(self):
        self.user32.GetForegroundWindow.return_value = 90
        self.user32.IsHungAppWindow.side_effect = lambda hwnd: hwnd == 90
        self.user32.SendMessageTimeoutW.return_value = 1
        self.user32.GetWindowThreadProcessId.side_effect = lambda hwnd, _pid: {90: 900, 58: 580}.get(hwnd, 0)
        with unittest.mock.patch.object(win_api, "send_keys"), unittest.mock.patch.object(win_api.kernel32, "GetCurrentThreadId", return_value=1):
            win_api.force_foreground(58)
        attached = [call.args[1] for call in self.user32.AttachThreadInput.call_args_list]
        self.assertNotIn(900, attached)
        self.assertIn(580, attached)

    def test_foreground_without_coupling_when_windows_allows_it(self):
        self.user32.GetForegroundWindow.side_effect = [90, 58]  # vorher fremd, nach SetForegroundWindow unser Fenster
        self.user32.SetForegroundWindow.return_value = 1
        with unittest.mock.patch.object(win_api, "send_keys"), unittest.mock.patch.object(win_api, "responsive", return_value=True):
            win_api.force_foreground(58)
        self.user32.AttachThreadInput.assert_not_called()

    def test_zorder_leaves_desktop_owner_alone(self):
        self.user32.GetWindow.return_value = 70  # Besitzer: der Explorer-Desktop
        with unittest.mock.patch.object(win_api, "_pid", side_effect=lambda hwnd: 4 if hwnd == 70 else os.getpid()), \
                unittest.mock.patch.object(win_api, "responsive", return_value=True):
            win_api.set_zorder(59, win_api.HWND_BOTTOM)
        self.assertTrue(self.user32.SetWindowPos.call_args.args[-1] & win_api.SWP_NOOWNERZORDER)

    def test_zorder_skips_while_desktop_owner_hangs(self):
        self.user32.GetWindow.return_value = 70
        with unittest.mock.patch.object(win_api, "_pid", return_value=4), \
                unittest.mock.patch.object(win_api, "responsive", side_effect=lambda hwnd: hwnd != 70):
            win_api.set_zorder(59, win_api.HWND_BOTTOM)
        self.user32.SetWindowPos.assert_not_called()


class WidgetsStayBehindPrograms(unittest.TestCase):
    """Ein Klick auf freien Desktop (unten neben der Taskleiste) holte die Widgets über die offenen Programme."""

    def keep(self, foreground_class: str, raised: bool) -> list:
        from types import SimpleNamespace
        from unittest import mock
        from core import win_api
        from ui.widgets.base import DeskletWindow
        moves = []
        widget = SimpleNamespace(winId=lambda: 5, _drag_offset=None, _desktop_state="bottom")
        with mock.patch.object(win_api, "foreground_window", return_value=9),                 mock.patch.object(win_api, "class_name", return_value=foreground_class),                 mock.patch.object(win_api, "desktop_raised", return_value=raised),                 mock.patch.object(win_api, "set_zorder", side_effect=lambda hwnd, after: moves.append(after)):
            DeskletWindow._keep_on_desktop(widget)
        return moves

    def test_click_on_free_desktop_keeps_widgets_behind(self):
        self.assertEqual(self.keep("Progman", raised=False), [])

    def test_show_desktop_still_lifts_widgets(self):
        from core import win_api
        self.assertEqual(self.keep("WorkerW", raised=True), [win_api.HWND_TOP])

    def test_desktop_counts_as_raised_only_without_programs_above(self):
        from unittest import mock
        from core import win_api
        chain = {1: 2, 2: 3, 3: 0}  # Desktop 1, darüber 2 und 3
        fake = mock.Mock()
        fake.GetWindow.side_effect = lambda hwnd, _how: chain[hwnd]
        fake.IsIconic.side_effect = lambda hwnd: hwnd == 3
        with mock.patch.object(win_api, "user32", fake),                 mock.patch.object(win_api, "class_name", return_value="Progman"), mock.patch.object(win_api, "_is_task_window", side_effect=lambda hwnd: hwnd == 3):
            self.assertTrue(win_api.desktop_raised(1))  # nur ein minimiertes Programm darüber
        with mock.patch.object(win_api, "user32", fake),                 mock.patch.object(win_api, "class_name", return_value="Progman"), mock.patch.object(win_api, "_is_task_window", side_effect=lambda hwnd: hwnd == 2):
            self.assertFalse(win_api.desktop_raised(1))  # ein offenes Programm liegt darüber


class MediaCard(unittest.TestCase):
    """Player wie die Windows-Karte: Cover als Hintergrund, Titel, Fortschritt und Knöpfe mittig."""

    def song(self, **extra):
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        image = QImage(64, 36, QImage.Format.Format_RGB32)
        image.fill(QColor("#336699"))
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        media = {"title": "Washing Machine Heart", "artist": "Mitski", "app": "spotify", "playing": True,
                 "thumbnail": bytes(data), "position": 30.0, "duration": 120.0}
        media.update(extra)
        return media

    def test_progress_runs_on_between_reports(self):
        from ui.taskbar import media_progress
        self.assertAlmostEqual(media_progress(30, 120, True, 30), 0.5)
        self.assertAlmostEqual(media_progress(30, 120, False, 30), 0.25)  # pausiert bleibt sie stehen
        self.assertEqual(media_progress(500, 120, True, 0), 1.0)
        self.assertEqual(media_progress(10, 0, True, 5), 0.0)  # Player ohne Zeitleiste

    def test_cover_fills_the_card_without_stretching(self):
        from ui.taskbar import cover_crop
        self.assertEqual(cover_crop(300, 300, 250, 50), (0, 120, 300, 60))
        self.assertEqual(cover_crop(1600, 900, 100, 100), (350, 0, 900, 900))

    def test_only_seeking_counts_as_a_change(self):
        from core.media_controller import media_changed
        old = self.song()
        self.assertFalse(media_changed(old, self.song(position=31.0), 1.0))  # läuft nur weiter
        self.assertTrue(media_changed(old, self.song(position=90.0), 1.0))  # gespult
        self.assertTrue(media_changed(old, self.song(playing=False), 1.0))
        self.assertTrue(media_changed(old, None, 1.0))
        self.assertFalse(media_changed(None, None, 1.0))

    def test_song_position_counts_time_since_the_last_report(self):
        from datetime import datetime, timedelta, timezone
        from core.media_controller import song_position
        now = datetime(2026, 11, 8, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(song_position(10, 100, True, now - timedelta(seconds=5), now), 15)
        self.assertEqual(song_position(10, 100, False, now - timedelta(seconds=5), now), 10)
        self.assertEqual(song_position(99, 100, True, now - timedelta(seconds=50), now), 100)
        self.assertEqual(song_position(10, 0, True, None, now), 0.0)

    def test_full_style_is_a_card_with_centered_controls(self):
        from ui.taskbar import MediaBox
        ctx = ResetContext()
        box = MediaBox(ctx, width=250, tall=True)
        box.update_media(self.song())
        self.assertTrue(box.card)
        self.assertTrue(box.thumb.isVisibleTo(box))  # im Widget links das scharfe Cover
        self.assertEqual(box.thumb.pixmap().width(), box.thumb.width())
        self.assertTrue(box.artist.isVisibleTo(box))
        self.assertTrue(box.progress.isVisibleTo(box))
        self.assertAlmostEqual(box.progress.value, 0.25, places=1)
        self.assertFalse(box._cover.isNull())
        box.resize(250, 90)
        box.grab()  # zeichnen darf nicht abstürzen
        box.set_style("compact", 250)  # zurück zur alten Zeile
        self.assertFalse(box.card)
        self.assertFalse(box.progress.isVisibleTo(box))
        box.set_style("full", 250)
        self.assertTrue(box.card)
        self.assertIs(box.prev.parent(), box)

    def test_widget_card_has_a_fading_cover_on_a_dark_ground(self):
        from ui.taskbar import CARD_COVER, MediaBox
        ctx = ResetContext()
        box = MediaBox(ctx, width=260, tall=True)
        box.update_media(self.song())
        self.assertEqual(box.height(), CARD_COVER)  # das Cover reicht über die ganze Höhe
        image = box.thumb.pixmap().toImage()
        self.assertGreater(image.pixelColor(10, CARD_COVER // 2).alpha(), 240)  # links voll da
        self.assertLess(image.pixelColor(CARD_COVER - 2, CARD_COVER // 2).alpha(), 30)  # rechts ausgelaufen
        box.set_style("compact", 260)
        self.assertLess(box.minimumHeight(), CARD_COVER)  # die Zeile darf wieder niedrig sein

    def test_taskbar_card_stays_low(self):
        from ui.taskbar import MediaBox
        ctx = ResetContext()
        box = MediaBox(ctx, width=250)
        box.update_media(self.song())
        self.assertTrue(box.card)
        self.assertFalse(box.artist.isVisibleTo(box))  # in der Leiste nur Titel, Fortschritt und Knöpfe
        self.assertFalse(box.thumb.isVisibleTo(box))
        self.assertLessEqual(box.sizeHint().height(), 46)
        box.show()  # versteckt kommt das Größer-Ziehen erst beim Zeigen an
        box.resize(250, 40)  # wie im Widget: Cover links über die ganze Höhe, daneben der Rest
        side = box.height()
        self.assertEqual(box.layout().contentsMargins().left(), side + 2)
        cover = box._card_background()
        self.assertEqual((cover.width(), cover.height()), (side, side))
        image = cover.toImage()
        self.assertGreater(image.pixelColor(6, side // 2).alpha(), 240)
        self.assertLess(image.pixelColor(side - 2, side // 2).alpha(), 30)
        box.grab()
        box.set_compact(True)  # kompakte Themes: keine Karte
        self.assertFalse(box.card)

    def test_player_without_timeline_hides_the_line(self):
        from ui.taskbar import MediaBox
        box = MediaBox(ResetContext(), width=250, tall=True)
        box.update_media(self.song(position=0.0, duration=0.0))
        self.assertFalse(box.progress.isVisibleTo(box))
        self.assertFalse(box._ticker.isActive())


class StartVariants(unittest.TestCase):
    """Verschiedene Aussehen des Home-Menüs, mit Vorschau in den Einstellungen."""

    def setUp(self):
        self.ctx = ResetContext()
        self.ctx.windows = lambda: []

    def test_columns_per_variant(self):
        from ui.start_menu import variant_columns, variant_of
        self.assertEqual(variant_columns("list", 4, 6), 1)
        self.assertEqual(variant_columns("tiles", 4, 6), 3)
        self.assertEqual(variant_columns("strip", 4, 12), 8)
        self.assertEqual(variant_columns("grid", 5, 6), 5)
        self.assertEqual(variant_of({"layout": "quatsch"}), "grid")

    def test_menu_builds_every_variant(self):
        from ui.start_menu import VARIANTS
        menu = self.ctx.start_menu
        for key in VARIANTS:
            self.ctx.config.set("start_menu.layout", key)
            menu._rebuild()
            self.assertEqual(menu.search_bar.isVisibleTo(menu), key == "search", key)
            self.assertEqual(menu.grid.count(), len(self.ctx.config.get("start_menu.pinned")), key)
        self.ctx.config.set("start_menu.layout", "list")
        menu._rebuild()
        self.assertEqual({menu.grid.getItemPosition(i)[1] for i in range(menu.grid.count())}, {0})  # alles in einer Spalte

    def test_settings_preview_cards(self):
        window = self.ctx.settings
        self.assertEqual([card.key for card in window.start_cards], ["grid", "list", "tiles", "strip", "search"])
        window._pick_start_variant("tiles")
        self.assertEqual(self.ctx.config.get("start_menu.layout"), "tiles")
        self.assertTrue(next(c for c in window.start_cards if c.key == "tiles").isChecked())
        self.assertIn("Drei", window.start_hint.text())


class BarDesignerTests(unittest.TestCase):
    """Symbole von Topbar und Taskbar in einer kleinen Vorschau-Leiste an/aus schalten und umsortieren."""

    def setUp(self):
        self.ctx = ResetContext()
        self.ctx.windows = lambda: []
        self.key = screen_key(QGuiApplication.primaryScreen())

    @staticmethod
    def mouse(kind, x, buttons=Qt.MouseButton.LeftButton):
        from PySide6.QtGui import QMouseEvent
        point = QPointF(x, 40)
        button = Qt.MouseButton.LeftButton if kind != QEvent.Type.MouseMove else Qt.MouseButton.NoButton
        return QMouseEvent(kind, point, point, button, buttons, Qt.KeyboardModifier.NoModifier)

    def center_of(self, designer, key):
        item = next(i for i in designer.items if i.key == key)
        from ui.bar_designer import SLOT
        return designer._shown_x[key] + item.wide * SLOT / 2

    def test_click_toggles_and_drag_reorders_taskbar_buttons(self):
        designer = self.ctx.settings._dock_designer(self.key)
        designer.resize(700, 100)
        x = self.center_of(designer, "trash")
        designer.mousePressEvent(self.mouse(QEvent.Type.MouseButtonPress, x))
        designer.mouseReleaseEvent(self.mouse(QEvent.Type.MouseButtonRelease, x, Qt.MouseButton.NoButton))
        self.assertFalse(self.ctx.config.monitor(self.key)["show_recycle"])  # Klick: aus
        apps = self.center_of(designer, "apps")
        designer.mousePressEvent(self.mouse(QEvent.Type.MouseButtonPress, apps))
        designer.mouseReleaseEvent(self.mouse(QEvent.Type.MouseButtonRelease, apps, Qt.MouseButton.NoButton))
        self.assertTrue(all(i.on for i in designer.items if i.key == "apps"))  # die Apps lassen sich nicht abschalten
        start = self.center_of(designer, "start")
        designer.mousePressEvent(self.mouse(QEvent.Type.MouseButtonPress, start))
        for step in range(1, 30):
            designer.mouseMoveEvent(self.mouse(QEvent.Type.MouseMove, start + step * 25))
        designer.mouseReleaseEvent(self.mouse(QEvent.Type.MouseButtonRelease, start + 29 * 25, Qt.MouseButton.NoButton))
        order = self.ctx.config.monitor(self.key)["dock_order"]
        self.assertGreater(order.index("start"), order.index("apps"))  # Start steht jetzt rechts der Apps
        self.assertTrue(self.ctx.config.monitor(self.key)["show_start"])  # Ziehen schaltet nichts aus

    def test_topbar_designer_writes_order_and_visibility(self):
        from PySide6.QtGui import QMouseEvent
        designer = self.ctx.settings._top_designer(self.key)
        designer.resize(900, 220)
        first = designer.zones["right"][0].key
        corner = designer._shown[first]
        start = QPointF(corner.x() + 10, corner.y() + 20)
        target = QPointF(100, designer.row_rect("left").center().y())
        mouse = lambda kind, point, buttons=Qt.MouseButton.LeftButton: QMouseEvent(  # noqa: E731
            kind, point, point, Qt.MouseButton.LeftButton if kind != QEvent.Type.MouseMove else Qt.MouseButton.NoButton,
            buttons, Qt.KeyboardModifier.NoModifier)
        designer.mousePressEvent(mouse(QEvent.Type.MouseButtonPress, start))
        for step in range(1, 30):
            designer.mouseMoveEvent(mouse(QEvent.Type.MouseMove, start + (target - start) * (step / 29)))
        designer.mouseReleaseEvent(mouse(QEvent.Type.MouseButtonRelease, target, Qt.MouseButton.NoButton))
        state = self.ctx.config.monitor(self.key)
        self.assertIn(first, state["top_left"])  # in eine andere Reihe gezogen
        self.assertNotIn(first, state["top_order"])
        everything = state["top_left"] + state["top_center"] + state["top_order"]
        self.assertEqual(sorted(everything), sorted(set(everything)))  # nichts doppelt



class TopbarWeather(unittest.TestCase):
    """Wetter-Modul: Open-Meteo wird nie wirklich gefragt, die Antworten sind nachgebaut."""

    @staticmethod
    def opener(data):
        class Answer(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False
        return lambda request, timeout=0: Answer(json.dumps(data).encode("utf-8"))

    def test_place_and_forecast_are_read(self):
        from core import weather
        found = weather.find_place("Berlin", "de", self.opener(
            {"results": [{"name": "Berlin", "latitude": 52.52, "longitude": 13.41, "country": "Deutschland"}]}))
        self.assertEqual(found, {"place": "Berlin, Deutschland", "latitude": 52.52, "longitude": 13.41})
        self.assertIsNone(weather.find_place("Gibtsnicht", "de", self.opener({"generationtime_ms": 0.2})))
        forecast = weather.fetch_forecast(52.52, 13.41, self.opener(
            {"current": {"temperature_2m": -0.6, "weather_code": 0, "is_day": 0},
             "daily": {"time": ["2026-12-09"], "weather_code": [71], "temperature_2m_max": [2.0], "temperature_2m_min": [-3.0]}}))
        self.assertEqual(weather.format_temp(forecast["temp"]), "-1°")
        self.assertEqual(weather.describe(forecast["code"], forecast["day"])[0], "☾")  # klare Nacht
        self.assertEqual(forecast["days"][0], ("2026-12-09", 71, 2.0, -3.0))

    def test_fetch_at_most_every_half_hour(self):
        from core import weather
        self.assertTrue(weather.due(0, 1000, False))
        self.assertFalse(weather.due(1000, 1000 + 29 * 60, False))
        self.assertTrue(weather.due(1000, 1000 + 30 * 60, False))
        self.assertTrue(weather.due(1000, 1001, True))  # neuer Ort: sofort

@DEV_SKIP
class DevMenuHelpers(unittest.TestCase):
    """Dev-Menü: Fehler klar benennen und Changelogs mit PopWin KI umschreiben (ohne echte KI-Anfrage)."""

    def test_tools_page_builds_without_crashing(self):
        """Die Werkzeug-Kacheln überschrieben sizeHint über ihr Layout; unter PySide6 6.12 riss das PopWin beim Öffnen hart ab."""
        from _private.devmenu import view
        page = view.ToolsPage()
        scroll = view._wrap_scroll(page)
        self.assertGreater(scroll.sizeHint().height(), 0)
        for tile in page.tiles.values():
            self.assertGreaterEqual(tile.minimumHeight(), tile.title_label.sizeHint().height())
        scroll.deleteLater()

    def test_error_lines_find_the_reason(self):
        from _private.devmenu.menu import error_lines
        lines = ["Baue …", "ok", "Traceback (most recent call last):", '  File "build.py"', "ValueError: kaputt"]
        self.assertEqual(error_lines(lines), ["Traceback (most recent call last):", "ValueError: kaputt"])
        self.assertEqual(error_lines(["eins", "zwei", ""]), ["eins", "zwei"])  # ohne Fehlerwort: das Ende der Ausgabe
        self.assertEqual(len(error_lines([f"error {n}" for n in range(30)])), 8)

    def test_rewrite_prompt_and_cleanup(self):
        from _private.devmenu.menu import REWRITE_PRESETS, clean_list, rewrite_prompt
        system, content = rewrite_prompt("- Neu: Themes", "Mit Emojis", "lustig")
        self.assertIn("Markdown-Liste", system)
        self.assertIn(REWRITE_PRESETS["Mit Emojis"], content)
        self.assertIn("Wunsch: lustig", content)
        self.assertIn("- Neu: Themes", content)
        self.assertEqual(clean_list("Klar:\n```markdown\n* Eins\n- Zwei\n```"), "- Eins\n- Zwei")

    def test_worker_reports_failures_kindly(self):
        from _private.devmenu.menu import RewriteWorker
        from core import gemini_client
        worker = RewriteWorker("schluessel", ["m"], "s", "c")
        got = []
        worker.failed.connect(got.append)
        worker.done.connect(got.append)
        with unittest.mock.patch.object(gemini_client, "generate", side_effect=RuntimeError("weg")):
            worker.run()  # direkt, ohne Thread und ohne Netz
        self.assertEqual(len(got), 1)
        with unittest.mock.patch.object(gemini_client, "generate", return_value=("- a\n- b", "m")):
            worker.run()
        self.assertEqual(got[-1], "- a\n- b")


@DEV_SKIP
class ClaudeButtonSize(unittest.TestCase):
    def test_claude_button_is_as_big_as_home(self):
        from _private.devmenu.claude_button import ClaudeButton
        ctx = ResetContext()
        ctx.windows = lambda: []
        dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        claude = dock.claude or ClaudeButton(ctx)
        if claude.parent() is None:
            dock.root.layout().insertWidget(0, claude)
        dock.apply_theme()
        dock.root.ensurePolished()
        claude.ensurePolished()
        dock.start.ensurePolished()
        self.assertEqual(claude.sizeHint(), dock.start.sizeHint())  # gleiche Größe und Hover-Fläche wie Home
        self.assertEqual(claude.objectName(), dock.start.objectName())
        dock.close()


class TopbarAndAudioExtras(unittest.TestCase):
    """Eingabegeräte, Mikrofon-Fenster, Topbar-Symbole verschieben, Rechtsklick, Nicht stören, Theme in der Übersicht."""
    OUT = [system_status.AudioOutput("a", "Lautsprecher (Razer Kraken V4 X)", True),
           system_status.AudioOutput("b", "Lautsprecher (7.1 Surround Sound)", False)]
    IN = [system_status.AudioOutput("m1", "Mikrofon (HyperX QuadCast S)", True),
          system_status.AudioOutput("m2", "Mikrofon (Razer Kraken V4 X)", False)]

    def setUp(self):
        self.ctx = ResetContext()
        self.ctx.windows = lambda: []
        self.key = screen_key(QGuiApplication.primaryScreen())

    def test_microphone_names_get_short(self):
        self.assertEqual(self.IN[0].name, "HyperX QuadCast S")

    def test_switch_bar_shows_outputs_then_inputs(self):
        from ui.audio_outputs import AudioDevices
        with unittest.mock.patch("core.system_status.audio_outputs", return_value=self.OUT), \
                unittest.mock.patch("core.system_status.audio_inputs", return_value=self.IN):
            view = AudioDevices(4)
            view.refresh()
            self.assertEqual(view.title(), "Ausgabegeräte")
            self.assertIn("Razer", view.lists["out"].item(0).text())
            self.assertFalse(view.lists["out"].isHidden())
            view.buttons["in"].click()
            self.assertEqual(view.title(), "Eingabegeräte")
            self.assertTrue(view.lists["out"].isHidden())
            self.assertFalse(view.lists["in"].isHidden())
            self.assertTrue(view.lists["in"].item(0).text().startswith("✓"))
            with unittest.mock.patch("core.system_status.set_audio_output") as switch:
                view.lists["in"]._choose(view.lists["in"].item(1))
            switch.assert_called_once_with("m2")  # Standard-Mikrofon von Windows wechseln

    def test_switch_bar_keeps_its_height(self):
        from ui.quick_panel import QuickPanel
        outputs = self.OUT + [system_status.AudioOutput(c, f"Gerät {c}", False) for c in "cde"]
        with unittest.mock.patch("core.system_status.audio_outputs", return_value=outputs), \
                unittest.mock.patch("core.system_status.audio_inputs", return_value=self.IN):
            panel = QuickPanel(self.ctx, "")
            panel.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
            panel.outputs.refresh()
            panel.show()
            panel.adjustSize()
            app.processEvents()
            bar, tall = panel.outputs.bar.height(), panel.height()
            panel.outputs.buttons["in"].click()  # kürzere Liste
            app.processEvents()
            self.assertEqual(panel.outputs.bar.height(), bar)  # die Leiste bläht sich nicht auf
            self.assertLess(panel.height(), tall)  # das Fenster wird kleiner
            short = panel.height()
            panel.outputs.buttons["out"].click()
            app.processEvents()
            self.assertEqual(panel.outputs.bar.height(), bar)
            back = panel.height()
            self.assertGreater(back, short)
            panel.outputs.buttons["in"].click()
            panel.outputs.buttons["out"].click()
            app.processEvents()
            self.assertEqual((panel.outputs.bar.height(), panel.height()), (bar, back))  # hin und her bleibt gleich
        panel.close()

    def test_quick_panel_has_the_switch_bar(self):
        from ui.audio_outputs import AudioDevices
        from ui.quick_panel import QuickPanel
        panel = QuickPanel(self.ctx, "")
        self.assertIsInstance(panel.outputs, AudioDevices)
        panel.close()

    def test_mic_popup_shows_level_and_mutes(self):
        from ui.topbar import MicPopup
        with unittest.mock.patch("core.system_status.read_mic_volume", return_value=(40, False)):
            popup = MicPopup(self.ctx, "")
            popup.load(["Discord"])
        self.assertEqual(popup.label.text(), "Mikrofon 40 %")
        self.assertIn("Discord", popup.users.text())
        with unittest.mock.patch("core.system_status.set_mic_muted") as mute:
            popup.mute.click()
        mute.assert_called_once_with(True)
        self.assertEqual(popup.label.text(), "Mikrofon stumm")
        with unittest.mock.patch("core.system_status.write_mic_volume") as level:
            popup.slider.setValue(70)
        level.assert_called_once_with(70)
        popup.close()

    def test_mic_icon_opens_its_own_window(self):
        from ui.topbar import MicPopup
        top = TopBar(self.ctx, QGuiApplication.primaryScreen(), "top")
        with unittest.mock.patch.object(MicPopup, "toggle_at") as opened, \
                unittest.mock.patch("core.system_status.read_mic_volume", return_value=(10, False)), \
                unittest.mock.patch.object(win_api, "shell_open") as shell:
            top.mic.click()
        opened.assert_called_once()
        shell.assert_not_called()  # nicht mehr gleich die Windows-Einstellungen
        top.close()

    def test_right_click_on_an_icon_opens_its_menu(self):
        from PySide6.QtGui import QContextMenuEvent
        top = TopBar(self.ctx, QGuiApplication.primaryScreen(), "top")
        top.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.ctx.config.set_monitor(self.key, "show_network", True)
        top.show()
        top.root.layout().activate()
        app.processEvents()
        point = top.network.mapToGlobal(top.network.rect().center())
        seen = []
        top.network.clicked.disconnect()
        top.network.clicked.connect(lambda: seen.append("netz"))
        with unittest.mock.patch("ui.topbar.themed_menu") as menu:
            top.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, top.mapFromGlobal(point), point))
        self.assertEqual(seen, ["netz"])
        menu.assert_not_called()  # nicht das Menü der Leiste
        top.close()

    def test_dragging_a_top_icon_saves_the_new_place(self):
        top = TopBar(self.ctx, QGuiApplication.primaryScreen(), "top")
        top.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.ctx.config.set_monitor(self.key, "show_quick", True)
        self.ctx.config.set_monitor(self.key, "show_notifications", True)
        top.show()
        top.root.layout().activate()
        app.processEvents()
        top._top_drag = "bell"
        top._top_grab = QPoint(0, 0)
        far_left = top.root.mapToGlobal(QPoint(-400, 5))
        top._drag_top(top.bell, far_left)
        self.assertEqual(top._zones["left"][0], "bell")  # ganz links: in den Bereich links
        top._finish_top(top.bell)
        self.assertEqual(self.ctx.config.monitor(self.key)["top_left"][0], "bell")
        self.assertEqual(top._top_drag, "")
        self.assertTrue(top.bell.property("topDrag"))
        top.close()

    def test_notifications_have_a_do_not_disturb_button(self):
        from core import quick_settings
        from ui.notification_panel import NotificationPanel
        with unittest.mock.patch.object(quick_settings, "do_not_disturb", return_value=False):
            panel = NotificationPanel(self.ctx)
            panel.rebuild()
        self.assertEqual(panel.quiet.text(), "Nicht stören")
        with unittest.mock.patch.object(quick_settings, "set_do_not_disturb", return_value=True) as quiet:
            panel.quiet.click()
        quiet.assert_called_once_with(True)
        self.assertTrue(panel.quiet.isChecked())
        self.assertIn("an", panel.quiet.text())
        with unittest.mock.patch.object(quick_settings, "set_do_not_disturb", return_value=False):
            panel.quiet.click()  # Windows lehnt ab: Knopf zeigt den echten Zustand
        self.assertTrue(panel.quiet.isChecked())
        panel.close()

    def test_claude_star_is_bigger(self):
        from ui import claude_button
        self.assertGreaterEqual(claude_button.SPARK_SCALE, 0.75)

    def test_overview_shows_theme_and_switches_it(self):
        from ui.theme_page import ThemeQuickPick
        pick = ThemeQuickPick(self.ctx)
        themes = self.ctx.theme.all_themes()
        current = self.ctx.theme.current
        self.assertIn(themes[current], pick.dropdown.text())
        menu = pick.build_menu()
        labels = [action.text() for action in menu.actions()]
        self.assertIn("Neon-Nacht", labels)
        self.assertEqual(next(a for a in menu.actions() if a.isChecked()).text(), themes[current])
        pick.choose("neon_night")
        self.assertEqual(self.ctx.theme.current, "neon_night")
        self.assertIn("Neon-Nacht", pick.dropdown.text())
        self.assertEqual(pick.card.name, "neon_night")

    def test_settings_overview_starts_with_the_theme(self):
        window = SettingsWindow(self.ctx)
        self.assertTrue(hasattr(window, "theme_pick"))
        window.close()



class GameMinimizesBehindNova(unittest.TestCase):
    """Geometry Dash legt sich im Vollbild ab, sobald Nova den Fokus nimmt. Das darf kein „Vollbild vorbei“ sein."""
    MONITOR = (0, 0, 1920, 1080)
    GAME, OTHER, NOVA = 501, 502, 503

    def setUp(self):
        win_api._last_game.clear()
        self.addCleanup(win_api._last_game.clear)

    def _state(self, fullscreen, minimized, front):
        pids = {self.GAME: 1, self.OTHER: 2, self.NOVA: os.getpid()}
        return (unittest.mock.patch.object(win_api, "fullscreen_window", return_value=fullscreen),
                unittest.mock.patch.object(win_api, "is_window", return_value=True),
                unittest.mock.patch.object(win_api, "is_minimized", side_effect=lambda h: h == self.GAME and minimized),
                unittest.mock.patch.object(win_api, "foreground_window", return_value=front),
                unittest.mock.patch.object(win_api, "_pid", side_effect=lambda h: pids.get(h, 0)),
                unittest.mock.patch.object(win_api, "_is_task_window", side_effect=lambda h: h in pids))  # echte Apps

    def _fullscreen(self, fullscreen, minimized, front):
        patches = self._state(fullscreen, minimized, front)
        for patch in patches:
            patch.start()
        try:
            return win_api.fullscreen_on(self.MONITOR)
        finally:
            for patch in patches:
                patch.stop()

    def test_game_behind_nova_still_counts_as_fullscreen(self):
        self.assertTrue(self._fullscreen(self.GAME, False, self.GAME))  # spielt
        self.assertTrue(self._fullscreen(0, True, self.NOVA))  # Nova offen, Spiel hat sich abgelegt: kein Platz nehmen
        self.assertTrue(self._fullscreen(self.GAME, False, self.GAME))  # zurück im Spiel

    def test_another_program_ends_the_game_memory(self):
        self.assertTrue(self._fullscreen(self.GAME, False, self.GAME))
        self.assertFalse(self._fullscreen(0, True, self.OTHER))  # bewusst zu einem anderen Programm gewechselt
        self.assertFalse(self._fullscreen(0, True, self.NOVA))  # danach zählt das abgelegte Spiel nicht mehr

    def test_borderless_game_two_pixels_short_is_fullscreen(self):
        monitor = (0, 0, 3440, 1440)
        self.assertTrue(win_api.is_fullscreen_rect((0, 0, 3438, 1440), monitor, False))  # Geometry Dash
        self.assertTrue(win_api.is_fullscreen_rect((0, 48, 3438, 1488), monitor, False))  # schon verschoben: Platz freigeben
        self.assertFalse(win_api.is_fullscreen_rect((0, 700, 3438, 2140), monitor, False))  # weit weg: kein Vollbild hier
        self.assertFalse(win_api.is_fullscreen_rect((0, 0, 3000, 1440), monitor, False))  # nur ein großes Fenster
        self.assertFalse(win_api.is_fullscreen_rect((-8, -8, 3448, 1448), monitor, True))  # normal maximiert

    def test_click_through_overlays_do_not_hide_the_game(self):
        styles = {1: 0x280028, 2: 0x80000, 3: 0x100}  # Medal-Overlay, nur durchsichtig, normales Fenster
        with unittest.mock.patch.object(win_api.user32, "GetWindowLongPtrW", side_effect=lambda h, _i: styles[h]):
            self.assertTrue(win_api.is_overlay(1))
            self.assertFalse(win_api.is_overlay(2))
            self.assertFalse(win_api.is_overlay(3))

    def test_closed_or_restored_game_is_forgotten(self):
        self.assertTrue(self._fullscreen(self.GAME, False, self.GAME))
        self.assertFalse(self._fullscreen(0, False, self.NOVA))  # Spiel ist nicht abgelegt, nur nicht mehr Vollbild


# --- [Antigravity Start] Unit-Tests für TexttoSpeech for Windows ---
class TextToSpeechTests(unittest.TestCase):
    """Config-, Build-, DSP-, Lazy-Import-, Lifecycle- und UI-Tests für TexttoSpeech for Windows."""

    def test_config_and_build_integration(self):
        import importlib
        import runpy
        from core import paths
        from extensions.tts_for_windows import TTS_DEFAULTS

        self.assertEqual(DEFAULTS["extensions"]["tts_for_windows"], TTS_DEFAULTS)
        self.assertEqual(set(DEFAULTS["extensions"]["tts_for_windows"]), set(TTS_DEFAULTS))

        import build  # legt beim Import seit 4.5 keine Ordner mehr an
        for mod in ("extensions.tts_for_windows", "extensions.discord", "tts.app", "tts.audio"):
            self.assertIn(mod, build.APP_MODULES)

        self.assertEqual(paths.SCRIPTS["tts_for_windows"], "tts/app.py")

        self.assertEqual(win_api.popwin_app_of(["--app", "tts_for_windows"]), "tts_for_windows")
        self.assertEqual(win_api.popwin_app_of([str(ROOT_PATH / "tts" / "app.py")]), "tts_for_windows")
        self.assertEqual(win_api.popwin_app_of([f"{ROOT_PATH}/tts/app.py"]), "tts_for_windows")
        self.assertEqual(
            win_api.popwin_app_of([str(ROOT_PATH / "extensions" / "tts_for_windows.py")]),
            "tts_for_windows",
        )
        self.assertNotIn("tts_for_windows", win_api.INTERNAL_APPS)

        ctx = ResetContext()
        slot_key, slot_data = taskbar_slot(ctx, "tts_for_windows")
        self.assertEqual(slot_key, "popwin:tts_for_windows")
        self.assertEqual(slot_data["name"], "TexttoSpeech for Windows")

        if hasattr(popwin_main, "_module"):
            self.assertEqual(popwin_main._module["tts_for_windows"], "tts.app")
        else:
            saved_path = list(sys.path)
            self.addCleanup(setattr, sys, "path", saved_path)
            fake_mod = unittest.mock.Mock()
            fake_mod.main.return_value = 0
            with unittest.mock.patch.object(sys, "argv", ["PopWin.exe", "--app", "tts_for_windows"]), \
                    unittest.mock.patch.object(importlib, "import_module", return_value=fake_mod) as imp_mock:
                with self.assertRaises(SystemExit) as cm:
                    runpy.run_path(str(ROOT_PATH / "main.py"), run_name="__main__")
            self.assertEqual(cm.exception.code, 0)
            imp_mock.assert_called_once_with("tts.app")
            fake_mod.main.assert_called_once_with()

    def test_dsp_helpers_and_styles(self):
        import numpy as np
        from tts import audio as tts_audio

        self.assertEqual(tts_audio.STYLES, ("cyber", "droid", "classic", "clean"))

        self.assertTrue(tts_audio.is_scream_text("HALLO WELT"))
        self.assertTrue(tts_audio.is_scream_text("Hallo!"))
        self.assertFalse(tts_audio.is_scream_text("hallo welt"))
        self.assertTrue(tts_audio.is_scream_text("hallo welt", force_scream=True))

        src = np.sin(2.0 * np.pi * 220.0 * np.arange(2205, dtype=np.float32) / 22050.0).astype(np.float32)
        up = tts_audio.resample_1d(src, 22050, 44100)
        self.assertEqual(up.dtype, np.float32)
        self.assertEqual(up.size, 4410)
        self.assertTrue(np.all(np.isfinite(up)))

        down = tts_audio.resample_1d(up, 44100, 16000)
        self.assertEqual(down.dtype, np.float32)
        self.assertEqual(down.size, 1600)
        self.assertTrue(np.all(np.isfinite(down)))

        empty = tts_audio.resample_1d(np.zeros(0, dtype=np.float32), 22050, 44100)
        self.assertEqual(empty.dtype, np.float32)
        self.assertEqual(empty.size, 0)

        sr = 22050
        t = np.arange(int(sr * 0.2), dtype=np.float32) / np.float32(sr)
        tone = (0.5 * np.sin(2.0 * np.pi * 220.0 * t)).astype(np.float32)

        for style in tts_audio.STYLES:
            hp, vm = tts_audio.apply_robot_dsp(tone, sr, style=style, scream=False, boost_pct=280, normal_pct=100)
            self.assertEqual(hp.dtype, np.float32)
            self.assertEqual(vm.dtype, np.float32)
            self.assertGreater(hp.size, 0)
            self.assertEqual(hp.size, vm.size)
            self.assertTrue(np.all(np.isfinite(hp)))
            self.assertTrue(np.all(np.isfinite(vm)))
            self.assertLessEqual(float(np.max(np.abs(hp))), 0.96 + 1e-6)
            self.assertLessEqual(float(np.max(np.abs(vm))), 0.96 + 1e-6)
            self.assertLess(abs(float(hp[0])), 1e-4)
            self.assertLess(abs(float(hp[-1])), 1e-4)
            self.assertLess(abs(float(vm[0])), 1e-4)
            self.assertLess(abs(float(vm[-1])), 1e-4)

        def rms(arr: np.ndarray) -> float:
            return float(np.sqrt(np.mean(arr * arr)))

        hp_norm, vm_norm = tts_audio.apply_robot_dsp(tone, sr, style="cyber", scream=False, boost_pct=280, normal_pct=100)
        hp_scream, vm_scream = tts_audio.apply_robot_dsp(tone, sr, style="cyber", scream=True, boost_pct=280, normal_pct=100)
        _, vm_low_norm = tts_audio.apply_robot_dsp(tone, sr, style="cyber", scream=False, boost_pct=280, normal_pct=60)
        _, vm_high_norm = tts_audio.apply_robot_dsp(tone, sr, style="cyber", scream=False, boost_pct=280, normal_pct=140)
        _, vm_low_boost = tts_audio.apply_robot_dsp(tone, sr, style="cyber", scream=True, boost_pct=120, normal_pct=100)
        _, vm_high_boost = tts_audio.apply_robot_dsp(tone, sr, style="cyber", scream=True, boost_pct=380, normal_pct=100)

        self.assertGreater(rms(vm_scream), rms(vm_norm))
        self.assertGreater(rms(hp_scream), rms(hp_norm))
        self.assertGreater(rms(vm_high_norm), rms(vm_low_norm))
        self.assertGreater(rms(vm_high_boost), rms(vm_low_boost))

        hp_empty, vm_empty = tts_audio.apply_robot_dsp(np.zeros(0, dtype=np.float32), sr)
        self.assertEqual((hp_empty.size, vm_empty.size), (0, 0))
        hp_sil, vm_sil = tts_audio.apply_robot_dsp(np.zeros(256, dtype=np.float32), sr)
        self.assertEqual((hp_sil.size, vm_sil.size), (256, 256))
        self.assertTrue(np.all(np.isfinite(hp_sil)) and np.all(np.isfinite(vm_sil)))

    def test_extension_lazy_import(self):
        probe = (
            "import json, sys; "
            "import extensions.tts_for_windows; "
            "heavy = ('tts.audio', 'numpy', 'sounddevice', 'pycaw', 'winsdk'); "
            "loaded = [m for m in heavy if m in sys.modules or any(k.startswith(m + '.') for k in sys.modules)]; "
            "print(json.dumps(loaded))"
        )
        proc = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=str(ROOT_PATH),
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(json.loads(proc.stdout.strip()), [])

    def test_extension_settings_rows_and_voice_dedup(self):
        from PySide6.QtWidgets import QFormLayout
        import tts.audio  # noqa: F401 - stellt Patch-Ziel sicher

        ctx = ResetContext()
        ext = ctx.extensions.items["tts_for_windows"]

        voices = [
            ("auto", "Automatisch (Windows Standard)"),
            ("winsdk:katja", "Microsoft Katja (de-DE)"),
            ("sapi:hedda", "Microsoft Hedda [SAPI5]"),
        ]
        outs = [
            system_status.AudioOutput("o1", "Lautsprecher (Razer Kraken V4 X)", True),
            system_status.AudioOutput("o2", "Steam Streaming Microphone (Valve)", False),
        ]
        ins = [system_status.AudioOutput("i1", "Mikrofon (HyperX QuadCast S)", True)]

        host1 = QWidget()
        self.addCleanup(host1.deleteLater)
        form1 = QFormLayout(host1)
        with unittest.mock.patch.object(system_status, "audio_outputs", return_value=outs), \
                unittest.mock.patch.object(system_status, "audio_inputs", return_value=ins), \
                unittest.mock.patch("tts.audio.list_available_voices", return_value=voices), \
                unittest.mock.patch("tts.audio.find_virtual_output_device", return_value=(3, "Steam Streaming Microphone")):
            ext.settings(form1, None)

        self.assertEqual(form1.rowCount(), 19)
        combos1 = host1.findChildren(QComboBox)
        voice_combo1 = combos1[0]
        auto_ids = [i for i in range(voice_combo1.count()) if voice_combo1.itemData(i) == "auto"]
        auto_labels = [i for i in range(voice_combo1.count()) if voice_combo1.itemText(i) == "Automatisch (Windows Standard)"]
        self.assertEqual(len(auto_ids), 1)
        self.assertEqual(len(auto_labels), 1)
        voice_data1 = [voice_combo1.itemData(i) for i in range(voice_combo1.count())]
        self.assertIn("winsdk:katja", voice_data1)
        self.assertIn("sapi:hedda", voice_data1)
        all_labels1 = " | ".join(lbl.text() for lbl in host1.findChildren(QLabel))
        self.assertIn("Steam Streaming Microphone", all_labels1)

        host2 = QWidget()
        self.addCleanup(host2.deleteLater)
        form2 = QFormLayout(host2)
        with unittest.mock.patch.object(system_status, "audio_outputs", side_effect=RuntimeError("out fail")), \
                unittest.mock.patch.object(system_status, "audio_inputs", side_effect=RuntimeError("in fail")), \
                unittest.mock.patch("tts.audio.list_available_voices", side_effect=RuntimeError("voices fail")), \
                unittest.mock.patch("tts.audio.find_virtual_output_device", side_effect=RuntimeError("vm fail")):
            ext.settings(form2, None)

        self.assertEqual(form2.rowCount(), 19)
        voice_combo2 = host2.findChildren(QComboBox)[0]
        self.assertEqual([voice_combo2.itemData(i) for i in range(voice_combo2.count())].count("auto"), 1)

        host3 = QWidget()
        self.addCleanup(host3.deleteLater)
        form3 = QFormLayout(host3)
        with unittest.mock.patch.object(system_status, "audio_outputs", return_value=[]), \
                unittest.mock.patch.object(system_status, "audio_inputs", return_value=[]), \
                unittest.mock.patch("tts.audio.list_available_voices", return_value=[]), \
                unittest.mock.patch("tts.audio.find_virtual_output_device", return_value=(None, "Nicht gefunden")):
            ext.settings(form3, None)

        self.assertEqual(form3.rowCount(), 19)
        voice_combo3 = host3.findChildren(QComboBox)[0]
        self.assertEqual([voice_combo3.itemData(i) for i in range(voice_combo3.count())].count("auto"), 1)

    def test_extension_ipc_config_and_stop(self):
        import tts.audio  # noqa: F401 - stellt Patch-Ziel sicher

        ctx = ResetContext()
        ext = ctx.extensions.items["tts_for_windows"]

        written: list[str] = []
        pipe = unittest.mock.Mock()
        pipe.closed = False
        pipe.write.side_effect = written.append
        pipe.close.side_effect = lambda: setattr(pipe, "closed", True)

        proc = unittest.mock.Mock()
        proc.poll.return_value = None
        proc.stdin = pipe

        ext.process = proc
        ext._has_run = True

        ctx.config.set("extensions.tts_for_windows.robot_style", "droid", notify=False)
        ext._on_config_changed("extensions.tts_for_windows.robot_style")
        self.assertEqual(len(written), 1)
        msg = json.loads(written[0])
        self.assertEqual(msg["cmd"], "config")
        self.assertEqual(msg["data"]["robot_style"], "droid")

        ext._on_config_changed("unrelated.setting")
        self.assertEqual(len(written), 1)

        env_no_smoke = {k: v for k, v in os.environ.items() if k != "POPWIN_SMOKE"}
        with unittest.mock.patch.dict(os.environ, env_no_smoke, clear=True), \
                unittest.mock.patch("tts.audio.restore_normal_audio", return_value=(True, "ok")) as restore_mock:
            ext.stop()

        self.assertEqual(json.loads(written[-1]), {"cmd": "quit"})
        self.assertTrue(pipe.closed)
        self.assertTrue(pipe.flush.called)
        proc.wait.assert_called_once_with(timeout=1.5)
        self.assertIsNone(ext.process)
        self.assertFalse(ext.running)
        self.assertFalse(ext._has_run)
        restore_mock.assert_called_once_with(
            mute_virtual_speaker=True,
            preferred_input=ext._preferred_input,
            preferred_output=ext._preferred_output,
        )

    def test_compact_window_smoke_and_send_text(self):
        from PySide6.QtCore import QSize
        from tts.app import APP_TITLE, CompactTTSWindow

        win = CompactTTSWindow(smoke=True)
        self.addCleanup(win.cleanup)

        self.assertEqual(win.windowTitle(), APP_TITLE)
        self.assertEqual(APP_TITLE, "TexttoSpeech for Windows")
        self.assertEqual((win.width(), win.height()), (540, 74))
        self.assertEqual(win.minimumSize(), QSize(540, 74))
        self.assertEqual(win.maximumSize(), QSize(540, 74))
        flags = win.windowFlags()
        self.assertTrue(bool(flags & Qt.WindowType.FramelessWindowHint))
        self.assertTrue(bool(flags & Qt.WindowType.WindowStaysOnTopHint))
        self.assertFalse(win._anim_timer.isActive())

        mock_engine = unittest.mock.Mock()
        win._engine = mock_engine
        win.input.setText("  Hallo Roboter  ")
        win.send_text()
        self.assertEqual(win.input.text(), "")
        mock_engine.speak.assert_called_once_with("Hallo Roboter", force_scream=False)

        mock_engine.reset_mock()
        win.scream_btn.setChecked(True)
        win.input.setText("SCHREI")
        win.send_text()
        self.assertEqual(win.input.text(), "")
        mock_engine.speak.assert_called_once_with("SCHREI", force_scream=True)

        mock_engine.reset_mock()
        win.input.setText("   ")
        win.send_text()
        mock_engine.speak.assert_not_called()

    def test_legacy_config_normalization_and_canonical_precedence(self):
        from tts.app import CompactTTSWindow, _normalize_canonical_config

        legacy_only = {
            "voice_id": "sapi:Hedda",
            "speech_rate": 3,
            "normal_mic_volume": 125,
            "mic_device": "USB Mic",
        }
        norm = _normalize_canonical_config(legacy_only)
        self.assertEqual(norm["voice"], "sapi:Hedda")
        self.assertEqual(norm["rate"], 3)
        self.assertEqual(norm["virtual_volume"], 125)
        self.assertEqual(norm["input_device"], "USB Mic")

        win_legacy = CompactTTSWindow(initial_config=legacy_only, smoke=True)
        self.addCleanup(win_legacy.cleanup)
        self.assertEqual(win_legacy._config["voice"], "sapi:Hedda")
        self.assertEqual(win_legacy._config["rate"], 3)
        self.assertEqual(win_legacy._config["virtual_volume"], 125)
        self.assertEqual(win_legacy._config["input_device"], "USB Mic")

        both = {
            "voice": "winsdk:Katja",
            "voice_id": "sapi:Hedda",
            "rate": -2,
            "speech_rate": 4,
            "virtual_volume": 90,
            "normal_mic_volume": 135,
            "input_device": "HyperX",
            "mic_device": "AltMic",
        }
        win_canon = CompactTTSWindow(initial_config=both, smoke=True)
        self.addCleanup(win_canon.cleanup)
        self.assertEqual(win_canon._config["voice"], "winsdk:Katja")
        self.assertEqual(win_canon._config["rate"], -2)
        self.assertEqual(win_canon._config["virtual_volume"], 90)
        self.assertEqual(win_canon._config["input_device"], "HyperX")

        win_canon._apply_config_update({
            "voice_id": "sapi:Other",
            "speech_rate": 1,
            "normal_mic_volume": 75,
            "mic_device": "OtherMic",
        })
        self.assertEqual(win_canon._config["voice"], "winsdk:Katja")
        self.assertEqual(win_canon._config["rate"], -2)
        self.assertEqual(win_canon._config["virtual_volume"], 90)
        self.assertEqual(win_canon._config["input_device"], "HyperX")

        ctx = ResetContext()
        ext = ctx.extensions.items["tts_for_windows"]
        tts_cfg = ctx.config.data["extensions"]["tts_for_windows"]
        tts_cfg.pop("voice", None)
        tts_cfg["voice_id"] = "sapi:Legacy"
        self.assertEqual(ext.option("voice"), "sapi:Legacy")
        tts_cfg["voice"] = "winsdk:Canonical"
        self.assertEqual(ext.option("voice"), "winsdk:Canonical")
# --- [Antigravity Ende] ---


class DragHoverSwitch(unittest.TestCase):
    """Hinhalten beim Ziehen: Die Uhr läuft nur bei einem neuen Ziel an und löst genau einmal aus."""

    def test_same_target_does_not_restart_and_leave_cancels(self):
        from ui.drag_switch import DragHover
        hover = DragHover(hold_ms=10_000)
        seen = []
        hover.held.connect(seen.append)
        first, second = object(), object()
        hover.over(first)
        left = hover._timer.remainingTime()
        hover.over(first)
        self.assertLessEqual(hover._timer.remainingTime(), left)  # nicht neu gestartet
        hover._fire()
        self.assertEqual(seen, [first])
        hover.over(second)
        self.assertTrue(hover._timer.isActive())
        hover.leave()
        self.assertFalse(hover._timer.isActive())
        self.assertFalse(hover.active())
        hover._fire()
        self.assertEqual(seen, [first])  # nach dem Verlassen löst nichts mehr aus

    def test_tab_index_zero_counts_as_target(self):
        from ui.drag_switch import DragHover
        hover = DragHover(hold_ms=10_000)
        seen = []
        hover.held.connect(seen.append)
        hover.over(0)
        self.assertTrue(hover.active())
        hover._fire()
        self.assertEqual(seen, [0])


class QuickAnswers(unittest.TestCase):
    def test_calculator_only_calculates(self):
        from core.quick_answers import calculate
        self.assertEqual(calculate("12*3+4"), "40")
        self.assertEqual(calculate("2^10"), "1024")
        self.assertEqual(calculate("15% von 80"), "12")
        self.assertEqual(calculate("1,5+1"), "2,5")
        self.assertEqual(calculate("sqrt(16)"), "4")
        for text in ("2024", "chrome", "7zip", "__import__('os')", "open('x')", "1/0", "9**9**9", "(1).__class__", "x+1", "-5"):
            self.assertIsNone(calculate(text), text)

    def test_units_convert_only_within_one_kind(self):
        from core.quick_answers import convert
        self.assertEqual(convert("3 gb in mb"), "3072 mb")
        self.assertEqual(convert("2 h in min"), "120 min")
        self.assertEqual(convert("0 c in k"), "273.15 k")
        self.assertEqual(convert("1,5 kg in g"), "1500 g")
        self.assertIsNone(convert("5 km in kg"))
        self.assertIsNone(convert("hallo in welt"))

    def test_timer_and_prefixes(self):
        from core import quick_answers
        self.assertEqual(quick_answers.timer_minutes("timer 10"), 10)
        self.assertIsNone(quick_answers.timer_minutes("timer"))
        self.assertIsNone(quick_answers.timer_minutes("timer 999"))
        self.assertEqual(quick_answers.split_web_prefix("w wetter"), "wetter")
        self.assertIsNone(quick_answers.split_web_prefix("wetter"))
        self.assertEqual(quick_answers.split_clip_prefix("v abc"), "abc")
        self.assertIsNone(quick_answers.split_clip_prefix("vlc"))
        self.assertEqual(quick_answers.web_search_url("a b&c", "google"), "https://www.google.com/search?q=a+b%26c")

    def test_clip_history_keeps_newest_without_duplicates(self):
        from core.clip_history import ClipHistory
        history = ClipHistory(3)
        for text in ("a", "b", "", "a", "c", "d", "x" * 20000):
            history.add(text)
        self.assertEqual(history.items, ["d", "c", "a"])
        self.assertEqual(history.search("C"), ["c"])

    def test_file_index_finds_names_and_skips_deep_and_hidden(self):
        from core.quick_answers import FileIndex
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        for name in ("Rechnung 2024.pdf", "a/rechnung alt.pdf", "a/b/c/d/zu_tief.txt", "node_modules/rechnung.js", ".git/rechnung"):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("", encoding="utf-8")
        index = FileIndex([str(root)])
        index.build()
        self.assertEqual([Path(p).name for p in index.search("rechnung")], ["rechnung alt.pdf", "Rechnung 2024.pdf"])
        self.assertEqual(index.search("tief"), [])
        self.assertEqual(index.search("re"), [])  # zu kurz


class WindowTilesAndSchedule(unittest.TestCase):
    def test_tiles_meet_without_gaps(self):
        from core.window_tiles import next_window, tile_rect
        area = (0, 40, 2561, 1400)
        left, right = tile_rect(area, "left"), tile_rect(area, "right")
        self.assertEqual(left[0] + left[2], right[0])
        self.assertEqual(right[0] + right[2], 2561)
        top, bottom = tile_rect(area, "top_right"), tile_rect(area, "bottom_right")
        self.assertEqual(top[1] + top[3], bottom[1])
        self.assertEqual(next_window([5, 6, 7], 7, 1), 5)
        self.assertEqual(next_window([5, 6, 7], 5, -1), 7)
        self.assertEqual(next_window([5, 6], 9, 1), 5)
        self.assertEqual(next_window([], 1, 1), 0)

    def test_mode_follows_the_clock_also_across_midnight(self):
        from core.schedule import mode_for, parse_clock
        self.assertEqual(parse_clock("7:30", 0), 450)
        self.assertEqual(parse_clock("quatsch", 5), 5)
        self.assertEqual(mode_for(600, 420, 1140), "light")
        self.assertEqual(mode_for(1140, 420, 1140), "dark")
        self.assertEqual(mode_for(60, 1200, 300), "light")
        self.assertEqual(mode_for(600, 1200, 300), "dark")

    def test_rotation_starts_at_the_choice_and_shows_each_once(self):
        from core.schedule import rotation_pick
        choices = ["a", "b", "c"]
        self.assertEqual([rotation_pick(choices, "b", minute, 10, False) for minute in (0, 10, 25)], ["b", "c", "a"])
        mixed = [rotation_pick(choices, "b", step * 10, 10, True, seed=4) for step in range(3)]
        self.assertEqual(mixed[0], "b")
        self.assertEqual(sorted(mixed), choices)

    def test_task_state_changes_with_title_focus_and_minimize(self):
        from ui.taskbar import task_state
        window = unittest.mock.Mock(hwnd=1, title="a")
        groups = {"x.exe": {"target": "x", "name": "", "windows": [window]}}
        minimized = {1: False}
        base = task_state(groups, 1, minimized.get, [], (False,))
        self.assertEqual(base, task_state(groups, 1, minimized.get, [], (False,)))
        self.assertNotEqual(base, task_state(groups, 2, minimized.get, [], (False,)))
        minimized[1] = True
        self.assertNotEqual(base, task_state(groups, 1, minimized.get, [], (False,)))


class WallpaperSavings(unittest.TestCase):
    def test_big_gifs_are_not_cached(self):
        self.assertFalse(wallpapers.gif_fits_cache(100, 2560, 1440))
        self.assertTrue(wallpapers.gif_fits_cache(5, 1920, 1080))
        self.assertFalse(wallpapers.gif_fits_cache(0, 10, 10))

    def test_pauses_when_nobody_can_see_it(self):
        play = wallpapers.should_play
        self.assertTrue(play(False, [False, True], False, "cb"))  # ein Bildschirm ist frei
        self.assertFalse(play(False, [True, True], False, "cb"))
        self.assertTrue(play(False, [True], False, "b"))  # Verdecken zählt nur, wenn eingeschaltet
        self.assertFalse(play(True, [], False, ""))
        self.assertFalse(play(False, [False], True, "b"))
        self.assertEqual(wallpapers.pause_flags({"pause_covered": False, "pause_on_battery": True}), "b")


class SettingsBackups(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.path = self.folder / "settings.json"

    def _save(self, number: int, stamp: str):
        from config import config_manager
        self.path.write_text(json.dumps({"n": number}), encoding="utf-8")
        return config_manager.backup_settings(self.path, stamp=stamp)

    def test_keeps_five_and_skips_unchanged_or_broken(self):
        from config import config_manager
        for number in range(7):
            self.assertIsNotNone(self._save(number, f"2026111{number}-120000"))
        self.assertIsNone(config_manager.backup_settings(self.path, stamp="20261120-120000"))  # unverändert
        self.path.write_text("{kaputt", encoding="utf-8")
        self.assertIsNone(config_manager.backup_settings(self.path, stamp="20261121-120000"))
        names = [file.name for file in config_manager.list_backups(self.folder / "backups")]
        self.assertEqual(len(names), 5)
        self.assertEqual(names[0], "settings-20261116-120000.json")

    def test_broken_settings_fall_back_to_newest_backup(self):
        self._save(3, "20261111-120000")
        self.path.write_text("{kaputt", encoding="utf-8")
        self.assertEqual(ConfigManager(self.path).data["n"], 3)

    def test_restore_keeps_the_saved_taskbar_state(self):
        from config import config_manager
        backup = self._save(1, "20261111-120000")
        config = ConfigManager(self.path)
        config.data["shell"]["saved_taskbar_state"] = 2
        config.data["n"] = 9
        config_manager.restore_backup(config, backup)
        self.assertEqual(config.data["n"], 1)
        self.assertEqual(config.data["shell"]["saved_taskbar_state"], 2)


class SettingsUndo(unittest.TestCase):
    """Rückgängig in den Einstellungen: nur, was jemand im offenen Fenster ändert, schnelle Schritte gebündelt."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.config = ConfigManager(self.folder / "settings.json")

    def test_records_only_while_recording_and_skips_internal_paths(self):
        from config import config_manager
        self.config.set("animations.duration", 300)
        self.assertFalse(self.config.undo_stack.steps)
        self.config.record_changes = True
        self.config.set("animations.duration", 400)
        self.config.set("taskbar.order", {"x": [1]})
        self.config.set("animations.enabled", False)
        self.config.set("animations.duration", 999, record=False)
        self.assertEqual([step[0] for step in self.config.undo_stack.steps], ["animations.duration", "animations.enabled"])
        self.assertEqual(self.config.undo(), "animations.enabled")
        self.assertTrue(self.config.get("animations.enabled"))
        self.assertTrue(config_manager.undo_skipped("shell.saved_taskbar_state"))

    def test_quick_steps_on_one_field_are_one_step(self):
        from config.config_manager import UndoStack
        stack = UndoStack(limit=3, merge_seconds=0.6)
        stack.record("a", 1, 0.0)
        stack.record("a", 2, 0.3)
        stack.record("b", 5, 2.0)
        self.assertEqual([step[:2] for step in stack.steps], [("a", 1), ("b", 5)])

    def test_monitor_fields_undo_to_their_default(self):
        self.config.record_changes = True
        before = self.config.monitor()["auto_hide"]
        self.config.set_monitor(None, "auto_hide", not before)
        self.config.undo()
        self.assertEqual(self.config.monitor()["auto_hide"], before)


class HolidaysAndCalendar(unittest.TestCase):
    def test_wheel_scrolls_month_by_month(self):
        from ui.calendar_panel import wheel_months
        self.assertEqual(wheel_months(0, -120), (1, 0))  # nach unten drehen: nächster Monat
        self.assertEqual(wheel_months(0, 240), (-2, 0))
        self.assertEqual(wheel_months(0, -40), (0, -40))  # Touchpad: kleine Schritte sammeln sich
        self.assertEqual(wheel_months(-80, -40), (1, 0))

    def test_clock_in_the_top_centre_opens_the_calendar(self):
        from PySide6.QtTest import QTest
        ctx = ResetContext()
        ctx.config.set("calendar.appointments", False)
        ctx.config.set_monitor(None, "clock_place", "top_center")
        bar = TopBar(ctx, QGuiApplication.primaryScreen(), "top")
        bar.show()
        bar.resize(QGuiApplication.primaryScreen().geometry().width(), bar.height())  # sonst wird ein langes Datum gekürzt
        bar._tick()
        self.assertFalse(bar.center.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        QTest.mouseClick(bar.center, Qt.MouseButton.LeftButton)
        self.assertTrue(ctx.calendar.isVisible())
        ctx.calendar.hide()
        ctx.config.set_monitor(None, "clock_place", "top_right")
        bar._tick()  # zeigt die Mitte wieder den Fenstertitel, gehen Klicks durch sie hindurch
        self.assertTrue(bar.center.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        bar.close()

    def test_new_appointment_goes_to_windows(self):
        from datetime import date as day_type, datetime as moment
        from PySide6.QtTest import QTest
        from core import calendar_events
        text = calendar_events.ics_text(day_type(2026, 12, 24), moment(2026, 12, 2, 8, 0))
        self.assertIn("DTSTART;VALUE=DATE:20261224", text)
        self.assertIn("DTEND;VALUE=DATE:20261225", text)  # ganztägig: bis zum nächsten Tag
        self.assertTrue(text.endswith("END:VCALENDAR\r\n"))
        ctx = ResetContext()
        ctx.config.set("calendar.appointments", False)
        calendar = ctx.calendar
        calendar.show_today(load=False)
        opened = []
        with unittest.mock.patch.object(calendar_events, "_show_add", side_effect=OSError("kein Fenster")), \
                unittest.mock.patch.object(win_api, "shell_open", side_effect=lambda target, *a: opened.append(target)):
            cell = calendar.cells[10]
            QTest.mouseDClick(cell, Qt.MouseButton.LeftButton)
            calendar._adder.wait(3000)
            QApplication.processEvents()
            self.assertTrue(opened and opened[-1].endswith(f"{calendar._days[10]:%Y-%m-%d}.ics"))  # Ersatzweg: .ics
            self.assertEqual(calendar.selected, calendar._days[10])
            calendar._open_calendar_app()
            self.assertEqual(opened[-1], calendar_events.CALENDAR_APP)

    def test_calendar_opens_centred_and_slides(self):
        ctx = ResetContext()
        ctx.config.set("calendar.appointments", False)
        ctx.config.set("animations.enabled", True)
        calendar = ctx.calendar
        room = QGuiApplication.primaryScreen().availableGeometry()
        bar = QWidget()
        bar.setGeometry(room.left(), room.top(), room.width(), 32)
        clock = QLabel("Mi., 2. Dezember 07:33", bar)
        clock.setGeometry(room.width() // 2 - 90, 4, 180, 24)
        bar.show()
        calendar.toggle_at(clock)
        centre = clock.mapToGlobal(QPoint(clock.width() // 2, 0)).x()
        self.assertLessEqual(abs(calendar.x() + calendar.width() // 2 - centre), 1)  # mittig unter der Uhr
        start = (calendar.year, calendar.month)
        calendar.turn(1)
        self.assertIsNotNone(calendar._slide)  # der Monat gleitet weich weiter
        calendar.turn(-1)  # schnell zurück: der laufende Wechsel wird sauber abgeschlossen
        calendar._end_slide()
        self.assertEqual((calendar.year, calendar.month), start)
        self.assertIsNone(calendar.month_view.graphicsEffect())
        checked = [cell for cell in calendar.cells if cell.isChecked()]
        self.assertEqual(len(checked), 1)  # genau der gewählte Tag, kein alter Platz bleibt markiert
        calendar.turn(1)
        calendar._end_slide()
        self.assertTrue(all(not cell.isChecked() or day == calendar.selected
                            for cell, day in zip(calendar.cells, calendar._days)))
        bar.close()

    def test_easter_and_federal_holidays(self):
        from core.holidays import easter, holidays
        self.assertEqual(easter(2026), date(2026, 4, 5))
        self.assertEqual(easter(2027), date(2027, 3, 28))
        days = holidays(2026)
        self.assertEqual(len(days), 9)
        self.assertEqual(days[date(2026, 5, 25)], "Pfingstmontag")

    def test_state_holidays(self):
        from core.holidays import holidays
        self.assertIn(date(2026, 6, 4), holidays(2026, "BY"))  # Fronleichnam
        self.assertNotIn(date(2026, 6, 4), holidays(2026, "BE"))
        self.assertEqual(holidays(2026, "SN")[date(2026, 11, 18)], "Buß- und Bettag")
        self.assertNotIn(date(2022, 3, 8), holidays(2022, "MV"))

    def test_appointments_per_day(self):
        from core.calendar_events import Appointment, by_day
        items = [Appointment(datetime(2026, 6, 4, 9, 30), datetime(2026, 6, 4, 10), "Meeting"),
                 Appointment(datetime(2026, 6, 3), datetime(2026, 6, 6), "Urlaub", all_day=True)]
        days = by_day(items, date(2026, 6, 1), date(2026, 6, 30))
        self.assertEqual([item.subject for item in days[date(2026, 6, 4)]], ["Urlaub", "Meeting"])
        self.assertNotIn(date(2026, 6, 6), days)  # endet um Mitternacht


class OnePlayerLogic(unittest.TestCase):
    def test_buttons_follow_what_the_app_can(self):
        self.assertEqual(one_player.button_state(False, True, "grey"), "hide")
        self.assertEqual(one_player.button_state(True, False, "grey"), "grey")
        self.assertEqual(one_player.button_state(True, False, "hide"), "hide")
        self.assertEqual(one_player.format_time(3725), "1:02:05")

    def test_waves_are_flat_at_both_ends(self):
        self.assertEqual(one_player.wave_height(0.0, 0.5, 0.2), 0.0)
        self.assertLess(one_player.wave_height(1.0, 0.8, 0.2), 1e-6)
        self.assertGreater(one_player.wave_height(0.6, 0.6, 0.2), 0.9)

    def test_repeat_cycles_like_spotify(self):
        from core.media_controller import next_repeat, seek_ticks
        self.assertEqual([next_repeat(mode) for mode in (0, 2, 1)], [2, 1, 0])
        self.assertEqual(seek_ticks(1.5), 15_000_000)

    def test_card_opens_in_a_quarter_second(self):
        self.assertEqual(one_player.open_close_ms(220), (253, 176))
        self.assertEqual(one_player.open_close_ms(0), (0, 0))  # Animationen aus: sofort
        opening, closing = one_player.open_close_ms(60)
        self.assertGreaterEqual(opening, 160)  # auch bei kurzer Dauer bleibt der Bounce sichtbar
        self.assertLess(closing, opening)
        self.assertLessEqual(one_player.HOVER_MS, 250)

    def test_filling_a_card_never_asks_for_audio_devices(self):
        """Das Abfragen der Audiogeräte dauert unter Windows spürbar; beim Befüllen und Zeigen der Karte darf es nicht laufen."""
        session = {"title": "Song", "artist": "A", "app": "Spotify.exe", "playing": True, "position": 3, "duration": 100}
        with unittest.mock.patch("core.system_status.audio_outputs", return_value=[]) as outputs:
            card = one_player.PlayerCard(self.ctx(), "waves")
            card.set_session(session)
            card.show()
            card.set_session(session)
            card.close()
        outputs.assert_not_called()

    def test_timeline_keeps_running_when_an_old_state_is_shown_again(self):
        """Ein Stand von vor 30 s (etwa beim Öffnen der Karte) darf die Zeitleiste nicht auf die alte Stelle zurücksetzen."""
        from core.media_controller import media_changed, position_now
        song = {"title": "Song", "playing": True, "position": 60.0, "duration": 200.0, "read_at": 1000.0}
        self.assertAlmostEqual(position_now(song, now=1030.0), 90.0)
        self.assertAlmostEqual(position_now(dict(song, playing=False), now=1030.0), 60.0)
        self.assertAlmostEqual(position_now(song, now=2000.0), 200.0)
        self.assertFalse(media_changed(song, dict(song, position=61.0, read_at=1001.0), 1.0))  # nur weitergelaufen
        card = one_player.PlayerCard(self.ctx(), "waves")
        card.set_session(dict(song, read_at=time.monotonic() - 30))
        self.assertGreater(card._position[0], 89.0)

    def test_placeholder_titles_are_dropped(self):
        from core.media_controller import clean_titles
        self.assertEqual(clean_titles("assetMetadata.fullTitle.episodeOnly", "Black Clover"), ("Black Clover", ""))
        self.assertEqual(clean_titles("Folge 3 - assetMetadata.fullTitle.episodeOnly", "Black Clover"), ("Folge 3", "Black Clover"))
        for title in ("Mr. Brightside", "v1.2.3 Release", "www.example.com Podcast"):
            self.assertEqual(clean_titles(title, "A"), (title, "A"))

    def test_cards_swap_like_index_cards(self):
        from PySide6.QtCore import QRectF
        a, b = QRectF(0, 100, 100, 40), QRectF(0, 0, 200, 200)
        self.assertEqual(one_player.lerp_rect(a, b, 0.5), QRectF(0, 50, 150, 120))
        self.assertEqual((one_player.swap_fade(0.0), one_player.swap_fade(1.0)), (0.0, 1.0))
        session = {"title": "Song", "artist": "A", "playing": True, "position": 3, "duration": 100}
        stack = one_player.stack_order([dict(session, app="a"), dict(session, app="b")], "b")
        self.assertEqual([entry["app"] for entry in stack], ["b", "a"])

    def test_pill_shows_the_chosen_app(self):
        spotify = {"app": "Spotify", "title": "A", "playing": False}
        crunchy = {"app": "Crunchyroll", "title": "B", "playing": True}
        pick = one_player.pill_session
        self.assertIs(pick(crunchy, [crunchy, spotify], ""), crunchy)  # ohne Wahl: was Windows meldet
        self.assertEqual(pick(crunchy, [crunchy, dict(spotify, playing=True)], "Spotify")["app"], "Spotify")
        self.assertEqual(pick(crunchy, [crunchy, spotify], "Spotify")["app"], "Crunchyroll")  # gewählte pausiert, andere spielt
        paused = dict(crunchy, playing=False)
        self.assertEqual(pick(paused, [paused, spotify], "Spotify")["app"], "Spotify")  # beide pausiert: die gewählte
        self.assertIs(pick(crunchy, [crunchy], "Spotify"), crunchy)  # gewählte App ist weg

    def test_card_grows_centred_out_of_the_pill(self):
        ctx = ResetContext()
        ctx.config.set("animations.enabled", False)
        song = {"title": "Song", "artist": "A", "app": "Spotify.exe", "playing": True, "position": 3, "duration": 100}
        room = QGuiApplication.primaryScreen().availableGeometry()
        for left in (room.center().x() - 125, room.left()):  # mitten auf der Leiste und ganz am linken Rand
            bar = QWidget()
            bar.setGeometry(room.left(), room.bottom() - 60, room.width(), 56)
            pill = one_player.OnePill(ctx, bar)
            pill.setGeometry(left - room.left(), 8, 250, 40)
            bar.show()
            pill.update_media(song)
            popup = pill._ensure_popup()
            popup._deactivated = lambda: None
            pill.toggle()
            front = popup.cards[0]
            card_left = front.mapToGlobal(QPoint(0, 0)).x()
            pill_centre = pill.mapToGlobal(QPoint(0, 0)).x() + pill.width() / 2
            if left == room.left():
                self.assertGreaterEqual(card_left, room.left() + 4)  # bleibt ganz im Bild
            else:
                self.assertLessEqual(abs(card_left + front.width() / 2 - pill_centre), 1)
            popup.dismiss()
            bar.close()

    def test_floating_taskbar_holds_still_while_the_card_grows(self):
        ctx = ResetContext()
        ctx.windows = lambda: []
        for field, value in (("dock_floating", True), ("media_style", "oneui_pill"), ("show_media", True)):
            ctx.config.set_monitor(None, field, value)
        # Ohne den Entwickler-Knopf: Den gibt es nur mit dem privaten Dev-Ordner, und er rückt die Mitte um 1 px.
        with unittest.mock.patch("ui.taskbar.make_claude_button", return_value=None):
            dock = Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        dock.show()
        dock._area = (0, 800, 740, 56)
        dock.media.update_media({"title": "Song", "artist": "A", "app": "Spotify.exe", "playing": True})
        dock.media.show()
        dock.apply_geometry()
        narrow = dock._placed
        pill = dock.media.one
        placed = []
        with unittest.mock.patch.object(win_api, "place_window", side_effect=lambda *a: placed.append(a[1:])):
            self.assertTrue(dock.hold_wide(130))
            centre = pill.mapToGlobal(QPoint(pill.width() // 2, 0)).x()
            for width in range(252, 382, 2):  # die Box wächst in geraden Schritten, das Fenster bleibt stehen
                pill._set_slot(width)
                self.assertEqual(pill.mapToGlobal(QPoint(pill.width() // 2, 0)).x(), centre)
            self.assertEqual(len(placed), 1)
            self.assertLessEqual(dock.backdrop_rect().width(), dock.width())
            pill._set_slot(250)
            dock.release_wide()
        self.assertEqual(dock._placed, narrow)  # danach wieder genau so breit wie vorher
        dock.close()

    def test_morph_bounces_only_away_from_the_bar(self):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPixmap
        host = QWidget()
        host.resize(500, 400)
        card = QRectF(50, 50, 380, 200)
        layer = one_player.MorphLayer(host, "bottom", QRectF(115, 210, 250, 40), QPixmap(), card, QPixmap(), [], [], [])
        layer.set_size(1.05)
        rect, _radius = layer.shape()
        self.assertEqual((rect.left(), rect.right(), rect.bottom()), (card.left(), card.right(), card.bottom()))
        self.assertLess(rect.top(), card.top())  # nur nach oben, nie zur Seite oder in die Leiste
        layer.set_size(0.0)
        self.assertEqual(layer.shape()[0], QRectF(115, 210, 250, 40))  # beginnt genau als Pille
        self.assertTrue(one_player.snap(QLabel("x")).hasAlphaChannel())  # Teile ohne Kasten dahinter

    def test_right_click_lists_player_settings(self):
        from core import i18n
        ctx = ResetContext()
        host = QWidget()  # muss leben bleiben, sonst nimmt Qt das Menü gleich mit
        menu = one_player.player_menu(ctx, host)
        named = {action.text(): action for action in menu.actions()}
        self.assertIn(i18n.translate("Player-Einstellungen …"), named)
        named[i18n.translate("Mehrere Apps gestapelt zeigen")].trigger()
        self.assertFalse(ctx.config.get("player.stacked"))
        card = named[i18n.translate("Aufgeklappte Karte")].menu()
        next(action for action in card.actions() if action.text() == i18n.translate("Farbkarte")).trigger()
        self.assertEqual(ctx.config.get("player.card"), "color")

    def test_right_click_switches_lyrics_off(self):
        from core import i18n
        ctx = ResetContext()
        host = QWidget()
        menu = one_player.player_menu(ctx, host)
        lyrics = next(a for a in menu.actions() if a.text() == i18n.translate("Songtext anzeigen"))
        self.assertTrue(lyrics.isChecked())
        lyrics.trigger()
        self.assertFalse(ctx.config.get("lyrics.card"))
        self.assertIsNone(one_player.PlayerCard(ctx, "waves").lyrics)  # neu gebaute Karte ohne Songtext-Zeile

    def test_taskbar_widens_under_the_card(self):
        ctx = ResetContext()
        ctx.config.set("animations.enabled", False)
        bar = QWidget()
        bar.setGeometry(0, 700, 800, 56)
        box = QWidget(bar)
        box.setGeometry(275, 8, 250, 40)
        pill = one_player.OnePill(ctx, box)
        pill.setGeometry(box.rect())
        bar.show()
        pill.update_media({"title": "Song", "artist": "A", "app": "Spotify.exe", "playing": True})
        popup = pill._ensure_popup()
        popup._deactivated = lambda: None
        pill.toggle()
        self.assertEqual(box.width(), one_player.CARD_WIDTH)  # der Platz der Pille wird so breit wie die Karte
        front = popup.cards[0]
        # die große Karte steht dort, wo die Pille ist, und ragt nach oben über die Leiste hinaus
        self.assertEqual(front.mapToGlobal(QPoint(0, front.height())).y(), pill.mapToGlobal(QPoint(0, pill.height())).y())
        popup.dismiss()
        self.assertEqual((box.width(), pill.width()), (250, 250))
        self.assertEqual(pill.snapshot().width(), 250)
        bar.close()

    def test_pill_turns_into_the_card(self):
        ctx = ResetContext()
        ctx.config.set("animations.enabled", False)  # ohne Animation: sofort auf und zu
        bar = QWidget()
        bar.setGeometry(0, 700, 800, 56)
        pill = one_player.OnePill(ctx, bar)
        pill.setGeometry(200, 8, 250, 40)
        bar.show()
        song = {"title": "Song", "artist": "A", "app": "Spotify.exe", "playing": True, "position": 3, "duration": 100}
        pill.update_media(song)
        popup = pill._ensure_popup()
        popup._deactivated = lambda: None
        pill.toggle()
        corner = pill.mapToGlobal(QPoint(0, 0))
        self.assertTrue(pill.hollow)  # die Pille ist jetzt die Karte
        self.assertTrue(popup.geometry().contains(corner))  # das Fenster reicht bis über die Pille
        self.assertIsNone(popup._grow_layer)
        self.assertIsNone(popup.panel.graphicsEffect())
        popup.dismiss()
        self.assertFalse(popup.isVisible())
        self.assertFalse(pill.hollow)
        self.assertEqual(popup._margins, (one_player.BOUNCE_ROOM,) * 4)
        bar.close()

    @staticmethod
    def ctx():
        ctx = unittest.mock.MagicMock()
        ctx.config.get = lambda key, default=None: {"player": {"device": True}}.get(key, default)
        return ctx


class DesktopRaisedAndQuietLog(unittest.TestCase):
    def test_desktop_raised_with_and_without_window(self):
        classes = {1: "Progman", 2: "WorkerW", 3: "Chrome_WidgetWin_1"}
        with unittest.mock.patch.object(win_api, "class_name", side_effect=classes.get), \
                unittest.mock.patch.object(win_api, "foreground_window", return_value=2):
            self.assertTrue(win_api.desktop_raised(1))
            self.assertFalse(win_api.desktop_raised(3))
            self.assertFalse(win_api.desktop_raised(0))
            self.assertTrue(win_api.desktop_raised())  # ohne Angabe: das Vordergrundfenster

    def test_qt_warnings_say_where_in_the_ui(self):
        window = QWidget()
        window.setWindowTitle("Probe")
        child = QLabel("x", window, objectName="Inner")
        self.assertEqual(popwin_main.describe_widget(child), "QLabel#Inner < QWidget [Probe]")
        self.assertEqual(popwin_main.describe_widget(None), "-")
        self.assertIn("Aktives Fenster", popwin_main.qt_scene())
        window.deleteLater()

    def test_colour_profile_warnings_stay_out_of_diagnostics(self):
        self.assertTrue(popwin_main.is_harmless_qt("fromIccProfile: Invalid rTRC"))
        self.assertTrue(popwin_main.is_harmless_qt("Invalid curv table"))
        self.assertFalse(popwin_main.is_harmless_qt("QFont::setPointSize: Point size <= 0 (-1)"))


class SettingsLikeWindows(unittest.TestCase):
    """Einstellungen wie in Windows 11: links nur Kategorien, Kacheln zu den Unterseiten, Pfad oben, nichts doppelt."""

    def test_search_hits_are_opaque(self):
        ctx = ResetContext()
        window = SettingsWindow(ctx)
        window.apply_theme()
        style = window.hits.styleSheet()
        self.assertRegex(style, r"background: #[0-9a-f]{6};")  # deckend, ohne Alpha
        self.assertEqual(window.hits.horizontalScrollBarPolicy(), Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def test_no_double_theme_or_dock_width(self):
        ctx = ResetContext()
        window = SettingsWindow(ctx)
        labels = [box.text() for box in window.findChildren(QCheckBox)]
        self.assertNotIn("Schwebendes Dock (runde Pille mit Abstand zum Rand)", labels)  # jetzt in der Auswahl „Breite“
        self.assertIsNone(window.theme_combo)  # Theme nur noch auf der Seite „Themes“
        combos = [c for c in window.findChildren(QComboBox) if c.findData("float") >= 0 and c.findData("fit") >= 0]
        self.assertTrue(combos)
        kinds = combos[0]
        kinds.setCurrentIndex(kinds.findData("float"))
        profile = ctx.config.monitor(None)
        self.assertTrue(profile["dock_floating"])
        self.assertEqual(profile["dock_style"], "fit")
        kinds.setCurrentIndex(kinds.findData("full"))
        profile = ctx.config.monitor(None)
        self.assertEqual((profile["dock_floating"], profile["dock_style"]), (False, "full"))
        from ui.taskbar import dock_kind
        self.assertEqual(dock_kind({"dock_style": "full", "dock_floating": True}), "float")

    def setUp(self):
        self.window = SettingsWindow(ResetContext())
        self.tabs = self.window.tabs

    def test_left_shows_only_categories(self):
        names = [self.window.tabs.nav.item(row).data(LABEL_ROLE) for row in range(self.tabs.nav.count())]
        self.assertEqual(names, ["Start", "Personalisierung", "Topbar", "Taskbar", "Uhr & Kalender", "Menüs & Widgets",
                                 "Suche, Nova & KI", "System", "Datenschutz & Erweitert"])

    def test_tiles_open_subpages_and_back_goes_up(self):
        self.window.open_named("Player (One UI)")
        player = self.tabs.currentIndex()
        self.assertEqual([self.tabs.tabText(i) for i in self.tabs.path(player)], ["Taskbar", "Player (One UI)"])
        self.assertEqual(self.tabs.nav.currentItem().data(LABEL_ROLE), "Taskbar")  # links bleibt die Kategorie markiert
        self.window.mouse_step(-1)
        self.assertEqual(self.tabs.tabText(self.tabs.currentIndex()), "Taskbar")
        hub = self.tabs.currentWidget()
        tile = next(tile for tile in hub.tiles if tile.title.text() == "Player (One UI)")
        tile._opened()
        self.assertEqual(self.tabs.currentIndex(), player)

    def test_live_view_has_its_own_subpage(self):
        self.window.open_named("Live-Bild")
        page = self.tabs.currentIndex()
        self.assertEqual([self.tabs.tabText(i) for i in self.tabs.path(page)], ["Taskbar", "Live-Bild"])
        combo = next(c for c in self.tabs.widget(page).findChildren(QComboBox) if c.findData("small") >= 0)
        combo.setCurrentIndex(combo.findData("square"))
        self.assertEqual(self.window.ctx.config.get("live_view.corners"), "square")

    def test_nova_has_its_own_subpages(self):
        self.window.open_named("Stimme und Sprechen")
        self.assertEqual([self.tabs.tabText(i) for i in self.tabs.path(self.tabs.currentIndex())],
                         ["Suche, Nova & KI", "Nova", "Stimme und Sprechen"])

    def test_monitor_card_feeds_every_subpage(self):
        hosts = self.window.taskbar_monitors
        for name, title in (("buttons", "Elemente"), ("apps", "Apps"), ("position", "Position"), ("tools", "Symbolleiste")):
            titles = [box.title() for box in hosts[name].parentWidget().findChildren(QGroupBox)]
            self.assertTrue(any(title in t for t in titles), (name, titles))
        self.window._fill_taskbar_monitors()  # neu füllen hinterlässt keine doppelten Blöcke
        shown = [box for box in hosts["position"].parentWidget().findChildren(QGroupBox) if not box.isHidden()]
        self.assertEqual(len(shown), 1)

    def test_nothing_twice(self):
        from PySide6.QtWidgets import QFormLayout
        labels = [box.text() for box in self.window.findChildren(QCheckBox)]
        self.assertEqual(labels.count("Den Bildschirm ansehen"), 1)  # nur unter Datenschutz
        combos = [form.labelForField(combo).text() for form in self.window.findChildren(QFormLayout)
                  for combo in self.window.findChildren(QComboBox) if form.labelForField(combo) is not None]
        self.assertEqual(combos.count("Modus (auch für Windows)"), 1)  # nur unter Design
        groups = [box.title() for box in self.window.findChildren(QGroupBox)]
        self.assertEqual(groups.count("Wallpaper Engine"), 1)
        self.assertIsNotNone(self.window.hotkey_status)  # Launcher-Kürzel steht jetzt auf „Tastenkürzel“

    def test_setup_page_is_split_up(self):
        names = [self.tabs.tabText(i) for i in range(self.tabs.count())]
        self.assertNotIn("Einrichtung", names)
        where = {}
        for path, widget in (("Start & Updates", self.window.autostart), ("KI & Modelle", self.window.key_status),
                             ("Windows-Taskleiste", self.window.hide_taskbar)):
            page = next(i for i in range(self.tabs.count()) if self.tabs.widget(i).isAncestorOf(widget))
            where[path] = self.tabs.tabText(page)
        self.assertEqual(where, {name: name for name in where})
        self.window.open_named("Einrichtung")  # alte Namen führen zur neuen Seite
        self.assertEqual(self.tabs.tabText(self.tabs.currentIndex()), "Start & Updates")

    def test_search_shows_the_full_path(self):
        hits = self.window._matches("Spul-Leiste")
        self.assertTrue(hits and hits[0][0].startswith("Taskbar › Player (One UI) › "), hits)


class PackageImport(unittest.TestCase):
    """„Paket importieren“ für alle: Prüfung, Signatur, Wahl bei eigenen Änderungen, Sicherung und Rückgängig."""

    SECRET = bytes(range(32))

    def build(self, folder, files, base=None, deleted=(), version=2, sign=False, tamper=False, name="Test"):
        import hashlib
        import json
        import zipfile
        from core import ed25519, package_import as pi
        entries = []
        for path, data in files.items():
            entry = {"path": path, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
            if version >= 2:
                old = (base or {}).get(path)
                entry["base_sha256"] = hashlib.sha256(old).hexdigest() if old is not None else None
            entries.append(entry)
        manifest = {"format": pi.FORMAT, "version": version, "name": name, "files": entries, "deleted": list(deleted),
                    "changelog": ["Neu"]}
        if sign:
            manifest = pi.sign_manifest(manifest, "test", self.SECRET)
        if tamper:
            manifest["name"] = "Verändert"
        target = folder / ("paket.popwinpkg" if name == "Test" else f"{name}.popwinpkg")
        with zipfile.ZipFile(target, "w") as archive:
            archive.writestr(pi.MANIFEST, json.dumps(manifest))
            for path, data in files.items():
                archive.writestr(f"files/{path}", data)
        return target, {"test": ed25519.public_key(self.SECRET).hex()}

    def test_only_safe_paths(self):
        from core.package_import import allowed
        for path in ("ui/one_player.py", "assets/lang/de.json", "main.py", "config/config_manager.py", "themes/x.qss"):
            self.assertTrue(allowed(path), path)
        for path in ("../evil.py", "/etc/passwd", "C:/x.py", "config/settings.json", "core/version.py", "devtools/x.py",
                     "ui/run.bat", "nova/data/.env", "evil.py", "ui\\x.py"):
            self.assertFalse(allowed(path), path)

    def test_signature_and_tampering(self):
        from core import package_import as pi
        folder = Path(tempfile.mkdtemp())
        path, keys = self.build(folder, {"ui/a.py": b"neu"}, sign=True)
        with unittest.mock.patch.object(pi, "TRUSTED_KEYS", keys):
            self.assertEqual(pi.read(path).signer, "test")
            path, _ = self.build(folder, {"ui/a.py": b"neu"}, sign=True, tamper=True)
            package = pi.read(path)
            self.assertEqual((package.signer, package.bad_signature), ("", True))
            path, _ = self.build(folder, {"ui/a.py": b"neu"})
            self.assertEqual((pi.read(path).signer, pi.read(path).bad_signature), ("", False))  # unsigniert
        self.assertIn("popwin-1", pi.TRUSTED_KEYS)

    def test_broken_or_forbidden_packages_are_refused(self):
        import json
        import zipfile
        from core import package_import as pi
        folder = Path(tempfile.mkdtemp())
        (folder / "kein.zip").write_bytes(b"kein zip")
        with self.assertRaises(pi.PackageError):
            pi.read(folder / "kein.zip")
        path, _ = self.build(folder, {"config/settings.json": b"{}"})
        with self.assertRaises(pi.PackageError):
            pi.read(path)
        path, _ = self.build(folder, {"ui/a.py": b"neu"})
        with zipfile.ZipFile(path, "a") as archive:  # Inhalt passt nicht mehr zur Prüfsumme
            archive.writestr("files/ui/a.py", b"anders")
        with self.assertRaises(pi.PackageError):
            pi.read(path)

    def test_plan_apply_and_undo(self):
        from core import package_import as pi
        folder = Path(tempfile.mkdtemp())
        root = folder / "popwin"
        (root / "ui").mkdir(parents=True)
        (root / "ui" / "same.py").write_bytes(b"alt")
        (root / "ui" / "mine.py").write_bytes(b"meine Aenderung")
        (root / "ui" / "gone.py").write_bytes(b"weg")
        path, _ = self.build(folder, {"ui/same.py": b"neu", "ui/mine.py": b"paket", "ui/new.py": b"frisch"},
                             base={"ui/same.py": b"alt", "ui/mine.py": b"basis"}, deleted=["ui/gone.py"])
        package = pi.read(path)
        changes = {change.path: change for change in pi.plan(package, root)}
        self.assertEqual({path: change.kind for path, change in changes.items()},
                         {"ui/same.py": "update", "ui/mine.py": "local", "ui/new.py": "new", "ui/gone.py": "delete"})
        self.assertIn("-meine Aenderung", pi.diff_text(changes["ui/mine.py"]))
        record = pi.apply(package, list(changes.values()), {"ui/mine.py"}, root, folder / "backups")
        self.assertEqual((root / "ui" / "same.py").read_bytes(), b"neu")
        self.assertEqual((root / "ui" / "mine.py").read_bytes(), b"meine Aenderung")  # bewusst behalten
        self.assertEqual((root / "ui" / "new.py").read_bytes(), b"frisch")
        self.assertFalse((root / "ui" / "gone.py").exists())
        self.assertEqual(pi.last_record(folder / "backups").name, "Test")
        self.assertIn("ui/mine.py", record.kept)
        again = {change.path: change.kind for change in pi.plan(package, root)}
        self.assertEqual(again["ui/same.py"], "same")  # zweimal importieren ändert nichts
        pi.undo(pi.last_record(folder / "backups"))
        self.assertEqual((root / "ui" / "same.py").read_bytes(), b"alt")
        self.assertEqual((root / "ui" / "gone.py").read_bytes(), b"weg")
        self.assertFalse((root / "ui" / "new.py").exists())
        self.assertIsNone(pi.last_record(folder / "backups"))
        with unittest.mock.patch.object(win_api, "move_to_recycle_bin", side_effect=OSError("kein Papierkorb")):
            self.assertTrue(pi.remove_source(path) and not path.exists())  # sonst endgültig löschen

    def test_overlay_loads_first_and_steps_aside(self):
        import sys as system
        from core import overlay
        root = Path(tempfile.mkdtemp()) / "overlay"
        (root / "popwin_probe").mkdir(parents=True)
        (root / "popwin_probe" / "__init__.py").write_text("WHERE = 'overlay'", encoding="utf-8")
        (root / "popwin_probe" / "child.py").write_text("VALUE = 42", encoding="utf-8")
        finder = overlay.OverlayFinder(root)
        system.meta_path.insert(0, finder)
        try:
            import popwin_probe.child
            self.assertEqual((popwin_probe.WHERE, popwin_probe.child.VALUE), ("overlay", 42))
        finally:
            system.meta_path.remove(finder)
            for name in ("popwin_probe.child", "popwin_probe"):
                system.modules.pop(name, None)
        (root / overlay.STATE_FILE).write_text('{"version": "1.0"}', encoding="utf-8")
        self.assertEqual(overlay.check(root, "1.0"), "")
        self.assertEqual(overlay.check(root, "2.0"), "update")  # nach einem Update passen alte Pakete nicht mehr
        (root / overlay.GUARD_FILE).write_text("0", encoding="ascii")
        self.assertEqual(overlay.check(root, "1.0"), "start")  # letzter Start ist nicht hochgekommen
        self.assertEqual(overlay.check(root, "1.0", guard=False), "")  # Apps wie der Explorer deuten das nicht
        self.assertFalse(overlay.install(root, frozen=False))  # aus dem Quellordner gibt es kein Overlay

    def test_dialog_asks_before_it_overwrites(self):
        from core import package_import as pi
        from ui.package_dialog import KEEP, TAKE, PackageDialog
        folder = Path(tempfile.mkdtemp())
        root = folder / "popwin"
        (root / "ui").mkdir(parents=True)
        (root / "ui" / "mine.py").write_bytes(b"meine Aenderung")
        path, _ = self.build(folder, {"ui/mine.py": b"paket", "ui/new.py": b"frisch"}, base={"ui/mine.py": b"basis"})
        ctx = ResetContext()
        with unittest.mock.patch.object(pi, "target_root", return_value=root), \
                unittest.mock.patch("ui.package_dialog.PACKAGE_BACKUPS", folder / "backups"):
            dialog = PackageDialog(ctx, pi.read(path))
            self.assertFalse(dialog.go.isEnabled())  # unsigniert und eine eigene Änderung: erst entscheiden
            choice = dialog.choices[(str(path), "ui/mine.py")]
            choice.setCurrentIndex(choice.findData(KEEP))
            self.assertFalse(dialog.go.isEnabled())
            dialog.trust.setChecked(True)
            self.assertTrue(dialog.go.isEnabled())
            ctx.restart_ui = unittest.mock.MagicMock()
            dialog._import()
            ctx.restart_ui.assert_called_once()
        self.assertEqual((root / "ui" / "mine.py").read_bytes(), b"meine Aenderung")
        self.assertEqual((root / "ui" / "new.py").read_bytes(), b"frisch")
        self.assertTrue(path.exists())  # Original bleibt ab Werk liegen
        self.assertEqual(TAKE, "take")

    def test_queue_orders_chained_packages_and_restarts_later(self):
        from core import package_import as pi
        from ui.package_dialog import PackageDialog
        folder = Path(tempfile.mkdtemp())
        root = folder / "popwin"
        (root / "ui").mkdir(parents=True)
        (root / "ui" / "a.py").write_bytes(b"v1")
        first, keys = self.build(folder, {"ui/a.py": b"v2"}, base={"ui/a.py": b"v1"}, sign=True, name="eins")
        second, _ = self.build(folder, {"ui/a.py": b"v3"}, base={"ui/a.py": b"v2"}, sign=True, name="zwei")
        with unittest.mock.patch.object(pi, "TRUSTED_KEYS", keys):
            packages = [pi.read(second), pi.read(first)]  # falsch herum gewählt
        self.assertEqual([p.name for p in pi.chain_order(packages)], ["eins", "zwei"])
        ctx = ResetContext()
        backups = folder / "backups"
        with unittest.mock.patch.object(pi, "target_root", return_value=root), \
                unittest.mock.patch("ui.package_dialog.PACKAGE_BACKUPS", backups), \
                unittest.mock.patch("ui.package_dialog.show_restart_hint") as hint:
            dialog = PackageDialog(ctx, packages)
            self.assertEqual([p.name for p in dialog.packages], ["eins", "zwei"])
            self.assertEqual([c.kind for c in dialog.plans[1]], ["update"])  # baut auf „eins“ auf, keine Rückfrage
            self.assertTrue(dialog.later.isEnabled())
            dialog.shift(1, -1)  # von Hand umsortiert: „zwei“ zuerst passt dann nicht mehr zur Platte
            self.assertEqual([c.kind for c in dialog.plans[0]], ["local"])
            dialog.shift(0, 1)
            ctx.restart_ui = unittest.mock.MagicMock()
            dialog._import(restart=False)
            ctx.restart_ui.assert_not_called()
            hint.assert_called_once()
        self.assertEqual((root / "ui" / "a.py").read_bytes(), b"v3")
        self.assertEqual(pi.restart_pending(backups), ["eins", "zwei"])
        pi.clear_restart_pending(backups)
        self.assertEqual(pi.restart_pending(backups), [])

    def test_dialog_fits_small_screen_and_can_be_dragged(self):
        from PySide6.QtCore import QPoint, QRect
        from PySide6.QtTest import QTest
        from core import package_import as pi
        from ui.package_dialog import PackageDialog
        from ui.task_panel import CenteredPanel
        folder = Path(tempfile.mkdtemp())
        root = folder / "popwin"
        (root / "ui").mkdir(parents=True)
        files = {f"ui/f{n}.py": b"neu" for n in range(60)}
        package, keys = self.build(folder, files, sign=True, name="viel")
        area = QRect(0, 0, 1280, 600)
        ctx = ResetContext()
        with unittest.mock.patch.object(pi, "TRUSTED_KEYS", keys), \
                unittest.mock.patch.object(pi, "target_root", return_value=root), \
                unittest.mock.patch.object(CenteredPanel, "work_area", return_value=area):
            dialog = PackageDialog(ctx, pi.read(package))
            dialog.present(720)
            QApplication.processEvents()
            self.assertTrue(area.contains(dialog.geometry()), dialog.geometry())
            go = dialog.go.mapTo(dialog, QPoint(0, dialog.go.height()))
            self.assertLessEqual(dialog.y() + go.y(), area.bottom())  # Knopf ist erreichbar
            start = dialog.pos()
            # Windows übernimmt das Verschieben selbst (startSystemMove); geprüft wird PopWins Ersatzweg
            with unittest.mock.patch("PySide6.QtGui.QWindow.startSystemMove", return_value=False):
                QTest.mousePress(dialog.title, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
                QTest.mouseMove(dialog.title, QPoint(45, 25))
                QTest.mouseRelease(dialog.title, Qt.MouseButton.LeftButton, pos=QPoint(45, 25))
            self.assertNotEqual(dialog.pos(), start)  # am Titel gezogen
            dialog.dismiss()

    def test_multi_package_knows_every_earlier_state(self):
        import hashlib
        from core import package_import as pi
        folder = Path(tempfile.mkdtemp())
        root = folder / "popwin"
        (root / "ui").mkdir(parents=True)
        (root / "ui" / "a.py").write_bytes(b"zwischen")  # nur ein Teil der Einzelpakete war schon drin
        path, _ = self.build(folder, {"ui/a.py": b"neu"}, base={"ui/a.py": b"alt"})
        self.assertEqual([c.kind for c in pi.plan(pi.read(path), root)], ["local"])
        package = pi.read(path)
        package.manifest["files"][0]["known_sha256"] = [hashlib.sha256(b"zwischen").hexdigest()]
        self.assertEqual([c.kind for c in pi.plan(package, root)], ["update"])

    def test_double_click_argument(self):
        self.assertEqual(popwin_main.package_argument(["main.py", "--import-package", r"C:\x\a.popwinpkg"]),
                         r"C:\x\a.popwinpkg")
        self.assertEqual(popwin_main.package_argument(["main.py"]), "")


class WindowRulesLogic(unittest.TestCase):
    def test_rule_beats_last_position(self):
        from core.window_rules import placement_for, to_fraction
        rules = [{"exe": "discord.exe", "monitor": "M2", "place": "right"}]
        last = {"discord.exe": {"monitor": "M1", "rect": to_fraction((0, 0, 10, 10), (0, 0, 100, 100))}}
        self.assertEqual(placement_for(r"C:\D\Discord.exe", "", rules, last, True)["place"], "right")
        self.assertIsNone(placement_for("spotify.exe", "", rules, last, True))

    def test_windows_come_out_from_under_the_bars(self):
        from core.window_rules import out_of_bars
        monitor, work = (0, 0, 1920, 1080), (0, 40, 1920, 1032)  # Topbar oben, Taskbar unten
        self.assertEqual(out_of_bars((100, 10, 900, 610), work, monitor), (100, 40, 900, 640))
        self.assertEqual(out_of_bars((100, 600, 900, 1060), work, monitor), (100, 572, 900, 1032))
        self.assertIsNone(out_of_bars((100, 100, 900, 600), work, monitor))
        self.assertIsNone(out_of_bars((-300, 100, 500, 600), work, monitor))  # links ist keine Leiste


class WindowRulesLeaveDialogsAlone(unittest.TestCase):
    """Ordneroptionen, Eigenschaften und andere Fenster mit fester Größe bleiben, wie Windows sie öffnet."""

    def _placer(self, last):
        from core.window_placer import WindowPlacer
        ctx = QObject()
        ctx.config = unittest.mock.Mock()
        ctx.config.get.return_value = {"enabled": True, "remember": True, "rules": [], "last": last,
                                       "keep_out_of_bars": False}
        return WindowPlacer(ctx)

    def test_mode(self):
        from core.window_rules import placement_mode
        self.assertEqual(placement_mode(True, True, False), "full")
        self.assertEqual(placement_mode(False, False, False), "move")
        self.assertEqual(placement_mode(True, True, True), "move")

    def _place(self, shape):
        placer = self._placer({"explorer.exe": {"monitor": "M1", "rect": [0, 0, 1, 1], "maximized": True}})
        with unittest.mock.patch.multiple(win_api, is_window=lambda h: True, is_minimized=lambda h: False,
                                          looks_fullscreen=lambda h: False, window_exe=lambda h: "explorer.exe",
                                          window_title=lambda h: "Ordneroptionen", window_shape=lambda h: shape), \
                unittest.mock.patch.object(placer, "_apply") as apply:
            placer.place(5)
        return apply

    def test_folder_options_never_get_the_explorer_size(self):
        self._place((False, False, True)).assert_not_called()

    def test_real_explorer_window_still_gets_its_place(self):
        self._place((True, True, False)).assert_called_once()

    def test_dialogs_are_not_remembered(self):
        placer = self._placer({})
        with unittest.mock.patch.multiple(win_api, is_window=lambda h: True, own_window=lambda h: False,
                                          is_minimized=lambda h: False, looks_fullscreen=lambda h: False,
                                          window_shape=lambda h: (False, False, True)), \
                unittest.mock.patch.object(placer, "_screen_of") as screen:
            placer._remember(5)
        screen.assert_not_called()
        placer.ctx.config.set.assert_not_called()

    def test_stop_removes_both_window_hooks(self):
        placer = self._placer({})
        with unittest.mock.patch.object(win_api, "watch_new_windows", return_value=11), \
                unittest.mock.patch.object(win_api, "watch_move_end", return_value=12), \
                unittest.mock.patch("core.window_placer.QTimer.singleShot"):
            placer.start()
        with unittest.mock.patch.object(win_api, "unwatch") as unwatch:
            placer.stop()
            placer.stop()  # zweimal schadet nicht
        self.assertEqual([c.args[0] for c in unwatch.call_args_list], [11, 12])

    def test_shutdown_unhooks_the_window_watchers(self):
        source = (ROOT_PATH / "main.py").read_text(encoding="utf-8")
        body = source[source.index("    def shutdown(self)"):source.index("def _setup_logging")]
        self.assertIn("self.placer.stop()", body)
        self.assertIn("win_api.unwatch(self._window_hook)", body)

    def test_windows_return_between_the_bars_after_fullscreen(self):
        placer = self._placer({})
        placer.ctx.config.get.return_value = {"keep_out_of_bars": True}
        game_monitor, other = (0, 0, 1920, 1080), (1920, 0, 3840, 1080)
        windows = [types.SimpleNamespace(hwnd=h, popwin_app=False) for h in (1, 2)]
        placer.ctx.windows = lambda: windows
        with unittest.mock.patch.multiple(win_api, own_window=lambda h: False,
                                          window_monitor=lambda h: game_monitor if h == 1 else other), \
                unittest.mock.patch.object(placer, "out_of_bars") as out:
            placer.bars_returned(game_monitor)
            placer.bars_returned(game_monitor)  # Topbar und Taskbar melden sich beide
            self.assertTrue(placer._return_timer.isActive())
            placer._return_timer.stop()
            placer._fix_returned()
        out.assert_called_once_with(1)  # nur der Monitor mit dem Spiel

    def test_no_maximize_without_maximize_button(self):
        placer = self._placer({})
        area = (0, 0, 1920, 1040)
        with unittest.mock.patch.multiple(win_api, work_area_of=lambda m: area, window_shape=lambda h: (True, False, False),
                                          is_maximized=lambda h: False), \
                unittest.mock.patch.object(placer, "_screen_of", return_value=QGuiApplication.primaryScreen()), \
                unittest.mock.patch.object(win_api, "tile_window") as tile:
            placer._apply(5, {"monitor": "", "place": "max"})
        tile.assert_not_called()


class ShortcutLogic(unittest.TestCase):
    def test_normalize_and_conflicts(self):
        from core import shortcuts
        self.assertEqual(shortcuts.normalize("Alt + Strg + R"), "ctrl+alt+r")
        items = shortcuts.entries({"bindings": {"nova": "ctrl+alt+n", "tile_left": "win+alt+left"},
                                   "apps": [{"keys": "ctrl+alt+t", "target": "wt.exe"}],
                                   "snippets": [{"keys": "ctrl+alt+t", "text": "Hallo"}]})
        problems = shortcuts.conflicts(items, {"ctrl+alt+n": "Nova"})
        self.assertTrue(problems["ctrl+alt+n"].startswith("schon belegt"))
        self.assertEqual(problems["ctrl+alt+t"], "mehrfach vergeben")
        self.assertEqual([item[0] for item in shortcuts.without_conflicts(items, problems)], ["alt+win+left", "ctrl+alt+t"])

    def test_new_hotkey_names_parse(self):
        self.assertIsNotNone(parse_hotkey("win+alt+left"))
        self.assertIsNotNone(parse_hotkey("ctrl+pagedown"))


class ProfileLogic(unittest.TestCase):
    GAME = {"name": "Gaming", "triggers": {"apps": ["game.exe"]}, "areas": ["mode"], "values": {"mode": "dark"}}
    WORK = {"name": "Arbeit", "triggers": {"schedule": [{"days": [0, 1, 2, 3, 4], "from": "09:00", "to": "17:00"}]},
            "areas": ["mode"], "values": {"mode": "light"}}

    def test_top_matching_profile_wins_and_manual_holds(self):
        from core import profiles
        items = [self.GAME, self.WORK]
        playing = {"apps": {"game.exe"}, "weekday": 1, "minute": 600, "screens": set()}
        working = dict(playing, apps=set())
        self.assertEqual(profiles.automatic_profile(items, playing), "Gaming")
        self.assertEqual(profiles.automatic_profile(items, working), "Arbeit")
        manual = profiles.manual_choice("Arbeit", items, playing)
        self.assertEqual(profiles.choose(items, playing, manual)[0], "Arbeit")
        self.assertEqual(profiles.choose(items, working, manual), ("Arbeit", None))

    def test_night_window_belongs_to_the_day_it_started(self):
        from core.profiles import schedule_matches
        friday_night = {"from": "22:00", "to": "06:00", "days": [4]}
        self.assertTrue(schedule_matches(friday_night, 5, 60))
        self.assertFalse(schedule_matches(friday_night, 5, 23 * 60))

    def test_switching_restores_the_starting_point(self):
        from core.profiles import plan_switch
        writes, baseline = plan_switch(self.WORK, {}, {"mode": "dark"}.get)
        self.assertEqual((writes, baseline), ([("mode", "light")], {"mode": "dark"}))
        writes, baseline = plan_switch(None, baseline, {"mode": "light"}.get)
        self.assertEqual((writes, baseline), ([("mode", "dark")], {}))


class PresetsAreProfiles(unittest.TestCase):
    """Presets und Profile sind eins: ein Profil „Alle Einstellungen“ ohne Auslöser ist das frühere Preset."""

    def test_presets_become_manual_profiles(self):
        from core import profiles
        existing = [{"name": "Gaming", "areas": ["mode"], "values": {"mode": "dark"}, "triggers": {}}]
        merged = profiles.presets_to_profiles(existing, [("gaming", {"mode": "light"}),
                                                         ("Abend", {"mode": "dark", "profiles": {"list": []}})])
        self.assertEqual([item["name"] for item in merged], ["Gaming", "Abend"])  # gleichnamig: nicht doppelt
        self.assertEqual(merged[1]["areas"], ["all"])
        self.assertEqual(merged[1]["triggers"], {})  # nur von Hand
        self.assertNotIn("profiles", merged[1]["values"]["all"])  # nie die Profil-Liste selbst

    def test_adopt_apply_export_import(self):
        from config import config_manager as cm
        ctx = ResetContext()
        folder = Path(tempfile.mkdtemp())
        ctx.config.set("launcher.width", 999)
        cm.save_preset(ctx.config, "Breit", folder)
        ctx.config.set("launcher.width", 600)
        self.assertEqual(ctx.profiles.adopt_presets(folder), 1)
        self.assertEqual(ctx.profiles.adopt_presets(folder), 0)  # nur einmal
        ctx.profiles.apply_permanently("Breit")
        self.assertEqual(ctx.config.get("launcher.width"), 999)  # wie früher „Preset laden“
        self.assertEqual([item["name"] for item in ctx.config.get("profiles.list")], ["Breit"])  # Liste bleibt
        target = folder / "breit.json"
        ctx.profiles.export("Breit", target)
        self.assertEqual(ctx.profiles.import_file(target), "Breit 2")
        self.assertEqual(ctx.profiles.import_file(cm.preset_file("Breit", folder)), "Breit 3")  # alte Preset-Datei

    def test_profile_with_all_settings_switches_and_restores(self):
        ctx = ResetContext()
        ctx.config.set("launcher.width", 600)
        snapshot = ctx.profiles.capture(["all"])
        snapshot["all"]["launcher"]["width"] = 1200
        ctx.config.set("profiles.list", [{"name": "Groß", "enabled": True, "areas": ["all"], "values": snapshot,
                                          "triggers": {}}])
        ctx.profiles.choose("Groß")
        self.assertEqual(ctx.config.get("launcher.width"), 1200)
        ctx.profiles.choose("")
        self.assertEqual(ctx.config.get("launcher.width"), 600)  # zurück auf den Ausgangsstand
        self.assertEqual(len(ctx.config.get("profiles.list")), 1)


class ExplorerTools(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)

    def test_duplicates_by_content(self):
        from explorer.file_tools import collect_files, find_duplicates
        data = os.urandom(100_000)
        for name, content in (("a.bin", data), ("sub/b.bin", data), ("c.bin", data[:-1] + b"x"), ("e1", b""), ("e2", b"")):
            (self.folder / name).parent.mkdir(parents=True, exist_ok=True)
            (self.folder / name).write_bytes(content)
        groups = find_duplicates(collect_files([str(self.folder)]))
        self.assertEqual([sorted(Path(path).name for path in group) for group in groups], [["a.bin", "b.bin"]])

    def test_rename_swap_and_conflicts(self):
        from explorer.file_tools import RenameRule, apply_renames, rename_plan, undo_renames
        (self.folder / "a.txt").write_text("A", encoding="utf-8")
        (self.folder / "b.txt").write_text("B", encoding="utf-8")
        done = apply_renames(str(self.folder), [("a.txt", "b.txt"), ("b.txt", "a.txt")])
        self.assertEqual((self.folder / "a.txt").read_text(encoding="utf-8"), "B")
        undo_renames(str(self.folder), done)
        self.assertEqual((self.folder / "a.txt").read_text(encoding="utf-8"), "A")
        plan = rename_plan(["a.txt"], RenameRule(mode="replace", find="a", replace="b"), ["a.txt", "b.txt"])
        self.assertEqual(plan.problems.get("b.txt"), "Gibt es schon")
        numbered = rename_plan(["x.jpg", "y.jpg"], RenameRule(mode="number", pattern="Urlaub {n:03}"), [])
        self.assertEqual([new for _old, new in numbered.pairs], ["Urlaub 001.jpg", "Urlaub 002.jpg"])


class DiagnosticsLogic(unittest.TestCase):
    def test_sanitize_hides_profile_name_and_mail(self):
        from core.diagnostics import sanitize
        text = sanitize(r"C:\Users\Max Muster\x.txt, max@mail.de, Max", user="Max", home=r"C:\Users\Max Muster")
        self.assertNotIn("Muster", text)
        self.assertNotIn("mail.de", text)
        self.assertIn("<Benutzer>", text)

    def test_sessions_split_at_the_marker(self):
        from core.diagnostics import SESSION_MARK, parse_lines, problems, sessions
        lines = [f"2026-12-01 10:00:00,000 INFO popwin: {SESSION_MARK}", "2026-12-01 10:00:01,000 ERROR x: alt",
                 f"2026-12-01 10:05:00,000 INFO popwin: {SESSION_MARK}", "2026-12-01 10:05:01,000 WARNING y: neu"]
        parts = sessions(parse_lines(lines))
        self.assertEqual([entry["message"] for entry in problems(parts[0])], ["alt"])
        self.assertEqual([entry["message"] for entry in problems(parts[-1])], ["neu"])


class BrightnessLogic(unittest.TestCase):
    def test_ddc_ranges(self):
        from core.brightness import from_percent, latest_only, to_percent
        self.assertEqual(to_percent(80, 20, 140), 50)
        self.assertEqual(from_percent(50, 20, 140), 80)
        self.assertEqual(latest_only([("a", 1), ("b", 2), ("a", 3)]), [("b", 2), ("a", 3)])

    def test_worker_outlives_its_window(self):
        """Schloss das Fenster, während der Thread noch lief, beendete Qt den ganzen Prozess ohne Meldung."""
        import gc
        from core import brightness
        window = QWidget()
        worker = brightness.BrightnessWorker(window)
        self.assertIsNone(worker.parent())  # Qt löscht ihn nicht mit dem Fenster
        worker.read()
        self.assertIn(worker, brightness._RUNNING)
        del window, worker
        gc.collect()
        running = list(brightness._RUNNING)
        for thread in running:
            self.assertTrue(thread.wait(5000))
        QApplication.processEvents()
        self.assertEqual(brightness._RUNNING, set())


class StartsWithoutCrash(unittest.TestCase):
    """PopWin lädt seine Module, bevor es die Qt-App gibt. Ein Qt-Objekt, das schon beim Import entsteht
    (etwa ein QPixmap() als Standardwert), bricht dann den ganzen Start ab."""

    def test_main_imports_without_qt_app(self):
        result = subprocess.run([sys.executable, "-c", "import main"], cwd=str(ROOT_PATH), capture_output=True, text=True,
                                timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        self.assertNotIn("Must construct", result.stderr)


class PlayerSwitchOnce(unittest.TestCase):
    def test_classic_styles_switch_once(self):
        from config.config_manager import switch_player_once
        data = {"monitor_shared": {"media_style": "full"}, "monitors": {"A": {"media_style": "cover"}, "B": {}}, "player": {}}
        switch_player_once(data)
        self.assertEqual(data["monitor_shared"]["media_style"], "oneui_pill")
        self.assertEqual(data["monitors"]["A"]["media_style"], "oneui_pill")
        self.assertNotIn("media_style", data["monitors"]["B"])
        data["monitor_shared"]["media_style"] = "compact"  # danach wieder klassisch gewählt: bleibt
        switch_player_once(data)
        self.assertEqual(data["monitor_shared"]["media_style"], "compact")


class MediaExtrasNeverHideThePlayer(unittest.TestCase):
    """Kann ein Player Zufall, Wiederholen oder seine Fähigkeiten nicht liefern (so Spotify), bleibt er sichtbar."""

    @staticmethod
    def _session(broken: bool):
        class Info:
            playback_status = 4

            @property
            def controls(self):
                if broken:
                    raise OSError("controls")
                return type("Controls", (), {"is_next_enabled": True})()

            @property
            def is_shuffle_active(self):
                if broken:
                    raise OSError("shuffle")
                return True

            auto_repeat_mode = None

        class Session:
            source_app_user_model_id = "Spotify.exe"

            async def try_get_media_properties_async(self):
                return type("Props", (), {"title": "Song", "artist": "Band", "thumbnail": None})()

            def get_playback_info(self):
                return Info()

            def get_timeline_properties(self):
                raise OSError("keine Zeitleiste")

        return Session()

    def test_broken_extras_keep_title(self):
        controller = MediaController()
        with self.assertLogs("core.media_controller", level="WARNING") as logged:
            state = asyncio.run(controller._describe(self._session(broken=True)))
            asyncio.run(controller._describe(self._session(broken=True)))  # zweimal: nur einmal ins Log
        self.assertEqual((state["title"], state["artist"], state["playing"]), ("Song", "Band", True))
        self.assertEqual((state["shuffle"], state["caps"]), (False, {}))
        self.assertEqual(len([line for line in logged.output if "Zufall" in line]), 1)

    def test_working_extras_are_read(self):
        state = asyncio.run(MediaController()._describe(self._session(broken=False)))
        self.assertTrue(state["shuffle"])
        self.assertTrue(state["caps"]["next"])


class ThemeColorButtonStylesheet(unittest.TestCase):
    def test_stylesheet_has_no_double_braces(self):
        from ui.theme_page import ColorButton
        button = ColorButton("#336699", "Farbe")
        self.assertNotIn("}}", button.styleSheet())
        self.assertTrue(button.styleSheet().rstrip().endswith("}"))


class UpdateLaunch(unittest.TestCase):
    def test_setup_gets_a_clean_environment(self):
        from core.updater import setup_environment
        env = setup_environment({"PATH": "C:/Windows", "_PYI_APPLICATION_HOME_DIR": "x", "_MEIPASS2": "y",
                                 "QT_PLUGIN_PATH": "z", "PYTHONPATH": "p", "USERPROFILE": "u"})
        self.assertEqual(env, {"PATH": "C:/Windows", "USERPROFILE": "u", "PYINSTALLER_RESET_ENVIRONMENT": "1"})


class FreezeWatchTest(unittest.TestCase):
    def test_a_long_block_is_found_with_its_place(self):
        from core.diagnostics import FreezeWatch
        watch = FreezeWatch(ROOT_PATH)
        try:
            for _ in range(4):
                QApplication.processEvents()
                time.sleep(0.03)

            def slow_spot():
                time.sleep(0.4)  # hält den UI-Thread fest wie ein langsamer Aufruf
            slow_spot()
            for _ in range(10):
                QApplication.processEvents()
                time.sleep(0.03)
        finally:
            watch.stop()
        report = watch.report()
        self.assertTrue(report and "slow_spot" in report[0], report)

    def test_busy_threads_name_who_works_and_skip_who_waits(self):
        from core.diagnostics import busy_threads, read_stacks
        stop, started = threading.Event(), threading.Event()

        def rechnet():
            started.set()
            while not stop.is_set():
                sum(range(100))

        worker = threading.Thread(target=rechnet, name="Rechner", daemon=True)
        sleeper = threading.Thread(target=stop.wait, name="Wartet", daemon=True)
        worker.start()
        sleeper.start()
        started.wait(1)
        try:
            with tempfile.TemporaryFile() as dump:
                frames = read_stacks(dump)
            names = {thread.ident: thread.name for thread in threading.enumerate()}
            text = busy_threads(frames, ROOT_PATH, {threading.get_ident()}, names)
        finally:
            stop.set()
        self.assertIn("Rechner: tests/test_logic.py", text)
        self.assertNotIn("Wartet", text)

    def test_freeze_cause_tells_own_work_from_waiting(self):
        from core.diagnostics import freeze_cause
        names = {2: "PopWin-Icons"}
        before = {1: 0.0, 2: 0.0, 3: 0.0}
        # Hauptthread rechnete fast die ganze Zeit selbst: Zeichnen in Qt oder Windows
        verdict, detail = freeze_cause(300, before, {1: 0.28, 2: 0.0, 3: 0.0}, 1, names)
        self.assertEqual(verdict, "Hauptthread rechnet selbst")
        self.assertIn("Hauptthread 280 ms", detail)
        # Hauptthread stand, der Icon-Thread rechnete: Er hielt den Python-Lock
        verdict, detail = freeze_cause(300, before, {1: 0.01, 2: 0.25, 3: 0.0}, 1, names)
        self.assertEqual(verdict, "wartet auf PopWin-Icons (Python-Lock)")
        self.assertIn("PopWin-Icons 250 ms", detail)
        # ein Thread, der erst während des Hängers losging, zählt ganz
        verdict, _detail = freeze_cause(300, {1: 0.0}, {1: 0.0, 2: 0.2}, 1, names)
        self.assertEqual(verdict, "wartet auf PopWin-Icons (Python-Lock)")
        # niemand rechnete, ein Thread ohne Python-Namen erscheint mit Kennung
        verdict, detail = freeze_cause(300, before, {1: 0.01, 2: 0.0, 3: 0.05}, 1, names)
        self.assertEqual(verdict, "wartet auf Windows oder eine andere App")
        self.assertIn("Thread 3 50 ms", detail)
        self.assertEqual(freeze_cause(300, {}, {1: 0.1}, 1, names), ("", ""))

    def test_report_names_the_usual_cause(self):
        from core.diagnostics import FreezeWatch
        watch = FreezeWatch(ROOT_PATH)
        watch.stop()
        watch.record("main.py:1062 main", 200, verdict="wartet auf PopWin-Status", detail="Rechenzeit: …")
        watch.record("main.py:1062 main", 300, verdict="wartet auf PopWin-Status", detail="Rechenzeit: …")
        watch.record("main.py:1062 main", 150, verdict="Hauptthread rechnet selbst", detail="Rechenzeit: …")
        self.assertEqual(watch.report(), ["3× bis 300 ms (zusammen 650 ms): main.py:1062 main "
                                          "[meist: wartet auf PopWin-Status, 2×]"])


class BuildSync(unittest.TestCase):
    def test_three_way_decisions(self):
        from core.build_sync import DELETE_HERE, DELETE_THERE, PULL, PUSH, diff_states
        base = {"a": "1", "b": "1", "c": "1", "d": "1", "e": "1"}
        mine = {"a": ("1", 5), "b": ("2", 5), "c": ("2", 9), "e": ("1", 5), "f": ("9", 5)}
        theirs = {"a": ("2", 5), "b": ("1", 5), "c": ("3", 7), "d": ("1", 5), "g": ("8", 5)}
        self.assertEqual(diff_states(base, mine, theirs), [
            (PULL, "a"), (PUSH, "b"), (PUSH, "c"),  # c: beide geändert, hier neuer
            (DELETE_THERE, "d"), (DELETE_HERE, "e"), (PUSH, "f"), (PULL, "g")])
        first = diff_states(None, {"x": ("1", 9), "y": ("1", 1)}, {"x": ("2", 1), "y": ("2", 9), "z": ("3", 1)})
        self.assertEqual(first, [(PUSH, "x"), (PULL, "y"), (PULL, "z")])

    def make_build(self, folder, files, settings=None, nova=None):
        from core.build_sync import Build
        root = Path(folder)
        (root / "core").mkdir(parents=True)
        (root / "main.py").write_text("# main", encoding="utf-8")
        for path, text in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8")
        (root / "config").mkdir(exist_ok=True)
        (root / "config" / "settings.json").write_text(json.dumps(settings or {}), encoding="utf-8")
        for path, text in (nova or {}).items():
            (root / "nova" / "data" / path).parent.mkdir(parents=True, exist_ok=True)
            (root / "nova" / "data" / path).write_text(text, encoding="utf-8")
        return Build(root)

    def test_two_builds_exchange_features_settings_and_nova(self):
        from core import build_sync, package_import
        with tempfile.TemporaryDirectory() as folder:
            here = self.make_build(Path(folder) / "a", {"ui/x.py": "alt", "ui/mine.py": "neu hier"},
                                   {"theme": "aurora"}, {"memory.json": "[1]", ".env": "GEHEIM=1"})
            there = self.make_build(Path(folder) / "b", {"ui/x.py": "neu dort", "ui/extra.py": "nur dort",
                                                         "core/version.py": "VERSION='9'"},
                                    {"theme": "glass", "privacy": {"online_check": False}}, {"chats/1.json": "{}"})
            os.utime(there.settings, (time.time() + 60, time.time() + 60))  # dort neuer: theme kommt hierher
            plan = build_sync.compare(here, there)
            self.assertNotIn("core/version.py", plan.states["features"][1])  # nie mit dabei
            build_sync.push_features(plan)
            self.assertEqual((there.root / "ui" / "mine.py").read_text(encoding="utf-8"), "neu hier")
            package = build_sync.pull_package(plan)
            changes = package_import.plan(package, here.root)
            self.assertNotIn("local", {c.kind for c in changes})  # keine Rückfragen
            package_import.apply(package, changes, set(), here.root, here.backups)
            self.assertEqual((here.root / "ui" / "extra.py").read_text(encoding="utf-8"), "nur dort")
            build_sync.sync_nova(plan)
            self.assertTrue((here.nova / "chats" / "1.json").is_file())
            self.assertFalse((there.nova / ".env").exists())  # Geheimes bleibt
            incoming, outgoing = build_sync.settings_changes(plan)
            self.assertEqual(incoming, {"theme": "glass"})
            self.assertNotIn("privacy", incoming)  # Privates nie
            build_sync.send_to_inbox(there, outgoing, "Test")
            self.assertEqual(build_sync.take_inbox(there)[1], ["Test"])
            build_sync.save_base(here, there, build_sync.agreed_base(plan))
            (here.settings).write_text(json.dumps({"theme": "glass"}), encoding="utf-8")
            again = build_sync.compare(here, there)
            self.assertEqual({k: v for k, v in again.actions.items() if v}, {})  # alles gleich


class BuildSyncDialogUi(unittest.TestCase):
    def test_dialog_counts_and_refuses_own_folder(self):
        from ui.build_sync_dialog import BuildSyncDialog
        ctx = ResetContext()
        ctx.config.set("dev_sync.folder", str(ROOT_PATH))  # der eigene Ordner zählt nicht als anderer Build
        dialog = BuildSyncDialog(ctx)
        self.assertIsNone(dialog.other())
        self.assertFalse(dialog.go.isEnabled())
        with tempfile.TemporaryDirectory() as folder:
            other = BuildSync().make_build(Path(folder) / "b", {"ui/neu_vom_anderen.py": "x"})
            dialog.folder.setText(str(other.root))
            dialog.boxes["settings"].setChecked(False)
            dialog.boxes["nova"].setChecked(False)
            from core.build_sync import PULL
            self.assertIn((PULL, "ui/neu_vom_anderen.py"), dialog.plan.actions["features"])
            self.assertTrue(dialog.go.isEnabled())


class NoticesClearOnOpen(unittest.TestCase):
    def test_opening_an_app_hides_its_notices(self):
        from core.notifications import Notice, hide_ids, notices_of
        now = datetime(2026, 12, 1, 9, 0)
        notices = [Notice(1, "com.squirrel.Discord.Discord", "a", "", now), Notice(2, "Microsoft.Outlook_x!App", "b", "", now),
                   Notice(3, "com.squirrel.Discord.Discord", "c", "", now)]
        found = notices_of(notices, "Discord.exe", "", "Discord", {})
        self.assertEqual([n.id for n in found], [1, 3])
        self.assertEqual(hide_ids([9, 1], {1, 2, 3}, [1, 3]), [1, 3])  # 9 hat Windows gelöscht, nichts doppelt


class SongLyrics(unittest.TestCase):
    def test_lrc_with_offset_repeats_and_pauses(self):
        from core.lyrics import parse_lrc
        lines = parse_lrc("[offset:+500]\n[00:01.00][00:10.50]Hallo\n[00:05.20]Welt\n[00:07.00]\n[ar:x]\n[00:20.00]")
        self.assertEqual(lines, [(0.5, "Hallo"), (4.7, "Welt"), (6.5, ""), (10.0, "Hallo")])

    def test_line_and_pause_at_a_position(self):
        from core.lyrics import line_at, pause_at
        lines = [(8.0, "a"), (11.0, "b"), (14.0, ""), (25.0, "c")]
        times = [t for t, _ in lines]
        self.assertEqual([line_at(times, p) for p in (2, 8, 12.9, 30)], [-1, 0, 1, 3])
        self.assertEqual(pause_at(lines, 3), (0.0, 8.0))  # Vorspiel
        self.assertEqual(pause_at(lines, 20), (14.0, 25.0))
        self.assertIsNone(pause_at(lines, 9))

    def test_search_terms_drop_video_noise(self):
        from core.lyrics import search_terms
        self.assertEqual(search_terms("Rick Astley - Never Gonna Give You Up (Official Video)", "RickAstleyVEVO"),
                         ("Never Gonna Give You Up", "Rick Astley"))
        self.assertEqual(search_terms("Numb (Official Music Video) [4K UPGRADE] – Linkin Park", "Linkin Park"),
                         ("Numb", "Linkin Park"))
        self.assertEqual(search_terms("Bohemian Rhapsody - Remastered 2011", "Queen"), ("Bohemian Rhapsody", "Queen"))

    def test_only_music_gets_lyrics(self):
        from core.lyrics import lyrics_wanted
        self.assertTrue(lyrics_wanted({"title": "x", "app": "Spotify.exe", "duration": 200}))
        self.assertFalse(lyrics_wanted({"title": "x", "app": "4DF9E0F8.Netflix_mcm4njqhnhss8!Netflix.App", "duration": 200}))
        self.assertFalse(lyrics_wanted({"title": "Folge 12", "app": "Spotify.exe", "duration": 3600}))  # Podcast

    def test_best_result_matches_length_and_prefers_synced(self):
        from core.lyrics import pick_result
        results = [{"trackName": "Numb", "artistName": "Linkin Park", "duration": 186, "plainLyrics": "p"},
                   {"trackName": "Numb", "artistName": "Linkin Park", "duration": 187, "syncedLyrics": "[00:01.00]s"},
                   {"trackName": "Numb", "artistName": "Linkin Park", "duration": 240, "syncedLyrics": "[00:01.00]x"},
                   {"trackName": "Anderes", "artistName": "Linkin Park", "duration": 186, "syncedLyrics": "[00:01.00]y"}]
        self.assertEqual(pick_result(results, "Numb", "Linkin Park", 186)["syncedLyrics"], "[00:01.00]s")
        self.assertIsNone(pick_result(results[3:], "Numb", "Linkin Park", 186))

    def test_service_searches_once_and_remembers(self):
        from core import lyrics
        calls = []

        def answer(title, artist, duration):
            calls.append(title)
            return lyrics.Lyrics([(1.0, "Hallo")], True)
        config = unittest.mock.Mock()
        config.get = lambda key, default=None: default
        with tempfile.TemporaryDirectory() as folder, unittest.mock.patch.object(lyrics, "fetch", answer):
            service = lyrics.LyricsService(config, lyrics.LyricsCache(Path(folder)))
            media = {"title": "Song", "artist": "Band", "duration": 200, "app": "Spotify.exe"}
            service.follow(media)
            for _ in range(100):
                QApplication.processEvents()
                if service.state["status"] != "searching":
                    break
                time.sleep(0.02)
            self.assertEqual(service.state["status"], "found")
            fresh = lyrics.LyricsService(config, lyrics.LyricsCache(Path(folder)))
            fresh.follow(media)  # aus dem Speicher, ohne neue Suche
            self.assertEqual((fresh.state["status"], calls), ("found", ["Song"]))
            service.follow({**media, "app": "Netflix"})
            self.assertEqual(service.state["status"], "off")

    def test_two_players_keep_their_own_lyrics(self):
        from core import lyrics
        config = unittest.mock.Mock()
        config.get = lambda key, default=None: default
        with tempfile.TemporaryDirectory() as folder:
            cache = lyrics.LyricsCache(Path(folder))
            first = {"title": "Flügel", "artist": "Sido", "duration": 172, "app": "Spotify.exe"}
            second = {"title": "It's Finally Time", "artist": "Jambrie", "duration": 150, "app": "chrome"}
            cache.put(lyrics.song_key("Flügel", "Sido", 172), lyrics.Lyrics([(1.0, "Sido")], True))
            cache.put(lyrics.song_key("It's Finally Time", "Jambrie", 150), lyrics.Lyrics([(1.0, "Jambrie")], True))
            service = lyrics.LyricsService(config, cache)
            service.follow(second)  # Windows nennt Jambrie „aktuell“
            self.assertEqual(service.request(first)["lyrics"].lines, [(1.0, "Sido")])
            self.assertEqual(service.state_for(second)["lyrics"].lines, [(1.0, "Jambrie")])
            self.assertEqual(service.state["key"], lyrics.song_key("It's Finally Time", "Jambrie", 150))

    def test_card_shows_lyrics_of_its_own_app_after_a_swap(self):
        from core import lyrics
        ctx = ResetContext()
        with tempfile.TemporaryDirectory() as folder:
            ctx.lyrics.cache = lyrics.LyricsCache(Path(folder))
            ctx.lyrics.cache.put(lyrics.song_key("Flügel", "Sido", 172), lyrics.Lyrics([(1.0, "Sido")], True))
            ctx.lyrics.follow({"title": "Other", "artist": "X", "duration": 150, "app": "chrome"})  # andere App aktuell
            window = QWidget()
            window.show()  # Popup offen: so baut der Tausch die Karten neu
            card = one_player.PlayerCard(ctx, "waves", parent=window)
            card.set_session({"title": "Flügel", "artist": "Sido", "duration": 172, "position": 10, "playing": True,
                              "read_at": time.monotonic(), "app": "Spotify.exe"})
            self.assertTrue(card.lyrics.available)
            self.assertFalse(card.lyrics.isHidden())
            window.close()

    def test_lyrics_mode_follows_widget_height(self):
        from ui.widgets.media import lyrics_mode
        self.assertEqual([lyrics_mode(h) for h in (0, 200, 300, 500)], ["lines", "line", "lines", "full"])

    def test_view_highlights_the_sung_line(self):
        from core.lyrics import Lyrics, song_key
        from ui.lyrics_view import LyricsView
        ctx = ResetContext()
        view = LyricsView(ctx, "full")
        view.resize(300, 300)
        view.set_media({"title": "Song", "artist": "Band", "duration": 200, "position": 12.0, "playing": False,
                        "read_at": time.monotonic(), "app": "x"})
        view.set_state({"key": song_key("Song", "Band", 200), "status": "found",
                        "lyrics": Lyrics([(8.0, "a"), (11.0, "b"), (14.0, "c")], True)})
        self.assertTrue(view.available)
        view.show()
        view._frame()
        self.assertEqual(view._current, 1)
        view.close()


class KeyStack(unittest.TestCase):
    def test_texts_of_shortcuts(self):
        from extensions.keystack_core import MOD_CONTROL, MOD_SHIFT, combo_text, steps_text
        self.assertEqual(combo_text([MOD_CONTROL | MOD_SHIFT, ord("M")]), "Strg+Umschalt+M")
        self.assertEqual(steps_text([[MOD_CONTROL, ord("M")], [0, ord("P")]]), "Strg+M  →  P")

    def test_import_replaces_bindings_and_merges_settings(self):
        from extensions.keystack_core import DEFAULT_SETTINGS, import_keystack, merge_config
        current = merge_config(None)
        self.assertTrue(current["bindings"])  # ab Werk Beispiele
        self.assertTrue(all(b["id"] for b in current["bindings"]))
        data = {"settings": {"toast_ms": 3000, "start_hidden": True, "unbekannt": 1},
                "bindings": [{"name": "A", "steps": [[2, 65]], "type": "url", "url": "x.de"}, {"kaputt": True}]}
        merged = import_keystack(data, current)
        self.assertEqual([b["name"] for b in merged["bindings"]], ["A"])
        self.assertTrue(merged["bindings"][0]["id"])
        self.assertEqual(merged["settings"]["toast_ms"], 3000)
        self.assertEqual(set(merged["settings"]), set(DEFAULT_SETTINGS))  # Fremdes fällt weg
        only_settings = import_keystack({"settings": {"toast": False}}, current)
        self.assertEqual(only_settings["bindings"], current["bindings"])
        self.assertFalse(only_settings["settings"]["toast"])

    def test_extension_is_registered_off_and_window_saves_to_config(self):
        ctx = ResetContext()
        extension = ctx.extensions.items["keystack"]
        self.assertFalse(ctx.extensions.enabled("keystack"))
        self.assertFalse(extension.running)
        extension.open_window()
        try:
            self.assertTrue(ctx.extensions.enabled("keystack"))
            service = extension.service
            self.assertIsNotNone(service.window)
            panel = service.panel
            self.assertEqual(panel.table.rowCount(), len(service.cfg["bindings"]))
            service.cfg["bindings"].append({"id": "neu", "name": "Neu", "enabled": True, "steps": [[2, 66]],
                                            "type": "url", "url": "example.org"})
            service.apply()
            self.assertIn("neu", [b["id"] for b in ctx.config.get("extensions.keystack")["bindings"]])
            panel.s_pos.setCurrentIndex(panel.s_pos.findData("oben rechts"))
            self.assertEqual(ctx.config.get("extensions.keystack")["settings"]["toast_pos"], "oben rechts")
        finally:
            ctx.extensions.set_enabled("keystack", False)
        self.assertFalse(extension.running)


class UiScale(unittest.TestCase):
    def test_scale_is_read_before_qt_and_clamped(self):
        from config.config_manager import read_ui_scale
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            self.assertEqual(read_ui_scale(path), 100)  # keine Datei
            for stored, expected in ((125, 125), (300, 200), (50, 75), ("kaputt", 100)):
                path.write_text(json.dumps({"ui_scale": stored}), encoding="utf-8")
                self.assertEqual(read_ui_scale(path), expected)
            path.write_text("[1, 2]", encoding="utf-8")
            self.assertEqual(read_ui_scale(path), 100)

    def test_environment_gets_qt_factor(self):
        environ = {}
        popwin_main.apply_ui_scale(environ, 100)
        self.assertEqual(environ, {})
        popwin_main.apply_ui_scale(environ, 125)
        self.assertEqual(environ["QT_SCALE_FACTOR"], "1.25")
        environ = {"QT_SCALE_FACTOR": "2"}
        popwin_main.apply_ui_scale(environ, 150)
        self.assertEqual(environ["QT_SCALE_FACTOR"], "2")  # von außen gesetzt: bleibt

    def test_display_page_sets_scale(self):
        ctx = ResetContext()
        self.assertEqual(ctx.config.get("ui_scale"), 100)
        spins = [spin for spin in ctx.settings.findChildren(QSpinBox) if spin.suffix() == " %"
                 and spin.minimum() == 75 and spin.maximum() == 200]
        self.assertEqual(len(spins), 1)
        self.assertEqual(spins[0].singleStep(), 5)
        spins[0].setValue(150)
        self.assertEqual(ctx.config.get("ui_scale"), 150)
        ctx.config.set("ui_scale", 100)


class TrashEmpty(unittest.TestCase):
    def test_emptying_keeps_taskbar_buttons_plain_widgets(self):
        """winId() auf einem Knopf macht alle Teile der Taskbar zu Windows-Unterfenstern; die Indikator-Ebene schluckt
        dann jeden Klick. Besitzer der Abfrage ist deshalb die Taskbar selbst."""
        from PySide6.QtGui import QContextMenuEvent
        from ui import taskbar
        ctx = ResetContext()
        dock = taskbar.Dock(ctx, QGuiApplication.primaryScreen(), "bottom")
        dock.show()
        menus = []

        def menu(*_args):
            menus.append(QMenu())
            return menus[-1]
        with unittest.mock.patch.object(taskbar.win_api, "recycle_bin_info", return_value=(3, 100)), \
                unittest.mock.patch.object(taskbar.win_api, "empty_recycle_bin") as empty, \
                unittest.mock.patch.object(taskbar, "themed_menu", side_effect=menu):
            dock.trash.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(2, 2)))
            menus[-1].actions()[-1].trigger()  # „Papierkorb leeren“
        empty.assert_called_once_with(int(dock.winId()))
        native = [w for w in dock.findChildren(QWidget) if w.testAttribute(Qt.WidgetAttribute.WA_NativeWindow)]
        self.assertEqual(native, [])
        dock.hide()


class OverloadHint(unittest.TestCase):
    def test_watch_waits_holds_and_cools_down(self):
        from core.perf_watch import OverloadWatch
        watch = OverloadWatch(threshold=90, hold_s=30, cooldown_s=1800)
        self.assertIsNone(watch.feed(0, 50, 50))
        self.assertIsNone(watch.feed(1, 95, 50))
        self.assertIsNone(watch.feed(30, 95, 50))  # erst 29 s
        self.assertEqual(watch.feed(31, 95, 50), "cpu")
        self.assertIsNone(watch.feed(40, 95, 50))
        self.assertIsNone(watch.feed(100, 95, 50))  # Pause von 30 Minuten
        self.assertIsNone(watch.feed(2000, 40, 96))
        self.assertIsNone(watch.feed(2010, 40, 96, quiet=True))  # Spiel im Vollbild: zählt neu
        self.assertIsNone(watch.feed(2020, 40, 96))
        self.assertEqual(watch.feed(2051, 40, 96), "ram")

    def test_windows_and_popwin_are_protected(self):
        from core import perf_watch
        for name in ("svchost.exe", "DWM.exe", "explorer.exe", "pythonw.exe", ""):
            self.assertTrue(perf_watch.is_protected(name), name)
        self.assertFalse(perf_watch.is_protected("chrome.exe"))
        with unittest.mock.patch.object(perf_watch, "_processes") as found:
            self.assertEqual(perf_watch.terminate("svchost.exe"), 0)
            self.assertEqual(perf_watch.lower_priority("explorer.exe"), 0)
        found.assert_not_called()
        prompt = perf_watch.analysis_prompt(97, 60, [("chrome.exe", 55, 12.5, "C:/chrome.exe"), ("svchost.exe", 9, 1, "")])
        self.assertIn("chrome.exe (C:/chrome.exe): CPU 55 %", prompt)
        self.assertIn("svchost.exe: CPU 9 %, RAM 1.0 % [Teil von Windows oder PopWin]", prompt)

    def test_hint_appears_after_long_load(self):
        ctx = ResetContext()
        ctx.overload = __import__("core.perf_watch", fromlist=["x"]).OverloadWatch(hold_s=0)
        with unittest.mock.patch.object(ctx.perf_hint, "show_overload") as shown:
            ctx.config.set("performance.overload_hint", False)
            ctx._watch_load({"cpu": 99, "ram": 10})
            ctx._watch_load({"cpu": 99, "ram": 10})
            shown.assert_not_called()
            ctx.config.set("performance.overload_hint", True)
            ctx._watch_load({"cpu": 99, "ram": 10})
            ctx._watch_load({"cpu": 99, "ram": 10})
            shown.assert_called_once_with("cpu", 99.0)
        ctx.perf_hint.show_overload("ram", 93)
        self.assertIn("93", ctx.perf_hint.detail.text())
        ctx.perf_hint.dismiss()

    def test_check_window_lists_consumers_and_asks_ai(self):
        from ui.perf_check import PerfCheckWindow
        ctx = ResetContext()
        window = PerfCheckWindow(ctx)
        consumers = [("chrome.exe", 60.0, 20.0, "C:/chrome.exe"), ("svchost.exe", 5.0, 1.0, "")]
        with unittest.mock.patch.object(ctx.config, "api_key", return_value=""):
            window._measured(95.0, 70.0, consumers)
        self.assertEqual(window.table.rowCount(), 2)
        protected = window.table.cellWidget(1, 3).findChildren(QPushButton)
        self.assertTrue(all(not button.isEnabled() for button in protected))
        self.assertTrue(all(b.isEnabled() for b in window.table.cellWidget(0, 3).findChildren(QPushButton)))
        self.assertIn("API", window.analysis.text())
        with unittest.mock.patch.object(ctx.config, "api_key", return_value="k"), \
                unittest.mock.patch("core.gemini_client.generate", return_value=("- Chrome braucht viel.", "m")) as ask:
            window._measured(95.0, 70.0, consumers)
            for worker in list(window._workers):
                worker.wait(3000)
            QApplication.processEvents()
        self.assertIn("chrome.exe", ask.call_args.args[2])
        self.assertEqual(window.analysis.text(), "- Chrome braucht viel.")
        window.close()


class MusicHistoryViewTests(unittest.TestCase):
    def test_period_start_und_signal(self):
        import tempfile
        from datetime import datetime
        from pathlib import Path
        from core import music_history as mh
        now = datetime(2026, 12, 9, 15, 30)  # ein Mittwoch
        self.assertEqual(datetime.fromtimestamp(mh.period_start("today", now)), datetime(2026, 12, 9))
        self.assertEqual(datetime.fromtimestamp(mh.period_start("week", now)), datetime(2026, 12, 7))
        self.assertEqual(datetime.fromtimestamp(mh.period_start("month", now)), datetime(2026, 12, 1))
        path = Path(tempfile.mkdtemp()) / "m.db"
        history = mh.MusicHistory(path=path)
        saved = []
        history.saved.connect(lambda: saved.append(1))
        history._store(mh.Play(1000.0, "Titel", "Künstler", "app", 120.0))
        self.assertEqual(len(saved), 1)
        history.clear()
        self.assertEqual((len(saved), mh.load(0, path)), (2, []))


class GameLibraryTests(unittest.TestCase):
    ACF = '''"AppState"
{
\t"appid"\t\t"620"
\t"name"\t\t"Portal 2"
\t"StateFlags"\t\t"4"
\t"installdir"\t\t"Portal 2"
}'''

    def test_vdf_und_steam(self):
        from core import game_library as gl
        game = gl.parse_steam_manifest(self.ACF, Path("D:/lib/steamapps"))
        self.assertEqual((game.id, game.name, game.launch), ("steam:620", "Portal 2", "steam://rungameid/620"))
        self.assertIsNone(gl.parse_steam_manifest(self.ACF.replace("620", "228980"), Path("x")))
        self.assertIsNone(gl.parse_steam_manifest(self.ACF.replace('"4"', '"1026"'), Path("x")))
        vdf = gl.parse_vdf('"libraryfolders" { "0" { "path" "D:\\\\Spiele" } "1" "E:\\\\Alt" }')
        dirs = gl.steam_library_dirs(vdf, Path("C:/Steam"))
        self.assertEqual(len(dirs), 3)

    def test_steam_cover_layouts(self):
        from core import game_library as gl
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "appcache" / "librarycache"
            (cache / "7" / "abc").mkdir(parents=True)
            (cache / "7" / "abc" / "library_600x900.jpg").write_bytes(b"x")
            (cache / "5_library_600x900.jpg").write_bytes(b"x")
            self.assertTrue(gl.steam_cover(Path(tmp), "7").endswith("library_600x900.jpg"))
            self.assertTrue(gl.steam_cover(Path(tmp), "5").endswith("5_library_600x900.jpg"))
            self.assertEqual(gl.steam_cover(Path(tmp), "9"), "")

    def test_epic_gog_manuell_sortierung(self):
        from core import game_library as gl
        epic = gl.parse_epic_item(json.dumps({"AppName": "Fortnite", "DisplayName": "Fortnite", "CatalogNamespace": "fn",
                                              "CatalogItemId": "c1", "AppCategories": ["public", "games"]}))
        self.assertEqual(epic.launch, "com.epicgames.launcher://apps/fn%3Ac1%3AFortnite?action=launch&silent=true")
        self.assertIsNone(gl.parse_epic_item(json.dumps({"AppName": "a", "DisplayName": "A", "AppCategories": ["applications"]})))
        gog = gl.gog_game("1", {"gameName": "Witcher", "path": "C:\\\\GOG\\\\W", "exe": "w.exe"})
        games = gl.merge_games([gog, epic], [{"name": "Zelda", "exe": "C:\\\\x\\\\Zelda.exe"}])
        self.assertEqual([g.name for g in games], ["Fortnite", "Witcher", "Zelda"])
        stats = gl.record_start({}, "gog:1", 100.0)
        self.assertEqual(stats["gog:1"]["launches"], 1)
        self.assertEqual(stats["gog:1"]["seconds"], 0)
        self.assertEqual(gl.sort_games(games, "recent", stats)[0].name, "Witcher")
        self.assertEqual(gl.visible(games, {"gog:1"}, "o")[0].name, "Fortnite")


class FpsOverlayLogic(unittest.TestCase):
    """FPS-Overlay: CSV von PresentMon lesen und FPS, 1 % Low und Frametime rechnen (core/fps_monitor.py)."""

    def test_fps_frametime_and_low(self):
        from core import fps_monitor
        times = [10.0] * 99 + [50.0]
        self.assertAlmostEqual(fps_monitor.fps_of(times), 96.0)  # letzte Sekunde: 95 x 10 ms + 50 ms
        self.assertAlmostEqual(fps_monitor.frametime_of([20.0] * 100), 20.0)
        self.assertAlmostEqual(fps_monitor.one_percent_low(times), 20.0)  # langsamstes Hundertstel: der eine 50-ms-Frame
        self.assertIsNone(fps_monitor.fps_of([]))
        self.assertIsNone(fps_monitor.one_percent_low([]))
        self.assertEqual(fps_monitor.recent([600.0, 600.0, 600.0], 1000.0), [600.0, 600.0])

    def test_csv_v1_and_v2(self):
        from core import fps_monitor
        v1 = fps_monitor.parse_header("Application,ProcessID,SwapChainAddress,Runtime,msBetweenPresents\n")
        v2 = fps_monitor.parse_header("Application,ProcessID,SwapChainAddress,PresentRuntime,MsBetweenPresents")
        self.assertIsNotNone(v1)
        self.assertEqual(v1["msbetweenpresents"], v2["msbetweenpresents"])
        self.assertIsNone(fps_monitor.parse_header("warning: PresentMon requires elevated privilege"))
        self.assertEqual(fps_monitor.parse_row("game.exe,42,0x1A,DXGI,6.94\n", v1), ("0x1A", 6.94))
        self.assertIsNone(fps_monitor.parse_row("game.exe,42,0x1A,DXGI,NA", v1))
        self.assertIsNone(fps_monitor.parse_row("game.exe,42,0x1A,DXGI,9000", v1))  # Pause, kein Frame
        self.assertIsNone(fps_monitor.parse_row("my,game.exe,42,0x1A,DXGI,6.94", v1))

    def test_main_swapchain_wins(self):
        from core import fps_monitor
        frames = [("0x1", 10.0)] * 200 + [("0x2", 500.0)] * 5
        self.assertEqual(fps_monitor.main_chain(frames), "0x1")
        self.assertAlmostEqual(fps_monitor.summary(frames)["fps"], 100.0)

    def test_command_cleans_up_sessions(self):
        from core import fps_monitor
        args = fps_monitor.command("PresentMon.exe", 1234)
        for flag in ("--output_stdout", "--stop_existing_session", "--terminate_on_proc_exit", "--v1_metrics"):
            self.assertIn(flag, args)
        self.assertEqual(args[args.index("--process_id") + 1], "1234")
        self.assertEqual(args[args.index("--session_name") + 1], fps_monitor.SESSION)
        self.assertTrue(fps_monitor.rights_problem(["error: failed to start trace session: access denied."]))
        self.assertFalse(fps_monitor.rights_problem(["warning: PresentMon requires elevated privilege"]))
        self.assertEqual(len(fps_monitor.PRESENTMON_SHA256), 64)
        self.assertEqual(fps_monitor.grant_arguments("Leistungsprotokollbenutzer", "PC\\Michi"),
                         'localgroup "Leistungsprotokollbenutzer" "PC\\Michi" /add')

    def test_monitor_without_presentmon(self):
        from core import fps_monitor
        monitor = fps_monitor.FpsMonitor(finder=lambda: None)
        monitor.start(4321)
        monitor._thread.join(5)
        self.assertEqual(monitor.snapshot()["state"], "missing")
        self.assertIsNone(monitor.snapshot()["fps"])
        monitor.stop()

    def test_overlay_rows(self):
        from ui.fps_overlay import format_values
        rows = format_values({"fps": 143.6, "low": 88.2, "frametime": 6.96, "cpu": 12, "gpu": None, "ram": 55.5,
                              "state": "running"}, {})
        self.assertEqual(rows, [("FPS", "144"), ("1 % Low", "88"), ("Frametime", "7,0 ms"), ("CPU", "12 %"),
                                ("GPU", "–"), ("RAM", "56 %")])
        rows = format_values({"cpu": 1, "gpu": 2, "ram": 3, "state": "no_rights"}, {"ram": False})
        self.assertEqual(rows[0][0], "FPS: Freigabe fehlt")
        self.assertEqual([name for name, _value in rows[1:]], ["CPU", "GPU"])
        self.assertIn("fps_overlay", __import__("core.shortcuts", fromlist=["ACTIONS"]).ACTIONS)
        self.assertFalse(DEFAULTS["fps_overlay"]["enabled"])


class AiProviderTests(unittest.TestCase):
    """Weitere KI-Anbieter (core/ai_providers.py): Verlauf übersetzen, Streams lesen, Fehler einordnen."""

    @staticmethod
    def _history():
        from google.genai import types
        return [
            types.Content(role="user", parts=[types.Part(text="Wie spät ist es?")]),
            types.Content(role="model", parts=[types.Part(text="Ich schaue nach."), types.Part(
                function_call=types.FunctionCall(name="look_at_screen", args={}))]),
            types.Content(role="user", parts=[types.Part(function_response=types.FunctionResponse(
                name="look_at_screen", response={"ok": True, "result": "Foto"})),
                types.Part.from_bytes(data=b"\xff\xd8jpeg", mime_type="image/jpeg")]),
            types.Content(role="model", parts=[types.Part(text="Es ist 12 Uhr.")]),
        ]

    @staticmethod
    def _fake(lines):
        class Response:
            def __enter__(self):
                return iter(line.encode() for line in lines)

            def __exit__(self, *args):
                return False
        return lambda *args, **kwargs: Response()

    def test_anthropic_history_pairs_tool_calls(self):
        from core import ai_providers
        messages = ai_providers.to_anthropic(self._history())
        self.assertEqual([m["role"] for m in messages], ["user", "assistant", "user", "assistant"])
        call = messages[1]["content"][1]
        result = messages[2]["content"][0]
        self.assertEqual(call["type"], "tool_use")
        self.assertEqual(result["type"], "tool_result")
        self.assertEqual(result["tool_use_id"], call["id"])
        self.assertEqual(messages[2]["content"][1]["type"], "image")

    def test_chat_and_responses_history(self):
        from core import ai_providers
        openrouter, perplexity = ai_providers.provider("openrouter"), ai_providers.provider("perplexity")
        chat = ai_providers.to_chat(self._history(), "System", openrouter)
        self.assertEqual([m["role"] for m in chat], ["system", "user", "assistant", "tool", "user", "assistant"])
        self.assertEqual(chat[3]["tool_call_id"], chat[2]["tool_calls"][0]["id"])
        plain = ai_providers.to_chat(self._history(), "System", perplexity)  # ohne Werkzeuge: nur Text, abwechselnd
        self.assertEqual([m["role"] for m in plain], ["system", "user", "assistant"])
        self.assertIn("Es ist 12 Uhr.", plain[-1]["content"])
        items = ai_providers.to_responses(self._history())
        kinds = [item.get("type") or item["role"] for item in items]
        self.assertEqual(kinds, ["user", "assistant", "function_call", "function_call_output", "user", "assistant"])
        self.assertEqual(items[3]["call_id"], items[2]["call_id"])

    def test_tool_schema_lowercase(self):
        from core import ai_providers
        specs = ai_providers.tool_specs([{"function_declarations": [{"name": "t", "description": "d", "parameters": {
            "type": "OBJECT", "properties": {"x": {"type": "STRING"}}, "required": ["x"]}}, {"name": "u", "description": ""}]}])
        self.assertEqual(specs[0]["parameters"]["properties"]["x"]["type"], "string")
        self.assertEqual(specs[1]["parameters"], {"type": "object", "properties": {}})

    def test_anthropic_stream_text_and_tool(self):
        from core import ai_providers
        lines = [
            "event: content_block_start", 'data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}', "",
            'data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"Hallo"}}', "",
            'data: {"type":"content_block_start","index":1,"content_block":{"type":"tool_use","id":"toolu_1","name":"list_windows","input":{}}}', "",
            'data: {"type":"content_block_delta","index":1,"delta":{"type":"input_json_delta","partial_json":"{\\"a\\": "}}', "",
            'data: {"type":"content_block_delta","index":1,"delta":{"type":"input_json_delta","partial_json":"1}"}}', "",
            'data: {"type":"message_delta","delta":{"stop_reason":"tool_use"}}', "",
        ]
        seen = []
        with unittest.mock.patch.object(ai_providers, "_post", self._fake(lines)):
            reply = ai_providers.stream_anthropic(ai_providers.provider("anthropic"), "k", "claude-opus-5-5", "S", [], [],
                                                  seen.append, lambda: False)
        self.assertEqual(reply.text, "Hallo")
        self.assertEqual(seen, ["Hallo"])
        self.assertEqual((reply.calls[0].id, reply.calls[0].name, reply.calls[0].args), ("toolu_1", "list_windows", {"a": 1}))
        self.assertEqual(reply.native[0]["content"][1]["input"], {"a": 1})

    def test_chat_and_responses_streams(self):
        from core import ai_providers
        chat = ['data: {"choices":[{"delta":{"content":"Hi"}}]}', "",
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"name":"list_windows","arguments":"{"}}]}}]}', "",
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"}"}}]},"finish_reason":"tool_calls"}]}', "",
                "data: [DONE]", ""]
        with unittest.mock.patch.object(ai_providers, "_post", self._fake(chat)):
            reply = ai_providers.stream_chat(ai_providers.provider("mistral"), "k", "m", [], [], lambda _t: None, lambda: False)
        self.assertEqual((reply.text, reply.calls[0].id, reply.calls[0].args), ("Hi", "c1", {}))
        responses = ['event: response.output_text.delta', 'data: {"type":"response.output_text.delta","delta":"Moin"}', "",
                     'data: {"type":"response.output_item.done","item":{"type":"function_call","call_id":"f1","name":"x","arguments":"{\\"q\\":2}"}}', "",
                     'data: {"type":"response.completed"}', ""]
        with unittest.mock.patch.object(ai_providers, "_post", self._fake(responses)):
            reply = ai_providers.stream_responses(ai_providers.provider("openai"), "k", "m", "S", [], [], lambda _t: None,
                                                  lambda: False)
        self.assertEqual((reply.text, reply.calls[0].args), ("Moin", {"q": 2}))
        self.assertEqual(reply.native[0], {"role": "assistant", "content": "Moin"})

    def test_errors_and_model_chain(self):
        from core import ai_providers
        from core.gemini_client import friendly_error, should_try_next
        p = ai_providers.provider("openai")
        bad = ai_providers._http_error(p, 401, '{"error": {"message": "Incorrect API key"}}')
        self.assertTrue(bad.bad_key)
        self.assertFalse(should_try_next(bad))
        self.assertIn("API-Key ist ungültig", friendly_error(bad))
        self.assertTrue(should_try_next(ai_providers._http_error(p, 404, '{"error": {"message": "model not found"}}')))
        tried = []

        def one_shot(_p, _key, model, *_args):
            tried.append(model)
            if model == "weg":
                raise ai_providers._http_error(p, 404, "{}")
            return "ok"
        with unittest.mock.patch.object(ai_providers, "_one_shot", one_shot):
            self.assertEqual(ai_providers.generate(p, "k", ["weg", "da"], "Frage", "S"), ("ok", "da"))
        self.assertEqual(tried, ["weg", "da"])

    def test_settings_choose_provider_and_models(self):
        from core import ai_providers
        values = {"ai.search_provider": "anthropic", "ai.models.anthropic.search": "claude-haiku-5-5, x",
                  "launcher.search_models": "gemini-a,gemini-b"}

        class Config:
            def get(self, path, default=None):
                return values.get(path, default)

            def api_key(self, user):
                return {"anthropic_api_key": "sk"}.get(user, "")
        provider, key, models = ai_providers.search_setup(Config())
        self.assertEqual((provider.name, key, models), ("Claude", "sk", ["claude-haiku-5-5", "x"]))
        self.assertEqual(ai_providers.repair_setup(Config())[2], ["claude-haiku-5-5", "x"])  # PopWin-Kette des Anbieters
        values["ai.search_provider"] = "unbekannt"
        self.assertEqual(ai_providers.search_setup(Config())[2], ["gemini-a", "gemini-b"])
        values["launcher.repair_models"] = "gemini-r"
        self.assertEqual(ai_providers.repair_setup(Config())[2], ["gemini-r"])  # Gemini behält die eigene Reparatur-Kette



class RustCoreTests(unittest.TestCase):
    """Rust-Core (core/native.py): Fallback auf Python und die Anbindung in win_api und shell_hooks, mit einem
    nachgebauten Rust-Modul. Das echte Modul testet native/ selbst (cargo test)."""

    def setUp(self):
        from core import native
        self.native = native
        self._saved = (native._module, native._load_error, native._active)

    def tearDown(self):
        self.native._module, self.native._load_error, self.native._active = self._saved

    def fake(self, candidates=(), windows=()):
        module = types.SimpleNamespace(__version__="9.9", fullscreen_candidates=lambda own: list(candidates),
                                       task_windows=lambda: list(windows))
        self.native._module, self.native._load_error, self.native._active = module, "", True
        return module

    def test_missing_module_falls_back_to_python(self):
        self.native._module, self.native._load_error = None, "No module named popwin_native"
        self.assertFalse(self.native.activate(True))
        self.assertIsNone(self.native.module())
        self.assertEqual(self.native.engine(), "Python")

    def test_switch_off_keeps_python(self):
        self.fake()
        self.assertFalse(self.native.activate(False))
        self.assertIsNone(self.native.module())

    def test_top_windows_from_rust_candidates(self):
        left, right = (0, 0, 1920, 1080), (1920, 0, 3840, 1080)
        game = (1920, 0, 3840, 1080)
        self.fake([(11, 500, game, False, "UnityWndClass"), (12, 501, (0, 0, 800, 600), False, "Notepad"),
                   (13, 502, (0, 0, 1920, 1080), False, "Chrome")])
        with unittest.mock.patch.object(win_api.user32, "GetForegroundWindow", return_value=0), \
                unittest.mock.patch.object(win_api, "_screen_tool_pid", return_value=False):
            result = UNSTUBBED["top_windows"]([left, right])
        self.assertEqual(result[right], (11, True))
        self.assertEqual(result[left], (12, False))  # oberstes Fenster links ist das kleine, nicht das große darunter

    def test_rust_candidates_skip_screen_tool(self):
        monitor = (0, 0, 1920, 1080)
        self.fake([(21, 600, monitor, False, "Snip"), (22, 601, monitor, False, "Game")])
        with unittest.mock.patch.object(win_api.user32, "GetForegroundWindow", return_value=0), \
                unittest.mock.patch.object(win_api, "_screen_tool_pid", side_effect=lambda pid: pid == 600):
            self.assertEqual(win_api.fullscreen_window(monitor), 22)
            self.assertEqual(win_api.fullscreen_windows(monitor), [22])

    def test_list_windows_uses_rust_titles(self):
        self.fake(windows=[(31, 700, "Rust-Titel")])
        with unittest.mock.patch.object(win_api, "_real_exe", return_value=r"C:\\x\\app.exe"), \
                unittest.mock.patch.object(win_api, "_cached_app_id", return_value=""), \
                unittest.mock.patch.object(win_api, "window_title", side_effect=AssertionError("Titel kommt aus Rust")):
            windows = win_api.list_windows()
        self.assertEqual([(w.hwnd, w.pid, w.title) for w in windows], [(31, 700, "Rust-Titel")])

    def test_native_events_become_signals(self):
        from core.shell_hooks import ShellHooks
        hooks = ShellHooks("alt+space", True, True, True)
        seen = []
        hooks.desktop_right_click.connect(lambda: seen.append("menu"))
        hooks.launcher_requested.connect(lambda: seen.append("launcher"))
        hooks.win_key_tapped.connect(lambda: seen.append("win"))
        for event in (1, 2, 3, 99):
            hooks._on_native_event(event)
        self.assertEqual(seen, ["menu", "launcher", "win"])

    def test_native_hooks_get_pause(self):
        from core.shell_hooks import ShellHooks
        hooks = ShellHooks("alt+space", True, False, False)
        hooks._native = unittest.mock.Mock()
        hooks.pause_mouse(True)
        hooks._native.pause_mouse.assert_called_once_with(True)


if __name__ == "__main__":
    if "--list-classes" in sys.argv:  # für tests/find_crash.py: Klassen in der Reihenfolge der ganzen Reihe
        loader = unittest.defaultTestLoader
        for suite in loader.loadTestsFromModule(sys.modules[__name__]):
            tests = list(suite)
            if tests:
                print(type(tests[0]).__name__)
        sys.exit(0)
    if "--list-tests" in sys.argv:  # für tests/find_crash.py: die Tests einer Klasse, in ihrer Reihenfolge
        wanted = sys.argv[sys.argv.index("--list-tests") + 1]
        for name in unittest.defaultTestLoader.getTestCaseNames(getattr(sys.modules[__name__], wanted)):
            print(f"{wanted}.{name}")
        sys.exit(0)
    result = unittest.main(exit=False).result
    release_contexts()  # sauber abbauen, bevor Python die Fenster in beliebiger Reihenfolge wegräumt
    sys.exit(0 if result.wasSuccessful() else 1)
