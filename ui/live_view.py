"""Live-Bild (Bild-im-Bild): eine laufende App als kleines, skalierbares Fenster, das weiterläuft, auch hinter einem
Vollbild-Programm. Das Bild liefert Windows selbst (DWM-Thumbnail), PopWin zeichnet nichts nach.

Klick zeigt darüber eine Leiste im PopWin-Stil: links „Immer oben“ (aus: rotes / durch das Symbol), rechts
„Schließen“ (beendet nur das Live-Bild). Doppelklick holt die echte App nach vorn. Minimiert man die App, schiebt
PopWin sie statt dessen fast ganz aus dem Bild, damit das Bild weiterläuft (core/parking.py merkt sich das)."""
from __future__ import annotations

import logging

import shiboken6
from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from core import i18n, parking, win_api
from ui.base import ICON_FONT, G

log = logging.getLogger(__name__)

MIN_WIDTH = 160
DEFAULT_WIDTH = 400
EDGE = 10  # an den Rändern so breit zum Ziehen der Größe
BAR_HEIGHT = 34
BAR_HIDE_MS = 3000
WATCH_MS = 250  # so oft schauen: lebt die App noch, wurde sie minimiert, ist das Bild noch oben?


def fit_size(source: tuple[int, int], width: int) -> QSize:
    """Fenstergröße mit dem Seitenverhältnis der App."""
    w, h = source
    if w <= 0 or h <= 0:
        return QSize(width, round(width * 9 / 16))
    return QSize(width, max(60, round(width * h / w)))


class PinButton(QPushButton):
    """„Immer oben“: Ist es aus, liegt ein roter Strich quer über dem Symbol."""

    def __init__(self, parent=None):
        super().__init__(G.PIN, parent, objectName="LiveBarButton")  # einfarbig: der rote Strich muss sichtbar sein
        self.on = True
        self.setFixedSize(30, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_on(self, on: bool) -> None:
        self.on = on
        self.setToolTip(i18n.translate("Immer oben: an") if on else i18n.translate("Immer oben: aus"))
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.on:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor("#E5484D"), 2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        box = QRectF(self.rect()).adjusted(8, 5, -8, -5)
        painter.drawLine(box.bottomLeft(), box.topRight())
        painter.end()


class LiveBar(QWidget):
    """Leiste über dem Live-Bild. Eigenes Fenster: Das Bild von Windows läge sonst über ihr."""

    def __init__(self, view: "LiveView"):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.view = view
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 4, 6, 4)
        self.pin = PinButton(self)
        self.pin.clicked.connect(view.toggle_on_top)
        close = QPushButton(G.CLOSE, self, objectName="LiveBarButton")
        close.setFixedSize(30, 26)
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setToolTip(i18n.translate("Live-Bild schließen"))
        close.clicked.connect(view.close_view)
        row.addWidget(self.pin)
        row.addStretch(1)
        row.addWidget(close)
        self._hide = QTimer(self, singleShot=True, interval=BAR_HIDE_MS)
        self._hide.timeout.connect(self._maybe_hide)

    def colors(self) -> tuple[QColor, QColor]:
        meta = self.view.ctx.theme.meta()
        light = self.view.ctx.theme.mode == "light"
        background = QColor("#F3F3F3" if light else "#202020")
        accent = QColor(meta.get("ind_light" if light else "ind", "#5B8DEF"))
        return background, accent

    def apply_theme(self) -> None:
        background, accent = self.colors()
        text = "#111111" if background.lightness() > 128 else "#F2F2F2"
        self.setStyleSheet(f"""
            QPushButton#LiveBarButton {{ background: transparent; border: none; border-radius: 6px; color: {text};
                                         font-family: "{ICON_FONT[0]}", "{ICON_FONT[1]}"; font-size: 13px; }}
            QPushButton#LiveBarButton:hover {{ background: {accent.name()}40; }}
        """)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        background, _accent = self.colors()
        background.setAlpha(235)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(background)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 9, 9)
        painter.end()

    def show_over(self) -> None:
        self.apply_theme()
        self.pin.set_on(self.view.on_top)
        view = self.view.frameGeometry()
        self.setGeometry(view.x(), view.y() - BAR_HEIGHT - 4, view.width(), BAR_HEIGHT)
        self.show()
        self.raise_()
        self._hide.start()

    def enterEvent(self, event) -> None:
        self._hide.stop()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hide.start()
        super().leaveEvent(event)

    def _maybe_hide(self) -> None:
        if not self.underMouse():
            self.hide()


class LiveView(QWidget):
    """Ein Live-Bild einer App. `ctx.live` (LiveViews) verwaltet alle offenen."""

    def __init__(self, ctx, hwnd: int, manager: "LiveViews"):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.ctx, self.source, self.manager = ctx, hwnd, manager
        self.on_top = bool(ctx.config.get("live_view.on_top", True))
        self.thumbnail = 0
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setMinimumSize(MIN_WIDTH, 90)
        self.bar = LiveBar(self)
        self._press: tuple[QPoint, QRect, str] | None = None
        self._click = QTimer(self, singleShot=True, interval=230)
        self._click.timeout.connect(self._single_click)
        self._watch = QTimer(self, interval=WATCH_MS)
        self._watch.timeout.connect(self._check)
        self._source_state: tuple | None = None  # Zustand der App beim letzten Blick (minimiert, geparkt, Größe)
        self._warned = False

    # --- Anzeigen ---------------------------------------------------------------------
    def start(self) -> bool:
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.on_top)
        place = (self.ctx.config.get("live_view.places") or {}).get(self._app_key())
        self.show()  # erst mit Fenster kann Windows das Bild hineinlegen
        self.thumbnail = win_api.thumbnail_register(int(self.winId()), self.source)
        if not self.thumbnail:
            self.hide()
            return False
        if place and len(place) == 4:
            self.setGeometry(*place)
            self._fit_to_source()  # gemerkter Platz, aber die Form kommt immer von der App
        else:
            size = fit_size(win_api.thumbnail_source_size(self.thumbnail), DEFAULT_WIDTH)
            area = self.screen().availableGeometry()
            self.setGeometry(area.right() - size.width() - 24, area.bottom() - size.height() - 24, size.width(), size.height())
        self._update_thumbnail()
        self._watch.start()
        # Direkt nach dem Anzeigen übernimmt DWM das Bild manchmal nur als Standbild; ein neues Zielrechteck (wie beim
        # Größe ändern) bzw. ein Neu-Einhängen, sobald das Fenster sicher sichtbar ist, bringt es zum Laufen.
        for delay in (100, 400, 1200):
            QTimer.singleShot(delay, self._wake)
        QTimer.singleShot(300, self._reattach)
        return True

    def _app_key(self) -> str:
        try:
            return (win_api.window_exe(self.source) or "").lower()
        except OSError:
            return ""

    def _update_thumbnail(self) -> None:
        if self.thumbnail:
            ratio = self.devicePixelRatioF() or 1.0
            win_api.thumbnail_fill(self.thumbnail, (0, 0, round(self.width() * ratio), round(self.height() * ratio)))

    def _fit_to_source(self) -> None:
        """Form wie die App: Breite und Platz bleiben, die Höhe folgt ihrem Seitenverhältnis (sonst schwarze Balken).
        Solange die App minimiert ist, meldet Windows nur eine Mini-Größe, dann bleibt alles."""
        if not self.thumbnail or win_api.is_minimized(self.source):
            return
        size = fit_size(win_api.thumbnail_source_size(self.thumbnail), self.width())
        if abs(size.height() - self.height()) > 2:
            self.resize(size)

    def _wake(self) -> None:
        """Bild kurz 1 px kleiner und gleich wieder richtig setzen: weckt ein stehendes DWM-Bild, wie Größe ändern."""
        if not shiboken6.isValid(self) or not self.thumbnail or not self.isVisible():
            return
        self._fit_to_source()
        ratio = self.devicePixelRatioF() or 1.0
        width, height = round(self.width() * ratio), round(self.height() * ratio)
        win_api.thumbnail_fill(self.thumbnail, (0, 0, max(1, width - 1), max(1, height - 1)))
        win_api.thumbnail_fill(self.thumbnail, (0, 0, width, height))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_thumbnail()
        if self.bar.isVisible():
            self.bar.show_over()

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        if self.bar.isVisible():
            self.bar.show_over()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(12, 12, 14))  # hinter dem Bild, falls die App kurz nichts liefert
        painter.end()

    # --- Immer oben, Schließen ---------------------------------------------------------
    def toggle_on_top(self) -> None:
        self.set_on_top(not self.on_top)

    def set_on_top(self, on: bool) -> None:
        self.on_top = on
        self.ctx.config.set("live_view.on_top", on)
        geometry = self.geometry()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, on)
        self.setGeometry(geometry)
        self.show()  # Qt baut das Fenster für die neue Flagge neu: Bild neu einhängen
        if self.thumbnail:
            win_api.thumbnail_unregister(self.thumbnail)
        self.thumbnail = win_api.thumbnail_register(int(self.winId()), self.source)
        self._update_thumbnail()
        self.bar.pin.set_on(on)

    def close_view(self) -> None:
        self.manager.close(self.source)

    def shutdown(self) -> None:
        self._watch.stop()
        places = dict(self.ctx.config.get("live_view.places") or {})
        key = self._app_key()
        if key:
            g = self.geometry()
            places[key] = [g.x(), g.y(), g.width(), g.height()]
            self.ctx.config.set("live_view.places", places, notify=False)
        if self.thumbnail:
            win_api.thumbnail_unregister(self.thumbnail)
            self.thumbnail = 0
        self.bar.hide()
        self.bar.deleteLater()
        self.hide()
        self.deleteLater()

    def _check(self) -> None:
        """App weg: Bild weg. App minimiert: statt dessen parken, damit das Bild weiterläuft. Immer oben halten."""
        if not shiboken6.isValid(self):
            return
        if not win_api.is_window(self.source):
            self.close_view()
            return
        if win_api.is_minimized(self.source):
            try:
                self.manager.park(self.source)
            except Exception:  # noqa: BLE001 - im Timer gingen Fehler sonst still verloren
                log.exception("Live-Bild: App ließ sich nicht parken")
            if win_api.is_minimized(self.source) and not self._warned:
                self._warned = True
                log.warning("Live-Bild: App bleibt minimiert, Windows zeigt dann nur ein stehendes Bild (%s)", self._app_key())
        state = self._read_state()
        if state != self._source_state:
            changed = self._source_state is not None
            self._source_state = state
            if changed:  # minimiert, geparkt, zurückgeholt oder neue Größe: Bild neu einhängen, sonst bleibt es oft schwarz
                for delay in (150, 900):
                    QTimer.singleShot(delay, self._reattach)
        if self.on_top:
            win_api.set_zorder(int(self.winId()), win_api.HWND_TOPMOST)  # auch über ein Vollbild, das sich vordrängt

    def _read_state(self) -> tuple:
        try:
            left, top, right, bottom = win_api.window_rect(self.source)
        except (OSError, TypeError, ValueError):
            left = top = right = bottom = 0
        return (bool(win_api.is_minimized(self.source)), self.manager.is_parked(self.source), right - left, bottom - top)

    def _reattach(self) -> None:
        """Das Bild neu bei Windows anmelden: Nach Minimieren oder Parken liefert die alte Verbindung manchmal nur Schwarz."""
        if not shiboken6.isValid(self) or not self.isVisible() or not win_api.is_window(self.source):
            return
        fresh = win_api.thumbnail_register(int(self.winId()), self.source)
        if not fresh:
            log.warning("Live-Bild: Bild ließ sich nicht neu einhängen (%s)", self._app_key())
            return
        if self.thumbnail:
            win_api.thumbnail_unregister(self.thumbnail)
        self.thumbnail = fresh
        self._wake()

    # --- Maus: verschieben, Größe, Klick, Doppelklick -----------------------------------
    def _edge(self, point: QPoint) -> str:
        right = point.x() >= self.width() - EDGE
        bottom = point.y() >= self.height() - EDGE
        left = point.x() <= EDGE
        return "corner" if right and bottom else "right" if right else "bottom" if bottom else "left" if left else ""

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = (event.globalPosition().toPoint(), self.geometry(), self._edge(event.position().toPoint()))
            self._moved = False

    def mouseMoveEvent(self, event) -> None:
        point = event.position().toPoint()
        edge = self._edge(point)
        cursors = {"corner": Qt.CursorShape.SizeFDiagCursor, "right": Qt.CursorShape.SizeHorCursor,
                   "left": Qt.CursorShape.SizeHorCursor, "bottom": Qt.CursorShape.SizeVerCursor}
        if self._press is None:
            self.setCursor(cursors.get(edge, Qt.CursorShape.ArrowCursor))
            return
        start, geometry, grabbed = self._press
        delta = event.globalPosition().toPoint() - start
        if delta.manhattanLength() > 3:
            self._moved = True
        if not grabbed:
            self.move(geometry.topLeft() + delta)
            return
        source = win_api.thumbnail_source_size(self.thumbnail) if self.thumbnail else (16, 9)
        if grabbed == "bottom":
            height = max(self.minimumHeight(), geometry.height() + delta.y())
            width = round(height * source[0] / max(1, source[1]))
        else:
            change = -delta.x() if grabbed == "left" else delta.x()
            width = max(MIN_WIDTH, geometry.width() + change)
        size = fit_size(source, width)
        x = geometry.right() - size.width() + 1 if grabbed == "left" else geometry.x()
        self.setGeometry(x, geometry.y(), size.width(), size.height())

    def mouseReleaseEvent(self, event) -> None:
        moved = getattr(self, "_moved", False)
        self._press = None
        if event.button() == Qt.MouseButton.LeftButton and not moved:
            self._click.start()  # kurz warten: vielleicht wird es ein Doppelklick

    def mouseDoubleClickEvent(self, event) -> None:
        self._click.stop()
        self.manager.bring_back(self.source)

    def _single_click(self) -> None:
        if self.bar.isVisible():
            self.bar.hide()
        else:
            self.bar.show_over()


class LiveViews:
    """Alle Live-Bilder und die dafür geparkten Fenster."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.views: dict[int, LiveView] = {}
        self.parked: dict[int, dict] = {}

    def show(self, hwnd: int) -> bool:
        if not hwnd or not win_api.is_window(hwnd):
            return False
        if hwnd in self.views:
            self.views[hwnd].raise_()
            return True
        view = LiveView(self.ctx, hwnd, self)
        if not view.start():
            view.deleteLater()
            return False
        self.views[hwnd] = view
        return True

    def show_foreground(self) -> bool:
        """Tastenkürzel: Live-Bild für das Fenster vorne."""
        return self.show(win_api.foreground_window())

    def park(self, hwnd: int) -> None:
        parked = win_api.park_window(hwnd)
        log.info("Live-Bild: App geparkt: %s", bool(parked))
        if parked:
            if hwnd in self.parked:  # wieder minimiert, nachdem sie hervorgeholt wurde: alten Platz behalten
                parked = dict(parked, rect=self.parked[hwnd]["rect"], maximized=self.parked[hwnd]["maximized"])
            self.parked[hwnd] = parked
            parking.save(list(self.parked.values()))

    def is_parked(self, hwnd: int) -> bool:
        return hwnd in self.parked

    def unpark(self, hwnd: int, activate: bool = True) -> None:
        parked = self.parked.pop(hwnd, None)
        if parked:
            win_api.unpark_window(parked, activate)
            parking.save(list(self.parked.values()))

    def bring_back(self, hwnd: int) -> None:
        """Doppelklick aufs Bild: die echte App nach vorn, geparkt oder nicht."""
        if hwnd in self.parked:
            self.unpark(hwnd)
        else:
            win_api.activate_window(hwnd)

    def close(self, hwnd: int) -> None:
        view = self.views.pop(hwnd, None)
        if view is not None and shiboken6.isValid(view):
            view.shutdown()
        self.unpark(hwnd, activate=False)  # ohne Live-Bild gibt es keinen Grund mehr, sie versteckt zu halten

    def close_all(self) -> None:
        """Beim Beenden von PopWin: alle Bilder zu, alle geparkten Fenster zurück."""
        for hwnd in list(self.views):
            self.close(hwnd)
        for hwnd in list(self.parked):
            self.unpark(hwnd, activate=False)
