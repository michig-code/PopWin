"""Live-Bild (Bild-im-Bild): eine laufende App als kleines, skalierbares Fenster, das weiterläuft, auch hinter einem
Vollbild-Programm. Das Bild liefert Windows selbst (DWM-Thumbnail), PopWin zeichnet nichts nach.

Fährt die Maus über das Bild (oder ein Klick), gleitet darüber eine Leiste im PopWin-Stil herein: links „Immer oben“
(aus: rotes / durch das Symbol) und die Ecken (eckig, leicht rund, rund), rechts Einstellungen und „Schließen“ (beendet nur das
Live-Bild). Über Rand und Ecke zeigt eine kleine Akzent-Linie, dass man dort die Größe zieht. Losgelassen nahe am
Bildschirmrand rastet das Bild dort ein. Beim Ziehen zeigen Zielfelder (Ecken, Rand-Mitten), wohin es passt; dort
sitzt es dann verankert: bündig mit kleinem Abstand, wächst beim Größe ändern von der Ecke aus, bleibt bei neuer
Auflösung oder Taskbar dort und löst sich erst nach etwas Ziehen. Über den linken oder rechten Rand geschoben klappt es
ein, bis nur ein Streifen bleibt; Maus drauf holt es heraus. Ist die echte App selbst vorne (etwa nach Doppelklick), wird das Bild leicht
abgedunkelt und zeigt „Im Fenster geöffnet“ (oder blendet sich aus, einstellbar). Doppelklick holt die echte App nach
vorn. Minimiert man die App, schiebt
PopWin sie statt dessen fast ganz aus dem Bild, damit das Bild weiterläuft (core/parking.py merkt sich das).

Im Spiel (Vollbild vorne oder ein Programm mit eigener Spiel-Einstellung) kann das Bild durchklickbar werden, damit
ein Klick mit unsichtbarem Mauszeiger (Valorant & Co.) nicht aus Versehen das Bild trifft, verschiebt oder die App
nach vorn holt. Oder Klicks gehen an die App im Bild, ohne dass das Spiel den Fokus verliert. Einstellbar ab Werk für
alle Spiele und je Spiel, siehe GAME_INPUT.

Der Ausschnitt-Knopf in der Leiste macht das Bild kurz groß; ein gezogener Rahmen bestimmt, welcher Teil der App
weiterläuft (core/live_crop.py). Noch ein Klick zeigt wieder das ganze Fenster."""
from __future__ import annotations

import logging
import time

import shiboken6
from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPointF, QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from core import i18n, live_crop, parking, win_api
from core.monitor_manager import screen_key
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
ANCHORS = ("top_left", "top", "top_right", "right", "bottom_right", "bottom", "bottom_left", "left")  # im Uhrzeigersinn
CORNER_ANCHORS = ("top_left", "top_right", "bottom_right", "bottom_left")
GAP = 8  # Abstand zum Rand, wenn nichts eingestellt ist
ZONE_SHARE = 0.2  # äußerer Streifen des Bildschirms, in dem beim Ziehen ein Zielfeld greift
DETACH = 24  # verankert: erst so weit ziehen, dann löst es sich
TUCK_SHARE = 0.4  # so viel muss über den Rand hinaus, damit es einklappt
TUCK_VISIBLE = 14  # eingeklappt bleibt dieser Streifen sichtbar
TUCK_FOLD_MS = 1000
WATCH_MS = 250  # so oft schauen: lebt die App noch, wurde sie minimiert, ist das Bild noch oben?
# Verhalten im Spiel: „auto“ = durchklickbar, solange das Spiel die Maus fängt (im Menü bleibt das Bild bedienbar),
# „auto_forward“ = genauso, aber mit freier Maus gehen Klicks an die App im Bild, „through“ = immer durchklickbar,
# „forward“ = Klicks immer an die App im Bild, „normal“ = wie außerhalb von Spielen.
GAME_INPUT = ("auto", "auto_forward", "through", "forward", "normal")
CROP_SHARE = 0.75  # so viel vom Bildschirm füllt das Bild, während man den Ausschnitt wählt
GAME_CHECK_S = 0.2  # mehrere Live-Bilder teilen sich einen Blick aufs Spiel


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


def anchor_rect(anchor: str, size: QSize, area: QRect, gap: int = GAP) -> QRect:
    """Platz des Bilds, verankert an `anchor` (Ecke oder Rand-Mitte) im Arbeitsbereich, mit gleichem Abstand."""
    w, h = size.width(), size.height()
    if "left" in anchor:
        x = area.left() + gap
    elif "right" in anchor:
        x = area.right() - gap - w + 1
    else:
        x = area.x() + (area.width() - w) // 2
    if anchor.startswith("top"):
        y = area.top() + gap
    elif anchor.startswith("bottom"):
        y = area.bottom() - gap - h + 1
    else:
        y = area.y() + (area.height() - h) // 2
    return QRect(x, y, w, h)


def zone_at(point: QPoint, area: QRect, share: float = ZONE_SHARE) -> str:
    """Zielfeld unter der Maus: Ecken und Rand-Mitten liegen im äußeren Streifen, die Mitte bleibt frei."""
    if not area.contains(point) or area.width() <= 0 or area.height() <= 0:
        return ""
    fx = (point.x() - area.x()) / area.width()
    fy = (point.y() - area.y()) / area.height()
    col = 0 if fx < share else 2 if fx > 1 - share else 1
    row = 0 if fy < share else 2 if fy > 1 - share else 1
    return ((("top_left", "top", "top_right"), ("left", "", "right"), ("bottom_left", "bottom", "bottom_right"))
            [row][col])


def anchor_of(rect: QRect, area: QRect, gap: int = GAP) -> str:
    """Liegt das Bild bündig in einer Ecke, welche? Sonst leer."""
    left, right = rect.left() == area.left() + gap, rect.right() == area.right() - gap
    top, bottom = rect.top() == area.top() + gap, rect.bottom() == area.bottom() - gap
    if (left or right) and (top or bottom):
        return ("top" if top else "bottom") + ("_left" if left else "_right")
    return ""


def tuck_side(rect: QRect, area: QRect, share: float = TUCK_SHARE) -> str:
    """Steht das Bild zu mehr als `share` links oder rechts über den Rand, klappt es dort ein."""
    if area.left() - rect.left() > rect.width() * share:
        return "left"
    if rect.right() - area.right() > rect.width() * share:
        return "right"
    return ""


def tucked_rect(rect: QRect, area: QRect, side: str, visible: int = TUCK_VISIBLE) -> QRect:
    y = min(max(rect.y(), area.top()), area.bottom() - rect.height() + 1)
    x = area.left() - rect.width() + visible if side == "left" else area.right() - visible + 1
    return QRect(x, y, rect.width(), rect.height())


def next_corner(anchor: str) -> str:
    if anchor in CORNER_ANCHORS:
        return CORNER_ANCHORS[(CORNER_ANCHORS.index(anchor) + 1) % 4]
    return "bottom_right"


def next_corners(kind: str) -> str:
    return CORNERS[(CORNERS.index(kind) + 1) % len(CORNERS)] if kind in CORNERS else "round"


def game_input(mode: str, captured: bool) -> str:
    """Was das Live-Bild mit Klicks macht, solange ein Spiel vorne ist: "through" (durchlassen ins Spiel),
    "forward" (an die App im Bild) oder "" (normal)."""
    if mode == "through":
        return "through"
    if mode == "forward":
        return "forward"
    if mode in ("auto", "auto_forward"):
        if captured:
            return "through"
        return "forward" if mode == "auto_forward" else ""
    return ""


def game_mode_for(exe: str, default: str, games: dict | None) -> str:
    """Einstellung für ein Spiel: eigene Regel (nach Programmname, ohne Pfad) vor der Vorgabe für alle Spiele."""
    name = (exe or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
    mode = (games or {}).get(name) or default
    return mode if mode in GAME_INPUT else "auto"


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


class CropButton(QPushButton):
    """Zwei Winkel wie bei einem Zuschneide-Werkzeug; gefüllt, solange nur ein Ausschnitt zu sehen ist."""

    def __init__(self, parent=None):
        super().__init__("", parent, objectName="LiveBarButton")
        self.cropped = False
        self.color = QColor("#F2F2F2")
        self.setFixedSize(30, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.set_cropped(False)

    def set_cropped(self, cropped: bool) -> None:
        self.cropped = cropped
        self.setToolTip(i18n.translate("Wieder das ganze Fenster zeigen" if cropped else "Nur einen Ausschnitt zeigen"))
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(0, 0, 9, 9)
        box.moveCenter(QRectF(self.rect()).center())
        painter.setPen(QPen(self.color, 1.6))
        if self.cropped:
            painter.fillRect(box, self.color)
        out = 3.5
        painter.drawPolyline([QPointF(box.left(), box.top() - out), box.bottomLeft(), QPointF(box.right() + out, box.bottom())])
        painter.drawPolyline([QPointF(box.left() - out, box.top()), box.topRight(), QPointF(box.right(), box.bottom() + out)])
        painter.end()


class CropPicker(QWidget):
    """Liegt über dem vergrößerten Live-Bild: Rahmen ziehen wählt den Ausschnitt, Esc oder Rechtsklick bricht ab.
    Eigenes Fenster, weil das Bild von Windows sonst über dem Rahmen läge."""

    def __init__(self, view: "LiveView"):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.view = view
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.start: QPoint | None = None
        self.frame = QRect()

    def open(self) -> None:
        self.start, self.frame = None, QRect()
        self.setGeometry(self.view.geometry())
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        shade = QPainterPath()
        shade.addRect(QRectF(self.rect()))
        if not self.frame.isEmpty():
            hole = QPainterPath()
            hole.addRect(QRectF(self.frame))
            shade = shade.subtracted(hole)
            painter.fillRect(self.frame, QColor(0, 0, 0, 1))  # ganz durchsichtig ginge die Maus hindurch
        painter.fillPath(shade, QColor(0, 0, 0, 130))
        if self.frame.isEmpty():
            painter.setPen(QColor("#FFFFFF"))
            font = painter.font()
            font.setPixelSize(18)
            painter.setFont(font)
            painter.drawText(self.rect().adjusted(16, 16, -16, -16), int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap),
                             i18n.translate("Zieh einen Rahmen um das, was du sehen willst. Esc bricht ab."))
        else:
            painter.setPen(QPen(self.view.bar.colors()[1], 2))
            painter.drawRect(QRectF(self.frame).adjusted(1, 1, -1, -1))
        painter.end()

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            self.view.finish_crop(None)
            return
        self.start = event.position().toPoint()
        self.frame = QRect()

    def mouseMoveEvent(self, event) -> None:
        if self.start is not None:
            self.frame = QRect(self.start, event.position().toPoint()).normalized().intersected(self.rect())
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if self.start is None or event.button() != Qt.MouseButton.LeftButton:
            return
        self.start = None
        if self.frame.width() < 8 or self.frame.height() < 8:  # nur geklickt: noch einmal versuchen
            self.frame = QRect()
            self.update()
            return
        self.view.finish_crop(self.frame)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.view.finish_crop(None)

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.WindowDeactivate and self.isVisible():
            QTimer.singleShot(0, lambda: shiboken6.isValid(self) and self.isVisible() and self.view.finish_crop(None))
        return super().event(event)


# Ecken-Griffe: (rechts?, unten?)
CORNER_GRIPS = {"corner": (True, True), "corner_left": (False, True), "corner_tr": (True, False), "corner_tl": (False, False)}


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
        if self.edge in CORNER_GRIPS:
            right, bottom = CORNER_GRIPS[self.edge]
            x = g.right() - arm + 1 if right else g.left() - band
            y = g.bottom() - arm + 1 if bottom else g.top() - band
            self.setGeometry(x, y, arm + band, arm + band)
        elif self.edge in ("right", "left"):
            length = min(g.height() - 2 * arm, max(self.PILL, round(g.height() * 0.35)))
            x = g.right() + 1 if self.edge == "right" else g.left() - band
            self.setGeometry(x, g.center().y() - length // 2, band, max(24, length))
        elif self.edge in ("bottom", "top"):
            length = min(g.width() - 2 * arm, max(self.PILL, round(g.width() * 0.35)))
            y = g.bottom() + 1 if self.edge == "bottom" else g.top() - band
            self.setGeometry(g.center().x() - length // 2, y, max(24, length), band)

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
        if self.edge in CORNER_GRIPS:
            right, bottom = CORNER_GRIPS[self.edge]
            radius = float(CORNER_RADIUS.get(self.view.corners, 8)) + self.GAP
            arm = self.ARM - radius
            sx, sy = (1 if right else -1), (1 if bottom else -1)  # nach außen
            cx = (view.right() if right else view.left()) + sx * reach
            cy = (view.bottom() if bottom else view.top()) + sy * reach
            path = QPainterPath()
            path.moveTo(cx, cy - sy * (radius + arm))
            path.lineTo(cx, cy - sy * radius)
            path.quadTo(cx, cy, cx - sx * radius, cy)
            path.lineTo(cx - sx * (radius + arm), cy)
            stroke(lambda: painter.drawPath(path))
        elif self.edge in ("right", "left"):
            x = view.right() + reach if self.edge == "right" else view.left() - reach
            stroke(lambda: painter.drawLine(QPointF(x, 6), QPointF(x, self.height() - 6)))
        else:
            y = view.bottom() + reach if self.edge == "bottom" else view.top() - reach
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


class SnapZones(ResizeGrip):
    """Vorschau beim Ziehen, auf dem Bildschirm unter der Maus: Nur das Zielfeld des Bereichs, in dem die Maus gerade
    ist (Ecke oder Rand-Mitte), zeigt in der Akzentfarbe, wo das Bild landet. Wechselt die Maus den Bereich, gleitet
    die Vorschau weich hinüber; in der freien Mitte verblasst sie. Klicks gehen hindurch."""

    def __init__(self, view: "LiveView"):
        super().__init__(view)
        self.area = QRect()
        self.hot = ""
        self.target = QRectF()  # wo das Bild landen würde (eigene Koordinaten)
        self.shown_rect = QRectF()  # was gerade gezeichnet wird, gleitet zum Ziel
        self._slide = QVariantAnimation(self)
        self._slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._slide.valueChanged.connect(self._slid)

    def _slid(self, value) -> None:
        self.shown_rect = QRectF(value)
        self.update()

    def show_on(self, area: QRect, size: QSize, gap: int, hot: str) -> None:
        if not hot:
            self.fade()
            return
        moved_screen = area != self.area
        target = QRectF(anchor_rect(hot, size, area, gap).translated(-area.topLeft()))
        self.area = QRect(area)
        if hot == self.hot and target == self.target and self.isVisible() and not moved_screen:
            return
        shown = self.isVisible() and self.edge == "zones" and self.progress > 0 and not moved_screen
        self.hot, self.target = hot, target
        if shown:  # anderes Feld: Vorschau gleitet hinüber
            self._slide.stop()
            duration = duration_of(self.view.ctx.config, scale=0.6)
            if duration > 0:
                self._slide.setDuration(duration)
                self._slide.setStartValue(self.shown_rect)
                self._slide.setEndValue(target)
                self._slide.start()
            else:
                self._slid(target)
            self.pending = ""
            self._run(1.0)
            return
        self._slide.stop()
        self.shown_rect = target
        self.pending = ""
        self._extend("zones")

    def fade(self) -> None:
        self.hot = ""
        super().fade()

    def place(self) -> None:
        self.setGeometry(self.area)

    def paintEvent(self, _event) -> None:
        if self.edge != "zones" or self.progress <= 0 or self.shown_rect.isEmpty():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        _background, accent = self.view.bar.colors()
        radius = CORNER_RADIUS.get(self.view.corners, 8)
        fill = QColor(accent)
        fill.setAlphaF(0.32 * self.progress)
        line = QColor(accent)
        line.setAlphaF(self.progress)
        painter.setBrush(fill)
        painter.setPen(QPen(line, 2.5))
        painter.drawRoundedRect(self.shown_rect.adjusted(1, 1, -1, -1), radius, radius)
        painter.end()


class TuckTab(ResizeGrip):
    """Eingeklappt: über dem sichtbaren Streifen ein dunkler Griff mit Akzent-Pille, damit man ihn findet."""

    def show_tab(self) -> None:
        if self.edge != "tab" or not self.isVisible():
            self._extend("tab")
        else:
            self.place()

    def place(self) -> None:
        screen = self.view.screen()
        g = self.view.frameGeometry()
        visible = g.intersected(screen.geometry()) if screen is not None else g
        self.setGeometry(visible if not visible.isEmpty() else g)

    def paintEvent(self, _event) -> None:
        if self.edge != "tab" or self.progress <= 0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, round(150 * self.progress)))
        painter.drawRect(self.rect())
        _background, accent = self.view.bar.colors()
        accent.setAlphaF(self.progress)
        pill = QRectF(0, 0, 4, max(24.0, self.height() * 0.3))
        pill.moveCenter(QRectF(self.rect()).center())
        painter.setBrush(accent)
        painter.drawRoundedRect(pill, 2, 2)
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
        self.crop = CropButton(self)
        self.crop.clicked.connect(view.toggle_crop)
        row.addWidget(self.crop)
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
        self.corners.color = self.crop.color = QColor(text)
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
        self.crop.set_cropped(self.view.crop is not None)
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
        self.crop: live_crop.Crop | None = None  # nur dieser Teil der App (Anteile), None = alles
        self._before_crop: QRect | None = None  # Platz vor dem Vergrößern; gesetzt, solange man den Rahmen zieht
        self._picker: CropPicker | None = None
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setMinimumSize(MIN_WIDTH, 90)
        self.corners = str(ctx.config.get("live_view.corners", "round") or "round")
        self.bar = LiveBar(self)
        self.grip = ResizeGrip(self)
        self.veil = FrontVeil(self)
        self.zones = SnapZones(self)
        self.tab = TuckTab(self)
        self.animator = WindowAnimator(ctx, self, scale=0.9)
        self.anchor = ""  # verankert an Ecke/Rand-Mitte ("bottom_right" …), leer = frei
        self.anchor_screen = ""  # screen_key des Bildschirms, an dem es verankert ist
        self.tucked = ""  # "left"/"right": eingeklappt an diesem Rand
        self._unfolded = False  # eingeklappt, aber gerade herausgeholt (Maus drauf)
        self._detached = True
        self._fold = QTimer(self, singleShot=True, interval=TUCK_FOLD_MS)
        self._fold.timeout.connect(self._maybe_fold)
        self._hover_edge = ""
        self._front = ""  # "badge" oder "hide", solange die App selbst vorne ist
        self._glider: QPropertyAnimation | None = None
        self._press: tuple[QPoint, QRect, str] | None = None
        self._click = QTimer(self, singleShot=True, interval=230)
        self._click.timeout.connect(self._single_click)
        self._watch = QTimer(self, interval=WATCH_MS)
        self._watch.timeout.connect(self._check)
        self._source_state: tuple | None = None  # Zustand der App beim letzten Blick (minimiert, geparkt, Größe)
        self._warned = False
        self.input = ""  # im Spiel: "through" (durchklickbar), "forward" (Klicks an die App im Bild) oder "" (normal)
        self._skip_release = False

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
        handle = self.windowHandle()
        if handle is not None:  # anderer Bildschirm, andere Skalierung: Bild scharf halten, Ecken neu
            handle.screenChanged.connect(lambda _screen: QTimer.singleShot(0, self._screen_changed))
        if isinstance(place, dict):  # neu: Platz samt Verankerung
            self.anchor, self.anchor_screen = place.get("anchor", "") or "", place.get("screen", "") or ""
            self.tucked = place.get("tuck", "") or ""
            self.crop = live_crop.valid(place.get("crop"))
            self._limit_size()
            place = place.get("rect")
        if self.anchor not in ANCHORS:
            self.anchor = ""
        if place and len(place) == 4:
            self.setGeometry(*place)
            self._fit_to_source()  # gemerkter Platz, aber die Form kommt immer von der App
            self._keep_anchor(force=True)
            if self.tucked:
                self.setGeometry(tucked_rect(self.geometry(), self.screen().availableGeometry(), self.tucked))
                self.tab.show_tab()
        else:
            size = fit_size(self._shown_size(), DEFAULT_WIDTH)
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
            self._fill(round(self.width() * ratio), round(self.height() * ratio))

    def _fill(self, width: int, height: int) -> None:
        region = live_crop.pixels(self.crop, win_api.thumbnail_source_size(self.thumbnail)) if self.crop else None
        win_api.thumbnail_fill(self.thumbnail, (0, 0, width, height), region)

    def _shown_size(self) -> tuple[int, int]:
        """Größe dessen, was das Bild zeigt: der Ausschnitt oder die ganze App."""
        return live_crop.size(self.crop, win_api.thumbnail_source_size(self.thumbnail))

    # --- Ausschnitt -------------------------------------------------------------------
    def toggle_crop(self) -> None:
        """Knopf in der Leiste: Ausschnitt wählen, oder wieder die ganze App zeigen."""
        if self._before_crop is not None or not self.thumbnail or win_api.is_minimized(self.source):
            return
        if self.crop is not None:
            self._set_crop(None)
            return
        self.bar.hide_now()
        self.grip.fade()
        if self._glider is not None:
            self._glider.stop()
        self._before_crop = self.geometry()
        area = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        source = self._shown_size()
        width = min(area.width() * CROP_SHARE, area.height() * CROP_SHARE * source[0] / max(1, source[1]))
        size = fit_size(source, max(MIN_WIDTH, round(width)))
        rect = QRect(area.topLeft(), size)
        rect.moveCenter(area.center())
        self.setGeometry(rect)
        self._picker = CropPicker(self)
        self._picker.open()

    def finish_crop(self, frame: QRect | None) -> None:
        """Rahmen gezogen (`frame` im vergrößerten Bild) oder abgebrochen (None): zurück an den alten Platz."""
        if self._before_crop is None:
            return
        before, self._before_crop = self._before_crop, None
        picker, self._picker = self._picker, None
        if picker is not None:
            picker.hide()
            picker.deleteLater()
        crop = None
        if frame is not None:
            crop = live_crop.from_selection((frame.x(), frame.y(), frame.width(), frame.height()),
                                            (self.width(), self.height()), win_api.thumbnail_source_size(self.thumbnail))
        self.setGeometry(before)
        if crop is not None:
            self._set_crop(crop)

    def _limit_size(self) -> None:
        self.setMinimumSize(MIN_WIDTH, 60 if self.crop is not None else 90)  # ein Fortschrittsbalken darf flach sein

    def _set_crop(self, crop) -> None:
        self.crop = crop
        self._limit_size()
        self._fit_to_source()
        self._update_thumbnail()
        self._keep_anchor(force=True)
        self.bar.crop.set_cropped(crop is not None)

    def _fit_to_source(self) -> None:
        """Form wie die App: Breite und Platz bleiben, die Höhe folgt ihrem Seitenverhältnis (sonst schwarze Balken).
        Solange die App minimiert ist, meldet Windows nur eine Mini-Größe, dann bleibt alles."""
        if not self.thumbnail or win_api.is_minimized(self.source):
            return
        size = fit_size(self._shown_size(), self.width())
        if abs(size.height() - self.height()) > 2:
            self.resize(size)

    def _wake(self) -> None:
        """Bild kurz 1 px kleiner und gleich wieder richtig setzen: weckt ein stehendes DWM-Bild, wie Größe ändern."""
        if not shiboken6.isValid(self) or not self.thumbnail or not self.isVisible():
            return
        self._fit_to_source()
        ratio = self.devicePixelRatioF() or 1.0
        width, height = round(self.width() * ratio), round(self.height() * ratio)
        self._fill(max(1, width - 1), max(1, height - 1))
        self._fill(width, height)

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
        if self.tab.isVisible():
            self.tab.place()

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
        if self._picker is not None:
            self._picker.hide()
            self._picker.deleteLater()
            self._picker = None
        places = dict(self.ctx.config.get("live_view.places") or {})
        key = self._app_key()
        if key:
            g = self._before_crop or self.geometry()
            places[key] = {"rect": [g.x(), g.y(), g.width(), g.height()], "anchor": self.anchor,
                           "screen": self.anchor_screen, "tuck": self.tucked, "crop": list(self.crop) if self.crop else None}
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
        for extra in (self.zones, self.tab):
            extra.hide()
            extra.deleteLater()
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
        self._follow_game()
        self._keep_anchor()
        state = self._read_state()
        if state != self._source_state:
            changed = self._source_state is not None
            self._source_state = state
            if changed:  # minimiert, geparkt, zurückgeholt oder neue Größe: Bild neu einhängen, sonst bleibt es oft schwarz
                for delay in (150, 900):
                    QTimer.singleShot(delay, self._reattach)
        if self.on_top and self.isVisible():
            win_api.set_zorder(int(self.winId()), win_api.HWND_TOPMOST)  # auch über ein Vollbild, das sich vordrängt
            for extra in (self.veil, self.tab, self.bar, self.grip, self._picker):  # Leiste und Markierung bleiben über dem Bild
                if extra is not None and extra.isVisible():
                    win_api.set_zorder(int(extra.winId()), win_api.HWND_TOPMOST)

    def _follow_front(self) -> None:
        """Ist die echte App selbst vorne: Schleier „Im Fenster geöffnet“ (ab Werk) oder weich ausblenden; minimiert
        oder eine andere App vorne: wieder normal."""
        mode = self.ctx.config.get("live_view.when_front", "badge")
        front = (mode in ("badge", "hide") and self._press is None and self._before_crop is None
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

    def _follow_game(self) -> None:
        """Spiel vorne: je nach Einstellung durchklickbar oder Klicks an die App im Bild; sonst wieder normal."""
        try:
            wanted = self.manager.game_input() if self._press is None else self.input
        except Exception:  # noqa: BLE001 - im Timer gingen Fehler sonst still verloren
            log.exception("Live-Bild: Spiel-Zustand nicht lesbar")
            wanted = ""
        self.set_input(wanted)

    def set_input(self, mode: str) -> None:
        # Stile jedes Mal setzen (ändert nur, was fehlt): Qt nimmt „layered“ beim Ein-/Ausblenden weg und baut das
        # Fenster bei „Immer oben“ neu.
        hwnd = int(self.winId())
        win_api.set_click_through(hwnd, mode == "through")
        win_api.set_no_activate(hwnd, mode == "forward")  # Klick ins Bild nimmt dem Spiel nicht den Fokus
        if mode == self.input:
            return
        log.info("Live-Bild im Spiel: %s -> %s", self.input or "normal", mode or "normal")
        self.input = mode
        if mode == "through":
            self._click.stop()
            self.bar.conceal()
            self._hover_edge = ""
            self.grip.fade()

    def _forward_point(self, point: QPoint) -> tuple[float, float]:
        return live_crop.to_source(self.crop, point.x() / max(1, self.width() - 1), point.y() / max(1, self.height() - 1))

    def wheelEvent(self, event) -> None:
        if self.input == "forward":
            fx, fy = self._forward_point(event.position().toPoint())
            win_api.forward_wheel(self.source, fx, fy, event.angleDelta().y())
            event.accept()
            return
        super().wheelEvent(event)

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
        if self.tucked and not self._unfolded:
            return ""  # eingeklappt ist nur ein Streifen zu sehen: der verschiebt nur
        edge = min(EDGE, self.width() // 5, self.height() // 4)  # kleine Bilder behalten Platz zum Verschieben
        corner = min(CORNER, self.width() // 3, self.height() // 3)
        x, y, w, h = point.x(), point.y(), self.width(), self.height()
        right, left, bottom, top = x >= w - edge, x <= edge, y >= h - edge, y <= edge
        near_right, near_left = x >= w - corner, x <= corner
        near_bottom, near_top = y >= h - corner, y <= corner
        if (bottom and near_right) or (right and near_bottom):
            return "corner"
        if (bottom and near_left) or (left and near_bottom):
            return "corner_left"
        if (top and near_right) or (right and near_top):
            return "corner_tr"
        if (top and near_left) or (left and near_top):
            return "corner_tl"
        return "right" if right else "left" if left else "bottom" if bottom else "top" if top else ""

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        if self._before_crop is not None:
            return
        self._fold.stop()
        if self.tucked and not self._unfolded:
            self._unfold()
            return
        self.bar.reveal()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        if self._press is None:
            self._hover_edge = ""
            self.grip.fade()
            if self.tucked and self._unfolded:
                self._fold.start()

    def mousePressEvent(self, event) -> None:
        if self.input == "forward" and event.button() in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
            fx, fy = self._forward_point(event.position().toPoint())
            win_api.forward_click(self.source, fx, fy, "right" if event.button() == Qt.MouseButton.RightButton else "middle")
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self.manager.last = self.source
            self._press = (event.globalPosition().toPoint(), self.geometry(), self._edge(event.position().toPoint()))
            self._moved = False
            self._detached = not (self.anchor or self.tucked)  # verankert/eingeklappt: erst nach etwas Ziehen lösen
            if self._glider is not None:
                self._glider.stop()

    def mouseMoveEvent(self, event) -> None:
        point = event.position().toPoint()
        edge = self._edge(point)
        cursors = {"corner": Qt.CursorShape.SizeFDiagCursor, "corner_tl": Qt.CursorShape.SizeFDiagCursor,
                   "corner_left": Qt.CursorShape.SizeBDiagCursor, "corner_tr": Qt.CursorShape.SizeBDiagCursor,
                   "right": Qt.CursorShape.SizeHorCursor, "left": Qt.CursorShape.SizeHorCursor,
                   "bottom": Qt.CursorShape.SizeVerCursor, "top": Qt.CursorShape.SizeVerCursor}
        if self._press is None:
            self.setCursor(cursors.get(edge, Qt.CursorShape.ArrowCursor))
            if edge != self._hover_edge:  # nur beim Wechsel: die Leiste gleitet sonst bei jeder Bewegung neu
                self._hover_edge = edge
                self.grip.show_for(edge)
            return
        start, geometry, grabbed = self._press
        cursor = event.globalPosition().toPoint()
        delta = cursor - start
        if delta.manhattanLength() > 3:
            self._moved = True
        if not grabbed:
            self._drag_to(geometry, delta, cursor)
            return
        self._resize_by(geometry, grabbed, delta)

    def _drag_to(self, geometry: QRect, delta: QPoint, cursor: QPoint) -> None:
        if not self._detached:
            if delta.manhattanLength() < DETACH:
                return  # verankert: hält noch fest
            self._detached = True
            self.anchor = self.anchor_screen = ""
            self.tucked, self._unfolded = "", False
            self.tab.fade()
        self.move(geometry.topLeft() + delta)
        if not self.ctx.config.get("live_view.zones", True) or delta.manhattanLength() < 6 \
                or QGuiApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.zones.fade()  # Umschalt gedrückt: frei ablegen
            return
        screen = QGuiApplication.screenAt(cursor) or self.screen()
        if screen is None:
            return
        area = screen.availableGeometry()
        self.zones.show_on(area, self.size(), self._gap(), zone_at(cursor, area))

    def _resize_by(self, geometry: QRect, grabbed: str, delta: QPoint) -> None:
        """Größe ändern mit dem Seitenverhältnis der App. Frei bleibt die gegenüberliegende Seite stehen, verankert
        die Ecke/Kante, an der das Bild sitzt."""
        source = self._shown_size() if self.thumbnail else (16, 9)
        sx = 1 if grabbed in ("right", "corner", "corner_tr") else -1 if grabbed in ("left", "corner_left", "corner_tl") else 0
        sy = 1 if grabbed == "bottom" else -1 if grabbed == "top" else 0
        if self.anchor and sx:  # verankert: weg vom Rand ziehen macht größer, egal welcher Griff
            sx = -1 if "right" in self.anchor else 1 if "left" in self.anchor else sx
        if self.anchor and sy:
            sy = -1 if self.anchor.startswith("bottom") else 1 if self.anchor.startswith("top") else sy
        if sx:
            width = max(MIN_WIDTH, geometry.width() + sx * delta.x())
        else:
            height = max(self.minimumHeight(), geometry.height() + sy * delta.y())
            width = max(MIN_WIDTH, round(height * source[0] / max(1, source[1])))
        size = fit_size(source, width)
        if self.anchor:
            self.setGeometry(anchor_rect(self.anchor, size, self._anchor_area(), self._gap()))
            return
        x = geometry.right() - size.width() + 1 if sx < 0 else geometry.x()
        y = geometry.bottom() - size.height() + 1 if grabbed in ("top", "corner_tl", "corner_tr") else geometry.y()
        self.setGeometry(x, y, size.width(), size.height())

    def mouseReleaseEvent(self, event) -> None:
        moved = getattr(self, "_moved", False)
        grabbed = self._press[2] if self._press else ""
        self._press = None
        if event.button() != Qt.MouseButton.LeftButton:
            return
        hot = self.zones.hot if self.zones.isVisible() else ""
        self.zones.fade()
        skip, self._skip_release = self._skip_release, False
        if not moved and self.input == "forward" and not grabbed:
            if not skip:  # zweites Loslassen eines Doppelklicks ging schon mit dem Doppelklick an die App
                fx, fy = self._forward_point(event.position().toPoint())
                win_api.forward_click(self.source, fx, fy)
        elif not moved:
            self._click.start()  # kurz warten: vielleicht wird es ein Doppelklick
        elif not grabbed and self._detached:
            self._drop(hot, QCursor.pos())
        if not self.rect().contains(self.mapFromGlobal(QCursor.pos())):
            self._hover_edge = ""
            self.grip.fade()

    # --- Verankern, Einklappen, Wandern ------------------------------------------------
    def _gap(self) -> int:
        return max(0, min(32, int(self.ctx.config.get("live_view.gap", GAP) or 0)))

    def _screen_by_key(self, key: str):
        for screen in QGuiApplication.screens():
            if key and screen_key(screen) == key:
                return screen
        return self.screen() or QGuiApplication.primaryScreen()

    def _anchor_area(self) -> QRect:
        return self._screen_by_key(self.anchor_screen).availableGeometry()

    def _drop(self, hot: str, cursor: QPoint) -> None:
        """Losgelassen: ins Zielfeld, einklappen, an den Rand einrasten oder frei liegen lassen."""
        screen = (QGuiApplication.screenAt(cursor) if hot else None) or self.screen() or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        if hot:
            self.anchor_to(hot, screen)
            return
        side = tuck_side(self.geometry(), area) if self.ctx.config.get("live_view.tuck", True) else ""
        if side:  # nur an einem äußeren Rand: dahinter darf kein anderer Bildschirm liegen
            probe = QPoint(area.left() - 4 if side == "left" else area.right() + 4, self.geometry().center().y())
            if QGuiApplication.screenAt(probe) is not None:
                side = ""
        if side:
            self.tuck(side)
            return
        if not self.ctx.config.get("live_view.snap", True):
            return
        target = snap_rect(self.geometry(), area, SNAP_REACH, self._gap())
        corner = anchor_of(target, area, self._gap())
        if corner:
            self.anchor_to(corner, screen)
        elif target != self.geometry():
            self.glide(target)

    def anchor_to(self, anchor: str, screen=None) -> None:
        screen = screen or self.screen() or QGuiApplication.primaryScreen()
        self.anchor, self.anchor_screen = anchor, screen_key(screen)
        self.tucked, self._unfolded = "", False
        self.tab.fade()
        self.glide(anchor_rect(anchor, self.size(), screen.availableGeometry(), self._gap()))

    def _keep_anchor(self, force: bool = False) -> None:
        """Verankert: nach neuer Auflösung, Taskbar oder Abstand wieder genau an die Ecke (läuft im Wächter-Takt)."""
        if not self.anchor or self.tucked or self._press is not None or self._before_crop is not None:
            return
        if not force and self._glider is not None and self._glider.state() == QPropertyAnimation.State.Running:
            return
        target = anchor_rect(self.anchor, self.size(), self._anchor_area(), self._gap())
        if target != self.geometry():
            self.setGeometry(target) if force else self.glide(target)

    def tuck(self, side: str) -> None:
        self.anchor = self.anchor_screen = ""
        self.tucked, self._unfolded = side, False
        self.bar.conceal()
        self.grip.fade()
        self.glide(tucked_rect(self.geometry(), self.screen().availableGeometry(), side), after=self.tab.show_tab)

    def _unfold(self) -> None:
        area = self.screen().availableGeometry()
        g = self.geometry()
        x = area.left() + self._gap() if self.tucked == "left" else area.right() - self._gap() - g.width() + 1
        self._unfolded = True
        self.tab.fade()
        self.glide(QRect(x, g.y(), g.width(), g.height()), after=self._unfolded_done)

    def _unfolded_done(self) -> None:
        if self.frameGeometry().contains(QCursor.pos()):
            self.bar.reveal()
        else:
            self._fold.start()

    def _maybe_fold(self) -> None:
        if not self.tucked or not self._unfolded or self._press is not None:
            return
        cursor = QCursor.pos()
        if self.frameGeometry().contains(cursor) or (self.bar.shown and self.bar.frameGeometry().contains(cursor)):
            self._fold.start()
            return
        self._unfolded = False
        self.bar.conceal()
        self.glide(tucked_rect(self.geometry(), self.screen().availableGeometry(), self.tucked), after=self.tab.show_tab)

    def glide(self, target: QRect, after=None) -> None:
        """Weich an einen neuen Platz (und eine neue Größe)."""
        if self._glider is not None:
            self._glider.stop()
        duration = duration_of(self.ctx.config, scale=0.6)
        if duration <= 0 or target == self.geometry():
            self.setGeometry(target)
            if after:
                after()
            return
        self._glider = QPropertyAnimation(self, b"geometry", self)
        self._glider.setDuration(duration)
        self._glider.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._glider.setStartValue(self.geometry())
        self._glider.setEndValue(target)
        if after:
            self._glider.finished.connect(after)
        self._glider.start()

    def snap(self) -> None:
        """Am nächsten Rand einrasten (wie beim Loslassen ohne Zielfeld)."""
        self._drop("", self.geometry().center())

    def next_corner(self) -> None:
        self.anchor_to(next_corner(self.anchor), self._screen_by_key(self.anchor_screen) if self.anchor else None)

    def next_screen(self) -> None:
        """Auf den nächsten Bildschirm (von links nach rechts), an dieselbe Ecke bzw. an denselben relativen Platz."""
        screens = sorted(QGuiApplication.screens(), key=lambda sc: (sc.geometry().x(), sc.geometry().y()))
        here = self._screen_by_key(self.anchor_screen) if self.anchor else self.screen()
        if len(screens) < 2 or here is None:
            return
        target = screens[(screens.index(here) + 1) % len(screens)] if here in screens else screens[0]
        if self.anchor:
            self.anchor_to(self.anchor, target)
            return
        old, new = here.availableGeometry(), target.availableGeometry()
        fx = (self.x() - old.x()) / max(1, old.width() - self.width())
        fy = (self.y() - old.y()) / max(1, old.height() - self.height())
        self.tucked = ""
        self.tab.fade()
        x = new.x() + round(min(1.0, max(0.0, fx)) * max(0, new.width() - self.width()))
        y = new.y() + round(min(1.0, max(0.0, fy)) * max(0, new.height() - self.height()))
        self.glide(QRect(x, y, self.width(), self.height()))

    def _screen_changed(self) -> None:
        """Auf einen Bildschirm mit anderer Skalierung gezogen: Bild, Ecken und Begleiter neu."""
        if not shiboken6.isValid(self) or not self.isVisible():
            return
        self._update_thumbnail()
        self.apply_corners()
        self._follow()

    def mouseDoubleClickEvent(self, event) -> None:
        self._click.stop()
        if self.input == "forward":
            if event.button() == Qt.MouseButton.LeftButton and not self._edge(event.position().toPoint()):
                fx, fy = self._forward_point(event.position().toPoint())
                win_api.forward_click(self.source, fx, fy, double=True)
                self._skip_release = True
            return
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
        self.last = 0  # zuletzt benutztes Live-Bild (für die Kürzel zum Wandern)
        self._game_seen = (0.0, "")  # (Zeitpunkt, Ergebnis) des letzten Blicks aufs Spiel
        self._game_window = (0, "")  # (Fenster vorne, Programm): das Programm nur einmal je Fenster nachschlagen
        self._captured = False  # zuletzt gesehen: Spiel fängt die Maus
        ctx.config.changed.connect(self._config_changed)

    def _config_changed(self, key: str) -> None:
        """Ecken und „Immer oben“ aus den Einstellungen oder der Leiste gelten für alle offenen Live-Bilder."""
        if not key.startswith("live_view") or key.startswith("live_view.places"):
            return
        if key.startswith("live_view.gap"):  # neuer Abstand: verankerte Bilder rücken gleich nach
            for view in list(self.views.values()):
                if shiboken6.isValid(view):
                    view._keep_anchor()
        corners = str(self.ctx.config.get("live_view.corners", "round") or "round")
        on_top = bool(self.ctx.config.get("live_view.on_top", True))
        for view in list(self.views.values()):
            if not shiboken6.isValid(view):
                continue
            if view.corners != corners:
                view.apply_corners(corners)
            if view.on_top != on_top:
                view.set_on_top(on_top)

    def game_input(self) -> str:
        """Was alle Live-Bilder gerade mit Klicks machen (siehe game_input()). Ein Blick je GAME_CHECK_S."""
        now = time.monotonic()
        if now - self._game_seen[0] < GAME_CHECK_S:
            return self._game_seen[1]
        result = self._read_game()
        self._game_seen = (now, result)
        return result

    def _read_game(self) -> str:
        front = win_api.foreground_window()
        if not front or front in self.views or win_api.own_window(front):  # App im Bild oder PopWin vorne: kein Spiel
            return ""
        games = self.ctx.config.get("live_view.games") or {}
        if self._game_window[0] != front:
            exe = win_api.window_exe(front) or ""
            self._game_window = (front, exe)
        exe = self._game_window[1]
        name = exe.replace("\\", "/").rsplit("/", 1)[-1].lower()
        monitor = win_api.window_monitor(front)
        game = name in games or bool(monitor and win_api.fullscreen_window_on(front, monitor))
        if not game:
            self._captured = False
            return ""
        if not win_api.cursor_over_own_window():  # über dem Live-Bild zeigt Windows unseren Zeiger: alten Stand halten
            self._captured = win_api.cursor_captured()
        default = str(self.ctx.config.get("live_view.game_input", "auto") or "auto")
        return game_input(game_mode_for(name, default, games), self._captured)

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
        self.last = hwnd
        return True

    def current(self) -> "LiveView | None":
        view = self.views.get(self.last) or next(iter(self.views.values()), None)
        return view if view is not None and shiboken6.isValid(view) else None

    def next_corner(self) -> None:
        """Kürzel: zuletzt benutztes Live-Bild in die nächste Ecke (im Uhrzeigersinn)."""
        view = self.current()
        if view is not None:
            view.next_corner()

    def next_screen(self) -> None:
        """Kürzel: zuletzt benutztes Live-Bild auf den nächsten Bildschirm."""
        view = self.current()
        if view is not None:
            view.next_screen()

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
