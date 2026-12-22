"""Der Chat im Nova-Panel im Stil des CopilotPlus-Fensters: Glasflächen, Blasen mit Akzent-Verlauf, weiches Einblenden.

- `Glass`: runde Glasfläche mit haarfeiner Farbkante (wie `.glass` im CopilotPlus-Fenster)
- `LineButton`: runder Knopf mit gezeichnetem Linien-Symbol, unabhängig von Symbolschriften
- `ChatView`: die Nachrichten mit Autoscroll; Novas Antwort tippt sich weich ein (`StreamedText`)
- `Composer`: Eingabe, Enter schickt ab, Umschalt+Enter macht eine neue Zeile
"""
from __future__ import annotations

import math
import re

import shiboken6
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QLinearGradient, QPainter, QPainterPath, QPalette, QPen,
                           QTextOption)
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QTextBrowser,
                               QVBoxLayout, QWidget)

from ui.nova.style import RADIUS
from ui.nova_visuals import Ticker, TypingDots, appear

RENDER_MS = 60  # ohne Animationen: nicht jedes Stück einzeln neu setzen
TYPE_MS = 33  # Takt, in dem Novas Antwort Buchstabe für Buchstabe nachläuft
TYPE_CATCH_UP = 7  # je Takt ein Siebtel des Rückstands, mindestens TYPE_MIN Zeichen
TYPE_MIN = 3
APPEAR_MS = 320
BOTTOM_TOLERANCE = 24
BUBBLE_SHARE = 0.84  # so breit darf eine Blase höchstens werden, gemessen am Chat
BUBBLE_PAD_X, BUBBLE_PAD_Y = 14, 9
SMALL_CORNER = 6
MAX_LINES = 6
FIELD_CHROME = 10
GREETING = "Na, was steht an?"
GREETING_HINT = "Schreib mir, oder klick auf 🎤 und sprich."
_RGBA = re.compile(r"rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+)\s*)?\)")


def to_color(text: str, alpha: float | None = None) -> QColor:
    """QColor aus "#rrggbb" oder "rgba(r, g, b, a)", wie sie in den Nova-Farben stehen."""
    match = _RGBA.fullmatch(str(text).strip())
    if match:
        red, green, blue = (int(float(value)) for value in match.groups()[:3])
        color = QColor(red, green, blue)
        color.setAlphaF(float(match[4]) if match[4] is not None else 1.0)
    else:
        color = QColor(text)
    if alpha is not None:
        color.setAlphaF(max(0.0, min(1.0, alpha)))
    return color


def mix(first: str, second: str, share: float) -> QColor:
    """share Anteile von second in first, wie color-mix in CSS."""
    a, b = to_color(first), to_color(second)
    return QColor.fromRgbF(a.redF() + (b.redF() - a.redF()) * share, a.greenF() + (b.greenF() - a.greenF()) * share,
                           a.blueF() + (b.blueF() - a.blueF()) * share)


def bubble_path(rect: QRectF, radius: float, small: str = "") -> QPainterPath:
    """Abgerundetes Rechteck; die Ecke small ("bl" oder "br") bleibt fast spitz, wie bei Sprechblasen."""
    radius = min(radius, rect.height() / 2, rect.width() / 2)
    corners = {key: (SMALL_CORNER if key == small else radius) for key in ("tl", "tr", "br", "bl")}
    left, top, right, bottom = rect.left(), rect.top(), rect.right(), rect.bottom()
    path = QPainterPath()
    path.moveTo(left + corners["tl"], top)
    path.lineTo(right - corners["tr"], top)
    path.arcTo(QRectF(right - 2 * corners["tr"], top, 2 * corners["tr"], 2 * corners["tr"]), 90, -90)
    path.lineTo(right, bottom - corners["br"])
    path.arcTo(QRectF(right - 2 * corners["br"], bottom - 2 * corners["br"], 2 * corners["br"], 2 * corners["br"]), 0, -90)
    path.lineTo(left + corners["bl"], bottom)
    path.arcTo(QRectF(left, bottom - 2 * corners["bl"], 2 * corners["bl"], 2 * corners["bl"]), 270, -90)
    path.lineTo(left, top + corners["tl"])
    path.arcTo(QRectF(left, top, 2 * corners["tl"], 2 * corners["tl"]), 180, -90)
    path.closeSubpath()
    return path


def glass_edge(rect: QRectF, colors: dict, strength: float = 1.0) -> QLinearGradient:
    """Die Farbkante der Glasflächen: oben links Akzent, unten rechts ein Hauch der dritten Farbe."""
    edge = QLinearGradient(rect.topLeft(), rect.bottomRight())
    light = colors.get("light")
    edge.setColorAt(0, to_color(colors["accent"], (0.42 if light else 0.6) * strength))
    edge.setColorAt(0.45, to_color(colors["b2"], 0.12 * strength))
    edge.setColorAt(1, to_color(colors["b3"], (0.3 if light else 0.38) * strength))
    return edge


def paint_glass(painter: QPainter, path: QPainterPath, rect: QRectF, colors: dict, strength: float = 1.0) -> None:
    if colors.get("light"):
        painter.fillPath(path, to_color("#ffffff", 0.62))
    else:
        fill = QLinearGradient(rect.topLeft(), rect.bottomRight())
        fill.setColorAt(0, to_color("#ffffff", 0.06))
        fill.setColorAt(1, to_color("#ffffff", 0.018))
        painter.fillPath(path, fill)
    painter.setPen(QPen(QBrush(glass_edge(rect, colors, strength)), 1))
    painter.drawPath(path)


class Glass(QWidget):
    """Runde Glasfläche. Ihr Inhalt kommt in ihr Layout."""

    def __init__(self, colors: dict, radius: int = RADIUS, parent: QWidget | None = None):
        super().__init__(parent)
        self.colors = colors
        self.radius = radius
        self.strength = 1.0

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, self.radius, self.radius)
        paint_glass(painter, path, rect, self.colors, self.strength)


# --- Knöpfe mit Linien-Symbolen -------------------------------------------------------------------------------------
def _icon(painter: QPainter, kind: str, size: float) -> None:
    """Linien-Symbole wie im CopilotPlus-Fenster, um die Mitte gezeichnet, für eine Fläche von size Pixeln."""
    s = size / 24
    if kind == "plus":
        painter.drawLine(QPointF(0, -6 * s), QPointF(0, 6 * s))
        painter.drawLine(QPointF(-6 * s, 0), QPointF(6 * s, 0))
    elif kind == "close":
        painter.drawLine(QPointF(-5 * s, -5 * s), QPointF(5 * s, 5 * s))
        painter.drawLine(QPointF(5 * s, -5 * s), QPointF(-5 * s, 5 * s))
    elif kind == "settings":  # zwei Schieberegler
        painter.drawLine(QPointF(-8 * s, -5 * s), QPointF(1 * s, -5 * s))
        painter.drawLine(QPointF(5 * s, -5 * s), QPointF(8 * s, -5 * s))
        painter.drawLine(QPointF(-8 * s, 5 * s), QPointF(-5 * s, 5 * s))
        painter.drawLine(QPointF(-1 * s, 5 * s), QPointF(8 * s, 5 * s))
        painter.drawEllipse(QPointF(3 * s, -5 * s), 2 * s, 2 * s)
        painter.drawEllipse(QPointF(-3 * s, 5 * s), 2 * s, 2 * s)
    elif kind == "send":
        path = QPainterPath(QPointF(-8 * s, 0))
        path.lineTo(QPointF(8 * s, -8 * s))
        path.lineTo(QPointF(2 * s, 8 * s))
        path.lineTo(QPointF(-0.6 * s, 1.6 * s))
        path.closeSubpath()
        painter.drawPath(path)
    elif kind == "stop":
        painter.save()
        painter.setBrush(painter.pen().color())
        painter.drawRoundedRect(QRectF(-5 * s, -5 * s, 10 * s, 10 * s), 2 * s, 2 * s)
        painter.restore()
    elif kind in ("mic", "mic_off"):
        painter.drawRoundedRect(QRectF(-3 * s, -9 * s, 6 * s, 11 * s), 3 * s, 3 * s)
        path = QPainterPath(QPointF(-6.5 * s, -1 * s))
        path.arcTo(QRectF(-6.5 * s, -7.5 * s, 13 * s, 13 * s), 180, 180)
        painter.drawPath(path)
        painter.drawLine(QPointF(0, 5.5 * s), QPointF(0, 9 * s))
        if kind == "mic_off":
            painter.drawLine(QPointF(-8 * s, -9 * s), QPointF(8 * s, 9 * s))
    elif kind == "wave":  # Live-Gespräch: Schallwellen als senkrechte Striche
        for x, h in ((-7.5, 3), (-4.5, 6), (-1.5, 9), (1.5, 5), (4.5, 7.5), (7.5, 3)):
            painter.drawLine(QPointF(x * s, -h * s), QPointF(x * s, h * s))
    elif kind == "menu":  # drei Striche: Seitenleiste ein- und ausklappen
        for y in (-5, 0, 5):
            painter.drawLine(QPointF(-7 * s, y * s), QPointF(7 * s, y * s))
    elif kind == "box":  # Artefakte
        painter.drawRoundedRect(QRectF(-7 * s, -6 * s, 14 * s, 12 * s), 2.5 * s, 2.5 * s)
        painter.drawLine(QPointF(-7 * s, -1 * s), QPointF(7 * s, -1 * s))
        painter.drawLine(QPointF(-2 * s, 2.5 * s), QPointF(2 * s, 2.5 * s))


class LineButton(QPushButton):
    """Runder Knopf mit gezeichnetem Symbol. style: "plain" (nur beim Darüberfahren eine Fläche), "primary"
    (Akzent-Verlauf wie .send), "mic" (großer Verlauf-Knopf mit Ringen, solange er hört), "danger"."""

    def __init__(self, kind: str, tooltip: str, colors: dict, size: int = 32, style: str = "plain"):
        super().__init__()
        self.kind = kind
        self.colors = colors
        self.style_name = style
        self.active = False
        self.ready = True
        self.animated = True
        self.setFixedSize(size, size)
        self.setToolTip(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.ticker = Ticker(self, self.update)

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def set_kind(self, kind: str, tooltip: str = "") -> None:
        self.kind = kind
        if tooltip:
            self.setToolTip(tooltip)
        self.update()

    def set_active(self, active: bool) -> None:
        self.active = active
        (self.ticker.start if active and self.animated and self.isVisible() else self.ticker.stop)()
        self.update()

    def set_ready(self, ready: bool) -> None:
        self.ready = ready
        self.update()

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    def hideEvent(self, event) -> None:
        self.ticker.stop()
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        self.set_active(self.active)
        super().showEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = self.colors
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        hover = self.underMouse()
        down = self.isDown()
        fg = to_color(colors["fg"])
        icon = fg
        if self.style_name in ("primary", "mic") and (self.ready or self.active):
            fill = QLinearGradient(rect.topLeft(), rect.bottomRight())
            first, second = (colors["b3"], colors["accent"]) if self.active and self.style_name == "mic" else \
                (colors["accent"], colors["b3"])
            fill.setColorAt(0, to_color(first))
            fill.setColorAt(1, mix(first, second, 0.55) if self.style_name == "primary" else to_color(second))
            if hover:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(to_color(colors["accent"], 0.22))
                painter.drawEllipse(rect.center(), rect.width() / 2 + 0.5, rect.height() / 2 + 0.5)
            inner = rect.adjusted(2, 2, -2, -2) if not down else rect.adjusted(3, 3, -3, -3)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(fill))
            painter.drawEllipse(inner)
            icon = to_color(colors["on"])
        elif self.style_name in ("primary", "mic"):  # noch nichts zu senden: nur der Rand
            painter.setPen(QPen(to_color(colors["accent"], 0.55), 1))
            painter.setBrush(to_color(colors["accent"], 0.16 if hover else 0.06))
            painter.drawEllipse(rect.adjusted(2, 2, -2, -2))
            icon = to_color(colors["accent"]) if not colors.get("light") else fg
        elif self.style_name == "danger":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(to_color(colors["bad"], 0.95 if not down else 0.8))
            painter.drawEllipse(rect.adjusted(2, 2, -2, -2))
            icon = QColor("#ffffff")
        else:
            if hover or down or self.active:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(to_color(colors["accent"], 0.28 if down else 0.2 if self.active else 0.14))
                painter.drawEllipse(rect)
            icon = fg if (hover or self.active) else to_color(colors["muted"])
        if self.active and self.style_name == "mic" and self.ticker.isActive():
            for index in range(2):  # Ringe, solange er hört (.mic.live)
                phase = (self.ticker.clock / 1.5 + index * 0.4) % 1
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(to_color(colors["accent"], 0.7 * (1 - phase)), 1.5))
                radius = rect.width() / 2 * (0.85 + 0.25 * phase)
                painter.drawEllipse(rect.center(), radius, radius)
        painter.translate(rect.center())
        pen = QPen(icon, 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        _icon(painter, self.kind, min(22.0, rect.width() * 0.62))


# --- Text -------------------------------------------------------------------------------------------------------
class ChatText(QTextBrowser):
    """Text, der so hoch wird wie sein Inhalt. Auswählbar, und lange Pfade brechen um, statt den Chat zu sprengen."""

    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setOpenLinks(False)
        self.anchorClicked.connect(self._open_link)
        self.document().setDocumentMargin(0)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)

    @staticmethod
    def _open_link(url) -> None:
        if url.scheme() in ("http", "https"):
            from core import win_api
            win_api.shell_open(url.toString())

    def set_color(self, color: str, link: str) -> None:
        self.setStyleSheet(f"QTextBrowser {{ background: transparent; border: none; padding: 0; color: {color}; }}")
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Link, to_color(link))
        self.setPalette(palette)

    def _fit(self) -> None:
        self.setFixedHeight(math.ceil(self.document().size().height()))

    def wheelEvent(self, event) -> None:
        event.ignore()  # gehört dem Chat, nicht dem einzelnen Text

    def ideal_width(self, limit: int) -> int:
        """So breit, wie der Text ohne Umbruch wäre, höchstens limit."""
        document = self.document().clone()
        document.setDefaultFont(self.font())
        document.setTextWidth(-1)
        width = math.ceil(document.idealWidth()) + 2
        document.deleteLater()
        return min(limit, width)


class StreamedText:
    """Novas Antwort läuft weich nach, statt in Brocken zu springen, wie sie aus dem Netz kommen."""

    def __init__(self, bubble: "Bubble", smooth: bool):
        self.bubble = bubble
        self.target = ""
        self.shown = 0
        self.smooth = smooth
        self.done = False
        self.timer = QTimer(bubble, interval=TYPE_MS if smooth else RENDER_MS)
        self.timer.timeout.connect(self._step)
        bubble.stream = self  # lebt so lange wie die Blase, auch wenn schon die nächste Antwort läuft

    def set(self, text: str) -> None:
        self.target = text
        if not self.timer.isActive():
            self.timer.start()

    def finish(self) -> None:
        """Kommt nichts mehr nach: zu Ende tippen, dann ruht der Takt."""
        self.done = True
        if not self.smooth:
            self._show(len(self.target))
            self.timer.stop()

    def _step(self) -> None:
        backlog = len(self.target) - self.shown
        if backlog <= 0:
            self.timer.stop()
            return
        self._show(self.shown + max(TYPE_MIN, backlog // TYPE_CATCH_UP) if self.smooth else len(self.target))

    def _show(self, count: int) -> None:
        self.shown = min(count, len(self.target))
        if not shiboken6.isValid(self.bubble):  # die Blase ist schon weg, etwa nach „Neuer Chat“
            self.timer.stop()
            return
        self.bubble.set_markdown(self.target[:self.shown])


class Bubble(QWidget):
    """Eine Sprechblase. who "user": Akzent-Verlauf rechts (.row.user), "nova": Glas links (.row.ai).
    live: Solange man spricht, läuft ein Farbring um den Rand."""

    def __init__(self, who: str, colors: dict, animated: bool = True):
        super().__init__()
        self.who = who
        self.colors = colors
        self.animated = animated
        self.live = False
        self.thinking = False  # nur die Denk-Punkte, noch ohne Text
        self.limit = 0
        self.stream: StreamedText | None = None
        self.ticker = Ticker(self, self.update)
        box = QVBoxLayout(self)
        box.setContentsMargins(BUBBLE_PAD_X, BUBBLE_PAD_Y, BUBBLE_PAD_X, BUBBLE_PAD_Y)
        box.setSpacing(4)
        self.text = ChatText()
        box.addWidget(self.text)
        self.dots = TypingDots(colors, animated)
        self.dots.hide()
        box.addWidget(self.dots, 0, Qt.AlignmentFlag.AlignRight if who == "user" else Qt.AlignmentFlag.AlignLeft)
        self._tint()

    def _tint(self) -> None:
        colors = self.colors
        if self.who == "user":
            self.text.set_color(colors["on"], colors["on"])
        else:
            self.text.set_color(colors["fg"], colors["accent"])
        self.dots.colors = colors

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        self._tint()
        self.update()

    def set_plain(self, text: str) -> None:
        self.text.setPlainText(text)
        self.dots.setVisible(self.thinking or (self.live and not text))
        self.fit()

    def set_markdown(self, text: str) -> None:
        self.text.setMarkdown(text)
        self.fit()

    def plain(self) -> str:
        return self.text.toPlainText()

    def set_live(self, live: bool) -> None:
        self.live = live
        self.dots.setVisible(self.thinking or (live and not self.plain()))
        (self.ticker.start if live and self.animated and self.isVisible() else self.ticker.stop)()
        self.fit()
        self.update()

    def fit(self, limit: int = 0) -> None:
        """Nur so breit wie der Text, höchstens limit (ein Anteil der Chatbreite)."""
        self.limit = limit or self.limit
        if self.limit <= 0:
            return
        inner = self.limit - 2 * BUBBLE_PAD_X
        width = self.text.ideal_width(inner) if self.plain() else 0
        if self.dots.isVisibleTo(self):
            width = max(width, self.dots.width())
        self.setFixedWidth(max(width, 18) + 2 * BUBBLE_PAD_X)

    def showEvent(self, event) -> None:
        self.set_live(self.live)
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self.ticker.stop()
        super().hideEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = self.colors
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = bubble_path(rect, 18, "br" if self.who == "user" else "bl")
        if self.who == "user":
            fill = QLinearGradient(rect.topLeft(), rect.bottomRight())
            fill.setColorAt(0, to_color(colors["accent"]))
            fill.setColorAt(1, mix(colors["accent"], colors["b3"], 0.45))
            painter.fillPath(path, QBrush(fill))
            shine = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            shine.setColorAt(0, to_color("#ffffff", 0.16))
            shine.setColorAt(0.6, to_color("#ffffff", 0.0))
            painter.fillPath(path, QBrush(shine))
        else:
            painter.fillPath(path, to_color(colors["field"]) if not colors.get("light") else to_color("#ffffff", 0.7))
            painter.setPen(QPen(to_color(colors["line"]), 1))
            painter.drawPath(path)
        if self.live and self.ticker.isActive():
            ring = QConicalGradient(rect.center(), -self.ticker.clock * 240)
            for stop, key in ((0, "accent"), (0.33, "b2"), (0.66, "b3"), (1, "accent")):
                ring.setColorAt(stop, to_color(colors[key]))
            painter.setPen(QPen(QBrush(ring), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(bubble_path(rect.adjusted(0.75, 0.75, -0.75, -0.75), 18, "br" if self.who == "user" else "bl"))


class Composer(QPlainTextEdit):
    """Eingabe: Enter schickt ab, Umschalt+Enter macht eine neue Zeile. Sie wächst mit dem Text."""
    submitted = Signal()

    def __init__(self):
        super().__init__(objectName="NovaComposer")
        self.setPlaceholderText("Schreib Nova …")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTabChangesFocus(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(0)  # sonst fehlen unten vier Pixel und der Text wird abgeschnitten
        self.document().documentLayout().documentSizeChanged.connect(lambda _size: self._fit())
        self._fit()

    def _fit(self) -> None:
        count = round(self.document().size().height())
        lines = max(1, min(MAX_LINES, count))
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if count > MAX_LINES
                                        else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFixedHeight(lines * self.fontMetrics().lineSpacing() + FIELD_CHROME)

    def keyPressEvent(self, event) -> None:
        enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        if enter and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.submitted.emit()
        else:
            super().keyPressEvent(event)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self.parentWidget().update()  # der Rahmen leuchtet

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.parentWidget().update()


class InputWrap(QWidget):
    """Die Pille um das Eingabefeld (.inputwrap): Glas, beim Tippen ein Akzent-Rand mit weichem Schein."""

    def __init__(self, colors: dict):
        super().__init__()
        self.colors = colors

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = self.colors
        focus = any(child.hasFocus() for child in self.findChildren(Composer))
        rect = QRectF(self.rect()).adjusted(3.5, 3.5, -3.5, -3.5)
        radius = min(22.0, rect.height() / 2)
        if focus:
            painter.setPen(QPen(to_color(colors["accent"], 0.22), 4))
            painter.drawRoundedRect(rect.adjusted(-1, -1, 1, 1), radius + 1, radius + 1)
        painter.setPen(QPen(to_color(colors["accent"]) if focus else to_color(colors["line"]), 1))
        painter.setBrush(to_color("#ffffff", 0.75) if colors.get("light") else to_color(colors["field"]))
        painter.drawRoundedRect(rect, radius, radius)


class CallPill(QPushButton):
    """Im Live-Gespräch statt des Wellen-Knopfs: graue Pille mit drei blauen, atmenden Punkten und „Anruf beenden“."""

    def __init__(self, colors: dict):
        super().__init__("Anruf beenden")
        self.colors = colors
        self.animated = True
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip("Live-Gespräch beenden")
        self.setFixedHeight(30)
        self.ticker = Ticker(self, self.update)
        self._fit()

    def _fit(self) -> None:
        self.setFixedWidth(self.fontMetrics().horizontalAdvance(self.text()) + 50)

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def changeEvent(self, event) -> None:
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.LanguageChange):
            self._fit()
        super().changeEvent(event)

    def showEvent(self, event) -> None:
        if self.animated:
            self.ticker.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self.ticker.stop()
        super().hideEvent(event)

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = self.colors
        light = colors.get("light")
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        hover = self.underMouse()
        base = "#000000" if light else "#ffffff"
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(to_color(base, (0.12 if hover else 0.07) if light else (0.2 if hover else 0.13)))
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        clock = self.ticker.clock
        blue = colors.get("b2") or colors["accent"]
        for index in range(3):  # drei Punkte, die nacheinander aufleuchten
            pulse = 0.5 + 0.5 * math.sin(clock * 4.2 - index * 0.9) if self.animated else 1.0
            painter.setBrush(to_color(blue, 0.45 + 0.55 * pulse))
            painter.drawEllipse(QPointF(14 + index * 6.5, rect.center().y()), 2.3, 2.3)
        painter.setPen(to_color(colors["fg"]))
        painter.drawText(rect.adjusted(36, 0, -12, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         self.text())


# --- Der Chat ---------------------------------------------------------------------------------------------------
class ChatView(QScrollArea):
    """Alle Nachrichten und Karten untereinander. Neues blendet unten ein, der Chat folgt, solange man unten ist."""

    def __init__(self, colors: dict, animated: bool = True):
        super().__init__()
        self.colors = colors
        self.animated = animated
        self.persona_name = "Nova"
        self.reply: Bubble | None = None
        self.reply_text = ""
        self.stream: StreamedText | None = None
        self.thinking: QWidget | None = None
        self.greeting: QWidget | None = None
        self.summary_note: QLabel | None = None
        self.bubbles: list[Bubble] = []
        self.labels: list[QLabel] = []  # „DU“ und „NOVA“ über den Blasen
        self.notes: list[QLabel] = []
        self.widgets: list[QWidget] = []  # Karten in voller Breite
        self._stick = True
        self.content = QWidget(objectName="NovaChatContent")
        self.list = QVBoxLayout(self.content)
        self.list.setContentsMargins(12, 12, 12, 12)
        self.list.setSpacing(6)
        self.list.addStretch(1)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidget(self.content)
        self.viewport().setAutoFillBackground(False)
        self.content.setAutoFillBackground(False)
        self.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget#NovaChatContent { background: transparent; }")
        bar = self.verticalScrollBar()
        bar.rangeChanged.connect(self._follow)
        bar.valueChanged.connect(self._track)
        self.viewport().installEventFilter(self)

    # --- Aussehen ----------------------------------------------------------------------------
    def motion(self, duration: int) -> int:
        return duration if self.animated else 0

    def set_animated(self, animated: bool) -> None:
        self.animated = animated
        for bubble in self.bubbles:
            bubble.animated = animated

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        for bubble in self._alive(self.bubbles):
            bubble.set_colors(colors)
        for label in self._alive(self.labels):
            self._tint_who(label)
        for note in self._alive(self.notes):
            self._tint_note(note)
        if self.thinking is not None:
            for part in self.thinking.findChildren(QWidget):
                if isinstance(part, TypingDots):
                    part.colors = colors
                elif isinstance(part, Bubble):
                    part.set_colors(colors)
        if self.greeting is not None:
            self._tint_greeting(self.greeting)
        for widget in self._alive(self.widgets):  # Karten von cards.py und Formulare
            if hasattr(widget, "set_colors"):
                widget.set_colors(colors)

    @staticmethod
    def _alive(widgets: list) -> list:
        widgets[:] = [widget for widget in widgets if shiboken6.isValid(widget)]
        return widgets

    def _tint_who(self, label: QLabel) -> None:
        color = self.colors["accent"] if label.property("who") == "user" else self.colors["good"]
        label.setStyleSheet(f"QLabel {{ color: {color}; font-size: 10px; font-weight: 700; letter-spacing: 1px; "
                            "background: transparent; }")

    def _tint_note(self, note: QLabel) -> None:
        colors = self.colors
        color = colors["bad"] if note.property("bad") else colors["muted"]
        back = "rgba(255, 255, 255, 0.7)" if colors.get("light") else colors["field"]
        note.setStyleSheet(f"QLabel {{ color: {color}; background: {back}; border: 1px solid {colors['line']}; "
                           "border-radius: 11px; padding: 3px 12px; font-size: 12px; }")

    def _tint_greeting(self, greeting: QWidget) -> None:
        colors = self.colors
        greeting.title.setStyleSheet(f"QLabel {{ color: {colors['fg']}; font-size: 18px; font-weight: 700; "
                                     "background: transparent; }")
        greeting.hint.setStyleSheet(f"QLabel {{ color: {colors['muted']}; font-size: 12px; background: transparent; }}")

    # --- Breite und Autoscroll -------------------------------------------------------------------
    def limit(self) -> int:
        margins = self.list.contentsMargins()
        return max(120, round((self.viewport().width() - margins.left() - margins.right()) * BUBBLE_SHARE))

    def eventFilter(self, watched, event) -> bool:
        if watched is self.viewport() and event.type() == QEvent.Type.Resize:
            limit = self.limit()
            for bubble in self._alive(self.bubbles):
                bubble.fit(limit)
            for note in self._alive(self.notes):
                self._size_note(note, limit)
        return super().eventFilter(watched, event)

    @staticmethod
    def _size_note(note: QLabel, limit: int) -> None:
        """Ein Hinweis bricht erst um, wenn er breiter als eine Blase würde (sonst wird er im Zeilenlayout ganz schmal)."""
        note.ensurePolished()
        wanted = note.fontMetrics().horizontalAdvance(note.text()) + 30
        note.setMaximumWidth(limit)
        note.setMinimumWidth(min(limit, wanted))

    def _follow(self, _low: int, high: int) -> None:
        if self._stick:
            self.verticalScrollBar().setValue(high)

    def _track(self, value: int) -> None:
        self._stick = value >= self.verticalScrollBar().maximum() - BOTTOM_TOLERANCE

    def stick(self) -> None:
        """Ab jetzt wieder unten bleiben, etwa nach einer eigenen Nachricht."""
        self._stick = True
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())

    # --- Inhalt -----------------------------------------------------------------------------------
    def _insert(self, widget: QWidget, animate: bool) -> None:
        """Neues kommt unten an, aber immer über die Denk-Punkte, die bleiben das Letzte im Chat."""
        at = self.list.count() - 1
        if self.thinking is not None and self.list.indexOf(self.thinking) >= 0:
            at = self.list.indexOf(self.thinking)
        self.list.insertWidget(at, widget)
        if animate:
            appear(widget, self.motion(APPEAR_MS))

    def _row(self, bubble: QWidget, who: str, label: str = "") -> QWidget:
        row = QWidget()
        box = QVBoxLayout(row)
        box.setContentsMargins(0, 2, 0, 2)
        box.setSpacing(3)
        if label:
            name = QLabel(label.upper())
            name.setProperty("who", who)
            name.setContentsMargins(8, 4, 8, 0)
            self._tint_who(name)
            self.labels.append(name)
            box.addWidget(name, 0, Qt.AlignmentFlag.AlignRight if who == "user" else Qt.AlignmentFlag.AlignLeft)
        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        if who == "user":
            line.addStretch(1)
        line.addWidget(bubble)
        if who != "user":
            line.addStretch(1)
        box.addLayout(line)
        return row

    def _drop_greeting(self) -> None:
        if self.greeting is not None:
            self.greeting.hide()
            self.greeting.deleteLater()
            self.greeting = None

    def add_user(self, text: str, animate: bool = True, live: bool = False) -> Bubble:
        self._drop_greeting()
        bubble = Bubble("user", self.colors, self.animated)
        self.bubbles.append(bubble)
        bubble.row = self._row(bubble, "user", "Du")
        bubble.live = live
        bubble.set_plain(text)
        self._insert(bubble.row, animate)
        bubble.fit(self.limit())
        self.stick()
        return bubble

    def add_nova(self, markdown: str, animate: bool = False) -> Bubble:
        self._drop_greeting()
        bubble = Bubble("nova", self.colors, self.animated)
        self.bubbles.append(bubble)
        bubble.row = self._row(bubble, "nova", self.persona_name)
        bubble.set_markdown(markdown)
        self._insert(bubble.row, animate)
        bubble.fit(self.limit())
        return bubble

    def feed(self, chunk: str) -> None:
        """Ein Stück von Novas Antwort: Die Blase entsteht beim ersten Stück und tippt sich weich weiter."""
        self.hide_thinking()
        if self.reply is None:
            self.reply_text = ""
            self.reply = self.add_nova("", animate=True)
            self.stream = StreamedText(self.reply, bool(self.motion(1)))
        self.reply_text += chunk
        self.stream.set(self.reply_text)

    add_nova_stream = feed

    def end_reply(self) -> None:
        if self.stream is not None:
            self.stream.finish()
        self.reply = self.stream = None

    def add_widget(self, widget: QWidget, animate: bool = True) -> None:
        """Karten (Schritt, Aufgabenliste, Freigabe, Diff …) in voller Breite."""
        self._drop_greeting()
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, widget.sizePolicy().verticalPolicy())
        self.widgets.append(widget)
        self._insert(widget, animate)

    def add_note(self, text: str, bad: bool = False) -> QLabel:
        note = QLabel(text)
        note.setTextFormat(Qt.TextFormat.PlainText)
        note.setWordWrap(True)
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        note.setProperty("bad", bad)
        self._tint_note(note)
        self.notes.append(note)
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 4, 0, 4)
        line.addStretch(1)
        line.addWidget(note, 0)
        line.addStretch(1)
        self._size_note(note, self.limit())
        self._insert(row, True)
        return note

    def show_greeting(self, title: str = GREETING, hint: str = GREETING_HINT) -> None:
        self._drop_greeting()
        greeting = QWidget()
        box = QVBoxLayout(greeting)
        box.setContentsMargins(0, 36, 0, 0)
        box.setSpacing(4)
        greeting.title = QLabel(title, alignment=Qt.AlignmentFlag.AlignHCenter)
        greeting.hint = QLabel(hint, alignment=Qt.AlignmentFlag.AlignHCenter)
        greeting.hint.setWordWrap(True)
        box.addWidget(greeting.title)
        box.addWidget(greeting.hint)
        self._tint_greeting(greeting)
        self.list.insertWidget(self.list.count() - 1, greeting)
        self.greeting = greeting
        appear(greeting, self.motion(600))

    def show_summary(self, summary: str) -> None:
        """Oben im Chat: Hinweis, dass Nova den älteren Teil nur noch als Zusammenfassung kennt."""
        if not summary:
            return
        if self.summary_note is None or not shiboken6.isValid(self.summary_note):
            note = self.summary_note = QLabel("Ältere Nachrichten sind zusammengefasst")
            note.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._tint_note(note)
            self.notes.append(note)
            self.list.insertWidget(0, note, 0, Qt.AlignmentFlag.AlignHCenter)
        self.summary_note.setToolTip(summary)

    def show_thinking(self) -> None:
        """Drei Punkte in einer Glasblase, solange Nova an ihrer Antwort sitzt."""
        if self.thinking is not None:
            return
        bubble = Bubble("nova", self.colors, self.animated)
        bubble.thinking = True
        bubble.text.hide()
        bubble.dots.show()
        bubble.setFixedWidth(bubble.dots.width() + 2 * BUBBLE_PAD_X)
        row = self._row(bubble, "nova")
        self.list.insertWidget(self.list.count() - 1, row)
        self.thinking = row
        appear(row, self.motion(APPEAR_MS))

    def hide_thinking(self) -> None:
        row, self.thinking = self.thinking, None
        if row is not None:
            row.hide()
            row.deleteLater()

    def clear(self) -> None:
        if self.stream is not None:
            self.stream.timer.stop()
        self.reply = self.stream = self.thinking = self.greeting = self.summary_note = None
        self.bubbles, self.labels, self.notes, self.widgets = [], [], [], []
        while self.list.count() > 1:
            item = self.list.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        self._stick = True
