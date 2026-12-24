"""PopWin - Entry-Point, App-Initialisierung und Safe-Exit."""
from __future__ import annotations

from core import start_guard

if __name__ == "__main__":
    start_guard.begin()  # vor allem anderen: Startet PopWin nach einem Paket-Import nicht, wird der zurückgenommen

from core.dev import open_dev_window  # [Antigravity]

import atexit
import ctypes
import logging
import logging.handlers
import os
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
if __name__ == "__main__":
    # Installiert ist alles eine PopWin.exe: Die Apps dürfen PopWin selbst nicht mitstarten.
    from core.paths import app_from_arguments
    _app, _arguments = app_from_arguments(sys.argv[1:])
    # Importierte Pakete der EXE zuerst laden (core/overlay.py), vor allen anderen PopWin-Modulen.
    from core import overlay as _overlay
    _overlay.install(guard=_app == "main")
    if _app == "main" and _overlay.run_newer_main(__file__):
        sys.exit(0)
    if _app != "main":
        import importlib
        sys.argv = sys.argv[:1] + _arguments
        _module = {"explorer": "explorer.app", "editor": "editor.app", "terminal": "terminal.app",
                   "studio": "studio.app", "wallpaper": "wallpaper.app", "cleanup": "core.cleanup", "stream": "stream.app", "watchdog": "core.taskbar_watchdog",
                   "nova_tool": "core.nova_tool_runner", "tts_for_windows": "tts.app"}[_app]  # [Antigravity]
        sys.exit(importlib.import_module(_module).main())

# Muss vor Qt im Hauptthread geladen werden: comtypes meldet COM beim Beenden im Hauptthread ab.
# Beim ersten Import in einem Hintergrund-Thread entzieht das Qt die COM-Initialisierung -> Absturz.
import comtypes  # noqa: E402,F401
import shiboken6  # noqa: E402
from PySide6.QtCore import QObject, QTimer, QtMsgType, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QCursor, QFont, QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from config.config_manager import DEFAULT_DEBOUNCE_MS, ConfigManager  # noqa: E402
from core import hardware, i18n, native, net_stats, paths, wallpapers, win_api, windows_pins  # noqa: E402
from core.clip_history import ClipHistory, is_secret  # noqa: E402
from core.quick_answers import FileIndex  # noqa: E402
from core.music_history import MusicHistory  # noqa: E402
from core import new_features  # noqa: E402
from core.game_library import GameLibrary  # noqa: E402
from core.window_placer import WindowPlacer  # noqa: E402
from core.profile_manager import ProfileManager  # noqa: E402
from core import shortcuts  # noqa: E402
from core.diagnostics import SESSION_MARK, DiagnosticHub  # noqa: E402
from core.fullscreen import FullscreenWatch  # noqa: E402
from ui.error_hint import ErrorHint  # noqa: E402
from core.schedule import mode_for, parse_clock  # noqa: E402
from config import config_manager  # noqa: E402
from core.version import VERSION  # noqa: E402
from core.paths import DATA_DIR, LOG_DIR, app_command, app_shortcut  # noqa: E402
from core.app_index import AppIndex  # noqa: E402
from core.media_controller import MediaController  # noqa: E402
from core.lyrics import LyricsService  # noqa: E402
from core.process_trim import ProcessTrimmer  # noqa: E402
from core.monitor_manager import MonitorManager, native_rect, screen_key  # noqa: E402
from core.nova.session import Nova  # noqa: E402
from ui.nova.panel import NovaPanel  # noqa: E402
from core.quick_settings import FocusTimer  # noqa: E402
from core.shell_hooks import ShellHooks  # noqa: E402
from core.system_status import SystemStatus  # noqa: E402
from core.theme_manager import ThemeManager  # noqa: E402
from ui.animation import animation_duration  # noqa: E402
from ui import base  # noqa: E402
from ui.base import ForegroundWatch  # noqa: E402
from ui.context_menu import ContextMenu  # noqa: E402
from ui.desktop_groups import DesktopGroups  # noqa: E402
from ui.search_launcher import SearchLauncher  # noqa: E402
from core.notifications import NotificationWatcher  # noqa: E402
from core.task_progress import TaskProgressWatcher  # noqa: E402
from extensions import ExtensionManager  # noqa: E402
from ui.notification_panel import NotificationPanel  # noqa: E402
from ui.calendar_panel import CalendarPanel  # noqa: E402
from ui.settings_window import SettingsWindow  # noqa: E402
from ui.update_dialog import UpdateDialog  # noqa: E402
from core.updater import UpdateChecker  # noqa: E402
from ui.start_menu import StartMenu  # noqa: E402
from ui.task_panel import TaskController  # noqa: E402
from ui.task_preview import TaskPreview  # noqa: E402
from ui.taskbar import Dock, merge_pins, pin_for_path  # noqa: E402
from ui.topbar import TopBar  # noqa: E402
from ui.widgets import WidgetManager  # noqa: E402
from ui import sidebar  # noqa: E402  # [Antigravity]

log = logging.getLogger("popwin")
PID_FILE = LOG_DIR / "popwin.pid"
_MUTEX_NAME = "PopWin.SingleInstance"
SESSION_RETRY_MS = 30000
WINDOW_CHANGE_DELAY_MS = 60  # Taskbar nach einem geschlossenen oder neuen Fenster sofort nachziehen
SHUTDOWN_SECONDS = 60  # so lange lässt sich „Wenn fertig, PC herunterfahren“ noch abbrechen
UPDATE_DELAY_MS = 20000  # erst wenn alles steht; die Suche fragt GitHub
TASKBAR_GUARD_FAST_MS = 250
TASKBAR_GUARD_SLOW_MS = 500  # länger lag die Windows-Taskleiste spürbar über dem Dock und fing Klicks ab
TASKBAR_GUARD_CALM_TICKS = 4
TASKBAR_GUARD_GAME_MS = 2000  # ein Vollbild-Spiel liegt ohnehin darüber
GC_SETTLE_MS = 25_000  # wenn der Start durch ist, siehe core/main_thread_gc.settle
ERROR_ALREADY_EXISTS = 183
GIL_SWITCH_S = 0.001  # siehe create_application


class PopWinApp(QObject):
    """Hält alle Teile zusammen; die Module bekommen diese Klasse als `ctx`."""

    def __init__(self, config: ConfigManager | None = None):
        super().__init__()
        self.config = config or ConfigManager(debounce_ms=DEFAULT_DEBOUNCE_MS)
        # Rust-Core (Beta): gilt für diesen Start; der Schalter wirkt nach einem Neustart (core/native.py)
        native.activate(bool(self.config.get(native.CONFIG_KEY)))
        i18n.install(QApplication.instance(), self.config.get("language"))
        self.theme = ThemeManager(self.config)
        self.monitors = MonitorManager()
        self.status = SystemStatus(self)
        self.status.check_online = lambda: self.config.get("privacy.online_check")
        self.status.want_gpu = self._wants_gpu
        self.media = MediaController(self)
        self.lyrics = LyricsService(self.config, parent=self)  # Songtext zum laufenden Song (core/lyrics.py)
        self.apps = AppIndex(self)
        self.focus = FocusTimer(self)
        self.last_media: dict | None = None
        self.bars: list = []
        self.hooks: ShellHooks | None = None
        self._game_focused = False  # ein Vollbild-Spiel hat gerade den Fokus
        self._watchdog: subprocess.Popen | None = None
        self._closed = False
        self._exiting = False
        self.restart_requested = False
        self._started = False
        self._taskbar_hidden = False
        self._windows_cache: list[win_api.WindowInfo] = []
        self.shortcut_problems: dict[str, str] = {}  # Kürzel -> warum es nicht geht (für die Einstellungsseite)
        self._shortcut_entries: list[tuple[str, str, str]] = []
        self._windows_time = 0.0
        # Ein einziger Vollbild-Wächter für alle Monitore (core/fullscreen.py); die Leisten fragen nur ihn.
        self.fullscreen = FullscreenWatch(self)
        # Gleich danach, nicht mittendrin: Der Wächter meldet sich auch, während die Leisten ihn gerade fragen.
        self.fullscreen.changed.connect(lambda _monitor, _on: QTimer.singleShot(0, self._sync_bars))
        self.fullscreen.game_focused.connect(self._game_focused_on)
        from ui.fps_overlay import FpsOverlay
        self.fps_overlay = FpsOverlay(self)  # FPS- und Leistungs-Overlay über Spielen

        self.config.set("mode", win_api.system_mode(), notify=False)
        self.media.updated.connect(self._remember_media)
        self.media.updated.connect(self.lyrics.follow)
        self.music_history = MusicHistory(lambda: self.config.get("music_history.enabled"))
        self.media.updated.connect(self.music_history.follow)
        self.status.updated.connect(self._follow_system_mode)

        # Dateisuche und Zwischenablage-Verlauf der Suche; beide bleiben leer, solange ihre Einstellung aus ist.
        self.files = FileIndex([str(Path.home() / name) for name in ("Desktop", "Documents", "Downloads", "Pictures")])
        self.clips = ClipHistory()
        QGuiApplication.clipboard().dataChanged.connect(self._remember_clip)
        self.task_preview = TaskPreview(self)
        self.tasks = TaskController(self)
        self.nova = Nova(self)
        from core import nova_brain
        from core.nova.recipes import RecipeBook
        self.recipes = RecipeBook(nova_brain.NOVA_DATA / "rezepte.json", self)
        self._recipe_keys = self.recipes.shortcuts()
        self.recipes.changed.connect(self._recipes_changed)
        self.games = GameLibrary(self)  # Spiele-Bibliothek (core/game_library.py), vor Suche und Home-Menü
        self.games_window = None
        self.launcher = SearchLauncher(self)
        self.notifications = NotificationWatcher(self)
        self.task_progress = TaskProgressWatcher(self)  # startet erst, wenn eine Taskbar Fortschritt anzeigen will
        from core.finish_watch import FinishWatcher
        self.finish = FinishWatcher(self.task_progress, time.monotonic, self)  # „Sag Bescheid, wenn’s fertig ist“
        self.finish.finished.connect(self._task_finished)
        from core.shelf import Shelf
        self.shelf = Shelf(DATA_DIR / "ablage", self)  # Ablage in der Taskbar, muss vor den Leisten da sein
        self.shelf_panel = None
        self.look_window = None
        self.clip_panel = None
        self.report_window = None
        self.notification_panel = NotificationPanel(self)
        self.calendar = CalendarPanel(self)
        self.nova_panel = NovaPanel(self)
        self.start_menu = StartMenu(self)
        self.context_menu = ContextMenu(self)
        self.widgets = WidgetManager(self)
        self.extensions = ExtensionManager(self)
        self.speed = net_stats.SpeedHistory(self)
        self.desktop_groups = DesktopGroups(self)
        self.settings = SettingsWindow(self)
        self.updates = UpdateChecker(self.config, self)
        self.update_dialog: UpdateDialog | None = None
        self.updates.found.connect(self._offer_update)

        self._hook_timer = QTimer(self, singleShot=True, interval=300)
        self._hook_timer.timeout.connect(self._restart_hooks)
        self._taskbar_guard_calm = 0
        self._taskbar_guard = QTimer(self, interval=TASKBAR_GUARD_FAST_MS)
        self._taskbar_guard.timeout.connect(self._keep_taskbar_hidden)
        self._bar_sync_timer = QTimer(self, interval=1000)
        self._bar_sync_timer.timeout.connect(self._sync_bars)
        # Geht ein Programm zu, meldet Windows das sofort; kurz gesammelt, weil oft mehrere Fenster auf einmal gehen.
        self._window_change_timer = QTimer(self, singleShot=True, interval=WINDOW_CHANGE_DELAY_MS)
        self._window_change_timer.timeout.connect(self._windows_changed)
        self._window_hook = 0

        self.wallpaper = wallpapers.WallpaperPlayer(self)
        self.placer = WindowPlacer(self)  # Fenster-Regeln und „nicht unter die Leisten“
        self.profiles = ProfileManager(self)
        # Fehler nicht still verschlucken: sammeln für die Diagnose-Seite und kurz darauf hinweisen
        self.diagnostics = DiagnosticHub(self)
        logging.getLogger().addHandler(self.diagnostics.handler)
        self.error_hint = ErrorHint(self)
        self.diagnostics.error.connect(self.error_hint.show_error)
        # Länger überlastet (CPU oder RAM): Hinweis unten rechts, Prüfung mit KI auf Klick
        from core.perf_watch import OverloadWatch
        from ui.perf_hint import PerfHint
        self.overload = OverloadWatch()
        self.perf_hint = PerfHint(self)
        self.perf_check = None
        self.status.updated.connect(self._watch_load)
        self.freeze_watch = None  # Hänger der Oberfläche finden (Diagnose), siehe core/diagnostics.FreezeWatch
        if self.config.get("diagnostics.freeze_watch", True):
            from core.diagnostics import FreezeWatch
            self.freeze_watch = FreezeWatch(paths.ROOT, self)
        # Selbstschutz: Macht eine einzelne Funktion ständig Ärger, pausiert nur sie
        from core.feature_guard import FeatureGuard
        self.guard = FeatureGuard(self.config, str(paths.ROOT), VERSION, DATA_DIR, parent=self)
        self.guard.paused.connect(self._feature_paused)
        logging.getLogger().addHandler(self.guard.handler)
        if self.freeze_watch is not None:
            self.freeze_watch.on_freeze = self.guard.on_freeze
        from core.season import SeasonPlayer
        self.season = SeasonPlayer(self)  # Schnee und Feuerwerk, eigener Prozess
        self._scheduled_mode = ""  # was die Uhr zuletzt verlangt hat; nur ein Wechsel davon schaltet um
        self._mode_timer = QTimer(self, interval=60_000)
        self._mode_timer.timeout.connect(self._follow_clock)
        self.config.changed.connect(lambda key: key.startswith("auto_mode") and self._sync_mode_clock())
        self.trimmer = ProcessTrimmer(self.config, self)
        self.config.changed.connect(self._on_config)
        self.config.changed.connect(lambda key: key == "desktop_groups.style" and self.desktop_groups.sync())
        self.config.changed.connect(lambda key: key.startswith("wallpaper.") and self.wallpaper.sync())
        self.status.updated.connect(lambda _state: self.wallpaper.sync())
        # Windows meldet einen Monitorwechsel in mehreren Schritten, dazwischen stehen sterbende Bildschirme
        # noch in der Liste. Erst bauen, wenn es ruhig ist.
        self._screens_timer = QTimer(self, singleShot=True, interval=800)
        self._screens_timer.timeout.connect(self._screens_settled)
        self.monitors.screens_changed.connect(self._screens_timer.start)

    def start(self) -> None:
        try:
            win_api.ensure_start_menu_entry(*app_shortcut("main"), str(ROOT / "assets" / "popwin.ico"))
            win_api.move_autostart_link(*app_shortcut("main"))
            win_api.register_package_type(*app_shortcut("main"), str(ROOT / "assets" / "popwin.ico"))
            from core import package_import
            from core.paths import PACKAGE_BACKUPS
            package_import.clear_restart_pending(PACKAGE_BACKUPS)  # jetzt läuft der neue Stand
            from core.dev import is_dev
            if is_dev():
                self._take_build_sync()
        except Exception as exc:  # die Oberfläche darf daran nie scheitern
            log.warning("Startmenü-Eintrag nicht anlegbar: %s", exc)
        try:  # Doppelklick auf ein Paket, während PopWin läuft
            from core.package_handoff import Receiver
            self.package_receiver = Receiver(self)
            self.package_receiver.received.connect(self.import_package)
        except Exception as exc:
            log.info("Paket-Übergabe nicht verfügbar: %s", exc)
        self.guard.start()  # zuerst: Was zuletzt abgestürzt ist, soll gar nicht erst anlaufen
        config_manager.backup_settings(self.config.path)  # ein Stand pro Start, die letzten fünf bleiben
        self._sync_mode_clock()
        self.status.start()
        self.media.start()
        self.apps.start()
        self.notifications.start()
        self.nova.start()
        # Zuerst die Windows-Taskleiste: Sonst docken die Leisten über ihr an und rutschen danach nach.
        self._started = True
        if not self.config.get("taskbar.windows_pins_imported"):
            self.import_windows_pins()
        leftover = self.config.get("shell.saved_taskbar_state") is not None  # nach einem Neustart noch versteckt
        self._apply_native_taskbar()
        if leftover and not self._taskbar_hidden:
            self._restore_native_taskbar()
        if not self._taskbar_hidden:  # keine eigene Taskbar: Die Zweitleisten von Windows sollen gleich wiederkommen
            win_api.restore_secondary_taskbars(notify=True)
        self.rebuild_bars()
        self._bar_sync_timer.start()
        self._window_hook = win_api.watch_window_changes(self._on_window_change,
                                                         lambda: {w.hwnd for w in self._windows_cache})
        self.placer.start()
        self.profiles.start()
        for bar in self.bars:
            if hasattr(bar, "_fullscreen_timer"):
                bar._fullscreen_timer.stop()
            if isinstance(bar, Dock):
                bar.timer.stop()
        self.widgets.start()
        self.trimmer.sync()
        self.desktop_groups.sync()
        self.extensions.start()
        ForegroundWatch.get().changed.connect(self.fullscreen.on_foreground)
        self.fullscreen.start()
        self.fps_overlay.start()
        from core.private_windows import PrivateWindows
        self.private_windows = PrivateWindows(self)  # beim Streamen unsichtbar
        self.private_windows.sync()
        self.season.start()
        self.shelf.clean_up()
        ForegroundWatch.get().changed.connect(self._on_foreground)
        self._restart_hooks()
        # Läuft beim Start schon ein Spiel, kommt dafür kein Fokuswechsel mehr
        self._follow_game(win_api.is_fullscreen_window(win_api.foreground_window()))
        collector = getattr(QApplication.instance(), "main_thread_gc", None)
        if collector is not None:
            QTimer.singleShot(GC_SETTLE_MS, collector.settle)
        QTimer.singleShot(UPDATE_DELAY_MS, self.updates.check)  # auch nach "PopWin neu starten"
        if self.config.get("first_run"):
            self.config.set("first_run", False, notify=False)
            self.config.set("updates.seen", VERSION, notify=False)
            new_features.mark_seen(self.config, new_features.BIG_FEATURES)  # neue Installation: nichts nachfragen
            QTimer.singleShot(600, self.show_setup)
        else:
            QTimer.singleShot(1500, self.show_whats_new)

    def show_setup(self) -> None:
        """Die animierte Einrichtung; auch später über Einstellungen → Start zu öffnen."""
        from ui.intro_screens import SetupWizard
        if getattr(self, "_intro", None) is not None and self._intro.isVisible():
            self._intro.raise_()
            return
        self._intro = SetupWizard(self)
        self._intro.destroyed.connect(lambda: setattr(self, "_intro", None))
        self._intro.present()

    def show_package_reset(self) -> None:
        """Hinweis, falls PopWin nach einem Paket-Import nicht startete und ihn deshalb zurückgenommen hat."""
        notice = start_guard.take_notice(paths.PACKAGE_BACKUPS)
        if notice:
            log.warning("Paket-Import zurückgenommen, PopWin startete damit nicht: %s\nDateien von davor: %s\n%s",
                        ", ".join(notice["names"]), notice["saved"], notice["error"])
            from ui.package_dialog import show_reset_hint
            show_reset_hint(self, notice)

    def show_whats_new(self, force: bool = False) -> bool:
        """Nach einem Update einmal die Neuerungen in kurzen Stichpunkten; `force` zeigt die neueste Version erneut."""
        from ui.intro_screens import WhatsNew, changelog_sections, sections_since
        seen = self.config.get("updates.seen", "")
        # Große neue Funktionen fragt PopWin einmal ab, auch wenn sie mit einem Paket ohne neue Versionsnummer kamen
        features = new_features.pending(self.config.get(new_features.SEEN_KEY))
        if seen == VERSION and not force and not features:
            return False
        self.config.set("updates.seen", VERSION, notify=False)
        new_features.mark_seen(self.config, features)
        sections = []
        if seen != VERSION or force:
            try:
                text = (paths.ROOT / "CHANGELOG.md").read_text(encoding="utf-8-sig")
            except OSError:
                text = ""
            sections = sections_since(changelog_sections(text), "" if force else seen)
        if not sections and not features:
            return False
        self._news = WhatsNew(self, sections, features)
        self._news.present()
        return True

    # --- Leisten ------------------------------------------------------------
    def _wanted_bars(self) -> dict[tuple, tuple]:
        """(Monitor, Leiste, Rand) -> (Bildschirm, Klasse, Stil) laut Einstellungen."""
        wanted = {}
        for screen in self.monitors.screens():
            key = screen_key(screen)
            primary = self.monitors.is_primary(screen)
            state = self.config.monitor(key)
            for kind, cls in (("topbar", TopBar), ("taskbar", Dock)):
                if self.config.bar_on(kind, key, primary):
                    edge = sidebar.effective_edge(state[f"{kind}_position"]) if kind == "taskbar" else state[f"{kind}_position"]  # [Antigravity: Sidebar Support]
                    wanted[(key, cls, edge)] = (screen, cls, state["theme"])
        return wanted

    def rebuild_bars(self, recreate: bool = False) -> None:
        """Ändert nur, was sich wirklich geändert hat.

        Jede An- und Abmeldung einer AppBar lässt Fenster springen; viele davon auf einmal
        blockieren sogar den Explorer. Ein reiner Stilwechsel kommt deshalb ganz ohne aus.
        `recreate` ist für Monitorwechsel: Dann zeigen die Leisten auf ungültige Bildschirme.
        """
        wanted = {} if recreate else self._wanted_bars()
        kept = {}
        for bar in self.bars:
            slot = (bar.screen_id, type(bar), bar.edge)
            if slot in wanted:
                kept[slot] = bar
            else:
                bar.undock()
                bar.deleteLater()
        if recreate:
            wanted = self._wanted_bars()
        self.bars = []
        added = []
        for slot, (screen, cls, theme) in wanted.items():
            bar = kept.get(slot)
            if bar is None:
                try:
                    bar = cls(self, screen, slot[2], theme)
                    self.bars.append(bar)  # sofort eintragen: Sonst liefe sie bei einem Fehler herrenlos weiter
                    bar.dock()
                    added.append(bar)
                except Exception:  # eine kaputte Leiste darf die übrigen nicht mitnehmen
                    log.exception("Leiste für %s nicht angelegt", slot[0])
                continue
            if bar.theme_name != theme:
                bar.set_theme_name(theme)
            self.bars.append(bar)
        # Erst wenn alle stehen: Das Andocken blockiert, einzeln würde die Animation ruckeln.
        for bar in added:
            bar.reveal()

    def _on_screens_changed(self) -> None:
        win_api.invalidate_monitor_cache()
        self.fullscreen.reset()  # andere Monitore: Die neuen Leisten fragen gleich selbst
        self.rebuild_bars(recreate=True)
        self._apply_native_taskbar()

    def _sync_bars(self) -> None:
        if not self.bars or self._exiting or self._closed:
            return
        live = [(bar, native_rect(bar.bar_screen)) for bar in list(self.bars)
                if shiboken6.isValid(bar) and getattr(bar, "_registered", False)]
        if not live:
            return
        for bar, monitor in live:
            bar.apply_fullscreen_state(self.fullscreen.is_fullscreen(monitor))
        if any(isinstance(bar, Dock) and not bar.behind_game() for bar, _monitor in live):
            self.windows()
            for bar, _monitor in live:
                if isinstance(bar, Dock):
                    bar.refresh()

    def _on_window_change(self) -> None:
        if not self._closed and not self._window_change_timer.isActive():
            self._window_change_timer.start()

    def _windows_changed(self) -> None:
        self._windows_time = 0.0  # Zwischenspeicher verwerfen, sonst zeigte die Taskbar das Fenster noch bis zu 1 s
        self._sync_bars()
        self.profiles.poke()  # „App läuft“-Auslöser

    def windows(self) -> list[win_api.WindowInfo]:
        """Kurz zwischengespeichert: Jedes Dock fragt das sonst pro Monitor einzeln ab."""
        now = time.monotonic()
        if now - self._windows_time > 0.9:
            self._windows_cache = win_api.list_windows() + self._own_windows()
            self._windows_time = now
        return self._windows_cache

    def fullscreen_on(self, monitor: tuple[int, int, int, int]) -> bool:
        """Liegt auf diesem Monitor ein Vollbild vorn? Antwort des Vollbild-Wächters, ohne neuen Durchlauf."""
        return self.fullscreen.is_fullscreen(monitor)

    def _game_focused_on(self, monitor: tuple[int, int, int, int]) -> None:
        """Das Spiel hat wieder den Fokus: Die Leisten dieses Monitors gehen sofort dahinter, Hereinschauen endet."""
        for bar in list(self.bars):
            if shiboken6.isValid(bar) and getattr(bar, "_registered", False) and native_rect(bar.bar_screen) == monitor:
                bar.release_to_game()

    def _own_windows(self) -> list[win_api.WindowInfo]:
        """list_windows lässt PopWin aus, die Einstellungen sollen aber wie eine App in der Taskbar stehen."""
        # getattr: Seiten der Einstellungen können schon fragen, während das Fenster selbst noch gebaut wird
        widgets = getattr(self, "widgets", None)
        windows = [("settings", getattr(self, "settings", None)), ("widgets", getattr(widgets, "gallery", None))]
        # --- [Antigravity Start] Dev-Menü auf der Taskbar anzeigen ---
        dev_menu = open_dev_window()  # None ohne den privaten Dev-Teil
        if dev_menu is not None:
            windows.append(("dev", dev_menu))
        # --- [Antigravity Ende] ---
        return [win_api.WindowInfo(int(window.winId()), window.windowTitle(), sys.executable, os.getpid(), popwin_app=app)
                for app, window in windows if window is not None and window.isVisible()]

    def _on_config(self, key: str) -> None:
        if key == "monitors":
            self.rebuild_bars()
            self._apply_native_taskbar()
        elif key in ("launcher.hotkey", "launcher.override_win_s", "context_menu.enabled", "start_menu.win_key",
                     "nova.hotkey", "nova.enabled") or key.startswith("shortcuts"):
            self._hook_timer.start()

    def _restart_hooks(self) -> None:
        if self.hooks:
            self.hooks.stop()
        settings = self.config.get("shortcuts") or {}
        found = shortcuts.entries(settings)
        if self.nova_enabled():
            found += [(shortcuts.normalize(keys), "recipe", key) for keys, key in self.recipes.shortcuts()]
        self.shortcut_problems = shortcuts.conflicts(found, self.reserved_hotkeys())
        self._shortcut_entries = shortcuts.without_conflicts(found, self.shortcut_problems)
        self.hooks = ShellHooks(self.config.get("launcher.hotkey"), self.config.get("context_menu.enabled"),
                                self.config.get("launcher.override_win_s"),
                                self.config.get("start_menu.win_key") != "windows",
                                self.config.get("nova.hotkey") if self.nova_enabled() else "", self,
                                extra_hotkeys=[keys for keys, _kind, _target in self._shortcut_entries])
        self.hooks.shortcut.connect(lambda index: self.run_shortcut(*self._shortcut_entries[index][1:])
                                    if index < len(self._shortcut_entries) else None)
        self.hooks.shortcuts_failed.connect(self._shortcuts_failed)
        self.hooks.launcher_requested.connect(self.launcher.toggle)
        self.hooks.win_key_tapped.connect(self._on_win_key)
        self.hooks.nova_requested.connect(self.nova.toggle)
        self.hooks.kill_requested.connect(self.disable_ui)
        self.hooks.desktop_right_click.connect(lambda: self.show_context_menu(QCursor.pos(), desktop=True))
        self.hooks.hotkey_active.connect(self.settings.show_active_hotkey)
        self.hooks.pause_mouse(self._game_focused)
        self.hooks.start()

    # --- Frei belegte Tastenkürzel ------------------------------------------------------
    def reserved_hotkeys(self) -> dict[str, str]:
        """Kürzel, die PopWin selbst schon nutzt; die Einstellungsseite meldet Treffer darauf als Konflikt."""
        reserved = {self.config.get("launcher.hotkey") or "": "Suche", "ctrl+alt+shift+k": "Notfall-Beenden"}
        if self.nova_enabled():
            reserved[self.config.get("nova.hotkey") or ""] = "Nova"
        tts = self.config.get("extensions.tts_for_windows.hotkey")
        if tts:
            reserved[tts] = "TexttoSpeech for Windows"
        return {keys: label for keys, label in reserved.items() if keys}

    def _shortcuts_failed(self, failed: list) -> None:
        for keys in failed:
            self.shortcut_problems.setdefault(shortcuts.normalize(keys), "von Windows oder einem anderen Programm belegt")
        page = getattr(self.settings, "show_shortcut_problems", None)
        if page is not None:
            page()

    def run_shortcut(self, kind: str, target: str) -> None:
        """Führt ein frei belegtes Kürzel aus. Fehler landen im Log und in der Diagnose, nie als Absturz."""
        try:
            if kind == "app":
                from core.replacements import launch
                launch(self, target)
            elif kind == "text":
                self._type_when_released(target, 0)
            elif kind == "recipe":
                self.run_recipe(target)
            else:
                self._shortcut_action(target)
        except Exception:
            log.exception("Tastenkürzel %s nicht ausgeführt", target)

    def _type_when_released(self, text: str, waited: int) -> None:
        """Erst tippen, wenn Strg/Alt/Win losgelassen sind; sonst würde aus dem Text ein Kürzel nach dem anderen."""
        if win_api.modifiers_down() and waited < 1500:
            QTimer.singleShot(30, lambda: self._type_when_released(text, waited + 30))
            return
        win_api.type_text(text)

    def _target_window(self) -> int:
        hwnd = win_api.foreground_window()
        return 0 if not hwnd or win_api.own_window(hwnd) else hwnd

    def _shortcut_action(self, action: str) -> None:
        from core import quick_settings, system_status
        if action.startswith("tile_"):
            hwnd = self._target_window()
            if hwnd:
                win_api.tile_window(hwnd, action.removeprefix("tile_"))
            return
        if action.startswith("desktop_") and action[8:].isdigit():
            count, current = win_api.virtual_desktops()
            wanted = int(action[8:]) - 1
            if wanted < count:
                win_api.switch_virtual_desktop(wanted - current)
            return
        if action == "live_view":
            hwnd = self._target_window()
            if hwnd:
                self.show_live_view(hwnd)
        elif action in ("live_view_next_corner", "live_view_next_screen"):
            live = getattr(self, "live", None)
            if live is not None:
                live.next_corner() if action == "live_view_next_corner" else live.next_screen()
        elif action == "next_monitor":
            hwnd = self._target_window()
            if hwnd:
                self.placer.move_to_next_monitor(hwnd)
        elif action == "on_top":
            hwnd = self._target_window()
            if hwnd:
                win_api.toggle_topmost(hwnd)
        elif action == "audio_next":
            outputs = system_status.audio_outputs()
            if len(outputs) > 1:
                current = next((index for index, output in enumerate(outputs) if output.active), 0)
                system_status.set_audio_output(outputs[(current + 1) % len(outputs)].id)
        elif action == "mic_mute":
            state = system_status.read_mic_volume()
            if state is not None:
                system_status.set_mic_muted(not state[1])
        else:
            simple = {
                "search": self.launcher.toggle, "nova": self.nova.toggle, "settings": self.open_settings,
                "home": lambda: self.toggle_start_menu(None),
                "dark": lambda: self.set_dark_mode("light" if self.theme.mode == "dark" else "dark"),
                "widgets": lambda: self.widgets.set_visible(not self.config.get("widgets_visible")),
                "quiet": lambda: quick_settings.set_do_not_disturb(not quick_settings.do_not_disturb()),
                "profile_next": lambda: getattr(self, "profiles", None) and self.profiles.next_profile(),
                "fps_overlay": self.fps_overlay.toggle, "clips": self.open_clips, "shelf": lambda: self.toggle_shelf(None),
                "play_pause": self.media.play_pause, "media_next": self.media.next, "media_previous": self.media.previous,
                "volume_up": lambda: win_api.send_internal_keys(0xAF), "volume_down": lambda: win_api.send_internal_keys(0xAE),
                "desktop_next": lambda: win_api.switch_virtual_desktop(1),
                "desktop_previous": lambda: win_api.switch_virtual_desktop(-1),
                "screenshot": win_api.open_snipping, "project": win_api.open_projection,
                "record": lambda: win_api.send_internal_keys(0x5B, 0x10, ord("R")),  # Win+Umschalt+R: Aufnahme im Snipping Tool
                "lock": win_api.lock_workstation, "sleep": win_api.sleep_system,
                "taskmgr": lambda: win_api.shell_open("taskmgr.exe"), "empty_trash": lambda: win_api.empty_recycle_bin(0),
            }
            run = simple.get(action)
            if run is not None:
                run()

    def _on_foreground(self, hwnd: int) -> None:
        """Hat ein Vollbild-Spiel den Fokus, läuft keine einzige Mausbewegung mehr durch PopWin."""
        self._follow_game(win_api.is_fullscreen_window(hwnd))
        self.placer.on_foreground(hwnd)

    def _follow_game(self, focused: bool) -> None:
        changed, self._game_focused = focused != self._game_focused, focused
        if self.hooks:
            self.hooks.pause_mouse(focused)
        if not changed:
            return
        resting = focused and bool(self.config.get("performance.game_mode", True))
        if self.freeze_watch is not None:
            self.freeze_watch.pause(resting)
        if not focused:  # zurück am Desktop: gleich wieder schnell nachsehen
            self._taskbar_guard_calm = 0
            self._taskbar_guard.setInterval(TASKBAR_GUARD_FAST_MS)

    def _wants_gpu(self) -> bool:
        """Zeigt gerade jemand die GPU-Last? Im Spiel nur das Overlay oder ein GPU-Widget auf einem anderen Monitor."""
        if not self._game_focused or self.config.get("fps_overlay.enabled"):
            return True
        return any(spec.get("type") in ("gpu", "sysmon") for spec in self.config.get("widgets") or [])

    def _screens_settled(self) -> None:
        """Spiele mit eigener Auflösung (etwa „gestreckt“ in Fortnite) melden das als Monitorwechsel.
        Alle Leisten neu anzumelden blockiert dann mitten im Spiel sekundenlang und verschiebt den Arbeitsbereich,
        deshalb erst, wenn das Vollbild weg ist. Bis dahin liegen die Leisten ohnehin hinter dem Spiel."""
        if win_api.foreground_is_fullscreen():
            self._screens_timer.start()
            return
        self._on_screens_changed()  # Monitor-Cache leeren, Leisten neu, Windows-Taskleiste abgleichen
        self.profiles.poke()  # „Bildschirm-Aufbau“-Auslöser

    # --- Aktionen für die Module -----------------------------------------------
    def show_launcher(self) -> None:
        self.launcher.open()

    def toggle_start_menu(self, anchor) -> None:
        self.start_menu.animator.length = 0  # per Klick in normalem Tempo
        self.start_menu.toggle(anchor)

    def _on_win_key(self) -> None:
        if self.config.get("start_menu.win_key") == "launcher":
            self.launcher.toggle()
            return
        # An der Taskbar des gewählten Bildschirms; gibt es dort keine, frei in der Mitte unter der Maus.
        dock = self._home_dock()
        # Im Spiel geht alles schneller, beim Öffnen wie beim Zurückklicken.
        self.start_menu.animator.length = base.QUICK_MS if dock is not None and dock._fullscreen else 0
        peek = dock is not None and not self.start_menu.isVisible()
        if self.start_menu.isVisible() or dock is None or not dock.option("show_start"):
            self.start_menu.toggle(None if dock is None or not dock.option("show_start") else dock.start)
        else:
            dock.show_then(lambda: self.start_menu.toggle(dock.start))
        if peek:
            # Erst nach dem Home-Menü: Dann hat PopWin den Vordergrund, und Leisten und Menü starten ihre Animation
            # im selben Augenblick. Vorher kamen die Leisten hinter dem Spiel ein Stück später nach.
            self._peek_bars(dock.bar_screen)

    def _peek_bars(self, screen) -> None:
        for bar in self.bars:  # im Vollbild lagen die Leisten hinter dem Spiel oder Video
            if bar.bar_screen == screen:
                bar.peek()

    def _home_dock(self) -> Dock | None:
        docks = [bar for bar in self.bars if isinstance(bar, Dock)]
        if self.config.get("start_menu.win_key_screen") == "cursor":
            screen = QGuiApplication.screenAt(QCursor.pos())
            return next((dock for dock in docks if dock.bar_screen == screen), None)
        return next((dock for dock in docks if self.monitors.is_primary(dock.bar_screen)), None)

    def nova_enabled(self) -> bool:
        """Wer Nova im Setup abgelehnt hat, sieht sie nirgends außer in den Einstellungen."""
        return bool(self.config.get("nova.enabled", True))

    def open_settings(self) -> None:
        self.settings.open_page()

    def open_widget_settings(self) -> None:
        self.widgets.open_gallery()

    def has_feature(self, name: str) -> bool:
        return not self.config.get("hide_missing_hardware") or hardware.available(self.status.state["hardware"], name)

    def import_package(self, path: str = "") -> None:
        """„Paket importieren“: Datei wählen (oder `path`), Vorschau, Import, Neustart. Siehe ui/package_dialog.py."""
        from ui.package_dialog import open_package
        open_package(self, None, path)

    def show_live_view(self, hwnd: int) -> None:
        """Live-Bild (Bild-im-Bild) einer App, siehe ui/live_view.py."""
        if getattr(self, "live", None) is None:
            from ui.live_view import LiveViews
            self.live = LiveViews(self)
        self.live.show(hwnd)
        self.private_windows.sync()  # das neue Bild sofort, nicht erst beim nächsten Takt

    def open_clips(self) -> None:
        """Verlauf der Zwischenablage an der Maus (ui/clip_panel.py)."""
        from ui.clip_panel import ClipPanel
        if self.clip_panel is None:
            self.clip_panel = ClipPanel(self)
        self.clip_panel.toggle()

    def open_report(self) -> None:
        """Problem melden (ui/report_window.py)."""
        from ui.report_window import ReportWindow
        if self.report_window is None:
            self.report_window = ReportWindow(self)
        self.report_window.present()

    def toggle_shelf(self, anchor) -> None:
        """Ablage am Knopf öffnen; ohne Knopf (Suche, Kürzel) am ersten sichtbaren."""
        from ui.shelf import ShelfPanel
        if anchor is None:
            anchor = next((bar.shelf for bar in self.bars if isinstance(bar, Dock) and bar.shelf.isVisible()), None)
        if anchor is None:
            self.open_settings_at("Taskbar")  # noch ausgeschaltet oder überall ausgeblendet
            return
        if self.shelf_panel is None:
            self.shelf_panel = ShelfPanel(self)
        self.shelf_panel.toggle_at(anchor)

    def share_look(self, path: Path | None = None) -> None:
        """Eigenen Look als Datei weitergeben, oder mit `path` einen fremden ansehen (ui/look_window.py)."""
        from ui.look_window import LookWindow
        if self.look_window is None:
            self.look_window = LookWindow(self)
        self.look_window.open_file(path) if path is not None else self.look_window.share()

    # --- Nova-Rezepte (core/nova/recipes.py) ---------------------------------------------
    def run_recipe(self, recipe_id: str) -> None:
        recipe = self.recipes.get(recipe_id)
        if recipe is not None and self.nova_enabled():
            self.recipes.count_use(recipe)
            self.nova.ask(recipe.prompt())

    def _recipes_changed(self) -> None:
        keys = self.recipes.shortcuts()
        if keys != self._recipe_keys:
            self._recipe_keys = keys
            self._hook_timer.start()

    # --- Selbstschutz (core/feature_guard.py) ----------------------------------------------
    def _feature_paused(self, feature, kind: str, count: int) -> None:
        from core.feature_guard import CRASH, FREEZE
        from ui.hint import Hint
        why = {FREEZE: "PopWin hing dort {}-mal. Alles andere läuft weiter.",
               CRASH: "PopWin ist dort {}-mal abgestürzt. Alles andere läuft weiter."}.get(
                   kind, "Dort gab es {} Fehler kurz hintereinander. Alles andere läuft weiter.")
        Hint(self, i18n.translate("{} pausiert").replace("{}", i18n.translate(feature.label)),
             i18n.translate(why).replace("{}", str(count)),
             [(i18n.translate("Wieder an"), lambda: self.guard.resume(feature.path), True),
              (i18n.translate("Aus lassen"), lambda: self.guard.forget(feature.path), False),
              (i18n.translate("Problem melden"), self.open_report, False)], show_ms=0).present()

    # --- „Sag Bescheid, wenn’s fertig ist“ (core/finish_watch.py) ------------------------
    def watch_finish(self, key: str, target: str, name: str, progress: tuple[str, float], shutdown: bool) -> None:
        from core.finish_watch import Watch
        self.finish.add(Watch(key, target, name, shutdown, progress[1], progress[0]))

    def _task_finished(self, watch, result: str) -> None:
        from core.finish_watch import DONE, FAILED
        from ui.hint import Hint
        if watch.shutdown and result == DONE:
            self._offer_shutdown(watch.name)
            return
        title = {DONE: "{} ist fertig", FAILED: "{} meldet einen Fehler"}.get(result, "{} zeigt keinen Fortschritt mehr")
        if result == DONE:
            text = "Der Fortschritt ist durchgelaufen."
        elif watch.shutdown:
            text = "Vielleicht fertig, vielleicht abgebrochen. Der PC bleibt deshalb an."
        else:
            text = "Der Fortschritt blieb stehen, bevor er voll war. Sieh lieber kurz nach."
        Hint(self, i18n.translate(title).replace("{}", watch.name), i18n.translate(text)).present(sound=True)

    def _offer_shutdown(self, name: str) -> None:
        """Eine Minute zum Abbrechen; Schließen der Meldung zählt auch als Abbrechen."""
        from ui.hint import Hint
        left = [SHUTDOWN_SECONDS]
        text = i18n.translate("Der PC fährt in {} Sekunden herunter. Speichere, was noch offen ist.")
        hint = Hint(self, i18n.translate("{} ist fertig").replace("{}", name), text.replace("{}", str(left[0])),
                    [(i18n.translate("Abbrechen"), None, True)], show_ms=0)
        timer = QTimer(hint, interval=1000)

        def tick() -> None:
            left[0] -= 1
            hint.detail.setText(text.replace("{}", str(left[0])))
            if left[0] <= 0:
                timer.stop()
                win_api.shutdown()
        timer.timeout.connect(tick)
        hint.closed.connect(timer.stop)
        timer.start()
        hint.present(sound=True)

    def sync_builds(self) -> None:
        """Dev-Menü: mit dem anderen Devbuild abgleichen (ui/build_sync_dialog.py)."""
        from ui.build_sync_dialog import open_build_sync
        open_build_sync(self)

    def _take_build_sync(self) -> None:
        """Beim Start: Einstellungen und Hinweis, die der andere Devbuild beim Abgleich hierher geschickt hat."""
        from core import build_sync
        from core.paths import ROOT as root
        settings, notes = build_sync.take_inbox(build_sync.Build(root))
        for path, value in settings.items():
            self.config.set(path, value)
        if settings or notes:
            log.info("Vom anderen Build übernommen: %s", ", ".join(notes) or f"{len(settings)} Einstellungen")

    def undo_package(self) -> None:
        from ui.package_dialog import undo_last
        undo_last(self)

    def _watch_load(self, state: dict) -> None:
        quiet = (not self.config.get("performance.overload_hint", True) or self._game_focused
                 or self.is_exiting())
        cpu, ram = float(state.get("cpu") or 0), float(state.get("ram") or 0)
        kind = self.overload.feed(time.monotonic(), cpu, ram, quiet)
        if kind:
            self.perf_hint.show_overload(kind, cpu if kind == "cpu" else ram)

    def open_perf_check(self) -> None:
        """Leistung prüfen: größte Verbraucher und KI-Einschätzung (Key der Suche)."""
        from ui.perf_check import PerfCheckWindow
        if self.perf_check is None:
            self.perf_check = PerfCheckWindow(self)
        self.perf_check.present()

    def open_games(self) -> None:
        """Spiele-Bibliothek (ui/games_window.py), eigenes Fenster."""
        if not self.games.enabled:
            return
        from ui.games_window import GamesWindow
        if self.games_window is None:
            self.games_window = GamesWindow(self)
        self.games_window.present()

    def open_settings_at(self, page: str) -> None:
        self.settings.open_named(page)

    def open_explorer(self, path: str = "") -> None:
        self.open_app("explorer", *([path] if path else []))

    def open_app(self, name: str, *arguments: str) -> None:
        subprocess.Popen(app_command(name, *arguments), cwd=ROOT, creationflags=subprocess.CREATE_NO_WINDOW)

    def import_windows_pins(self) -> int:
        """Übernimmt die Apps der Windows-Taskleiste; bereits vorhandene bleiben unverändert."""
        shortcuts, store_ids = windows_pins.pinned_paths()
        new = [pin_for_path(p) for p in shortcuts] + [windows_pins.store_pin(a) for a in store_ids]
        pinned = self.config.get("taskbar.pinned")
        merged = merge_pins(pinned, new)
        self.config.data["taskbar"]["windows_pins_imported"] = True
        self.config.set("taskbar.pinned", merged)
        return len(merged) - len(pinned)

    def show_context_menu(self, position, desktop: bool) -> None:
        self.context_menu.show_at(position, desktop)

    def primary_geometry(self):
        return QGuiApplication.primaryScreen().availableGeometry()

    def set_dark_mode(self, mode: str) -> None:
        win_api.set_system_mode(mode)
        self.theme.set_mode(mode)

    def _sync_mode_clock(self) -> None:
        if self.config.get("auto_mode.enabled"):
            self._scheduled_mode = ""  # neue Zeiten gelten sofort
            self._mode_timer.start()
            self._follow_clock()
        else:
            self._mode_timer.stop()

    def _follow_clock(self) -> None:
        """Hell und Dunkel nach Uhrzeit. Geschaltet wird nur, wenn die Uhr die Seite wechselt: Wer zwischendurch
        von Hand umstellt, behält das bis zum nächsten Wechsel."""
        settings = self.config.get("auto_mode")
        if self.profiles.sets_mode():
            return  # ein Profil bestimmt gerade Hell oder Dunkel
        now = time.localtime()
        mode = mode_for(now.tm_hour * 60 + now.tm_min, parse_clock(settings["light_from"], 7 * 60),
                        parse_clock(settings["dark_from"], 19 * 60))
        if mode != self._scheduled_mode:
            self._scheduled_mode = mode
            if mode != self.theme.mode:
                self.set_dark_mode(mode)

    def _remember_clip(self) -> None:
        """Nur im Arbeitsspeicher, nie etwas als geheim Markiertes, und nur, wenn der Verlauf eingeschaltet ist."""
        if not self.config.get("privacy.clipboard_history"):
            self.clips.clear()
            return
        board = QGuiApplication.clipboard()
        mime = board.mimeData()
        if mime is None or is_secret(mime):
            return
        if mime.hasText():  # Office legt Text und Bild zugleich ab, gemeint ist der Text
            self.clips.add(mime.text())
        elif mime.hasImage():
            self.clips.add_image(board.image())

    def _remember_media(self, media) -> None:
        self.last_media = media

    def _follow_system_mode(self, _state) -> None:
        mode = win_api.system_mode()
        if mode != self.theme.mode:
            self.theme.set_mode(mode)

    # --- Native Taskleiste ------------------------------------------------------
    def set_native_taskbar_hidden(self, hidden: bool) -> None:
        self.config.set("shell.hide_native_taskbar", hidden, notify=False)
        self._apply_native_taskbar()

    def _apply_native_taskbar(self) -> None:
        """Ausgeblendet, solange PopWin läuft - aber nie, wenn es gar keine eigene Taskbar gibt."""
        if not self._started:
            return
        has_dock = any(cls is Dock for _screen, cls, _theme in self._wanted_bars().values())
        hide = bool(self.config.get("shell.hide_native_taskbar")) and has_dock
        if hide == self._taskbar_hidden:
            return
        self._taskbar_hidden = hide
        if hide:
            # Muss vor dem Ausblenden gespeichert sein, der Wächter liest ihn nach einem Absturz.
            # Steht schon einer da, kommt PopWin aus einem Neustart: Die Leiste ist noch versteckt, der alte Wert ist der echte.
            if self.config.get("shell.saved_taskbar_state") is None:
                self.config.set("shell.saved_taskbar_state", win_api.taskbar_state(), notify=False)
            self.config.flush()
            self._start_watchdog()
            win_api.hide_native_taskbar()
            # Nach dem Anmelden: Die Zweitleisten wurden gar nicht erst gebaut, der echte Wert kommt still zurück.
            win_api.restore_secondary_taskbars(notify=False)
            self._taskbar_guard_calm = 0
            self._taskbar_guard.setInterval(TASKBAR_GUARD_FAST_MS)
            self._taskbar_guard.start()
        else:
            self._restore_native_taskbar()

    def _restore_native_taskbar(self) -> None:
        self._taskbar_guard.stop()
        win_api.show_native_taskbar(self.config.get("shell.saved_taskbar_state"))
        self.config.set("shell.saved_taskbar_state", None, notify=False)
        self.config.flush()

    def session_ending(self) -> None:
        """Beim Herunterfahren beendet Windows PopWin, bevor es aufräumen kann. Auto-Hide speichert Windows aber dauerhaft,
        und nach dem nächsten Anmelden fehlte die Taskleiste, bis PopWin da ist. Deshalb sofort zurückstellen.
        Bricht man das Herunterfahren ab, blendet PopWin sie kurz danach wieder aus."""
        if self._taskbar_hidden:
            self._taskbar_hidden = False
            self._restore_native_taskbar()
            if win_api.autostart_enabled():  # beim nächsten Anmelden blitzen sonst die Zweitleisten kurz auf
                win_api.suppress_secondary_taskbars()
            QTimer.singleShot(SESSION_RETRY_MS, self._apply_native_taskbar)
        self.config.flush()

    def _keep_taskbar_hidden(self) -> None:
        # Der Explorer blendet sie nach einem Neustart oder Monitorwechsel wieder ein.
        if win_api.tray_overflow_window():
            return
        if win_api.reinforce_taskbar_hidden():
            self._taskbar_guard_calm = 0
            self._taskbar_guard.setInterval(TASKBAR_GUARD_FAST_MS)
            for bar in self.bars:
                if shiboken6.isValid(bar) and bar.isVisible() and not bar._fullscreen:
                    bar.ensure_on_top()
        else:
            self._taskbar_guard_calm += 1
            resting = self._game_focused and self.config.get("performance.game_mode", True)
            calm = TASKBAR_GUARD_GAME_MS if resting else TASKBAR_GUARD_SLOW_MS
            if self._taskbar_guard_calm >= TASKBAR_GUARD_CALM_TICKS and self._taskbar_guard.interval() != calm:
                self._taskbar_guard.setInterval(calm)

    def _start_watchdog(self) -> None:
        if self._watchdog is None or self._watchdog.poll() is not None:
            self._watchdog = subprocess.Popen(
                app_command("watchdog", str(win_api.kernel32.GetCurrentProcessId())),
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW)

    # --- Safe Exit --------------------------------------------------------------
    def disable_ui(self) -> None:
        """Kill-Switch: blendet alles aus, räumt auf und beendet PopWin."""
        if self._exiting:
            return
        self._exiting = True
        for window in [*self.bars, *self.widgets.windows.values()]:
            window.animator.leave()
        delay = animation_duration(self.config.get("animations"), level=self.config.get("performance.level", "balanced")) + 40
        QTimer.singleShot(delay, self._finish_exit)

    def _offer_update(self, release: dict) -> None:
        if self.update_dialog is None:
            self.update_dialog = UpdateDialog(self)
        self.update_dialog.offer(release)

    def restart_ui(self) -> None:
        """Beendet PopWin wie der Kill-Switch; main() startet es danach neu.

        Offene Fenster wie der PopWin Explorer bleiben, wie sie sind: Ein Start von PopWin öffnet nie von selbst ein Fenster,
        nur beim allerersten Mal die Einstellungen auf der Setup-Seite.
        """
        self.restart_requested = True
        self.disable_ui()

    def is_exiting(self) -> bool:
        return self._exiting or self._closed

    def _finish_exit(self) -> None:
        self.shutdown()
        QApplication.quit()

    def shutdown(self) -> None:
        self.music_history.flush()  # der laufende Song zählt mit, wenn er lang genug lief
        if getattr(self, "live", None) is not None:
            self.live.close_all()  # geparkte Fenster zurück, bevor PopWin geht
        logging.getLogger().removeHandler(self.diagnostics.handler)
        if self.freeze_watch is not None:
            self.freeze_watch.stop()
        self.wallpaper.stop()
        self.season.stop()
        self.desktop_groups.stop()
        if self._closed:
            return
        self._closed = True
        self._bar_sync_timer.stop()
        self.fullscreen.stop()
        self._window_change_timer.stop()
        self.placer.stop()
        win_api.unwatch(self._window_hook)
        self._window_hook = 0
        # Zuerst die Taskleiste: Sie muss zurückkommen, selbst wenn danach etwas schiefgeht.
        # Beim Neustart nicht: Sie nähme kurz Platz und schöbe ein laufendes Spiel (Valorant) nach oben.
        # Das neue PopWin versteckt sie gleich wieder; kommt es nicht, stellt der Wächter sie zurück.
        if self._taskbar_hidden and not self.restart_requested:
            self._restore_native_taskbar()
        for bar in self.bars:
            bar.undock()
        self.fps_overlay.shutdown()  # PresentMon beenden; eine übrige ETW-Sitzung räumt der nächste Start ab
        self.widgets.shutdown()
        self.extensions.shutdown()
        self.launcher.shutdown()
        self.games.shutdown()
        self.nova.stop()
        if self.hooks:
            self.hooks.stop()
        self.status.stop()
        self.media.stop()
        self.notifications.stop()
        self.finish.stop()
        self.task_progress.stop()
        self.apps.wait(1000)
        self.config.flush()
        logging.getLogger().removeHandler(self.guard.handler)
        self.guard.stop()  # ganz am Ende: Bis hierher zählt ein Absturz noch


def _setup_logging() -> None:
    handler = logging.handlers.RotatingFileHandler(LOG_DIR / "popwin.log", maxBytes=500_000, backupCount=1, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler],
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    sys.excepthook = lambda *exc: log.critical("Unbehandelter Fehler", exc_info=exc)
    qInstallMessageHandler(_qt_message)


_qt_seen: set[str] = set()
_qt_log = logging.getLogger("qt")


HARMLESS_QT = ("fromIccProfile", "curv table", "ICC profile", "iCCP")


def is_harmless_qt(message: str) -> bool:
    """Meldungen, die nichts kaputt machen und nur die Diagnose füllen würden (ungültiges Farbprofil des Monitors)."""
    return any(part.lower() in message.lower() for part in HARMLESS_QT)


def describe_widget(widget) -> str:
    """Kurz, welches Widget das ist: Klasse und objectName bis zu drei Ebenen nach oben, dazu der Fenstertitel."""
    if widget is None or not shiboken6.isValid(widget):
        return "-"
    parts, current = [], widget
    while current is not None and len(parts) < 4:
        parts.append(type(current).__name__ + (f"#{current.objectName()}" if current.objectName() else ""))
        current = current.parentWidget()
    title = widget.window().windowTitle()
    return " < ".join(parts) + (f" [{title}]" if title else "")


def qt_scene() -> str:
    """Was in der Oberfläche gerade los ist. Meldungen aus Qts eigener Verarbeitung (etwa beim Zeichnen) haben keine
    Python-Stelle; aktives Fenster, offenes Menü, Fokus und das Widget unter der Maus zeigen dann, wo sie entstehen."""
    app = QApplication.instance()
    if app is None:
        return ""
    try:
        return "; ".join(f"{label}: {describe_widget(widget)}" for label, widget in (
            ("Aktives Fenster", app.activeWindow()), ("Menü/Popup", app.activePopupWidget()),
            ("Fokus", app.focusWidget()), ("Unter der Maus", app.widgetAt(QCursor.pos()))))
    except Exception:  # eine Beschreibung darf nie selbst einen Fehler auslösen
        return ""


def _qt_message(kind, _context, message: str) -> None:
    """Qt-Warnungen ins Log statt in die Konsole, jede nur einmal; beim ersten Mal mit der Python-Stelle, die sie
    ausgelöst hat. So lässt sich etwa „QFont::setPointSize: Point size <= 0“ später einer Zeile im Code zuordnen."""
    text = re.sub(r"0x[0-9a-fA-F]+", "0x…", message)  # gleiche Meldung für verschiedene Objekte nur einmal
    if text in _qt_seen or len(_qt_seen) > 200:
        return
    _qt_seen.add(text)
    if is_harmless_qt(message):  # Farbprofil des Monitors: Qt nutzt dann sRGB, sonst passiert nichts
        _qt_log.debug("%s", message)
        return
    where = "".join(traceback.format_stack(limit=6)[:-1]).strip()
    level = logging.WARNING if kind in (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg) else logging.INFO
    scene = qt_scene()
    _qt_log.log(level, "%s\n%s%s", message, where or "(aus Qt selbst, ohne Python-Stelle)",
                f"\nGerade: {scene}" if scene else "")


def apply_ui_scale(environ=os.environ, scale: int | None = None) -> None:
    """Größe der Oberfläche (System › Anzeige): Qt skaliert damit alle Fenster und Leisten gleichmäßig. Ein von außen
    gesetztes QT_SCALE_FACTOR bleibt unangetastet."""
    scale = config_manager.read_ui_scale() if scale is None else scale
    if scale != 100 and "QT_SCALE_FACTOR" not in environ:
        environ["QT_SCALE_FACTOR"] = f"{scale / 100:g}"


def create_application(argv: list[str]) -> QApplication:
    apply_ui_scale()
    # Jeder Windows-Aufruf über ctypes und jeder Sprung von Qt nach Python gibt den Python-Lock (GIL) kurz ab. Rechnet
    # gerade ein Hintergrund-Thread, bekam der Hauptthread ihn erst nach bis zu 5 ms zurück, bei Hunderten solcher
    # Sprünge pro Durchlauf stand die Oberfläche so ganze Zehntelsekunden. 1 ms holt ihn fünfmal schneller zurück.
    sys.setswitchinterval(GIL_SWITCH_S)
    app = QApplication(argv)
    app.setApplicationName("PopWin")
    app.setQuitOnLastWindowClosed(False)
    # ClearType erzeugt auf transparenten Fenstern Farbsäume an Schrift und Symbolen.
    font = app.font()
    font.setStyleStrategy(QFont.StyleStrategy.NoSubpixelAntialias)
    app.setFont(font)
    from core.main_thread_gc import MainThreadGC
    app.main_thread_gc = MainThreadGC(app)  # Qt-Objekte dürfen nur im Hauptthread sterben, nie in einem Hintergrund-Thread
    return app


def package_argument(arguments: list[str]) -> str:
    """Pfad hinter --import-package (Doppelklick auf eine .popwinpkg-Datei), sonst leer."""
    from core.paths import PACKAGE_FLAG
    if PACKAGE_FLAG in arguments:
        index = arguments.index(PACKAGE_FLAG)
        if index + 1 < len(arguments):
            return arguments[index + 1]
    return ""


def main() -> int:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    _setup_logging()
    log.info(SESSION_MARK)  # die Diagnose-Seite trennt daran diese von der letzten Sitzung
    if os.environ.get("POPWIN_SMOKE"):  # Build-Test: Alles lädt, ohne Leisten und ohne das laufende PopWin zu stören.
        app = create_application(sys.argv)
        PopWinApp()
        app.processEvents()
        log.info("Build-Test: PopWin vollständig geladen")
        logging.shutdown()
        os._exit(0)  # ohne Aufräumen: Die Fenster wurden nie gezeigt, Windows meldet dabei einen Exitcode ungleich 0
    package = package_argument(sys.argv)
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, _MUTEX_NAME)
    if ctypes.windll.kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        log.info("PopWin läuft bereits")  # nichts aufpoppen lassen, egal ob Autostart, .bat oder Startmenü
        if package:  # Doppelklick auf ein Paket: an das laufende PopWin weitergeben
            from PySide6.QtCore import QCoreApplication
            from core.package_handoff import send
            _relay = QCoreApplication.instance() or QCoreApplication(sys.argv[:1])
            send(package)
        return 0

    if win_api.AUTOSTART_FLAG in sys.argv:
        log.info("Autostart: PopWin lädt")  # mit dem Zeitstempel unten sieht man, wie lange der Start dauert
        win_api.wait_for_shell()
    PID_FILE.write_text(str(win_api.kernel32.GetCurrentProcessId()), encoding="ascii")
    app = create_application(sys.argv)
    popwin = PopWinApp()
    app.aboutToQuit.connect(popwin.shutdown)
    app.commitDataRequest.connect(lambda _manager: popwin.session_ending())
    app.commitDataRequest.connect(lambda _manager: start_guard.started())  # Herunterfahren ist kein Fehlstart
    atexit.register(popwin.shutdown)
    popwin.start()
    log.info("PopWin steht")
    from core import overlay
    if overlay.disabled_reason:  # ein Paket hat den letzten Start verhindert oder passt nicht zur neuen Version
        log.error("Importierte Pakete wurden abgeschaltet (%s). Sie liegen noch im Ordner overlay-aus-… unter %s.",
                  "nach einem Fehlstart" if overlay.disabled_reason == "start" else "nach einem Update", DATA_DIR)
    QTimer.singleShot(20_000, overlay.started)  # 20 s ohne Absturz: Pakete gelten als gut
    QTimer.singleShot(20_000, start_guard.started)
    QTimer.singleShot(3000, popwin.show_package_reset)
    if package:
        QTimer.singleShot(1500, lambda: popwin.import_package(package))
    code = app.exec()
    start_guard.started()  # normal beendet, auch wenn es keine 20 s waren
    PID_FILE.unlink(missing_ok=True)
    ctypes.windll.kernel32.CloseHandle(mutex)
    if popwin.restart_requested:  # erst jetzt: solange der Mutex lebt, gäbe das neue PopWin sofort auf
        start_guard.restart(app_command("main"))
    return code


if __name__ == "__main__":
    sys.exit(main())
