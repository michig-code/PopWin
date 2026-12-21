"""Karten im Chat der neuen Nova: Schritte, Aufgabenliste, Freigaben, Diffs, Grenze, Pause und kleine Hinweise.

Der Look kommt aus dem CopilotPlus-Fenster (.tool, .tool.ok, .tool.fail, .spin, .sys: Glas, runde Ecken, Feder-Animationen),
das Verhalten von Claude Code. Jede Karte bekommt `colors = ui.nova.style.palette(ctx)` und lässt sich mit
`set_colors(colors)` umfärben. Animationen sind kurz; Kreisel und Pulsieren laufen nur, solange sie sichtbar sind.
"""
from __future__ import annotations

import html
import json
import math
import re

from PySide6.QtCore import QEasingCurve, QPointF, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLayout, QPushButton, QScrollArea, QSizePolicy, QTextEdit, QVBoxLayout,
    QWidget,
)

from core import i18n
from core.nova import edits
from core.nova.providers import euro

MAX = 16777215  # QWIDGETSIZE_MAX
RUNNING, WAITING, OK, FAILED, DENIED = "laeuft", "wartet", "ok", "fehler", "abgelehnt"
TASK_MARKS = {"offen": "○", "laeuft": "●", "erledigt": "✔", "fehlgeschlagen": "✖", "uebersprungen": "–"}
ARG_LENGTH = 240  # so viel von einer langen Angabe zeigt die aufgeklappte Schritt-Karte
DIFF_HEIGHT = 260
DIFF_FULL = 1400  # auch „Ganz zeigen“ scrollt ab hier
DANGER = "Achtung: löscht, überschreibt oder führt Code aus"
_RGBA = re.compile(r"rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+)\s*)?\)")


def _t(text: str) -> str:
    return i18n.translate(text)


# --- Farben ---------------------------------------------------------------------------------------------
def qcolor(text, alpha: float | None = None) -> QColor:
    """QColor aus "#rrggbb" oder "rgba(r, g, b, a)" (so stehen field und line in der Palette); alpha ersetzt die Deckkraft."""
    if isinstance(text, QColor):
        color = QColor(text)
    else:
        match = _RGBA.fullmatch(str(text).strip())
        if match:
            red, green, blue = (int(float(match[index])) for index in (1, 2, 3))
            color = QColor(red, green, blue)
            color.setAlphaF(float(match[4]) if match[4] is not None else 1.0)
        else:
            color = QColor(text)
    if alpha is not None:
        color.setAlphaF(max(0.0, min(1.0, alpha)))
    return color


def css(text, alpha: float | None = None) -> str:
    color = qcolor(text, alpha)
    return f"rgba({color.red()}, {color.green()}, {color.blue()}, {color.alphaF():.3f})"


def mono_font(size: int = 12) -> QFont:
    font = QFont()
    font.setFamilies(["Cascadia Mono", "Consolas", "JetBrains Mono", "DejaVu Sans Mono", "monospace"])
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPixelSize(size)
    return font


def _tone_color(colors: dict, tone: str) -> QColor | None:
    return qcolor(colors[tone]) if tone in ("good", "bad", "warn", "accent") else None


def card_qss(c: dict) -> str:
    """Gemeinsames Stylesheet aller Karten: Texte, Pillen-Knöpfe, Textkästen, schmale Scrollleisten."""
    box = "rgba(255, 255, 255, 0.55)" if c["light"] else "rgba(0, 0, 0, 0.22)"
    return f"""
QLabel {{ color: {c['fg']}; background: transparent; font-size: 13px; }}
QLabel#Title {{ font-weight: 700; }}
QLabel#Muted {{ color: {c['muted']}; font-size: 12px; }}
QLabel#Caption {{ color: {c['muted']}; font-size: 10px; font-weight: 700; letter-spacing: 0.6px; }}
QLabel#Settled {{ color: {c['muted']}; font-size: 12px; font-weight: 600; }}
QLabel#Danger {{ color: {c['bad']}; font-size: 12px; font-weight: 600; background: {css(c['bad'], 0.10)};
    border: 1px solid {css(c['bad'], 0.30)}; border-radius: 9px; padding: 5px 9px; }}
QPushButton {{ color: {c['fg']}; background: transparent; border: 1px solid {css(c['line'])}; border-radius: 14px;
    padding: 5px 14px; font-size: 12px; font-weight: 600; min-height: 16px; }}
QPushButton:hover {{ background: {css(c['accent'], 0.14)}; border-color: {css(c['accent'], 0.55)}; }}
QPushButton:pressed {{ background: {css(c['accent'], 0.24)}; }}
QPushButton:disabled {{ color: {c['muted']}; }}
QPushButton#Go {{ border-color: {css(c['accent'], 0.80)};
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {css(c['accent'], 0.38)}, stop:1 {css(c['b3'], 0.30)}); }}
QPushButton#Go:hover {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {css(c['accent'], 0.55)},
    stop:1 {css(c['b3'], 0.45)}); }}
QPushButton#No {{ color: {c['bad']}; border-color: {css(c['bad'], 0.45)}; }}
QPushButton#No:hover {{ background: {css(c['bad'], 0.14)}; border-color: {css(c['bad'], 0.70)}; }}
QPushButton#Warn {{ border-color: {css(c['warn'], 0.70)}; background: {css(c['warn'], 0.22)}; }}
QPushButton#Warn:hover {{ background: {css(c['warn'], 0.34)}; }}
QPushButton#Link {{ border: none; padding: 3px 8px; color: {c['muted']}; font-weight: 600; border-radius: 10px; }}
QPushButton#Link:hover {{ color: {c['fg']}; background: {css(c['field'])}; }}
QTextEdit {{ color: {c['fg']}; background: {box}; border: 1px solid {css(c['line'])}; border-radius: 10px;
    selection-background-color: {c['accent']}; selection-color: {c['on']}; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QAbstractScrollArea::corner {{ background: transparent; border: none; }}
QScrollBar:vertical {{ width: 8px; background: transparent; margin: 3px 1px 3px 0; }}
QScrollBar:horizontal {{ height: 8px; background: transparent; margin: 0 3px 1px 3px; }}
QScrollBar::handle {{ background: {css(c['muted'], 0.35)}; border-radius: 3px; min-height: 24px; min-width: 24px; }}
QScrollBar::handle:hover {{ background: {c['accent']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
"""


def animate(owner, start: float, end: float, duration: int, step, done=None, curve=QEasingCurve.Type.OutCubic):
    """Kleine Wert-Animation; eine laufende Animation desselben Besitzers unter gleichem Namen wird ersetzt."""
    anim = QVariantAnimation(owner)
    anim.setStartValue(float(start))
    anim.setEndValue(float(end))
    anim.setDuration(duration)
    anim.setEasingCurve(curve)
    anim.valueChanged.connect(step)
    if done is not None:
        anim.finished.connect(done)
    anim.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)
    return anim


def spring() -> QEasingCurve:
    curve = QEasingCurve(QEasingCurve.Type.OutBack)
    curve.setOvershoot(1.6)
    return curve


def slide(widget: QWidget, show: bool, width: int, duration: int = 240) -> None:
    """Klappt einen Bereich weich auf oder zu (Höhe), danach hat er wieder freie Höhe oder ist versteckt."""
    old = getattr(widget, "_slide", None)
    if old is not None:
        try:
            old.stop()
        except RuntimeError:
            pass
    if show:
        start = widget.height() if widget.isVisible() else 0
        widget.setMaximumHeight(start)
        widget.show()
        layout = widget.layout()
        width = max(40, width)
        target = layout.totalHeightForWidth(width) if layout and layout.hasHeightForWidth() else widget.sizeHint().height()
    else:
        if not widget.isVisible():
            return
        start, target = widget.height(), 0

    def done():
        widget._slide = None
        widget.setMaximumHeight(MAX)
        if not show:
            widget.hide()

    widget._slide = animate(widget, start, target, duration, lambda value: widget.setMaximumHeight(int(value)), done)


def _short(value, length: int = ARG_LENGTH) -> str:
    if not isinstance(value, str):
        try:
            value = json.dumps(value, ensure_ascii=False)
        except (TypeError, ValueError):
            value = str(value)
    value = value.strip()
    return value if len(value) <= length else value[:length].rstrip() + " …"


# --- Bausteine ------------------------------------------------------------------------------------------
class Glass(QWidget):
    """Glasfläche mit runden Ecken wie .glass/.tool im CopilotPlus-Fenster. tone färbt Rand und Tönung."""

    def __init__(self, colors: dict, radius: int = 14, parent=None):
        super().__init__(parent)
        self.colors = colors
        self.radius = radius
        self.tone = ""  # "", good, bad, warn, accent, muted
        self.dashed = False
        self.fill = 0.0  # Tönung der Fläche in der Farbe von tone
        self._entrance = True
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setStyleSheet(card_qss(colors))

    def skip_entrance(self) -> None:
        """Ohne Einblenden, etwa wenn ein alter Chat geladen wird."""
        self._entrance = False

    def set_tone(self, tone: str, dashed: bool = False, fill: float = 0.0) -> None:
        if (tone, dashed, fill) != (self.tone, self.dashed, self.fill):
            self.tone, self.dashed, self.fill = tone, dashed, fill
            self.update()

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        self.setStyleSheet(card_qss(colors))
        for child in self.findChildren(QWidget):
            if hasattr(child, "recolor"):
                child.recolor(colors)
        self._refresh()
        self.update()

    def _refresh(self) -> None:
        """Rich-Text mit eingebauten Farben neu setzen (in den Unterklassen)."""

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._entrance:
            self._entrance = False
            effect = QGraphicsOpacityEffect(self)
            effect.setOpacity(0.0)
            self.setGraphicsEffect(effect)

            def done():
                if self.graphicsEffect() is effect:
                    self.setGraphicsEffect(None)
            animate(self, 0.0, 1.0, 280, effect.setOpacity, done)

    def paintEvent(self, _event) -> None:
        c = self.colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        if c["light"]:
            gradient.setColorAt(0, QColor(255, 255, 255, 190))
            gradient.setColorAt(1, QColor(255, 255, 255, 120))
        else:
            gradient.setColorAt(0, QColor(255, 255, 255, 20))
            gradient.setColorAt(1, QColor(255, 255, 255, 6))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor(c["field"]))
        painter.drawRoundedRect(rect, self.radius, self.radius)
        painter.setBrush(gradient)
        painter.drawRoundedRect(rect, self.radius, self.radius)
        tone = _tone_color(c, self.tone)
        if tone is not None and self.fill:
            painter.setBrush(qcolor(tone, self.fill))
            painter.drawRoundedRect(rect, self.radius, self.radius)
        border = qcolor(tone, 0.45) if tone is not None else qcolor(c["line"])
        pen = QPen(border, 1)
        if self.dashed:
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([4, 3])
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, self.radius, self.radius)


class IconBox(QWidget):
    """Das Symbol-Kästchen links (.tool .ic): Emoji auf getönter Fläche."""

    def __init__(self, colors: dict, icon: str = "", size: int = 28):
        super().__init__()
        self.colors, self.icon, self.tone = colors, icon or "•", "warn"
        self.setFixedSize(size, size)

    def recolor(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def set_icon(self, icon: str, tone: str = "") -> None:
        self.icon, self.tone = icon or "•", tone or self.tone
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        tone = _tone_color(self.colors, self.tone)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor(tone, 0.22) if tone is not None else qcolor(self.colors["field"]))
        painter.drawRoundedRect(QRectF(self.rect()), 9, 9)
        font = QFont(self.font())
        font.setPixelSize(int(self.height() * 0.5))
        painter.setFont(font)
        painter.setPen(QColor(self.colors["fg"]))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.icon)


class StatusIcon(QWidget):
    """Status rechts: Kreisel (läuft), Uhr (wartet), ✔ (ok), ✖ (Fehler), ⊘ (abgelehnt). Haken ploppen mit Feder."""

    def __init__(self, colors: dict, size: int = 18):
        super().__init__()
        self.colors, self.state = colors, ""
        self.angle = 0.0
        self.scale = 1.0
        self.setFixedSize(size, size)
        self._timer = QTimer(self, interval=33)
        self._timer.timeout.connect(self._tick)

    def recolor(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def set_state(self, state: str, pop: bool = True) -> None:
        if state == self.state:
            return
        self.state = state
        if pop and state in (OK, FAILED, DENIED):
            animate(self, 0.2, 1.0, 420, self._scale, curve=spring())
        self._sync()
        self.update()

    def _scale(self, value) -> None:
        self.scale = value
        self.update()

    def _sync(self) -> None:
        if self.state == RUNNING and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def _tick(self) -> None:
        self.angle = (self.angle + 13) % 360
        if not self.visibleRegion().isEmpty():
            self.update()

    def paintEvent(self, _event) -> None:
        c = self.colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = self.width()
        painter.translate(size / 2, size / 2)
        painter.scale(self.scale, self.scale)
        half = size / 2 - 2
        if self.state == RUNNING:  # .spin: Ring in line, oben in warn
            painter.setPen(QPen(qcolor(c["line"], max(0.25, qcolor(c["line"]).alphaF())), 2.5))
            painter.drawEllipse(QPointF(0, 0), half, half)
            pen = QPen(QColor(c["warn"]), 2.5)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawArc(QRectF(-half, -half, 2 * half, 2 * half), int(-self.angle * 16), 100 * 16)
        elif self.state == WAITING:  # Uhr in warn
            pen = QPen(QColor(c["warn"]), 1.8)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawEllipse(QPointF(0, 0), half, half)
            painter.drawLine(QPointF(0, 0), QPointF(0, -half * 0.6))
            painter.drawLine(QPointF(0, 0), QPointF(half * 0.45, half * 0.2))
        elif self.state in (OK, FAILED, DENIED):
            color = QColor(c["good"] if self.state == OK else c["bad"] if self.state == FAILED else c["muted"])
            pen = QPen(color, 2.4)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            if self.state == OK:
                path = QPainterPath(QPointF(-half * 0.72, 0.05 * half))
                path.lineTo(QPointF(-half * 0.2, half * 0.55))
                path.lineTo(QPointF(half * 0.75, -half * 0.55))
                painter.drawPath(path)
            elif self.state == FAILED:
                k = half * 0.55
                painter.drawLine(QPointF(-k, -k), QPointF(k, k))
                painter.drawLine(QPointF(-k, k), QPointF(k, -k))
            else:
                pen.setWidthF(1.8)
                painter.setPen(pen)
                painter.drawEllipse(QPointF(0, 0), half * 0.85, half * 0.85)
                k = half * 0.6
                painter.drawLine(QPointF(-k, k), QPointF(k, -k))


class Chevron(QWidget):
    """▸, dreht sich beim Aufklappen mit Feder auf ▾."""

    def __init__(self, colors: dict):
        super().__init__()
        self.colors, self.angle = colors, 0.0
        self.setFixedSize(14, 18)

    def recolor(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def turn(self, open_: bool) -> None:
        animate(self, self.angle, 90.0 if open_ else 0.0, 320, self._set, curve=spring())

    def _set(self, value) -> None:
        self.angle = value
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(self.width() / 2, self.height() / 2)
        painter.rotate(self.angle)
        path = QPainterPath(QPointF(-2.5, -4.5))
        path.lineTo(QPointF(3, 0))
        path.lineTo(QPointF(-2.5, 4.5))
        pen = QPen(QColor(self.colors["muted"]), 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPath(path)


class ElideLabel(QWidget):
    """Eine Zeile, die sich mit … kürzt statt die Karte breit zu machen (.tool .tx span)."""

    def __init__(self, colors: dict, text: str = "", size: int = 12, mono: bool = False):
        super().__init__()
        self.colors, self.text = colors, ""
        self.color_key = "muted"
        font = mono_font(size) if mono else QFont(self.font())
        if not mono:
            font.setPixelSize(size)
        self.setFont(font)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(QFontMetrics(font).height() + 1)
        self.set_text(text)

    def recolor(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def set_text(self, text: str) -> None:
        text = " ".join(str(text or "").split())
        if text != self.text:
            self.text = text
            self.setToolTip(text if len(text) > 40 else "")
            self.update()

    def sizeHint(self) -> QSize:
        return QSize(min(260, QFontMetrics(self.font()).horizontalAdvance(self.text) + 2), self.height())

    def minimumSizeHint(self) -> QSize:
        return QSize(20, self.height())

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setPen(QColor(self.colors.get(self.color_key, self.colors["muted"])))
        shown = QFontMetrics(self.font()).elidedText(self.text, Qt.TextElideMode.ElideRight, self.width())
        painter.drawText(self.rect(), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), shown)


class TextBox(QTextEdit):
    """Lesbarer Textkasten (Eingabe, Ergebnis, Befehl): bricht überall um, wächst bis max_height, scrollt danach."""

    def __init__(self, colors: dict, mono: bool = True, max_height: int = 220):
        super().__init__()
        self.max_height = max_height
        self.setReadOnly(True)
        self.setFrameShape(QTextEdit.Shape.NoFrame)
        self.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        self.setWordWrapMode(self.wordWrapMode().WrapAtWordBoundaryOrAnywhere)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.document().setDocumentMargin(7)
        self.setCursorWidth(0)
        if mono:
            self.setFont(mono_font(12))
        else:
            font = QFont(self.font())
            font.setPixelSize(12)
            self.setFont(font)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.document().contentsChanged.connect(self.updateGeometry)

    def recolor(self, colors: dict) -> None:
        self.viewport().update()

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        doc = self.document().clone()
        doc.setDefaultFont(self.font())
        doc.setTextWidth(max(20, width - 2 * self.frameWidth() - 10))  # Platz für die Scrollleiste freihalten
        return int(min(math.ceil(doc.size().height()) + 2 * self.frameWidth() + 6, self.max_height))

    def show_text(self, text: str, rich: bool = False) -> None:
        """Setzt den Inhalt und springt nach oben."""
        if rich:
            self.setHtml(text)
        else:
            self.setPlainText(text)
        self.verticalScrollBar().setValue(0)

    def sizeHint(self) -> QSize:
        return QSize(200, self.heightForWidth(self.width() if self.width() > 40 else 320))

    def minimumSizeHint(self) -> QSize:
        return QSize(40, min(36, self.sizeHint().height()))


class FlowRow(QLayout):
    """Knöpfe nebeneinander, die bei schmalem Panel in die nächste Zeile rutschen statt abgeschnitten zu werden."""

    def __init__(self, parent=None, spacing: int = 8, align_right: bool = False):
        super().__init__(parent)
        self._items = []
        self._space = spacing
        self.align_right = align_right
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._place(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect) -> None:
        super().setGeometry(rect)
        self._place(rect, False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        return size

    def _place(self, rect, test: bool) -> int:
        rows, row, row_width = [], [], 0
        for item in self._items:
            if item.isEmpty():
                continue
            hint = item.sizeHint()
            if row and row_width + self._space + hint.width() > rect.width():
                rows.append((row, row_width))
                row, row_width = [], 0
            row_width += hint.width() + (self._space if row else 0)
            row.append(item)
        if row:
            rows.append((row, row_width))
        y = rect.y()
        for row, row_width in rows:
            line = max(item.sizeHint().height() for item in row)
            x = rect.x() + (max(0, rect.width() - row_width) if self.align_right else 0)
            for item in row:
                hint = item.sizeHint()
                width = min(hint.width(), rect.width())
                if not test:
                    item.setGeometry(QRect(x, y + (line - hint.height()) // 2, width, hint.height()))
                x += width + self._space
            y += line + self._space
        return max(0, y - rect.y() - self._space) if rows else 0


def button(text: str, kind: str = "", handler=None) -> QPushButton:
    knob = QPushButton(text)
    if kind:
        knob.setObjectName(kind)
    knob.setCursor(Qt.CursorShape.PointingHandCursor)
    knob.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    if handler is not None:
        knob.clicked.connect(handler)
    return knob


def label(text: str = "", name: str = "", wrap: bool = True) -> QLabel:
    item = QLabel(text)
    if name:
        item.setObjectName(name)
    item.setWordWrap(wrap)
    item.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
    return item


def caption(text: str) -> QLabel:
    """Kleine Überschrift in Großbuchstaben (EINGABE, ERGEBNIS)."""
    item = label(text, "Caption", wrap=False)
    font = QFont(item.font())
    font.setCapitalization(QFont.Capitalization.AllUppercase)
    item.setFont(font)
    return item


class Clickable(QWidget):
    """Kopfzeile, die auf Klick reagiert (Auf-/Zuklappen)."""

    def __init__(self, on_click=None):
        super().__init__()
        self.on_click = on_click
        self.enabled_click = on_click is not None

    def set_clickable(self, on: bool) -> None:
        self.enabled_click = on
        self.setCursor(Qt.CursorShape.PointingHandCursor if on else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, event) -> None:
        if self.enabled_click and self.on_click and event.button() == Qt.MouseButton.LeftButton \
                and self.rect().contains(event.position().toPoint()):
            self.on_click()
        super().mouseReleaseEvent(event)


# --- Schritt-Karte --------------------------------------------------------------------------------------
class StepCard(Glass):
    """Ein Werkzeug-Aufruf wie bei Claude Code: zugeklappt Symbol, Text, Detail und Status; aufgeklappt Eingabe und Ergebnis."""

    def __init__(self, colors: dict, data: dict):
        super().__init__(colors, radius=14)
        self.data: dict = {}
        self._open = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 12, 8)
        outer.setSpacing(0)
        self.head = Clickable(self.toggle)
        row = QHBoxLayout(self.head)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self.icon = IconBox(colors)
        row.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        self.title = label("", "Title")
        self.detail = ElideLabel(colors)
        texts.addWidget(self.title)
        texts.addWidget(self.detail)
        row.addLayout(texts, 1)
        self.status = StatusIcon(colors)
        row.addWidget(self.status, 0, Qt.AlignmentFlag.AlignVCenter)
        self.chevron = Chevron(colors)
        row.addWidget(self.chevron, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addWidget(self.head)

        self.body = QWidget()
        body = QVBoxLayout(self.body)
        body.setContentsMargins(0, 10, 0, 2)
        body.setSpacing(5)
        self.args_caption = caption("Eingabe")
        self.args_box = TextBox(colors, mono=False, max_height=150)
        self.result_caption = caption("Ergebnis")
        self.result_box = TextBox(colors, mono=True, max_height=220)
        for widget in (self.args_caption, self.args_box, self.result_caption, self.result_box):
            body.addWidget(widget)
        self.body.hide()
        outer.addWidget(self.body)
        self.update_step(data, first=True)

    def update_step(self, data: dict, first: bool = False) -> None:
        self.data.update(data or {})
        d = self.data
        state = d.get("state", "")
        self.title.setText(str(d.get("card") or d.get("name") or ""))
        self.detail.set_text(d.get("detail", ""))
        self.detail.setVisible(bool(self.detail.text))
        tone = {RUNNING: "warn", WAITING: "warn", OK: "good", FAILED: "bad"}.get(state, "")
        self.icon.set_icon(d.get("icon", "•"), tone or "muted")
        self.set_tone(tone, dashed=state in (RUNNING, WAITING))
        self.status.set_state(state, pop=not first)
        self._fill_body()

    def _fill_body(self) -> None:
        d = self.data
        args = d.get("args") or {}
        rows = []
        if isinstance(args, dict):
            for key, value in args.items():
                if value in (None, "", [], {}):
                    continue
                rows.append(f"<span style='color:{self.colors['muted']}'>{html.escape(str(key))}</span>&nbsp;&nbsp;"
                            f"{html.escape(_short(value)).replace(chr(10), '<br>')}")
        elif args:
            rows.append(html.escape(_short(args)))
        if rows:
            self.args_box.show_text("<div style='line-height:130%'>" + "<br>".join(rows) + "</div>", rich=True)
        result = str(d.get("result") or "").rstrip()
        if result and self.result_box.toPlainText() != result:
            self.result_box.show_text(result)
        self.args_caption.setVisible(bool(rows))
        self.args_box.setVisible(bool(rows))
        self.result_caption.setVisible(bool(result))
        self.result_box.setVisible(bool(result))
        has_body = bool(rows or result)
        self.chevron.setVisible(has_body)
        self.head.set_clickable(has_body)
        if self._open and not has_body:
            self.toggle()

    def _refresh(self) -> None:
        self._fill_body()

    def toggle(self) -> None:
        self._open = not self._open
        self.chevron.turn(self._open)
        margins = self.layout().contentsMargins()
        slide(self.body, self._open, self.width() - margins.left() - margins.right())


# --- Aufgabenliste --------------------------------------------------------------------------------------
class TaskMark(QWidget):
    """○ offen, ● läuft (pulsiert im Akzent), ✔ erledigt (ploppt), ✖ fehlgeschlagen, – übersprungen."""

    def __init__(self, colors: dict):
        super().__init__()
        self.colors, self.state = colors, "offen"
        self.phase, self.scale = 0.0, 1.0
        self.setFixedSize(18, 18)
        self._timer = QTimer(self, interval=40)
        self._timer.timeout.connect(self._tick)

    def recolor(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def set_state(self, state: str, pop: bool) -> None:
        if state == self.state:
            return
        self.state = state
        if pop and state in ("erledigt", "fehlgeschlagen", "laeuft"):
            animate(self, 0.15, 1.0, 460, self._scale, curve=spring())
        self._sync()
        self.update()

    def _scale(self, value) -> None:
        self.scale = value
        self.update()

    def _sync(self) -> None:
        if self.state == "laeuft" and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def _tick(self) -> None:
        self.phase = (self.phase + 0.04 / 1.3) % 1.0
        if not self.visibleRegion().isEmpty():
            self.update()

    def paintEvent(self, _event) -> None:
        c = self.colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(self.width() / 2, self.height() / 2)
        painter.scale(self.scale, self.scale)
        pen = QPen(QColor(c["muted"]), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        if self.state == "laeuft":  # wie .dot mit pulse: Ring wächst und verblasst
            accent = QColor(c["accent"])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(qcolor(accent, 0.55 * (1 - self.phase)))
            painter.drawEllipse(QPointF(0, 0), 4.5 + 4.5 * self.phase, 4.5 + 4.5 * self.phase)
            painter.setBrush(accent)
            painter.drawEllipse(QPointF(0, 0), 4.5, 4.5)
        elif self.state == "erledigt":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(qcolor(c["good"], 0.20))
            painter.drawEllipse(QPointF(0, 0), 8, 8)
            pen.setColor(QColor(c["good"]))
            pen.setWidthF(2.0)
            painter.setPen(pen)
            path = QPainterPath(QPointF(-3.6, 0.2))
            path.lineTo(QPointF(-1.0, 2.8))
            path.lineTo(QPointF(3.8, -2.6))
            painter.drawPath(path)
        elif self.state == "fehlgeschlagen":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(qcolor(c["bad"], 0.20))
            painter.drawEllipse(QPointF(0, 0), 8, 8)
            pen.setColor(QColor(c["bad"]))
            pen.setWidthF(2.0)
            painter.setPen(pen)
            painter.drawLine(QPointF(-2.8, -2.8), QPointF(2.8, 2.8))
            painter.drawLine(QPointF(-2.8, 2.8), QPointF(2.8, -2.8))
        elif self.state == "uebersprungen":
            pen.setWidthF(2.0)
            painter.setPen(pen)
            painter.drawLine(QPointF(-4, 0), QPointF(4, 0))
        else:
            painter.setPen(pen)
            painter.drawEllipse(QPointF(0, 0), 5.5, 5.5)


class TaskRow(QWidget):
    def __init__(self, colors: dict):
        super().__init__()
        self.colors, self.item = colors, {}
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(9)
        self.mark = TaskMark(colors)
        row.addWidget(self.mark, 0, Qt.AlignmentFlag.AlignTop)
        self.text = label()
        self.text.setTextFormat(Qt.TextFormat.RichText)
        row.addWidget(self.text, 1)

    def recolor(self, colors: dict) -> None:
        self.colors = colors
        self.render()

    def set_item(self, item: dict, pop: bool) -> None:
        self.item = dict(item)
        self.mark.set_state(self.item.get("state", "offen"), pop)
        self.render()

    def render(self) -> None:
        c, state = self.colors, self.item.get("state", "offen")
        text = html.escape(str(self.item.get("text", "")))
        if state == "erledigt":
            text = f"<s style='color:{c['muted']}'>{text}</s>"
        elif state == "uebersprungen":
            text = f"<span style='color:{c['muted']}'>{text}</span>"
        elif state == "laeuft":
            text = f"<span style='font-weight:600'>{text}</span>"
        note = str(self.item.get("note") or "").strip()
        if note:
            color = c["bad"] if state == "fehlgeschlagen" else c["muted"]
            text += f"&nbsp;&nbsp;<span style='color:{color}; font-size:11px'>{html.escape(note)}</span>"
        self.text.setText(f"<div style='line-height:125%'>{text}</div>")


class Progress(QWidget):
    """Dünner Fortschrittsbalken mit Akzent-Verlauf; der Wert gleitet weich."""

    def __init__(self, colors: dict):
        super().__init__()
        self.colors, self.value, self.target = colors, 0.0, 0.0
        self.setFixedHeight(4)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def recolor(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def set_value(self, value: float, smooth: bool) -> None:
        if abs(value - self.target) < 1e-6:
            return
        self.target = value
        if smooth:
            animate(self, self.value, value, 500, self._set)
        else:
            self._set(value)

    def _set(self, value) -> None:
        self.value = value
        self.update()

    def paintEvent(self, _event) -> None:
        c = self.colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor(c["muted"], 0.18))
        painter.drawRoundedRect(rect, 2, 2)
        if self.value > 0:
            done = QRectF(rect.x(), rect.y(), max(rect.height(), rect.width() * self.value), rect.height())
            gradient = QLinearGradient(rect.topLeft(), rect.topRight())
            gradient.setColorAt(0, QColor(c["b1"]))
            gradient.setColorAt(0.5, QColor(c["b2"]))
            gradient.setColorAt(1, QColor(c["b3"]))
            painter.setBrush(gradient)
            painter.drawRoundedRect(done, 2, 2)


class TaskListCard(Glass):
    """Novas Aufgabenliste, live wie bei Claude Code: Kopf „Aufgabe: …“, Fortschritt, Punkte mit Zustand."""

    def __init__(self, colors: dict):
        super().__init__(colors, radius=16)
        self.title_text, self.items = "", []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 11, 14, 12)
        outer.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(10)
        self.title = label("", "Title")
        self.title.setTextFormat(Qt.TextFormat.RichText)
        self.count = label("", "Muted", wrap=False)
        head.addWidget(self.title, 1)
        head.addWidget(self.count, 0, Qt.AlignmentFlag.AlignTop)
        outer.addLayout(head)
        self.progress = Progress(colors)
        outer.addWidget(self.progress)
        self.rows_layout = QVBoxLayout()
        self.rows_layout.setContentsMargins(0, 2, 0, 0)
        self.rows_layout.setSpacing(5)
        outer.addLayout(self.rows_layout)
        self.rows: list[TaskRow] = []
        self._filled = False
        self.set_tone("accent")

    def set_tasks(self, data: dict) -> None:
        data = data or {}
        self.title_text = str(data.get("title") or "")
        self.items = list(data.get("items") or [])
        while len(self.rows) < len(self.items):
            row = TaskRow(self.colors)
            self.rows.append(row)
            self.rows_layout.addWidget(row)
        while len(self.rows) > len(self.items):
            row = self.rows.pop()
            row.hide()
            row.deleteLater()
        for row, item in zip(self.rows, self.items):
            row.set_item(item, pop=self._filled)
        states = [item.get("state", "offen") for item in self.items]
        finished = sum(state in ("erledigt", "uebersprungen", "fehlgeschlagen") for state in states)
        total = len(states)
        self.count.setText(f"{finished}/{total}" if total else "")
        self.progress.set_value(finished / total if total else 0.0, smooth=self._filled)
        if total and finished == total:
            self.set_tone("bad" if "fehlgeschlagen" in states else "good")
        else:
            self.set_tone("accent")
        self._refresh()
        self._filled = True

    def _refresh(self) -> None:
        title = html.escape(self.title_text or _t("Aufgabe"))
        self.title.setText(f"<span style='color:{self.colors['muted']}; font-weight:600'>"
                           f"{html.escape(_t('Aufgabe:'))}</span> {title}")


# --- Diff -----------------------------------------------------------------------------------------------
_HUNK = re.compile(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


class DiffCanvas(QWidget):
    """Malt die Diff-Zeilen: Zeilennummer, Zeichen, Text; '+' grün und '-' rot hinterlegt, '@' als Trenner."""

    PAD = 6

    def __init__(self, colors: dict, change):
        super().__init__()
        self.colors = colors
        self.dim = False
        self.setFont(mono_font(12))
        self.rows = self._rows(change)
        metrics = QFontMetrics(self.font())
        self.line_height = metrics.height() + 3
        numbers = [number for _kind, number, _text in self.rows if number]
        self.gutter = metrics.horizontalAdvance("8" * max(2, len(str(max(numbers, default=0))))) + 14
        self.sign_width = metrics.horizontalAdvance("+") + 10
        widest = max((metrics.horizontalAdvance(text) for _kind, _number, text in self.rows), default=0)
        self.content = QSize(self.gutter + self.sign_width + widest + 14, len(self.rows) * self.line_height + 2 * self.PAD)
        self.setMinimumSize(self.content)

    @staticmethod
    def _rows(change) -> list[tuple[str, int, str]]:
        """(Art, Zeilennummer, Text); Art: + - space, hunk (Trenner), note (Hinweis)."""
        rows, old, new = [], 0, 0
        lines = edits.diff_lines(change)
        if not lines:
            if change.before is None and change.after is None and not change.binary:
                return [("note", 0, _t("Der Inhalt ist nicht mehr gespeichert."))]
            return [("note", 0, _t("Keine Änderung am Inhalt."))]
        for line in lines:
            kind, text = line[:1], line[1:].replace("\t", "    ")
            if len(text) > 1000:
                text = text[:1000] + " …"
            if kind == "@":
                found = _HUNK.match(line)
                if found:
                    old, new = int(found[1]), int(found[2])
                    if rows:
                        rows.append(("hunk", 0, "⋯"))
                else:
                    rows.append(("note", 0, text.strip()))
            elif kind == "+":
                rows.append(("+", new, text))
                new += 1
            elif kind == "-":
                rows.append(("-", old, text))
                old += 1
            else:
                rows.append((" ", new, text))
                old += 1
                new += 1
        return rows

    def recolor(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def sizeHint(self) -> QSize:
        return self.content

    def paintEvent(self, event) -> None:
        c = self.colors
        painter = QPainter(self)
        painter.setFont(self.font())
        if self.dim:
            painter.setOpacity(0.45)
        clip = event.rect()
        first = max(0, (clip.top() - self.PAD) // self.line_height)
        last = min(len(self.rows), (clip.bottom() - self.PAD) // self.line_height + 1)
        width = self.width()
        good, bad, muted, fg = QColor(c["good"]), QColor(c["bad"]), QColor(c["muted"]), QColor(c["fg"])
        strength = 0.16 if c["light"] else 0.17
        for index in range(first, last):
            kind, number, text = self.rows[index]
            top = self.PAD + index * self.line_height
            rect = QRect(0, top, width, self.line_height)
            if kind in ("+", "-"):
                color = good if kind == "+" else bad
                painter.fillRect(rect, qcolor(color, strength))
                painter.fillRect(QRect(0, top, 3, self.line_height), qcolor(color, 0.85))
            elif kind == "hunk":
                painter.fillRect(rect, qcolor(c["field"]))
            middle = int(Qt.AlignmentFlag.AlignVCenter)
            if number:
                painter.setPen(qcolor(muted, 0.75))
                painter.drawText(QRect(0, top, self.gutter - 8, self.line_height), middle | int(Qt.AlignmentFlag.AlignRight),
                                 str(number))
            x = self.gutter
            if kind in ("+", "-"):
                painter.setPen(good if kind == "+" else bad)
                painter.drawText(QRect(x, top, self.sign_width, self.line_height), middle, kind)
            x += self.sign_width
            if kind == "hunk":
                painter.setPen(muted)
                painter.drawText(QRect(self.gutter - 18, top, 40, self.line_height), middle, text)
            elif kind == "note":
                painter.setPen(muted)
                font = QFont(self.font())
                font.setItalic(True)
                painter.setFont(font)
                painter.drawText(QRect(10, top, width - 10, self.line_height), middle, text)
                painter.setFont(self.font())
            else:
                painter.setPen(fg)
                painter.drawText(QRect(x, top, width - x, self.line_height), middle, text)


class DiffView(QWidget):
    """Diff einer Änderung: monospace, ohne Umbruch, waagerecht scrollbar, bis ~260 px hoch, aufklappbar auf ganz."""

    def __init__(self, colors: dict, change):
        super().__init__()
        self.colors, self.change = colors, change
        self.full = False
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(2)
        self.canvas = DiffCanvas(colors, change)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.canvas)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.viewport().setAutoFillBackground(False)
        self.scroll.setMinimumWidth(60)
        self.frame = _CodeFrame(colors, self.scroll)
        outer.addWidget(self.frame)
        self.more = button("Ganz zeigen", "Link", self.toggle_full)
        outer.addWidget(self.more, 0, Qt.AlignmentFlag.AlignRight)
        self._height = 0
        self._anim = None
        self._fit(animated=False)

    def recolor(self, colors: dict) -> None:
        self.colors = colors

    def set_dim(self, dim: bool) -> None:
        self.canvas.dim = dim
        self.canvas.update()

    def _wanted(self) -> int:
        content = self.canvas.content
        viewport = max(40, self.frame.width() - 2) if self.frame.width() > 40 else 330
        bar = self.scroll.horizontalScrollBar().sizeHint().height() if content.width() > viewport else 0
        cap = DIFF_FULL if self.full else DIFF_HEIGHT
        return min(content.height(), cap) + bar + 2

    def _fit(self, animated: bool) -> None:
        self.more.setVisible(self.canvas.content.height() > DIFF_HEIGHT)
        self.more.setText(_t("Weniger zeigen") if self.full else _t("Ganz zeigen"))
        target = self._wanted()
        if target == self._height:
            return
        if self._anim is not None:
            self._anim.stop()
        if animated:
            self._anim = animate(self, self.frame.height(), target, 260, self._set_height, self._anim_done)
        else:
            self._set_height(target)
        self._height = target

    def _anim_done(self) -> None:
        self._anim = None

    def _set_height(self, value) -> None:
        self.frame.setFixedHeight(int(value))

    def toggle_full(self) -> None:
        self.full = not self.full
        self._fit(animated=True)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._anim is None:
            self._fit(animated=False)


class _CodeFrame(QWidget):
    """Runder Rahmen um den Diff; der Inhalt scrollt darin."""

    def __init__(self, colors: dict, inner: QWidget):
        super().__init__()
        self.colors = colors
        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.addWidget(inner)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def recolor(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(qcolor(self.colors["line"]), 1))
        painter.setBrush(QColor(255, 255, 255, 150) if self.colors["light"] else QColor(0, 0, 0, 60))
        painter.drawRoundedRect(rect, 10, 10)


CHANGE_ICONS = {"legt an": "➕", "löscht": "🗑", "ändert": "✏"}
ACTION_TEXT = {"legt an": "neu", "löscht": "wird gelöscht", "ändert": "geändert"}


class ChangeHead(QWidget):
    """Kopf einer Dateiänderung: Symbol, Dateiname, Aktion, +N −M und gedämpft der Pfad."""

    def __init__(self, colors: dict, change, card: str = ""):
        super().__init__()
        self.colors, self.change, self.card = colors, change, card
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self.icon = IconBox(colors, CHANGE_ICONS.get(change.action, "✏"))
        row.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        self.title = label()
        self.title.setTextFormat(Qt.TextFormat.RichText)
        self.path = ElideLabel(colors, change.path, 11)
        texts.addWidget(self.title)
        texts.addWidget(self.path)
        row.addLayout(texts, 1)
        self.added, self.removed = edits.counts(change)
        self.render()

    def recolor(self, colors: dict) -> None:
        self.colors = colors
        self.render()

    def render(self) -> None:
        c, change = self.colors, self.change
        if self.card:  # Freigabe: „Bearbeitet notizen.txt“ sagt schon, was passiert
            prefix = f"<span style='color:{c['muted']}; font-weight:600'>{html.escape(self.card)}</span> "
            action = ""
        else:
            prefix = ""
            action = (f"&nbsp;&nbsp;<span style='color:{c['muted']}; font-size:12px'>"
                      f"{html.escape(_t(ACTION_TEXT.get(change.action, change.action)))}</span>")
        parts = []
        if not change.binary:
            if self.added or not self.removed:
                parts.append(f"<span style='color:{c['good']}; font-weight:700'>+{self.added}</span>")
            if self.removed:
                parts.append(f"<span style='color:{c['bad']}; font-weight:700'>−{self.removed}</span>")
        numbers = ("&nbsp;&nbsp;" + "&nbsp;".join(parts)) if parts and (self.added or self.removed) else ""
        self.title.setText(f"{prefix}<b>{html.escape(change.name)}</b>{action}{numbers}")


class DiffCard(Glass):
    """Eine schon angewendete Änderung mit „Rückgängig“; danach gedämpft „Zurückgenommen“."""

    def __init__(self, colors: dict, change, journal, on_undo):
        super().__init__(colors, radius=16)
        self.change, self.journal, self.on_undo = change, journal, on_undo
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)
        self.head = ChangeHead(colors, change)
        outer.addWidget(self.head)
        self.diff = DiffView(colors, change)
        outer.addWidget(self.diff)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.state_label = label("", "Settled")
        foot.addWidget(self.state_label, 1)
        self.diff.layout().removeWidget(self.diff.more)  # „Ganz zeigen“ wandert in die Fußzeile neben „Rückgängig“
        foot.addWidget(self.diff.more, 0, Qt.AlignmentFlag.AlignVCenter)
        self.undo_button = button("Rückgängig", "", self._undo)
        foot.addWidget(self.undo_button, 0, Qt.AlignmentFlag.AlignRight)
        outer.addLayout(foot)
        self.refresh()

    def _undo(self) -> None:
        self.undo_button.setEnabled(False)
        try:
            self.on_undo(self.change.id)
        finally:
            QTimer.singleShot(0, self.refresh)

    def refresh(self) -> None:
        """Zeigt den Zustand der Änderung (angewendet, zurückgenommen, abgelehnt) neu an."""
        state = self.change.state
        applied = state == edits.APPLIED
        self.undo_button.setVisible(applied)
        self.undo_button.setEnabled(applied)
        texts = {edits.UNDONE: "↶  " + _t("Zurückgenommen"), edits.REJECTED: "⊘  " + _t("Abgelehnt"),
                 edits.PENDING: _t("Noch nicht angewendet")}
        self.state_label.setText(texts.get(state, ""))
        self.state_label.setVisible(not applied)
        self.diff.set_dim(not applied)
        self.set_tone("" if not applied else "accent")
        self.head.icon.tone = "accent" if applied else "muted"
        self.head.icon.update()

    def set_undone(self) -> None:
        self.refresh()


# --- Freigabe -------------------------------------------------------------------------------------------
class ApprovalCard(Glass):
    """Nova fragt vor einem Schritt: echter Inhalt oder Diff, dazu Erlauben / Für diesen Chat / Ablehnen."""

    def __init__(self, colors: dict, data: dict, journal, on_answer):
        super().__init__(colors, radius=16)
        self.data, self.on_answer = dict(data or {}), on_answer
        self.number = self.data.get("number")
        self.change = journal.get(self.data["change"]) if self.data.get("change") and journal is not None else None
        self.allowed = None
        self.settled = False
        self._open = True
        dangerous = bool(self.data.get("dangerous"))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 11, 12, 11)
        outer.setSpacing(9)

        self.head = Clickable(self._toggle)
        head = QHBoxLayout(self.head)
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(10)
        if self.change is not None:
            self.change_head = ChangeHead(colors, self.change, str(self.data.get("card") or ""))
            head.addWidget(self.change_head, 1)
        else:
            self.change_head = None
            self.icon = IconBox(colors, self.data.get("icon", "•"))
            self.icon.tone = "bad" if dangerous else "accent"
            head.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
            texts = QVBoxLayout()
            texts.setSpacing(1)
            self.title = label(str(self.data.get("card") or self.data.get("name") or ""), "Title")
            self.ask = label("Darf ich das?", "Muted")
            texts.addWidget(self.title)
            texts.addWidget(self.ask)
            head.addLayout(texts, 1)
        self.chevron = Chevron(colors)
        self.chevron.angle = 90.0
        self.chevron.hide()
        head.addWidget(self.chevron, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addWidget(self.head)

        self.content = QWidget()
        content = QVBoxLayout(self.content)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(8)
        if self.change is not None:
            self.view = DiffView(colors, self.change)
        else:
            self.view = TextBox(colors, mono=True, max_height=180)
            self.view.show_text(str(self.data.get("detail") or "").strip())
            self.view.setVisible(bool(self.data.get("detail")))
        content.addWidget(self.view)
        self.danger = label("⚠  " + _t(DANGER), "Danger")
        self.danger.setVisible(dangerous)
        content.addWidget(self.danger)
        outer.addWidget(self.content)

        self.buttons = QWidget()
        flow = FlowRow(self.buttons, align_right=False)
        if self.change is not None:
            self.yes = button("Annehmen", "Go", lambda: self._answer(True, False))
            flow.addWidget(self.yes)
            self.chat = None
            self.no = button("Nein", "No", lambda: self._answer(False, False))
        else:
            self.yes = button("Erlauben", "Go", lambda: self._answer(True, False))
            flow.addWidget(self.yes)
            self.chat = button("Für diesen Chat", "", lambda: self._answer(True, True)) if self.data.get("for_chat") else None
            if self.chat is not None:
                flow.addWidget(self.chat)
            self.no = button("Ablehnen", "No", lambda: self._answer(False, False))
        flow.addWidget(self.no)
        outer.addWidget(self.buttons)

        self.result = label("", "Settled")
        self.result.setTextFormat(Qt.TextFormat.RichText)
        self.result.hide()
        outer.addWidget(self.result)
        self.dangerous = dangerous
        self.set_tone("bad" if dangerous else "accent", fill=0.05 if dangerous else 0.0)

    def _answer(self, allowed: bool, for_chat: bool) -> None:
        if self.allowed is not None or self.settled:
            return
        self.allowed = allowed
        for knob in (self.yes, self.chat, self.no):
            if knob is not None:
                knob.setEnabled(False)
        self.on_answer(self.number, allowed, for_chat)

    def settle(self, text: str = "", allowed: bool | None = None) -> None:
        """Nach der Antwort: Knöpfe weg, kleine Zeile „Erlaubt“/„Abgelehnt“, Inhalt zugeklappt (Kopf klappt ihn auf)."""
        if allowed is None:
            allowed = self.allowed
        if not text:
            text = "Erlaubt" if allowed else "Abgelehnt"
        self.settled = True
        width = self._inner_width()
        slide(self.buttons, False, width)
        if self._open:
            self._open = False
            slide(self.content, False, width)
        c = self.colors
        mark, color = ("✔", c["good"]) if allowed else ("✖", c["bad"]) if allowed is False else ("•", c["muted"])
        self._settled_html = (mark, color, _t(text))
        self._refresh()
        self.result.show()
        self.chevron.angle = 0.0
        self.chevron.show()
        self.head.set_clickable(True)
        self.set_tone("good" if allowed else "", fill=0.0)
        if self.change_head is None:
            self.ask.hide()

    def _refresh(self) -> None:
        if getattr(self, "_settled_html", None):
            mark, _color, text = self._settled_html
            c = self.colors
            color = c["good"] if mark == "✔" else c["bad"] if mark == "✖" else c["muted"]
            self.result.setText(f"<span style='color:{color}; font-weight:800'>{mark}</span>&nbsp; {html.escape(text)}")

    def _inner_width(self) -> int:
        margins = self.layout().contentsMargins()
        return self.width() - margins.left() - margins.right()

    def _toggle(self) -> None:
        if not self.settled:
            return
        self._open = not self._open
        self.chevron.turn(self._open)
        slide(self.content, self._open, self._inner_width())


# --- Grenze, Pause, Hinweis -----------------------------------------------------------------------------
class LimitCard(Glass):
    """Schritt- oder Kostengrenze erreicht: weitermachen oder aufhören?"""

    def __init__(self, colors: dict, data: dict, on_answer):
        super().__init__(colors, radius=16)
        self.data, self.on_answer = dict(data or {}), on_answer
        self.number = self.data.get("number")
        self.go_on = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 11, 12, 11)
        outer.setSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.icon = IconBox(colors, "⏱")
        self.icon.tone = "warn"
        row.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        text = _t("Ich habe {} Schritte gemacht (etwa {}). Soll ich weitermachen?")
        steps, amount = int(self.data.get("steps") or 0), float(self.data.get("cost") or 0.0)
        self.text = label(text.replace("{}", str(steps), 1).replace("{}", euro(amount), 1))
        row.addWidget(self.text, 1)
        outer.addLayout(row)
        self.buttons = QWidget()
        flow = FlowRow(self.buttons)
        self.yes = button("Weitermachen", "Go", lambda: self._answer(True))
        self.no = button("Hier aufhören", "", lambda: self._answer(False))
        flow.addWidget(self.yes)
        flow.addWidget(self.no)
        outer.addWidget(self.buttons)
        self.result = label("", "Settled")
        self.result.hide()
        outer.addWidget(self.result)
        self.set_tone("warn", fill=0.06)

    def _answer(self, go_on: bool) -> None:
        if self.go_on is not None:
            return
        self.go_on = go_on
        self.yes.setEnabled(False)
        self.no.setEnabled(False)
        self.on_answer(self.number, go_on)

    def settle(self, text: str = "") -> None:
        if not text:
            text = "Weiter geht's" if self.go_on else "Hier aufgehört"
        margins = self.layout().contentsMargins()
        slide(self.buttons, False, self.width() - margins.left() - margins.right())
        self.result.setText(("▶  " if self.go_on else "■  ") + _t(text))
        self.result.show()
        self.set_tone("", fill=0.0)


class PauseIcon(QWidget):
    def __init__(self, colors: dict):
        super().__init__()
        self.colors = colors
        self.setFixedSize(28, 28)

    def recolor(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        warn = QColor(self.colors["warn"])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor(warn, 0.22))
        painter.drawEllipse(QRectF(self.rect()))
        painter.setBrush(warn)
        painter.drawRoundedRect(QRectF(9.5, 8.5, 3.2, 11), 1.4, 1.4)
        painter.drawRoundedRect(QRectF(15.3, 8.5, 3.2, 11), 1.4, 1.4)


class PauseBanner(Glass):
    """Gelbes Glas-Banner: Nova wartet, weil der Host die Maus bewegt hat. „Weiter“ macht dort weiter."""

    def __init__(self, colors: dict, on_resume):
        super().__init__(colors, radius=16)
        self.on_resume = on_resume
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(10)
        self.icon = PauseIcon(colors)
        row.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignVCenter)
        self.text = label("Pausiert: Du hast die Maus bewegt.")
        self.text.setStyleSheet("font-weight: 600;")
        row.addWidget(self.text, 1)
        self.resume_button = button("Weiter", "Warn", self._resume)
        row.addWidget(self.resume_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.set_tone("warn", fill=0.14)

    def set_reason(self, text: str) -> None:
        self.text.setText(text or _t("Pausiert: Du hast die Maus bewegt."))

    def _resume(self) -> None:
        self.on_resume()


class NoteLine(QWidget):
    """Kleine zentrierte Pille wie .sys im CopilotPlus-Fenster; kind "bad" färbt sie rot."""

    def __init__(self, colors: dict, text: str, kind: str = "info"):
        super().__init__()
        self.colors, self.kind = colors, kind
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 3, 0, 3)
        row.addStretch(1)
        self.pill = label(text)
        self.pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pill.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        row.addWidget(self.pill, 100)
        row.addStretch(1)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.set_colors(colors)

    def set_text(self, text: str) -> None:
        self.pill.setText(text)
        self._fit()

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        bad = self.kind == "bad"
        color = colors["bad"] if bad else colors["muted"]
        background = css(colors["bad"], 0.10) if bad else css(colors["field"])
        border = css(colors["bad"], 0.30) if bad else css(colors["line"])
        self.pill.setStyleSheet(f"QLabel {{ color: {color}; background: {background}; border: 1px solid {border};"
                                f" border-radius: 11px; padding: 3px 13px; font-size: 11px; }}")

    def _fit(self) -> None:
        metrics = QFontMetrics(self.pill.font())
        natural = metrics.horizontalAdvance(self.pill.text()) + 30
        self.pill.setMaximumWidth(max(60, natural))

    def showEvent(self, event) -> None:
        self._fit()
        super().showEvent(event)
