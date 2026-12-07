"""Live-Bild (Bild-im-Bild): eine laufende App als kleines, skalierbares Fenster, das weiterläuft, auch hinter einem
Vollbild-Programm. Das Bild liefert Windows selbst (DWM-Thumbnail), PopWin zeichnet nichts nach.

Fährt die Maus über das Bild (oder ein Klick), gleitet darüber eine Leiste im PopWin-Stil herein: links „Immer oben“
(aus: rotes / durch das Symbol) und die Ecken (eckig, leicht rund, rund), rechts Einstellungen und „Schließen“ (beendet nur das
Live-Bild). Über Rand und Ecke zeigt eine kleine Akzent-Linie, dass man dort die Größe zieht. Losgelassen nahe am
Bildschirmrand rastet das Bild dort ein. Ist die echte App selbst vorne (etwa nach Doppelklick), wird das Bild leicht
abgedunkelt und zeigt „Im Fenster geöffnet“ (oder blendet sich aus, einstellbar). Doppelklick holt die echte App nach
vorn. Minimiert man die App, schiebt
PopWin sie statt dessen fast ganz aus dem Bild, damit das Bild weiterläuft (core/parking.py merkt sich das)."""
from __future__ import annotations

import logging

import shiboken6
from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QCursor, QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from core import i18n, parking, win_api
from ui.animation import WindowAnimator, duration_of
from ui.base import ICON_FONT, G

log = logging.getLogger(__name__)

MIN_WIDTH = 160
DEFAULT_WIDTH = 400
EDGE = 18  # an den Rändern so breit zum Ziehen der Größe (großzügig: man muss den Rand nicht genau treffen)
CORNER = 32  # so weit vor der Ecke zählt es schon als Ecke
BAR_HEIGHT = 34
BAR_HIDE_MS = 700  # so lange darf die Maus weg sein, bevor die Leiste weggleitet
BAR_POLL_MS = 150
BAR_SLIDE = 8
SNAP_REACH = 24  # so nah am Rand rastet das Bild beim Loslassen ein ...
SNAP_GAP = 12  # ... und zwar mit diesem Abstand
CORNERS = ("square", "small", "round")
CORNER_RADIUS = {"square": 0, "small": 4, "round": 8}
CORNER_NAMES = {"square": "Ecken: eckig", "small": "Ecken: leicht rund", "round": "Ecken: rund"}
WATCH_MS = 250  # so oft schauen: lebt die App noch, wurde sie minimiert, ist das Bild noch oben?


def fit_size(source: tuple[int, int], width: int) -> QSize:
    """Fenstergröße mit dem Seitenverhältnis der App."""
    w, h = source
    if w <= 0 or h <= 0:
        return QSize(width, round(width * 9 / 16))
    return QSize(width, max(60, round(width * h / w)))


def snap_rect(rect: QRect, area: QRect, reach: int = SNAP_REACH, gap: int = SNAP_GAP) -> QRect:
    """Liegt eine Kante näher als `reach` am Rand des Arbeitsbereichs, rastet sie `gap` davor ein (Ecke: beide)."""
    x, y = rect.x(), rect.y()
    if abs(rect.left() - area.left()) <= reach:
        x = area.left() + gap
    elif abs(area.right() - rect.right()) <= reach:
        x = area.right() - gap - rect.width() + 1
    if abs(rect.top() - area.top()) <= reach:
        y = area.top() + gap
    elif abs(area.bottom() - rect.bottom()) <= reach:
        y = area.bottom() - gap - rect.height() + 1
    return QRect(x, y, rect.width(), rect.height())


def next_corners(kind: str) -> str:
    return CORNERS[(CORNERS.index(kind) + 1) % len(CORNERS)] if kind in CORNERS else "round"


def rounded_region(width: int, height: int, radius: int) -> QRegion:
    """Ersatz für Windows 10 (kann keine DWM-Ecken): abgerundeter Fensterbereich."""
    if radius <= 0:
        return QRegion(0, 0, width, height)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, width, height), radius, radius)
    return QRegion(path.toFillPolygon().toPolygon())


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


class CornerButton(QPushButton):
    """Zeigt die aktuelle Ecken-Stufe als kleines Quadrat mit genau diesen Ecken; Klick schaltet weiter."""

    def __init__(self, parent=None):
        super().__init__("", parent, objectName="LiveBarButton")
        self.kind = "round"
        self.color = QColor("#F2F2F2")
        self.setFixedSize(30, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_kind(self, kind: str) -> None:
        self.kind = kind if kind in CORNERS else "round"
        self.setToolTip(i18n.translate(CORNER_NAMES[self.kind]))
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(self.color, 1.6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        box = QRectF(0, 0, 13, 13)
        box.moveCenter(QRectF(self.rect()).center())
        radius = {"square": 0.0, "small": 2.0, "round": 4.0}[self.kind]
        painter.drawRoundedRect(box, radius, radius)
        painter.end()


class ResizeGrip(QWidget):
    """Mini-Leiste, die außen aus Rand oder Ecke herausgleitet, an der man gerade die Größe ziehen würde. Wechselt die
    Maus zu einer anderen Stelle, gleitet sie dort zurück und an der neuen heraus; weg vom Rand gleitet sie weich
    hinein. Eigenes Fenster (das Bild von Windows läge sonst darüber), Klicks gehen hindurch ans Live-Bild."""

    ARM = 44  # Schenkellänge an der Ecke
    BAND = 14  # so weit ragt das Fenster außen über das Bild hinaus
    GAP = 5  # Abstand der Linie zum Bild
    PILL = 80  # Mindestlänge an einem Rand (sonst gut ein Drittel der Kante)
    WIDTH = 4.0

    def __init__(self, view: "LiveView"):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.NoDropShadowWindowHint | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.view = view
        self.edge = ""
        self.pending = ""  # nächste Stelle, sobald die alte Leiste zurückgeglitten ist
        self.progress = 0.0
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._animation = QVariantAnimation(self)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._step)
        self._animation.finished.connect(self._done)

    def _step(self, value: float) -> None:
        self.progress = float(value)
        self.update()

    def _done(self) -> None:
        if self.progress > 0.0:
            return
        if self.pending:
            edge, self.pending = self.pending, ""
            self._extend(edge)
            return
        self.edge = ""
        self.hide()

    def _run(self, end: float, scale: float = 0.7) -> None:
        self._animation.stop()
        duration = duration_of(self.view.ctx.config, scale=scale)
        if duration <= 0:
            self._step(end)
            self._done()
            return
        self._animation.setDuration(max(1, round(duration * abs(end - self.progress))) if self.progress != end else 1)
        self._animation.setStartValue(self.progress)
        self._animation.setEndValue(end)
        self._animation.start()

    def _extend(self, edge: str) -> None:
        self.edge = edge
        self.progress = 0.0
        self.place()
        self.show()
        self.raise_()
        self._run(1.0)

    def show_for(self, edge: str) -> None:
        if not edge:
            self.fade()
            return
        if edge == self.edge and self.isVisible():
            self.pending = ""
            self._run(1.0)  # auch mitten im Zurückgleiten: wieder heraus
            return
        if self.isVisible() and self.edge and self.progress > 0:
            self.pending = edge  # erst die alte Leiste weich zurück, dann die neue heraus
            self._run(0.0, scale=0.45)
            return
        self._extend(edge)

    def fade(self) -> None:
        self.pending = ""
        if self.isVisible() and self.edge:
            self._run(0.0)

    def place(self) -> None:
        g = self.view.frameGeometry()
        arm, band = self.ARM, self.BAND
        if self.edge == "corner":
            self.setGeometry(g.right() - arm + 1, g.bottom() - arm + 1, arm + band, arm + band)
        elif self.edge == "corner_left":
            self.setGeometry(g.left() - band, g.bottom() - arm + 1, arm + band, arm + band)
        elif self.edge in ("right", "left"):
            length = min(g.height() - 2 * arm, max(self.PILL, round(g.height() * 0.35)))
            x = g.right() + 1 if self.edge == "right" else g.left() - band
            self.setGeometry(x, g.center().y() - length // 2, band, max(24, length))
        elif self.edge == "bottom":
            length = min(g.width() - 2 * arm, max(self.PILL, round(g.width() * 0.35)))
            self.setGeometry(g.center().x() - length // 2, g.bottom() + 1, max(24, length), band)

    def _view_rect(self) -> QRectF:
        """Das Bild in eigenen Koordinaten: darüber wird nie gemalt, so kommt die Leiste aus dem Rand heraus."""
        top_left = self.mapFromGlobal(self.view.frameGeometry().topLeft())
        return QRectF(top_left.x(), top_left.y(), self.view.width(), self.view.height())

    def paintEvent(self, _event) -> None:
        if not self.edge or self.progress <= 0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        outside = QRegion(self.rect()).subtracted(QRegion(self._view_rect().toRect()))
        painter.setClipRegion(outside)
        _background, accent = self.view.bar.colors()
        accent = QColor(accent.lighter(115))
        glow = QColor(accent)
        glow.setAlphaF(0.30 * self.progress)
        accent.setAlphaF(min(1.0, 0.4 + 0.6 * self.progress))
        pen = QPen(accent, self.WIDTH)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        glow_pen = QPen(glow, self.WIDTH + 5)  # weicher Schein dahinter: auch auf hellen Bildern gut zu sehen
        glow_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        def stroke(draw) -> None:
            for current in (glow_pen, pen):
                painter.setPen(current)
                draw()
        view = self._view_rect()
        push = (1.0 - self.progress) * (self.GAP + 4)  # eingefahren liegt die Linie im (unsichtbaren) Bild
        reach = self.GAP - push
        if self.edge in ("corner", "corner_left"):
            radius = float(CORNER_RADIUS.get(self.view.corners, 8)) + self.GAP
            arm = self.ARM - radius
            path = QPainterPath()
            cy = view.bottom() + reach
            if self.edge == "corner":
                cx = view.right() + reach
                path.moveTo(cx, cy - radius - arm)
                path.lineTo(cx, cy - radius)
                path.quadTo(cx, cy, cx - radius, cy)
                path.lineTo(cx - radius - arm, cy)
            else:
                cx = view.left() - reach
                path.moveTo(cx, cy - radius - arm)
                path.lineTo(cx, cy - radius)
                path.quadTo(cx, cy, cx + radius, cy)
                path.lineTo(cx + radius + arm, cy)
            stroke(lambda: painter.drawPath(path))
        elif self.edge in ("right", "left"):
            x = view.right() + reach if self.edge == "right" else view.left() - reach
            stroke(lambda: painter.drawLine(QPointF(x, 6), QPointF(x, self.height() - 6)))
        else:
            y = view.bottom() + reach
            stroke(lambda: painter.drawLine(QPointF(6, y), QPointF(self.width() - 6, y)))
        painter.end()


class FrontVeil(ResizeGrip):
    """Schleier über dem Bild, solange die echte App vorne ist: abgedunkelt, mittig ein Fenster-Symbol mit Pfeil und
    „Im Fenster geöffnet“. Klicks gehen hindurch (Doppelklick, Verschieben bleiben)."""

    def show_veil(self) -> None:
        if self.edge != "veil" or not self.isVisible():
            self._extend("veil")
        else:
            self._run(1.0)

    def place(self) -> None:
        self.setGeometry(self.view.frameGeometry())

    def paintEvent(self, _event) -> None:
        if self.edge != "veil" or self.progress <= 0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, round(130 * self.progress)))
        radius = CORNER_RADIUS.get(self.view.corners, 8)
        painter.drawRoundedRect(QRectF(self.rect()), radius, radius)
        _background, accent = self.view.bar.colors()
        size = max(18.0, min(34.0, self.height() * 0.18))
        center = QRectF(self.rect()).center() - QPointF(0, size * 0.35 if self.height() > 120 else 0)
        # Fenster-Symbol: Rahmen mit Titelzeile, darauf ein Pfeil nach rechts oben (= läuft im großen Fenster)
        box = QRectF(0, 0, size * 1.3, size)
        box.moveCenter(center)
        white = QColor(255, 255, 255, round(235 * self.progress))
        pen = QPen(white, 2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(box, 3, 3)
        painter.drawLine(QPointF(box.left(), box.top() + size * 0.25), QPointF(box.right(), box.top() + size * 0.25))
        accent.setAlphaF(self.progress)
        pen.setColor(accent)
        pen.setWidthF(2.4)
        painter.setPen(pen)
        tip = QPointF(box.center().x() + size * 0.28, box.center().y() - size * 0.05)
        tail = QPointF(box.center().x() - size * 0.22, box.center().y() + size * 0.32)
        painter.drawLine(tail, tip)
        painter.drawLine(tip, tip - QPointF(size * 0.24, 0))
        painter.drawLine(tip, tip + QPointF(0, size * 0.24))
        if self.height() > 120:
            painter.setPen(white)
            font = painter.font()
            font.setPixelSize(12)
            painter.setFont(font)
            text = QRectF(0, box.bottom() + 6, self.width(), 20)
            painter.drawText(text, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                             i18n.translate("Im Fenster geöffnet"))
        painter.end()


class LiveBar(QWidget):
    """Leiste über dem Live-Bild. Eigenes Fenster: Das Bild von Windows läge sonst über ihr. Gleitet weich herein,
    sobald die Maus über dem Bild ist, und wieder weg, wenn sie Bild und Leiste kurz verlassen hat."""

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
        self.corners = CornerButton(self)
        self.corners.clicked.connect(view.cycle_corners)
        close = QPushButton(G.CLOSE, self, objectName="LiveBarButton")
        close.setFixedSize(30, 26)
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setToolTip(i18n.translate("Live-Bild schließen"))
        close.clicked.connect(view.close_view)
        row.addWidget(self.pin)
        row.addWidget(self.corners)
        row.addStretch(1)
        settings = QPushButton(G.SETTINGS, self, objectName="LiveBarButton")
        settings.setFixedSize(30, 26)
        settings.setCursor(Qt.CursorShape.PointingHandCursor)
        settings.setToolTip(i18n.translate("Live-Bild-Einstellungen"))
        settings.clicked.connect(view.open_settings)
        row.addWidget(settings)
        row.addWidget(close)
        self.animator = WindowAnimator(view.ctx, self, scale=0.8)
        self._away = 0  # wie lange die Maus schon weg ist (ms)
        self._poll = QTimer(self, interval=BAR_POLL_MS)
        self._poll.timeout.connect(self._follow_mouse)

    def colors(self) -> tuple[QColor, QColor]:
        meta = self.view.ctx.theme.meta()
        light = self.view.ctx.theme.mode == "light"
        background = QColor("#F3F3F3" if light else "#202020")
        accent = QColor(meta.get("ind_light" if light else "ind", "#5B8DEF"))
        return background, accent

    def apply_theme(self) -> None:
        background, accent = self.colors()
        text = "#111111" if background.lightness() > 128 else "#F2F2F2"
        self.corners.color = QColor(text)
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

    def target(self) -> QRect:
        """Über dem Bild; steht das Bild ganz oben am Bildschirm, liegt die Leiste oben im Bild."""
        view = self.view.frameGeometry()
        y = view.y() - BAR_HEIGHT - 4
        screen = self.view.screen()
        if screen is not None and y < screen.geometry().top():
            y = view.y() + 4
        return QRect(view.x(), y, view.width(), BAR_HEIGHT)

    @property
    def shown(self) -> bool:
        return self.isVisible() and not self.animator.closing

    def show_over(self) -> None:
        """Sofort an den richtigen Platz (beim Verschieben, Größe ändern), ohne Animation."""
        self.apply_theme()
        self.pin.set_on(self.view.on_top)
        self.corners.set_kind(self.view.corners)
        self.setGeometry(self.target())
        if self.animator.running:  # mitten im Hereingleiten: das Ziel wandert mit
            self.animator._base = self.pos()
        if not self.isVisible():
            self.show()
        self.raise_()
        self._away = 0
        self._poll.start()

    def reveal(self) -> None:
        """Weich hereingleiten (Maus über dem Bild)."""
        self._away = 0
        if self.shown:
            self._poll.start()
            return
        self.show_over()
        self.animator.enter(1.0, slide=BAR_SLIDE)

    def conceal(self) -> None:
        self._poll.stop()
        if self.isVisible():
            self.animator.leave()

    def hide_now(self) -> None:
        self._poll.stop()
        self.animator._animation.stop()
        self.animator.closing = False
        self.hide()
        self.setWindowOpacity(1.0)

    def _follow_mouse(self) -> None:
        if not shiboken6.isValid(self.view) or self.view._press is not None:
            return
        cursor = QCursor.pos()
        inside = self.view.frameGeometry().adjusted(0, -BAR_HEIGHT - 6, 0, 0).contains(cursor) \
            or self.frameGeometry().contains(cursor)
        self._away = 0 if inside else self._away + BAR_POLL_MS
        if self._away >= BAR_HIDE_MS:
            self.conceal()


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
        self.corners = str(ctx.config.get("live_view.corners", "round") or "round")
        self.bar = LiveBar(self)
        self.grip = ResizeGrip(self)
        self.veil = FrontVeil(self)
        self.animator = WindowAnimator(ctx, self, scale=0.9)
        self._hover_edge = ""
        self._front = ""  # "badge" oder "hide", solange die App selbst vorne ist
        self._snap: QPropertyAnimation | None = None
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
        self.apply_corners()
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
        self._apply_mask()
        self._follow()

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        self._follow()

    def _follow(self) -> None:
        """Leiste und Größen-Markierung wandern mit."""
        if self.bar.shown:
            self.bar.show_over()
        if self.grip.isVisible():
            self.grip.place()
        if self.veil.isVisible():
            self.veil.place()

    # --- Ecken ------------------------------------------------------------------------
    def apply_corners(self, kind: str | None = None) -> None:
        if kind is not None:
            self.corners = kind if kind in CORNERS else "round"
        self._native_corners = bool(win_api.set_corners(int(self.winId()), self.corners))
        self._apply_mask()
        self.bar.corners.set_kind(self.corners)
        self.grip.update()
        self.veil.update()

    def _apply_mask(self) -> None:
        """Kann Windows die Ecken nicht selbst runden (Windows 10), schneidet PopWin das Fenster zu."""
        if getattr(self, "_native_corners", True) or self.corners == "square":
            self.clearMask()
        else:
            self.setMask(rounded_region(self.width(), self.height(), CORNER_RADIUS[self.corners]))

    def cycle_corners(self) -> None:
        self.ctx.config.set("live_view.corners", next_corners(self.corners))  # LiveViews wendet es auf alle an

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
        self.apply_corners()
        self.bar.pin.set_on(on)

    def open_settings(self) -> None:
        self.bar.conceal()
        opener = getattr(self.ctx, "open_settings_at", None)
        if opener:
            opener("Live-Bild")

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
        self.bar.hide_now()
        self.bar.deleteLater()
        self.grip.hide()
        self.grip.deleteLater()
        self.veil.hide()
        self.veil.deleteLater()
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
        self._follow_front()
        state = self._read_state()
        if state != self._source_state:
            changed = self._source_state is not None
            self._source_state = state
            if changed:  # minimiert, geparkt, zurückgeholt oder neue Größe: Bild neu einhängen, sonst bleibt es oft schwarz
                for delay in (150, 900):
                    QTimer.singleShot(delay, self._reattach)
        if self.on_top and self.isVisible():
            win_api.set_zorder(int(self.winId()), win_api.HWND_TOPMOST)  # auch über ein Vollbild, das sich vordrängt
            for extra in (self.veil, self.bar, self.grip):  # Leiste und Markierung bleiben über dem Bild
                if extra.isVisible():
                    win_api.set_zorder(int(extra.winId()), win_api.HWND_TOPMOST)

    def _follow_front(self) -> None:
        """Ist die echte App selbst vorne: Schleier „Im Fenster geöffnet“ (ab Werk) oder weich ausblenden; minimiert
        oder eine andere App vorne: wieder normal."""
        mode = self.ctx.config.get("live_view.when_front", "badge")
        front = (mode in ("badge", "hide") and self._press is None
                 and not self.manager.is_parked(self.source) and not win_api.is_minimized(self.source)
                 and win_api.foreground_window() == self.source)
        if front and not self._front:
            self._front = mode
            if mode == "hide":
                self.bar.conceal()
                self.grip.fade()
                self.animator.leave()
            else:
                self.veil.show_veil()
        elif not front and self._front:
            was, self._front = self._front, ""
            self.veil.fade()
            if was == "hide":
                self.setWindowOpacity(0.0)
                self.show()
                self.animator.enter(1.0)
                QTimer.singleShot(120, self._reattach)  # nach dem Verstecken liefert DWM sonst manchmal ein Standbild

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
        edge = min(EDGE, self.width() // 5, self.height() // 4)  # kleine Bilder behalten Platz zum Verschieben
        corner = min(CORNER, self.width() // 3, self.height() // 3)
        right = point.x() >= self.width() - edge
        bottom = point.y() >= self.height() - edge
        left = point.x() <= edge
        near_bottom = point.y() >= self.height() - corner
        if (bottom and point.x() >= self.width() - corner) or (right and near_bottom):
            return "corner"
        if (bottom and point.x() <= corner) or (left and near_bottom):
            return "corner_left"
        return "right" if right else "bottom" if bottom else "left" if left else ""

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self.bar.reveal()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        if self._press is None:
            self._hover_edge = ""
            self.grip.fade()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = (event.globalPosition().toPoint(), self.geometry(), self._edge(event.position().toPoint()))
            self._moved = False

    def mouseMoveEvent(self, event) -> None:
        point = event.position().toPoint()
        edge = self._edge(point)
        cursors = {"corner": Qt.CursorShape.SizeFDiagCursor, "corner_left": Qt.CursorShape.SizeBDiagCursor,
                   "right": Qt.CursorShape.SizeHorCursor, "left": Qt.CursorShape.SizeHorCursor,
                   "bottom": Qt.CursorShape.SizeVerCursor}
        if self._press is None:
            self.setCursor(cursors.get(edge, Qt.CursorShape.ArrowCursor))
            if edge != self._hover_edge:  # nur beim Wechsel: die Leiste gleitet sonst bei jeder Bewegung neu
                self._hover_edge = edge
                self.grip.show_for(edge)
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
            change = -delta.x() if grabbed in ("left", "corner_left") else delta.x()
            width = max(MIN_WIDTH, geometry.width() + change)
        size = fit_size(source, width)
        x = geometry.right() - size.width() + 1 if grabbed in ("left", "corner_left") else geometry.x()
        self.setGeometry(x, geometry.y(), size.width(), size.height())

    def mouseReleaseEvent(self, event) -> None:
        moved = getattr(self, "_moved", False)
        grabbed = self._press[2] if self._press else ""
        self._press = None
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if not moved:
            self._click.start()  # kurz warten: vielleicht wird es ein Doppelklick
        elif not grabbed:
            self.snap()
        if not self.rect().contains(self.mapFromGlobal(QCursor.pos())):
            self._hover_edge = ""
            self.grip.fade()

    def snap(self) -> None:
        """Nach dem Verschieben nahe am Bildschirmrand: weich an den Rand einrasten."""
        if not self.ctx.config.get("live_view.snap", True) or self.screen() is None:
            return
        target = snap_rect(self.geometry(), self.screen().availableGeometry())
        if target.topLeft() == self.pos():
            return
        duration = duration_of(self.ctx.config, scale=0.6)
        if duration <= 0:
            self.move(target.topLeft())
            return
        self._snap = QPropertyAnimation(self, b"pos", self)
        self._snap.setDuration(duration)
        self._snap.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._snap.setStartValue(self.pos())
        self._snap.setEndValue(target.topLeft())
        self._snap.start()

    def mouseDoubleClickEvent(self, event) -> None:
        self._click.stop()
        self.manager.bring_back(self.source)

    def _single_click(self) -> None:
        if self.bar.shown:
            self.bar.conceal()
        else:
            self.bar.reveal()


class LiveViews:
    """Alle Live-Bilder und die dafür geparkten Fenster."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.views: dict[int, LiveView] = {}
        self.parked: dict[int, dict] = {}
        ctx.config.changed.connect(self._config_changed)

    def _config_changed(self, key: str) -> None:
        """Ecken und „Immer oben“ aus den Einstellungen oder der Leiste gelten für alle offenen Live-Bilder."""
        if not key.startswith("live_view") or key.startswith("live_view.places"):
            return
        corners = str(self.ctx.config.get("live_view.corners", "round") or "round")
        on_top = bool(self.ctx.config.get("live_view.on_top", True))
        for view in list(self.views.values()):
            if not shiboken6.isValid(view):
                continue
            if view.corners != corners:
                view.apply_corners(corners)
            if view.on_top != on_top:
                view.set_on_top(on_top)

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
