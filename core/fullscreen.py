"""Vollbild-Wächter: Ein einziger Ort weiß für jeden Monitor, ob dort gerade ein echtes Vollbild vorn liegt.

So hält es auch die Windows-Taskleiste:
- Topbar und Taskbar behalten ihren Platz am Rand immer. Ein Vollbild ändert nur, ob sie vorn oder hinter ihm liegen.
  Kein Fenster wird dabei verschoben, und so kann sich nichts mehr gegenseitig hin- und herschaukeln.
- Vollbild ist nur ein App-Fenster, das ganz oben auf seinem Monitor liegt und ihn vollständig füllt (Spiel, Video,
  F11 im Browser). Alles andere bleibt zwischen Topbar und Taskbar.
- Hinein geht es sofort. Hinaus auch sofort, wenn eine andere App vorn ist (Alt+Tab, Klick in eine App) oder das Spiel
  zu ist. Füllt das Fenster selbst den Bildschirm bloß nicht mehr, wartet der Wächter LEAVE_S ab: Spiele ändern beim
  Umschalten kurz ihre Größe, und dafür sollen die Leisten nicht aufblitzen.
- Liegt ein randloses Spiel vorn nicht genau auf dem Monitor, weil es sich am Arbeitsbereich ausgerichtet hat oder
  verschoben wurde (Geometry Dash unter der Topbar), holt der Wächter es auf den ganzen Bildschirm, höchstens dreimal.
- Ein Spiel, das sich ablegt, sobald ein PopWin-Menü oder die Alt+Tab-Ansicht den Fokus hat (Geometry Dash), bleibt
  Vollbild, bis wirklich eine App vorn ist.

Die Regeln stecken in `step` (ohne Windows, ohne Qt, prüfbar). `FullscreenWatch` sammelt dafür die Fakten: einen
leichten Blick alle 250 ms (nur Fokus und Spielfenster), den vollen Durchlauf bei jedem Fokuswechsel und alle 2 s.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from PySide6.QtCore import QObject, QTimer, Signal

from core import win_api

LEAVE_S = 0.3  # so lange darf ein Vollbild-Fenster kurz kleiner sein, ohne dass die Leisten vorkommen
QUICK_MS = 250  # leichter Blick auf Fokus und Spielfenster
FULL_S = 2.0  # spätestens dann der volle Durchlauf über alle Fenster
REFILL_MS = 250  # so lange darf Windows ein Spiel nach dem Platznehmen der Leisten selbst einpassen
MAX_PUT_BACK = 3  # so oft holt der Wächter ein verschobenes Spiel zurück; wehrt es sich, lässt er es in Ruhe

Monitor = tuple[int, int, int, int]


@dataclass(frozen=True)
class Look:
    """Was ein Blick auf einen Monitor ergibt."""
    top: int = 0  # oberstes App-Fenster auf dem Monitor (0: keins, nur Desktop)
    fills: bool = False  # füllt es den Monitor ganz?
    app_in_front: bool = False  # hat eine echte App (oder der Desktop) den Fokus, nicht ein Menü oder Alt+Tab?
    game_alive: bool = False  # gibt es das bisherige Vollbild-Fenster noch?
    game_minimized: bool = False


@dataclass(frozen=True)
class Screen:
    """Der Zustand eines Monitors."""
    game: int = 0  # das Vollbild-Fenster, 0: kein Vollbild
    leaving: float | None = None  # seit wann es den Bildschirm nicht mehr füllt

    @property
    def fullscreen(self) -> bool:
        return bool(self.game)


def step(state: Screen, look: Look, now: float) -> Screen:
    """Die Regeln des Wächters: aus dem bisherigen Zustand und einem neuen Blick der nächste Zustand."""
    if look.top and look.fills:
        return Screen(look.top)  # hinein: sofort
    if not state.game or not look.game_alive:
        return Screen()  # kein Vollbild, oder das Spiel ist zu
    if look.game_minimized:
        # Abgelegt, weil ein PopWin-Menü oder die Alt+Tab-Ansicht den Fokus hat: Das Spiel wartet nur.
        return Screen() if look.app_in_front else Screen(state.game)
    if look.top and look.top != state.game and look.app_in_front:
        return Screen()  # eine andere App liegt vorn: sofort hinaus, wie bei Windows
    since = now if state.leaving is None else state.leaving
    if now - since >= LEAVE_S:
        return Screen()  # füllt den Bildschirm wirklich nicht mehr (F11 aus, Fenstermodus)
    return Screen(state.game, since)


class FullscreenWatch(QObject):
    """Beobachtet alle Monitore und meldet, sobald sich dort das Vollbild ändert."""
    changed = Signal(object, bool)  # Monitor, Vollbild ja/nein
    game_focused = Signal(object)  # das Vollbild-Fenster dieses Monitors hat (wieder) den Fokus

    def __init__(self, parent=None):
        super().__init__(parent)
        self._screens: dict[Monitor, Screen] = {}
        self._refill: dict[int, Monitor] = {}  # Spiel -> Monitor, falls Windows es beim Platznehmen verkleinert hat
        self._put_backs: dict[int, int] = {}  # Spiel -> wie oft schon auf den ganzen Bildschirm zurückgeholt
        self._last_full = 0.0
        self._signature: tuple = ()
        self._quick = QTimer(self, interval=QUICK_MS)
        self._quick.timeout.connect(self._glance)
        self._settle = QTimer(self, singleShot=True, interval=int(LEAVE_S * 1000) + 30)
        self._settle.timeout.connect(self.refresh)

    # --- Fragen -----------------------------------------------------------------------
    def is_fullscreen(self, monitor: Monitor) -> bool:
        """Ein Monitor, nach dem noch niemand gefragt hat, wird sofort angesehen."""
        if monitor not in self._screens:
            self._screens[monitor] = Screen()
            self.refresh()
        return self._screens[monitor].fullscreen

    def game(self, monitor: Monitor) -> int:
        state = self._screens.get(monitor)
        return state.game if state else 0

    # --- Steuerung --------------------------------------------------------------------
    def start(self) -> None:
        self._quick.start()

    def stop(self) -> None:
        self._quick.stop()
        self._settle.stop()

    def reset(self) -> None:
        """Monitore haben sich geändert: Alles neu, die Leisten fragen gleich wieder."""
        self._screens.clear()
        self._refill.clear()
        self._put_backs.clear()
        self._signature = ()

    def on_foreground(self, hwnd: int) -> None:
        """Fokuswechsel: sofort neu ansehen. Ist es ein Spiel, das Windows verkleinert hat, bekommt es den Bildschirm zurück."""
        monitor = self._refill.pop(hwnd, None)
        if monitor is not None:
            QTimer.singleShot(REFILL_MS, lambda: self._fill(hwnd, monitor))
        self.refresh()
        self._announce_front(hwnd)

    def focus_returned(self) -> None:
        """Ein PopWin-Menü hat den Fokus abgegeben. Ging er ans Spiel, sollen die Leisten im selben Moment gehen."""
        self.refresh()
        self._announce_front(win_api.foreground_window())

    def before_space_change(self, monitor: Monitor) -> None:
        """Gleich ändert sich der Arbeitsbereich: Windows passt dabei auch Spiele ein, die sich als maximiert melden
        (Valorant). Sie werden gemerkt und bekommen beim Zurückwechseln wieder den ganzen Bildschirm."""
        for hwnd in win_api.fullscreen_windows(monitor):
            self._refill[hwnd] = monitor

    # --- Innen ------------------------------------------------------------------------
    def _announce_front(self, hwnd: int) -> None:
        if not hwnd:
            return
        for monitor, state in list(self._screens.items()):
            if state.game == hwnd:
                self.game_focused.emit(monitor)

    def _fill(self, hwnd: int, monitor: Monitor) -> None:
        """Nur ohne Titelleiste: Ein Spiel im Fenstermodus bleibt, wie es ist."""
        if win_api.is_window(hwnd) and not win_api.is_minimized(hwnd) and win_api.foreground_window() == hwnd \
                and not win_api.has_caption(hwnd) and win_api.window_rect(hwnd) != monitor:
            win_api.fill_monitor(hwnd, monitor)
            self.refresh()

    def _put_back(self, hwnd: int, monitor: Monitor) -> bool:
        """Ein randloses Spiel vorn, das nicht genau auf dem Monitor liegt, weil es sich am Arbeitsbereich ausgerichtet hat
        oder Windows es eingepasst hat: zurück auf den ganzen Bildschirm, dann liegt es über Topbar und Taskbar."""
        if self._put_backs.get(hwnd, 0) >= MAX_PUT_BACK or not win_api.displaced_fullscreen(hwnd, monitor):
            return False
        if len(self._put_backs) > 256:
            self._put_backs.clear()
        self._put_backs[hwnd] = self._put_backs.get(hwnd, 0) + 1
        win_api.fill_monitor(hwnd, monitor)
        return True

    def _glance(self) -> None:
        """Der leichte Blick: Hat sich am Fokus oder an einem Spielfenster etwas getan? Nur dann der volle Durchlauf."""
        try:
            front = win_api.foreground_window()
            parts = [front, win_api.window_rect(front) if front else None]
            for state in self._screens.values():
                if state.game:
                    alive = win_api.is_window(state.game)
                    parts.append((state.game, alive and win_api.window_rect(state.game),
                                  alive and win_api.is_minimized(state.game)))
            signature = tuple(parts)
        except Exception:  # ein Fenster kann jederzeit verschwinden
            signature = ()
        if signature != self._signature or time.monotonic() - self._last_full >= FULL_S:
            self._signature = signature
            self.refresh()

    def refresh(self) -> None:
        """Der volle Durchlauf: ein EnumWindows für alle Monitore, dann die Regeln aus `step`."""
        if not self._screens:
            return
        now = time.monotonic()
        self._last_full = now
        monitors = list(self._screens)
        tops = win_api.top_windows(monitors)
        app_in_front = win_api.foreground_is_app()
        front = win_api.foreground_window()
        waiting = False
        for monitor in monitors:
            state = self._screens[monitor]
            alive = bool(state.game) and win_api.is_window(state.game)
            top, fills = tops.get(monitor, (0, False))
            if top and top == front and self._put_back(top, monitor):
                fills = True
            look = Look(top, fills, app_in_front, alive, alive and win_api.is_minimized(state.game))
            new = step(state, look, now)
            self._screens[monitor] = new
            waiting = waiting or new.leaving is not None
            if new.fullscreen != state.fullscreen:
                self.changed.emit(monitor, new.fullscreen)
        if waiting and not self._settle.isActive():
            self._settle.start()
