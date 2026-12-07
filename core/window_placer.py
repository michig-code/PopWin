"""Setzt neue Fenster an ihren Platz: nach festen Regeln, an den zuletzt gemerkten Platz, und nie halb unter eine Leiste.

Windows legt Fenster an die Stelle, die eine App beim letzten Schließen gespeichert hat. Lag die Topbar damals noch
nicht da (vor einem Neustart von PopWin oder mit Auto-Hide), landet das Fenster halb unter ihr, und beim ersten
Ändern der Größe springt es nach unten, weil die App sich dann selbst in den Arbeitsbereich zurückholt.
PopWin rückt solche Fenster gleich beim Öffnen an den freien Platz."""
from __future__ import annotations

import logging
import time

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QGuiApplication

from core import win_api
from core.monitor_manager import native_rect, screen_key
from core.window_rules import (
    exe_key, from_fraction, keep_inside, moved_only, out_of_bars, outer_from_frame, placement_for, placement_mode,
    remember_entry, target_rect, to_fraction,
)

log = logging.getLogger(__name__)
PLACE_DELAY_MS = 220  # viele Apps verschieben sich nach dem Erscheinen noch selbst; erst danach eingreifen
AGAIN_SECONDS = 2.0  # dasselbe Fenster nicht mehrmals kurz hintereinander setzen (Apps zeigen sich oft doppelt)
STARTUP_PASS_MS = 2500  # nach dem Start einmal alle offenen Fenster aus den Leisten holen
BARS_BACK_MS = 350  # nach dem Vollbild: warten, bis Windows den neuen Arbeitsbereich kennt und maximierte Fenster eingepasst hat


class WindowPlacer(QObject):
    def __init__(self, ctx):
        super().__init__(ctx)
        self.ctx = ctx
        self._hooks: list[int] = []
        self._placed: dict[int, float] = {}
        self._foreground = 0
        self._returned: set[tuple[int, int, int, int]] = set()  # Monitore, auf denen die Leisten gerade Platz nahmen
        self._return_timer = QTimer(self, singleShot=True, interval=BARS_BACK_MS)
        self._return_timer.timeout.connect(self._fix_returned)

    def _options(self) -> dict:
        return self.ctx.config.get("window_rules") or {}

    def start(self) -> None:
        if self._hooks:
            return
        self._hooks = [win_api.watch_new_windows(self._on_new), win_api.watch_move_end(self._remember)]
        QTimer.singleShot(STARTUP_PASS_MS, self.fix_open_windows)

    def stop(self) -> None:
        for hook in self._hooks:
            win_api.unwatch(hook)
        self._hooks = []

    # --- Bildschirme ------------------------------------------------------------------
    @staticmethod
    def _screen_of(hwnd: int):
        monitor = win_api.window_monitor(hwnd)
        return next((screen for screen in QGuiApplication.screens() if native_rect(screen) == monitor), None)

    @staticmethod
    def _screen_by_key(key: str):
        return next((screen for screen in QGuiApplication.screens() if screen_key(screen) == key), None)

    # --- Neue Fenster -------------------------------------------------------------------
    def _on_new(self, hwnd: int) -> None:
        if win_api.own_window(hwnd):
            return
        if time.monotonic() - self._placed.get(hwnd, 0.0) < AGAIN_SECONDS:
            return
        QTimer.singleShot(PLACE_DELAY_MS, lambda: self.place(hwnd))

    def place(self, hwnd: int) -> None:
        """Regel oder gemerkter Platz zuerst; danach in jedem Fall aus den Leisten heraus."""
        options = self._options()
        if not options.get("enabled", True) or not win_api.is_window(hwnd) or win_api.is_minimized(hwnd):
            return
        if win_api.is_fullscreen_window(hwnd):
            return  # Spiele und Videos im Vollbild fasst PopWin nie an
        self._placed[hwnd] = time.monotonic()
        try:
            exe = win_api.window_exe(hwnd)
            # Dialoge und Fenster mit fester Größe (Ordneroptionen, Eigenschaften, Ausführen) bleiben, wie Windows
            # sie öffnet: Sonst erbten sie Platz und Größe des Explorer-Fensters.
            placement = None
            if self._mode(hwnd) == "full":
                placement = placement_for(exe, win_api.window_title(hwnd), options.get("rules") or [],
                                          options.get("last") or {}, bool(options.get("remember", True)))
            if placement is not None:
                self._apply(hwnd, placement)
            if options.get("keep_out_of_bars", True):
                self.out_of_bars(hwnd)
        except Exception:  # ein Fenster kann jederzeit verschwinden
            log.debug("Fenster nicht platziert", exc_info=True)

    @staticmethod
    def _mode(hwnd: int) -> str:
        try:
            return placement_mode(*win_api.window_shape(hwnd))
        except Exception:
            return "move"  # im Zweifel nie die Größe ändern

    def _apply(self, hwnd: int, placement: dict) -> None:
        screen = self._screen_by_key(placement.get("monitor", "")) or self._screen_of(hwnd)
        if screen is None:
            return
        area = win_api.work_area_of(native_rect(screen))
        if area is None:
            return
        rect = target_rect(placement, area)
        if rect is None:
            if not win_api.window_shape(hwnd)[1]:
                return  # ohne Maximieren-Knopf nie maximieren
            if not win_api.is_maximized(hwnd):
                # erst auf den richtigen Monitor, dann maximieren: sonst maximiert es auf dem alten
                frame = win_api.visible_rect(hwnd)
                width, height = frame[2] - frame[0], frame[3] - frame[1]
                win_api.place_window(hwnd, area[0], area[1], min(width, area[2] - area[0]), min(height, area[3] - area[1]))
                win_api.tile_window(hwnd, "max")
            return
        if win_api.is_maximized(hwnd):
            win_api.restore_window(hwnd)
        frame, outer = win_api.visible_rect(hwnd), win_api.window_rect(hwnd)
        left, top, right, bottom = outer_from_frame(frame, rect, outer)
        if (left, top, right, bottom) != outer:
            win_api.place_window(hwnd, left, top, right - left, bottom - top)

    def out_of_bars(self, hwnd: int) -> bool:
        """Holt ein Fenster, das in eine Leiste ragt, an den freien Platz daneben. True, wenn es bewegt wurde."""
        if win_api.is_maximized(hwnd) or win_api.is_minimized(hwnd) or win_api.is_fullscreen_window(hwnd):
            return False
        monitor = win_api.window_monitor(hwnd)
        work = win_api.work_area_of(monitor) if monitor else None
        if not monitor or not work or work == monitor:
            return False
        frame, outer = win_api.visible_rect(hwnd), win_api.window_rect(hwnd)
        wanted = out_of_bars(frame, work, monitor)
        if wanted is None:
            return False
        if self._mode(hwnd) == "move":
            wanted = moved_only(wanted, frame, work)  # feste Größe: nur verschieben, nie stauchen
            if wanted == tuple(frame):
                return False
        left, top, right, bottom = outer_from_frame(frame, wanted, outer)
        win_api.place_window(hwnd, left, top, right - left, bottom - top)
        log.info("Fenster aus der Leiste geholt: %s", exe_key(win_api.window_exe(hwnd)))
        return True

    def fix_open_windows(self) -> None:
        """Nach dem Start: Fenster, die schon vor PopWin offen waren, liegen oft unter der frisch reservierten Topbar."""
        if not self._options().get("keep_out_of_bars", True):
            return
        for window in self.ctx.windows():
            if not window.popwin_app and not win_api.own_window(window.hwnd):
                try:
                    self.out_of_bars(window.hwnd)
                except Exception:
                    log.debug("Fenster nicht geprüft", exc_info=True)

    def bars_returned(self, monitor: tuple[int, int, int, int]) -> None:
        """Die Leisten nehmen sich nach einem Vollbild (Alt+Tab aus dem Spiel, Spiel zu) ihren Platz zurück.
        Topbar und Taskbar melden sich beide: ein gemeinsamer Durchlauf kurz danach."""
        self._returned.add(monitor)
        if not self._return_timer.isActive():
            self._return_timer.start()

    def _fix_returned(self) -> None:
        """Solange das Spiel vorn war, galt der ganze Bildschirm als frei. Fenster, die in der Zeit aufgingen oder
        verschoben wurden, ragen jetzt in die Leisten: zurück zwischen Topbar und Taskbar, wie immer."""
        monitors, self._returned = self._returned, set()
        if not monitors or not self._options().get("keep_out_of_bars", True):
            return
        for window in self.ctx.windows():
            if window.popwin_app or win_api.own_window(window.hwnd):
                continue
            try:
                if win_api.window_monitor(window.hwnd) in monitors:
                    self.out_of_bars(window.hwnd)
            except Exception:  # ein Fenster kann jederzeit verschwinden
                log.debug("Fenster nicht geprüft", exc_info=True)

    # --- Zuletzt-Platz merken ----------------------------------------------------------
    def on_foreground(self, hwnd: int) -> None:
        """Beim Wechsel ins nächste Fenster den Platz des vorigen merken: Beim Schließen ist er sonst schon weg."""
        previous, self._foreground = self._foreground, hwnd
        if previous and previous != hwnd:
            self._remember(previous)

    def _remember(self, hwnd: int) -> None:
        options = self._options()
        if not options.get("enabled", True) or not options.get("remember", True):
            return
        if not win_api.is_window(hwnd) or win_api.own_window(hwnd) or win_api.is_minimized(hwnd):
            return
        if win_api.is_fullscreen_window(hwnd) or self._mode(hwnd) != "full":
            return  # Dialoge merken nichts: sonst überschreiben sie den Platz des Explorers
        screen = self._screen_of(hwnd)
        if screen is None:
            return
        area = win_api.work_area_of(native_rect(screen))
        exe = exe_key(win_api.window_exe(hwnd))
        if not area or not exe:
            return
        entry = remember_entry(screen_key(screen), win_api.visible_rect(hwnd), area, win_api.is_maximized(hwnd))
        last = dict(options.get("last") or {})
        if last.get(exe) != entry:
            last[exe] = entry
            self.ctx.config.set("window_rules.last", last, notify=False, record=False)

    def move_to_next_monitor(self, hwnd: int) -> None:
        """Schiebt ein Fenster an dieselbe Stelle des nächsten Bildschirms, im Verhältnis zu dessen Arbeitsbereich."""
        screens = QGuiApplication.screens()
        current = self._screen_of(hwnd)
        if len(screens) < 2 or current is None:
            return
        target = screens[(screens.index(current) + 1) % len(screens)]
        source_area = win_api.work_area_of(native_rect(current))
        target_area = win_api.work_area_of(native_rect(target))
        if not source_area or not target_area:
            return
        maximized = win_api.is_maximized(hwnd)
        if maximized:
            win_api.restore_window(hwnd)
        frame, outer = win_api.visible_rect(hwnd), win_api.window_rect(hwnd)
        wanted = from_fraction(to_fraction(frame, source_area), target_area)
        left, top, right, bottom = outer_from_frame(frame, keep_inside(wanted, target_area), outer)
        win_api.place_window(hwnd, left, top, right - left, bottom - top)
        if maximized:
            win_api.tile_window(hwnd, "max")

    # --- Für das Kontextmenü ------------------------------------------------------------
    def rule_from_window(self, hwnd: int) -> dict | None:
        """Eine Regel „immer hier öffnen“ aus Platz und Monitor eines offenen Fensters."""
        screen = self._screen_of(hwnd)
        area = win_api.work_area_of(native_rect(screen)) if screen is not None else None
        exe = exe_key(win_api.window_exe(hwnd))
        if not area or not exe:
            return None
        if win_api.is_maximized(hwnd):
            return {"exe": exe, "title": "", "monitor": screen_key(screen), "place": "max", "enabled": True}
        entry = remember_entry(screen_key(screen), win_api.visible_rect(hwnd), area, False)
        return {"exe": exe, "title": "", "monitor": entry["monitor"], "place": "rect", "rect": entry["rect"], "enabled": True}

    def add_rule(self, rule: dict) -> None:
        rules = [existing for existing in (self._options().get("rules") or [])
                 if not (existing.get("exe") == rule["exe"] and not existing.get("title"))]
        self.ctx.config.set("window_rules.rules", rules + [rule])
