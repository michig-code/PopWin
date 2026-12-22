"""Gemeinsame Bausteine: Theme-Anbindung, AppBar-Leisten, Popups, Symbole."""
from __future__ import annotations

import ctypes
import logging
import os
import queue
import shutil
import threading
import time
from ctypes import wintypes

import shiboken6
from PySide6.QtCore import QPointF, QSize, QEvent, QFileInfo, QObject, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QIcon, QImage, QMouseEvent, QPainter, QPen, QPixmap, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractSlider, QAbstractSpinBox, QApplication, QComboBox, QHBoxLayout, QMenu, QPushButton, QScrollArea, QScrollBar,
    QVBoxLayout, QWidget,
)

from core import win_api
from core.fullscreen import FullscreenWatch
from core.monitor_manager import native_rect, screen_key
from ui import glass
from ui.animation import WindowAnimator, animate_menu

log = logging.getLogger(__name__)
ICON_FONT = ("Segoe Fluent Icons", "Segoe MDL2 Assets")


class G:
    """Zeichen der Windows-Symbolschrift."""
    SIGN_OUT = ""
    CHEVRON_UP = ""
    CLOUD = ""
    MIC = ""
    MIC_OFF = ""
    ETHERNET = ""
    WIFI = ""
    NO_NET = ""
    BATTERY = "\uE83F"
    BLUETOOTH = ""
    VOLUME = ""
    MUTE = ""
    START = ""
    SEARCH = ""
    SETTINGS = ""
    POWER = ""
    RESTART = ""
    LOCK = ""
    SLEEP = ""
    PLAY = ""
    PAUSE = ""
    NEXT = ""
    PREV = ""
    TRASH = ""
    REFRESH = ""
    TERMINAL = ""
    NEW = ""
    FOLDER = ""
    DOC = ""
    DISPLAY = ""
    PERSONALIZE = ""
    APP = ""
    WINDOWS = ""
    CLOSE = ""
    NOTE = ""
    CLOCK = ""
    CPU = ""
    MUSIC = ""
    PIN = ""
    NOVA = "\uECCB"  # Orbit mit Planet in der Mitte; als Schriftzeichen folgt es hell und dunkel von selbst
    RESET = ""
    MEMORY = ""
    GPU = ""
    NETWORK = ""
    DISK = ""
    LIST = ""
    CALENDAR = ""
    STOPWATCH = ""
    UPTIME = ""
    ADD = ""
    QUICK = ""
    DARK = ""
    QUIET = ""
    BELL = ""
    WIDGETS = ""
    SEND = "\ue724"
    STOP = "\ue71a"
    ANIMATION = ""
    WALLPAPER = "\uE91B"
    DEV = "\uEC7A"
    GAME = "\uE7FC"


def resettable(editor: QWidget, reset) -> QWidget:
    """Feld mit Knopf daneben, der es auf den Standardwert zurücksetzt."""
    host = QWidget()
    row = QHBoxLayout(host)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(4)
    row.addWidget(editor, 1)
    button = IconButton(G.RESET, "Auf Standard zurücksetzen")
    button.clicked.connect(lambda: reset())
    row.addWidget(button)
    return host


def set_prop(widget: QWidget, name: str, value) -> None:
    """Setzt eine QSS-Eigenschaft und zeichnet das Widget nur bei echter Änderung neu."""
    if widget.property(name) != value:
        widget.setProperty(name, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def _paint_orbit(painter: QPainter, size: int, color: str) -> None:
    """Novas Zeichen: Planet in der Mitte, Ring außen, ein kleiner Mond auf dem Ring. Einfarbig, wie die übrigen Symbole."""
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    middle = QPointF(size / 2, size / 2)
    ring = size * 0.40
    moon = middle + QPointF(ring * 0.707, -ring * 0.707)
    painter.setPen(QPen(QColor(color), max(1.2, size * 0.075)))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(middle, ring, ring)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(middle, size * 0.19, size * 0.19)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)  # Lücke im Ring, damit der Mond frei steht
    painter.drawEllipse(moon, size * 0.17, size * 0.17)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    painter.drawEllipse(moon, size * 0.105, size * 0.105)


_glyph_cache: dict[tuple[str, int, str], QIcon] = {}


def glyph_icon(glyph: str, size: int, color: str) -> QIcon:
    """Symbol aus der Symbolschrift; einmal gemalt, danach aus dem Speicher (die Suche fragt bei jeder Taste)."""
    key = (glyph, size, color)
    cached = _glyph_cache.get(key)
    if cached is not None:
        return cached
    if len(_glyph_cache) > 512:
        _glyph_cache.clear()
    icon = _glyph_cache[key] = _paint_glyph(glyph, size, color)
    return icon


def _paint_glyph(glyph: str, size: int, color: str) -> QIcon:
    ratio = 2
    pixmap = QPixmap(size * ratio, size * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    if glyph == G.NOVA:
        _paint_orbit(painter, size, color)
    else:
        font = QFont(ICON_FONT[0])
        font.setFamilies(list(ICON_FONT))
        font.setPixelSize(size)
        painter.setFont(font)
        painter.setPen(QColor(color))
        painter.drawText(QRect(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, glyph)
    painter.end()
    return QIcon(pixmap)


MAX_ICON_CACHE = 256
_icon_cache: dict[str, QIcon] = {}


def icon_for_target(target: str) -> QIcon:
    """Icon einer .exe, einer Verknüpfung oder eines Befehls; leer, wenn es keine Datei gibt. Wartet auf Windows:
    Wo viele neue Icons auf einmal kommen (Suche, Benachrichtigungen), besser icon_later."""
    if target in _icon_cache:
        return _icon_cache[target]
    # --- [Antigravity Start] Icons für interne PopWin-Pins (z. B. popwin:settings) ---
    if target.startswith("popwin:"):
        from core.replacements import app_icon
        app_name = target.removeprefix("popwin:")
        icon_file = app_icon(app_name)
        if os.path.exists(icon_file):
            icon = QIcon(icon_file)
            _icon_cache[target] = icon
            return icon
    # --- [Antigravity Ende] ---
    return _keep_icon(target, _load_icon(target))


def _load_icon(target: str) -> QImage | str:
    """Der langsame Teil: fragt Windows. Ohne QPixmap, deshalb auch in einem Hintergrund-Thread erlaubt.
    Ein Text ist der Pfad einer .ico-Datei; die lädt Qt danach selbst in allen Größen."""
    packaged = win_api.packaged_app_target(target)
    if packaged or target.lower().startswith("shell:appsfolder"):
        return _take_image(win_api.shell_item_hicon(packaged or target))
    path = target if os.path.exists(target) else shutil.which(target)
    if path and path.lower().endswith(".lnk"):
        path = win_api.shortcut_icon_file(path) or path
    if path and path.lower().endswith(".ico"):
        return path
    return _take_image(win_api.file_hicon(path)) if path else QImage()


def _keep_icon(target: str, loaded: QImage | str) -> QIcon:
    """Aus dem Geladenen ein QIcon machen und merken; nur im Hauptthread."""
    if isinstance(loaded, str):
        icon = QIcon(loaded)
        if not _has_pixels(icon):
            icon = _take_icon(win_api.file_hicon(target))  # Installer-Icons kann Qt nicht immer lesen, Windows schon
    else:
        icon = QIcon(QPixmap.fromImage(loaded)) if not loaded.isNull() else QIcon()
    if len(_icon_cache) >= MAX_ICON_CACHE:
        _icon_cache.pop(next(iter(_icon_cache)))
    _icon_cache[target] = icon
    return icon


class _IconLoader(QObject):
    """Ein einziger Hintergrund-Thread holt Icons von Windows; je nach Platte und Explorer dauert eins bis zu 1 s."""
    loaded = Signal(str, object)

    def __init__(self):
        super().__init__()
        self._queue: queue.Queue = queue.Queue()
        self._waiting: dict[str, list] = {}
        self.loaded.connect(self._finish)
        threading.Thread(target=self._work, name="PopWin-Icons", daemon=True).start()

    def request(self, target: str, use) -> None:
        waiting = self._waiting.setdefault(target, [])
        waiting.append(use)
        if len(waiting) == 1:
            self._queue.put(target)

    def _work(self) -> None:
        import pythoncom
        pythoncom.CoInitialize()
        while True:
            target = self._queue.get()
            try:
                result = _load_icon(target)
            except Exception:  # ein kaputtes Icon darf den Thread nie beenden
                log.debug("Icon nicht lesbar: %s", target, exc_info=True)
                result = QImage()
            try:
                self.loaded.emit(target, result)
            except RuntimeError:  # PopWin geht gerade zu
                return

    def _finish(self, target: str, result) -> None:
        icon = _icon_cache[target] if target in _icon_cache else _keep_icon(target, result)
        for use in self._waiting.pop(target, []):
            use(icon)


_icon_loader: _IconLoader | None = None


def icon_later(target: str, use) -> QIcon | None:
    """Wie icon_for_target, aber ohne Warten: ein schon bekanntes Icon sofort, sonst None, und `use(icon)` kommt im
    Hauptthread, sobald Windows es geliefert hat."""
    global _icon_loader
    if target in _icon_cache or target.startswith("popwin:"):
        return icon_for_target(target)
    if _icon_loader is None:
        _icon_loader = _IconLoader()
    _icon_loader.request(target, use)
    return None


def blank_icon() -> QIcon:
    """Durchsichtiger Platzhalter: Die Zeile ist gleich so hoch wie mit dem echten Icon und springt nicht."""
    icon = _glyph_cache.get(("", 48, ""))
    if icon is None:
        pixmap = QPixmap(48, 48)
        pixmap.fill(Qt.GlobalColor.transparent)
        icon = _glyph_cache[("", 48, "")] = QIcon(pixmap)
    return icon


def _has_pixels(icon: QIcon) -> bool:
    image = icon.pixmap(32, 32).toImage()
    return any(image.pixelColor(x, y).alpha() for x in range(0, image.width(), 3) for y in range(0, image.height(), 3))


def _take_image(handle: int) -> QImage:
    image = QImage.fromHICON(handle) if handle else QImage()
    if handle:
        win_api.destroy_icon(handle)
    return image


def _take_icon(handle: int) -> QIcon:
    image = _take_image(handle)
    return QIcon(QPixmap.fromImage(image)) if not image.isNull() else QIcon()


WINDOWS_CORNER = 8  # runder als 8 px rundet Windows keine Fenster


def uses_native_backdrop(meta: dict) -> bool:
    """Blur und Ecken von Windows nur bei Stilen, deren Ecken Windows auch so rund schafft.
    Bei runderen Stilen malt Windows sonst um die runde Fläche ein dunkles 8-px-Rechteck: die falschen Ecken."""
    return int(meta.get("corner") or 0) <= WINDOWS_CORNER


class ThemedWindow(QWidget):
    """Top-Level-Fenster, das Theme, Modus und Blur automatisch nachzieht."""
    THEMED_CHILDREN = ("Bar", "Panel", "Desklet")
    GUARDS_INPUT = True  # Mausrad und Maustasten 4/5 am Fenster abfangen, siehe WindowInput

    def __init__(self, ctx, flags, theme_name: str = "", translucent: bool = True):
        super().__init__(None, flags)
        self.ctx = ctx
        self.theme_name = theme_name
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, translucent)
        ctx.theme.changed.connect(self.apply_theme)

    def apply_theme(self) -> None:
        theme = self.ctx.theme
        # Listen, Dialoge und Tooltips malen mit den Grundfarben von Qt, und die folgen sonst Windows statt PopWin.
        scheme = Qt.ColorScheme.Light if theme.mode == "light" else Qt.ColorScheme.Dark
        hints = QGuiApplication.styleHints()
        if hints.colorScheme() != scheme:
            hints.setColorScheme(scheme)
        sheet = self.theme_sheet()
        # Ein Stylesheet neu zu setzen stylt das ganze Fenster neu und kostet beim Home-Menü spürbar Zeit.
        # Popups rufen das bei jedem Öffnen auf, deshalb nur, wenn sich Stil oder Hell/Dunkel wirklich geändert haben.
        if self.styleSheet() != sheet or self.property("popMode") != theme.mode:
            self.setProperty("popMode", theme.mode)
            for child in self.findChildren(QWidget):
                if child.objectName() in self.THEMED_CHILDREN:
                    child.setProperty("popMode", theme.mode)
            self.setStyleSheet(sheet)  # stylt auch bei gleichem Text neu, das braucht der Wechsel von Hell/Dunkel
        self._apply_window_effects(theme.meta(self.theme_name))
        glass.sync(self)

    def theme_sheet(self) -> str:
        """Das fertige Stylesheet des Fensters. Wer eigene Regeln braucht, hängt sie hier an, statt danach noch einmal
        setStyleSheet aufzurufen: Jeder Aufruf stylt das ganze Fenster neu."""
        return self.ctx.theme.stylesheet(self.theme_name)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.GUARDS_INPUT:
            WindowInput.attach(self)

    def mouse_step(self, step: int) -> bool | None:
        """Maustaste 4 (-1) oder 5 (+1). False: Dieses Fenster macht damit nichts Eigenes."""
        return False

    def _apply_window_effects(self, meta: dict) -> None:
        """Eigene Fensterrahmen (window_frame.NativeWindow) überschreiben das."""
        hwnd = int(self.winId())
        if meta["glass"] == "1" and self.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground):
            win_api.set_blur(hwnd, "none")  # das Glas malt ui/glass.py, mit eigener Form
            win_api.set_rounded(hwnd, False)
        elif self.native_backdrop():
            win_api.set_blur(hwnd, meta["blur"], self.ctx.theme.tint(self.theme_name))
            win_api.set_rounded(hwnd, meta["rounded"] == "1")
        else:  # die Fläche malt Qt selbst mit den runden Ecken aus dem Stil
            win_api.set_blur(hwnd, "none")
            win_api.set_rounded(hwnd, False)

    def native_backdrop(self) -> bool:
        # Ein deckendes Fenster hat keine durchsichtigen Ecken; dort braucht es die Rundung von Windows.
        if not self.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground):
            return True
        return uses_native_backdrop(self.meta())

    def meta(self) -> dict:
        return self.ctx.theme.meta(self.theme_name)


class IconButton(QPushButton):
    def __init__(self, glyph: str, tooltip: str = "", parent: QWidget | None = None, name: str = "IconButton"):
        super().__init__(glyph, parent)
        self.setObjectName(name)
        self.setToolTip(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)


class NovaButton(IconButton):
    """Ein gezeichnetes Symbol statt eines Schriftzeichens; die Farbe zieht es deshalb selbst nach."""

    def __init__(self, ctx, size: int, name: str = "IconButton"):
        super().__init__("", "Nova", name=name)
        self.ctx = ctx
        self.setIconSize(QSize(size, size))
        ctx.theme.changed.connect(self._tint)
        self._tint()

    def _tint(self) -> None:
        size = self.iconSize().width()
        self.setIcon(glyph_icon(G.NOVA, size, "#FFFFFF" if self.ctx.theme.mode == "dark" else "#202020"))


# Stufe -> (Pixel vom Rand, Sekunden, die die Maus dort bleiben muss)
PEEK_SECONDS = 1.5  # so lange bleibt die Leiste im Vollbild mindestens vorn
QUICK_MS = 120  # im Spiel: Leisten und Home-Menü kommen und gehen schneller als sonst
EDGE_LEVELS = {1: (1, 0.45), 2: (2, 0.3), 3: (6, 0.15), 4: (16, 0.06), 5: (40, 0.0)}


def edge_reveals(hot: bool, since: float | None, now: float, level: int) -> tuple[bool, float | None]:
    """Soll die Leiste erscheinen? Liefert das und ab wann die Maus am Rand steht."""
    if not hot:
        return False, None
    start = now if since is None else since
    return now - start >= EDGE_LEVELS.get(level, EDGE_LEVELS[3])[1], start


def in_hot_zone(x: int, y: int, area: tuple[int, int, int, int], edge: str, depth: int) -> bool:
    """Liegt der Mauszeiger am Rand, an dem die Leiste aufklappt?"""
    left, top, right, bottom = area
    # --- [Antigravity Start: Sidebar Support (links/rechts)] ---
    if edge in ("left", "right"):
        if not top <= y < bottom:
            return False
        return left <= x < left + depth if edge == "left" else right - depth <= x < right
    # --- [Antigravity Ende: Sidebar Support] ---
    if not left <= x < right:
        return False
    return top <= y < top + depth if edge == "top" else bottom - depth <= y < bottom


class ForegroundWatch(QObject):
    """Meldet sofort, wenn ein anderes Programm den Fokus bekommt - etwa ein Spiel nach einem Klick hinein.
    Eine einzige Meldung für alle Leisten; sie kommt im Hauptthread an, Maus und Tastatur bleiben unberührt."""
    changed = Signal(int)
    _instance: "ForegroundWatch | None" = None

    @classmethod
    def get(cls) -> "ForegroundWatch":
        if cls._instance is None:
            cls._instance = cls(QApplication.instance())
            cls._instance.hook = win_api.watch_foreground(cls._instance.changed.emit)
        return cls._instance


def scroll_page_instead(widget: QWidget | None, event) -> bool:
    """Das Mausrad scrollt die Seite. Es verstellt keine Felder, über denen der Zeiger zufällig gerade steht."""
    if widget is None or isinstance(widget, QScrollBar):
        return False
    # Bei Zahlenfeldern trifft das Rad zuerst das Textfeld im Inneren.
    fields = (QAbstractSpinBox, QComboBox, QAbstractSlider)
    if not isinstance(widget, fields) and not isinstance(widget.parentWidget(), fields):
        return False
    parent = widget.parentWidget()
    while parent is not None and not isinstance(parent, QScrollArea):
        parent = parent.parentWidget()
    if parent is None:
        return False
    QApplication.sendEvent(parent.verticalScrollBar(), event)
    return True


class WindowInput(QObject):
    """Mausrad über Feldern und die Maustasten 4 und 5, abgefangen am Fenster selbst, bevor Qt sie verteilt.
    Früher hingen dafür zwei Filter an der ganzen App: Jedes Ereignis jedes Widgets, auch jedes Neuzeichnen und jeder
    Stilwechsel (beim Öffnen der Einstellungen über 40.000), lief zweimal durch Python."""

    @classmethod
    def attach(cls, window: QWidget) -> None:
        handle = window.windowHandle()
        if handle is None or handle.property("popInput"):
            return
        handle.setProperty("popInput", True)
        guard = cls(handle)  # lebt und stirbt mit dem Windows-Fenster
        guard.window = window
        handle.installEventFilter(guard)

    def eventFilter(self, _watched, event) -> bool:
        kind = type(event)  # billiger als event.type(); Mausbewegungen und Neuzeichnen sind hier sofort durch
        if kind is QWheelEvent:
            if not shiboken6.isValid(self.window):
                return False
            return scroll_page_instead(self.window.childAt(event.position().toPoint()), event)
        if kind is QMouseEvent and event.button() in (Qt.MouseButton.BackButton, Qt.MouseButton.ForwardButton):
            if event.type() != QEvent.Type.MouseButtonPress or not shiboken6.isValid(self.window):
                return False
            return self.window.mouse_step(-1 if event.button() == Qt.MouseButton.BackButton else 1) is not False
        return False


class BarWindow(ThemedWindow):
    """Leiste, die sich per SHAppBarMessage ihren Platz reserviert.

    Der Desktop selbst wird nie angefasst - Wallpaper Engine läuft darunter unverändert weiter.
    """
    SIZE_KEY = "bar"
    GUARDS_INPUT = False  # keine Felder in Scrollbereichen
    AUTO_HIDE_FIELD = "auto_hide"
    _APPBAR_MESSAGE = 0x8000 + 0x50
    _TASKBAR_CREATED = ctypes.windll.user32.RegisterWindowMessageW("TaskbarCreated")

    def __init__(self, ctx, screen, edge: str, theme_name: str = ""):
        flags = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint
                 | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.NoDropShadowWindowHint)
        super().__init__(ctx, flags, theme_name)
        self._screen = screen
        self.screen_id = screen_key(screen)
        self.edge = edge
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._registered = False
        self._rect = None
        self._area = None
        self._placed = None
        self.slide_offset = 0  # so weit steht die Leiste gerade neben ihrem Platz, in echten Pixeln
        self._revealed = True
        self._hide_at = 0.0
        self._hot_since: float | None = None
        self._edge_timer = QTimer(self, interval=100)
        self._edge_timer.timeout.connect(self._watch_edge)
        self.animator = WindowAnimator(ctx, self, self._shift, scale=0.9, max_reduced=80)
        self._reposition_timer = QTimer(self, singleShot=True, interval=120)
        self._reposition_timer.timeout.connect(self.reposition)
        self._fullscreen = False
        self._peek_until = 0.0
        self._on_top = True
        self._fullscreen_timer = QTimer(self, interval=1000)
        self._fullscreen_timer.timeout.connect(self._check_fullscreen)
        self._edge_level_cache = self.option("edge_level")
        ctx.config.changed.connect(self._on_bar_config)
        self._watching = False  # hört auf Fokuswechsel
        self._reposition_later = False  # im Vollbild aufgeschoben: jede Platzänderung schrumpft sonst das Spiel

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.root = QWidget(self, objectName="Bar")
        self.root.setProperty("popEdge", edge)
        self.root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        outer.addWidget(self.root)

    @property
    def bar_screen(self):
        """Windows ersetzt Bildschirme beim Umschalten von Monitoren, das alte Objekt ist dann tot.
        Ohne diesen Ersatz schlägt jede Aktualisierung fehl und die Leiste bleibt in falscher Breite stehen."""
        if not shiboken6.isValid(self._screen):
            self._screen = self.ctx.monitors.by_key(self.screen_id) or QGuiApplication.primaryScreen()
        return self._screen

    def option(self, field: str):
        """Wert aus dem Profil dieses Monitors - im Sync-Modus also dem gemeinsamen."""
        return self.ctx.config.monitor(self.screen_id)[field]

    def _on_bar_config(self, key: str) -> None:
        if key == "profile":
            self._edge_level_cache = self.option("edge_level")

    def _shift(self, offset: int) -> None:
        self.slide_offset = offset
        if self._placed:
            x, y, width, height = self._placed
            # --- [Antigravity Start: Sidebar Support (links/rechts)] ---
            if self.edge in ("left", "right"):
                win_api.place_window(int(self.winId()), x + offset, y, width, height)
                return
            # --- [Antigravity Ende: Sidebar Support] ---
            win_api.place_window(int(self.winId()), x, y + offset, width, height)

    def _fade_in(self, length: int = 0) -> None:
        self.animator.enter(1.0, slide=-12 if self.edge in ("top", "left") else 12, length=length)  # [Antigravity: Sidebar Support]

    # --- Auto-Hide ---------------------------------------------------------------
    def auto_hides(self) -> bool:
        return self.option(self.AUTO_HIDE_FIELD)

    def reveal(self) -> None:
        self._sync_auto_hide(first=True)

    def _sync_auto_hide(self, first: bool = False) -> None:
        if self.auto_hides():
            self._edge_timer.start()
            self._revealed = False
            if first:
                self.hide()
            else:
                self.animator.leave()
        else:
            self._edge_timer.stop()
            self._revealed = True
            # [Antigravity: Auch mitten im Ausblenden (closing) wieder einblenden]
            if not self.isVisible() or self.animator.closing or first:
                self.show()
                self._fade_in()

    def show_then(self, action) -> None:
        """Blendet die Leiste ein und ruft `action` sofort auf: Menüs rechnen ihre Verschiebung selbst heraus."""
        if not self.auto_hides() or (self._revealed and self.isVisible()):
            action()
            return
        self._hide_at = time.monotonic() + 1.0
        self._revealed = True
        self.show()
        win_api.set_zorder(int(self.winId()), win_api.HWND_TOPMOST)
        self._on_top = True
        self._fade_in()
        action()

    def _keeps_open(self) -> bool:
        panel = PopupPanel._open_panel
        # Ein Menü, das gerade ausblendet, hält die Leiste nicht mehr: Sonst bliebe sie nach dem Klick ins Spiel noch vorn.
        open_panel = panel is not None and panel.isVisible() and not panel.animator.closing
        return QApplication.activePopupWidget() is not None or open_panel

    def _watch_edge(self) -> None:
        """Zeigt die Leiste, solange die Maus am Rand oder auf ihr ist."""
        if self._fullscreen and not self.peeking():
            return
        cursor = QCursor.pos()
        screen = self.bar_screen.geometry()
        ratio = self.bar_screen.devicePixelRatio()
        x = screen.x() + round((cursor.x() - screen.x()) * ratio)
        y = screen.y() + round((cursor.y() - screen.y()) * ratio)
        level = self._edge_level_cache
        hot = in_hot_zone(x, y, native_rect(self.bar_screen), self.edge, round(EDGE_LEVELS.get(level, EDGE_LEVELS[3])[0] * ratio))
        busy = self.frameGeometry().contains(cursor) or self._keeps_open()
        now = time.monotonic()
        hot, self._hot_since = edge_reveals(hot, self._hot_since, now, level)
        if hot or (self._revealed and busy):
            self._hide_at = now + 0.5
            if not self._revealed:
                self._revealed = True
                self.show()
                win_api.set_zorder(int(self.winId()), win_api.HWND_TOPMOST)
                self._on_top = True
                self._fade_in()
        elif self._revealed and now >= self._hide_at:
            self._revealed = False
            self.animator.leave()

    def dock(self) -> None:
        self.setScreen(self.bar_screen)
        self.setWindowOpacity(0)  # unsichtbar andocken; reveal() blendet alle Leisten gemeinsam ein
        self.show()
        self.apply_theme()
        win_api.appbar_register(int(self.winId()), self._APPBAR_MESSAGE)  # meldet nur an, der Arbeitsbereich bleibt
        self._registered = True
        # Läuft beim Start schon ein Spiel, darf die Leiste ihm keinen Platz wegnehmen - noch vor dem ersten Platzieren prüfen.
        self._fullscreen = self._ask_fullscreen()
        self.reposition()
        if not (hasattr(self.ctx, "_bar_sync_timer") and self.ctx._bar_sync_timer.isActive()):
            self._fullscreen_timer.start()
        if not self._watching:
            self._watching = True
            ForegroundWatch.get().changed.connect(self._on_foreground)

    def ensure_on_top(self) -> None:
        if self._on_top and self._registered and self.isVisible() and not win_api.is_topmost(int(self.winId())):
            win_api.set_zorder(int(self.winId()), win_api.HWND_TOPMOST)

    def _watch(self) -> FullscreenWatch | None:
        """Der gemeinsame Vollbild-Wächter (core/fullscreen.py), falls PopWin einen hat."""
        watch = getattr(self.ctx, "fullscreen", None)
        return watch if isinstance(watch, FullscreenWatch) else None

    def _ask_fullscreen(self) -> bool:
        monitor = native_rect(self.bar_screen)
        watch = self._watch()
        return watch.is_fullscreen(monitor) if watch is not None else win_api.fullscreen_on(monitor)

    def apply_fullscreen_state(self, fullscreen: bool) -> None:
        """Vom Vollbild-Wächter über main.py, regelmäßig und bei jeder Änderung.

        Wie die Windows-Taskleiste: Ein Vollbild entscheidet nur, ob die Leiste vorn oder hinter ihm liegt. Ihren Platz
        am Rand behält sie. Früher gab sie ihn im Vollbild frei und nahm ihn danach zurück; dabei passte Windows jedes Mal
        alle maximierten Fenster neu ein, auch das Spiel, und die Erkennung schaukelte sich hin und her."""
        self._enforce_placement()
        self._fullscreen = fullscreen
        self._place_in_z()
        if self._on_top and self._registered and self.isVisible():
            self.ensure_on_top()
        if not self._fullscreen and self._reposition_later:
            # Aufgeschobene Platzänderung nachholen: Start mit laufendem Spiel, oder das Design hat sich im Spiel geändert.
            self._reposition_later = False
            monitor = native_rect(self.bar_screen)
            had_space = self._rect is not None
            watch = self._watch()
            if watch is not None:
                watch.before_space_change(monitor)
            self.reposition()
            if not had_space and self._rect is not None and self.reserves_space():
                # Windows passt nur maximierte Fenster neu ein. Normale Fenster, die während des Spiels geöffnet oder
                # verschoben wurden, lägen sonst weiter unter Topbar und Taskbar.
                placer = getattr(self.ctx, "placer", None)
                if placer is not None:
                    placer.bars_returned(monitor)

    def _check_fullscreen(self, fresh: bool = False) -> None:
        """Ohne gemeinsamen Wächter (Tests, einzelne Leiste) prüft die Leiste selbst."""
        watch = self._watch()
        if watch is not None and fresh:
            watch.refresh()
        self.apply_fullscreen_state(self._ask_fullscreen())

    def _on_foreground(self, hwnd: int) -> None:
        """Ohne Wächter: Ein anderes Programm hat den Fokus. Ist es das Vollbild auf diesem Monitor, geht die Leiste sofort."""
        if not self._registered or not shiboken6.isValid(self) or self._watch() is not None:
            return  # der Wächter meldet das selbst (main.py)
        if hwnd and win_api.fullscreen_window_on(hwnd, native_rect(self.bar_screen)):
            self.release_to_game()
            return
        self._check_fullscreen(fresh=True)

    def release_if_game_in_front(self) -> None:
        """Ein Menü hat den Fokus abgegeben. Ging er ans Spiel, verschwindet die Leiste im selben Moment wie das Menü."""
        if not self._registered or not shiboken6.isValid(self):
            return
        watch = self._watch()
        if watch is not None:
            watch.focus_returned()
            return
        hwnd = win_api.foreground_window()
        if hwnd and win_api.fullscreen_window_on(hwnd, native_rect(self.bar_screen)):
            self.release_to_game()

    def release_to_game(self) -> None:
        """Das Vollbild hat (wieder) den Fokus: Hereinschauen endet, die Leiste gleitet hinter das Spiel."""
        self._fullscreen = True
        self._peek_until = 0.0
        self._hot_since = None
        if not self._on_top and self.auto_hides() and self._revealed:
            self._revealed = False  # lag schon hinter dem Spiel
            self.animator.leave()
        self._place_in_z()

    def peek(self) -> None:
        """Windows-Taste im Vollbild: Die Leiste kommt nach vorn, solange das Home-Menü offen ist oder die Maus auf ihr liegt.
        Sie gleitet herein wie das Home-Menü, statt plötzlich dazustehen."""
        self._peek_until = time.monotonic() + PEEK_SECONDS
        if self._fullscreen and not self._on_top:
            self._on_top = True
            self._revealed = True
            self._hide_at = self._peek_until  # Auto-Hide nimmt sie sonst beim nächsten Blick auf den Rand gleich wieder weg
            self.show()
            self._fade_in(QUICK_MS)  # macht sie sofort durchsichtig - erst danach nach vorn, sonst blitzt sie auf
            win_api.set_zorder(int(self.winId()), win_api.HWND_TOPMOST)
        self._place_in_z()
        glass.look_now(self)

    def behind_game(self) -> bool:
        """Liegt hinter einem Vollbild-Spiel oder -Video und ist nicht zu sehen: Dann spart sich die Leiste ihre Arbeit.
        Der Spielmodus lässt sich abschalten, dann arbeitet sie auch dahinter weiter."""
        return self._fullscreen and not self._on_top and bool(self.ctx.config.get("performance.game_mode", True))

    def peeking(self) -> bool:
        if time.monotonic() < self._peek_until:
            return True
        if self._peek_until and (self._keeps_open() or self.frameGeometry().contains(QCursor.pos())):
            return True
        self._peek_until = 0.0
        return False

    def _place_in_z(self) -> None:
        on_top = not self._fullscreen or self.peeking()
        if on_top != self._on_top:
            self._on_top = on_top
            if on_top:
                win_api.set_zorder(int(self.winId()), win_api.HWND_TOPMOST)
            else:
                self._sink()

    def _sink(self) -> None:
        """Zurück ins Spiel: schnell hinausgleiten und dann hinter dem Spiel liegen, statt einfach wegzuspringen."""
        hwnd = int(self.winId())

        def behind() -> None:
            if not self._on_top:  # inzwischen wieder geholt
                win_api.set_zorder(hwnd, win_api.HWND_BOTTOM)

        if not self.isVisible() or self.animator.closing:
            behind()
            return
        if self.auto_hides():
            self._revealed = False
            self.animator.leave(behind, length=QUICK_MS)
        else:
            self.animator.leave(behind, hide=False, length=QUICK_MS)  # bleibt da, für die Zeit nach dem Spiel

    def undock(self) -> None:
        self._fullscreen_timer.stop()
        self._edge_timer.stop()
        self._reposition_timer.stop()
        if self._watching:
            self._watching = False
            ForegroundWatch.get().changed.disconnect(self._on_foreground)
        if self._registered:
            self._registered = False
            win_api.appbar_remove(int(self.winId()))
        self.hide()

    def reposition(self) -> None:
        if not self._registered:
            return
        hold = self._fullscreen or self._game_behind()
        if hold:
            # Ändert sich hier der reservierte Platz, passt Windows alle maximierten Fenster neu ein -
            # auch Spiele und Videos, die sich als maximiert melden (Valorant, Discord). Sie rutschten unter die Topbar.
            # Das gilt auch beim Start von PopWin: Dann steht die Leiste schon da, nimmt sich ihren Platz aber erst nach dem Spiel.
            self._reposition_later = True
            if self._rect is not None:
                return
        monitor = native_rect(self.bar_screen)
        ratio = self.bar_screen.devicePixelRatio()
        size = round(self.bar_size() * ratio)
        margin = round(self.bar_margin() * ratio)
        hwnd = int(self.winId())
        # Der Abstand gilt auf beiden Seiten: zum Bildschirmrand und zu den Fenstern.
        # Ohne Reservierung gehen Fenster bis zum Rand und die Leiste schwebt darüber.
        thickness = size + 2 * margin if self.reserves_space() else 0
        if hold:
            left, top, right, bottom = monitor  # an den Rand stellen, ohne Platz zu nehmen
        else:
            rect = win_api.appbar_set_pos(hwnd, self.edge, monitor, thickness, self._rect)
            self._rect = rect
            left, top, right, bottom = rect if thickness else monitor
        # --- [Antigravity Start: Sidebar Support (links/rechts)] ---
        if self.edge in ("left", "right"):
            x = left + margin if self.edge == "left" else right - size - margin
            self._area = (top + margin, bottom - margin, x, size)
            self.apply_geometry()
            return
        # --- [Antigravity Ende: Sidebar Support] ---
        y = top + margin if self.edge == "top" else bottom - size - margin
        self._area = (left + margin, right - margin, y, size)
        self.apply_geometry()

    def _game_behind(self) -> bool:
        """Vor dem ersten Platznehmen (Start, Neustart, Leiste wieder eingeschaltet): Liegt auf dem Monitor ein Vollbild,
        auch verdeckt oder während ein PopWin-Fenster den Fokus hat, wartet die Leiste.
        Ist aber eine normale App vorn (Alt+Tab aus dem Spiel), nimmt sie sich ihren Platz: Sonst bekämen Apps den ganzen
        Bildschirm und lägen über Topbar und Taskbar. Beim Zurückwechseln gibt sie ihn wieder frei."""
        if self._rect is not None or not self.reserves_space():
            return False
        monitor = native_rect(self.bar_screen)
        return win_api.fullscreen_present(monitor) and not win_api.normal_app_in_front(monitor)

    def reserves_space(self) -> bool:
        return not self.auto_hides()

    def bar_size(self) -> int:
        return int(self.meta()[self.SIZE_KEY])

    def bar_margin(self) -> int:
        return int(self.meta()["margin"])

    def apply_geometry(self) -> None:
        # --- [Antigravity Start: Sidebar Support (links/rechts)] ---
        if self.edge in ("left", "right"):
            top, bottom, x, size = self._area
            self._place(x, top, size, bottom - top)
            return
        # --- [Antigravity Ende: Sidebar Support] ---
        left, right, y, size = self._area
        self._place(left, y, right - left, size)

    def _place(self, x: int, y: int, width: int, height: int) -> None:
        if (x, y, width, height) != self._placed:
            self._placed = (x, y, width, height)
            win_api.place_window(int(self.winId()), x, y, width, height)
            # Qt erfährt die Größe sonst erst später und stellt beim nächsten Layout den alten Wert her.
            ratio = self.bar_screen.devicePixelRatio()
            self.resize(round(width / ratio), round(height / ratio))

    def _enforce_placement(self) -> None:
        """Holt die Leiste zurück, falls Qt oder ein anderes Programm sie verändert hat."""
        if not self._placed or self.animator.running or not self.isVisible():
            return
        x, y, width, height = self._placed
        actual = win_api.window_rect(int(self.winId()))
        expected = (x, y, x + width, y + height)
        if any(abs(a - b) > 1 for a, b in zip(actual, expected)):
            win_api.place_window(int(self.winId()), x, y, width, height)
        # --- [Antigravity Start] Qt-Fenstergröße mit nativer Platzierung synchron halten ---
        ratio = self.bar_screen.devicePixelRatio()
        wanted = QSize(round(width / ratio), round(height / ratio))
        if self.size() != wanted:
            self.resize(wanted)
        # --- [Antigravity Ende] ---

    def set_theme_name(self, name: str) -> None:
        self.theme_name = name
        self.apply_theme()

    def apply_theme(self) -> None:
        super().apply_theme()
        self.on_meta_changed(self.meta())
        self.reposition()

    def native_backdrop(self) -> bool:
        return True  # die Leisten regeln Blur und Ecken selbst (Taskbar: _apply_native_backdrop)

    def on_meta_changed(self, meta: dict) -> None:
        pass

    def nativeEvent(self, event_type, message):
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == self._APPBAR_MESSAGE:
            if msg.wParam == win_api.ABN_POSCHANGED:
                self._reposition_timer.start()
        elif msg.message == self._TASKBAR_CREATED and self._registered:
            win_api.appbar_register(int(self.winId()), self._APPBAR_MESSAGE)
            self._rect = None
            self._reposition_timer.start()
        return False, 0

    def contextMenuEvent(self, event) -> None:
        self.ctx.show_context_menu(event.globalPos(), desktop=False)


MENU_SIZES = {"kompakt": (3, 8), "normal": (6, 10), "gross": (9, 14)}


def style_menu(ctx, menu: QMenu, theme_name: str = "") -> None:
    """Das Aussehen aus den Einstellungen unter Kontextmenü, für jedes Rechtsklickmenü von PopWin gleich."""
    config = ctx.config.get("context_menu")
    theme = ctx.theme
    name = config["theme"] or theme_name or theme.current
    vertical, horizontal = MENU_SIZES.get(config["size"], MENU_SIZES["normal"])
    font = config["font_size"]
    menu.setProperty("popMode", theme.mode)
    menu.setStyleSheet(theme.stylesheet(name) + (
        f"\nQMenu {{ font-size: {font}px; }}"
        f"\nQMenu::item {{ padding: {vertical}px {horizontal + 8}px {vertical}px {horizontal}px; font-size: {font}px; }}"
        f"\nQMenu::icon {{ padding-left: {horizontal}px; }}"))
    menu.setWindowOpacity(config["opacity"])


def dress_menu(ctx, menu: QMenu, theme_name: str = "") -> None:
    """Der Hintergrund kommt von Windows und geht erst, wenn das Fenster existiert."""
    name = ctx.config.get("context_menu.theme") or theme_name
    meta = ctx.theme.meta(name)
    hwnd = int(menu.winId())
    clear = meta["glass"] == "1"
    win_api.set_blur(hwnd, "none" if clear else meta["blur"], ctx.theme.tint(name))
    win_api.set_rounded(hwnd, meta["rounded"] == "1" and not clear)
    glass.sync_menu(ctx, menu, clear)


def themed_menu(ctx, parent: QWidget, theme_name: str = "") -> QMenu:
    """Rechtsklickmenü im eingestellten Stil, das weich erscheint und verschwindet."""
    menu = QMenu(parent)
    menu.setWindowFlags(menu.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
    menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    style_menu(ctx, menu, theme_name)
    menu.aboutToShow.connect(lambda: dress_menu(ctx, menu, theme_name))
    animate_menu(ctx, menu)
    return menu


class PopupPanel(ThemedWindow):
    """Aufklappendes Fenster, das sich beim Klick daneben schließt, weich rein und raus.

    Kein Qt-Popup: Das schließt sich sofort und ohne Animation, und es klappt zu, wenn es per
    Hotkey aus einer anderen App den Fokus holt.
    """

    WINDOW_KIND = Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint
    CENTERED = False  # waagerecht in der Bildschirmmitte statt am Knopf
    UNDER_ANCHOR = False  # waagerecht mittig unter (oder über) dem Knopf statt an seiner linken Kante
    ANIM_SCALE = 0.85
    ANIM_MAX_REDUCED = 80
    ANIM_MAX_DURATION = 0
    _open_panel: "PopupPanel | None" = None  # die Leisten nehmen keinen Fokus, Klicks dort schließen sonst nichts

    def __init__(self, ctx, theme_name: str = "", shift=None):
        flags = self.WINDOW_KIND | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
        super().__init__(ctx, flags, theme_name)
        self.animator = WindowAnimator(
            ctx, self, shift,
            scale=self.ANIM_SCALE,
            max_reduced=self.ANIM_MAX_REDUCED,
            max_duration=self.ANIM_MAX_DURATION,
        )
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.panel = QWidget(self, objectName="Panel")
        self.panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        outer.addWidget(self.panel)
        self.body = QVBoxLayout(self.panel)
        self.body.setContentsMargins(12, 12, 12, 12)
        self.body.setSpacing(8)

    def dismiss(self) -> None:
        self.animator.leave()

    def closeEvent(self, event) -> None:
        # close() von außen: weich ausblenden, das Fenster bleibt für das nächste Öffnen bestehen.
        # Beim Beenden muss es sich schließen lassen, sonst blockiert es das Ende von PopWin.
        if self.ctx.is_exiting():
            event.accept()
            return
        event.ignore()
        self.dismiss()

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.WindowDeactivate:
            QTimer.singleShot(0, self._deactivated)
        return super().event(event)

    def _deactivated(self) -> None:
        self.dismiss()
        # Zurück ins Spiel geklickt: Leisten und Menü gehen gemeinsam, nicht erst, wenn Windows den Wechsel meldet.
        for bar in list(getattr(self.ctx, "bars", [])):
            bar.release_if_game_in_front()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.dismiss()
        else:
            super().keyPressEvent(event)

    def toggle_at(self, anchor: QWidget, prepare=None) -> None:
        if self.isVisible() and not self.animator.closing:
            self.dismiss()
            return
        if prepare:
            prepare()
        self.show_at(anchor)

    def _take_over(self) -> None:
        current = PopupPanel._open_panel
        if current is not None and current is not self:
            current.dismiss()
        PopupPanel._open_panel = self

    def show_at(self, anchor: QWidget, bar_gap: int = 0) -> None:
        """bar_gap: Abstand zur ganzen Leiste. Ohne ihn hängt das Fenster direkt am Knopf, die schwebende Taskbar ragt darüber."""
        self._take_over()
        self.apply_theme()
        self.adjustSize()
        screen = anchor.screen().availableGeometry()
        # Beim Ein- und Ausblenden steht die Leiste kurz daneben; das Menü richtet sich nach ihrem festen Platz.
        offset = round(getattr(anchor.window(), "slide_offset", 0) / anchor.devicePixelRatio())
        # --- [Antigravity Start: Sidebar Support (links/rechts)] ---
        bar_edge = getattr(anchor.window(), "edge", "bottom")
        if bar_edge in ("left", "right"):
            top_left = anchor.mapToGlobal(QPoint(0, 0)) - QPoint(offset, 0)
            bar_x = anchor.window().mapToGlobal(QPoint(0, 0)).x() - offset
            bar_w = anchor.window().width()
            gap = bar_gap or 8
            x = (bar_x + bar_w + gap) if bar_edge == "left" else (bar_x - self.width() - gap)
            x = min(max(x, screen.left() + 4), screen.right() - self.width() - 4)
            y = screen.center().y() - self.height() // 2 if self.CENTERED else top_left.y()
            y = min(max(y, screen.top() + 4), screen.bottom() - self.height() - 4)
            self.move(x, y)
            self.setWindowOpacity(0)  # sonst steht das Menü bis zum Start der Animation kurz voll da
            self.show()
            win_api.force_foreground(int(self.winId()))
            self.activateWindow()
            self.setFocus()
            self.animator.enter(1.0, slide=-8 if bar_edge == "left" else 8)
            return
        # --- [Antigravity Ende: Sidebar Support] ---
        top_left = anchor.mapToGlobal(QPoint(0, 0)) - QPoint(0, offset)
        if self.CENTERED:
            x = screen.center().x() - self.width() // 2
        elif self.UNDER_ANCHOR:
            x = top_left.x() + anchor.width() // 2 - self.width() // 2
        else:
            x = top_left.x()
        x = min(max(x, screen.left() + 4), screen.right() - self.width() - 4)
        below = top_left.y() + anchor.height() + 6
        opens_below = below + self.height() <= screen.bottom()
        y = below if opens_below else top_left.y() - self.height() - 6
        if bar_gap and not opens_below:
            bar_top = anchor.window().mapToGlobal(QPoint(0, 0)).y() - offset
            y = bar_top - self.height() - bar_gap
        self.move(x, y)
        self.setWindowOpacity(0)  # sonst steht das Menü bis zum Start der Animation kurz voll da
        self.show()
        win_api.force_foreground(int(self.winId()))
        self.activateWindow()
        self.setFocus()
        self.animator.enter(1.0, slide=-8 if opens_below else 8)
