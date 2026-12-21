"""Kleine Bausteine für die Bereiche der Seitenleiste, im Stil des CopilotPlus-Drawers: Schalter mit Feder, Segment-
Umschalter mit gleitendem Daumen, Abschnitts-Überschriften in gesperrten Großbuchstaben, Glas-Zeilen und Karten.

Alle Farben kommen aus `ui.nova.style.palette(ctx)`. `Page` ist die gemeinsame Grundlage der Bereiche: scrollt bei
Bedarf und reicht `set_colors` an alle Bausteine weiter, die selbst zeichnen.
"""
from __future__ import annotations

import re

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QButtonGroup, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton,
                               QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from core import i18n
from ui.nova import style

SPRING = QEasingCurve(QEasingCurve.Type.OutBack)
SPRING.setOvershoot(1.6)
SPRING_MS = 450
_RGBA = re.compile(r"rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+)\s*)?\)")


def qcolor(text: str) -> QColor:
    """QColor auch aus „rgba(r, g, b, a)“, wie es die Palette für Felder und Linien liefert."""
    match = _RGBA.fullmatch(str(text).strip())
    if match:
        red, green, blue = (int(float(value)) for value in match.groups()[:3])
        alpha = float(match[4]) if match[4] is not None else 1.0
        return QColor(red, green, blue, round(alpha * 255))
    return QColor(text)


def blend(first: QColor, second: QColor, amount: float) -> QColor:
    amount = max(0.0, min(1.0, amount))
    return QColor(*(round(a + (b - a) * amount) for a, b in zip(first.getRgb(), second.getRgb())))


def page_qss(c: dict) -> str:
    """Stylesheet für einen Bereich: Knöpfe, Felder, Karten, Abzeichen und Bildlaufleiste."""
    accent, bad, good, warn = c["accent"], c["bad"], c["good"], c["warn"]
    soft = style.rgba(accent, 0.14)
    return f"""
    #NovaPage, #NovaPageBody {{ background: transparent; }}
    #NovaPage QLabel {{ color: {c['fg']}; background: transparent; }}
    #NovaPage QLabel#NovaSec {{ color: {c['muted']}; font-size: 10px; }}
    #NovaPage QLabel#NovaSub {{ color: {c['muted']}; font-size: 11px; font-weight: 600; }}
    #NovaPage QLabel#NovaMuted, #NovaPage QLabel#NovaEmptyHint {{ color: {c['muted']}; font-size: 11px; }}
    #NovaPage QLabel#NovaTitle {{ font-size: 13px; font-weight: 600; }}
    #NovaPage QLabel#NovaText {{ font-size: 12px; }}
    #NovaPage QLabel#NovaEmpty {{ color: {c['fg']}; font-size: 13px; font-weight: 600; }}
    #NovaPage QLabel#NovaBadge {{ border-radius: 8px; padding: 1px 7px; font-size: 10px; font-weight: 700; }}
    #NovaPage QLabel#NovaBadge[tone="good"] {{ color: {good}; background: {style.rgba(good, 0.14)}; }}
    #NovaPage QLabel#NovaBadge[tone="warn"] {{ color: {warn}; background: {style.rgba(warn, 0.14)}; }}
    #NovaPage QLabel#NovaBadge[tone="off"] {{ color: {c['muted']}; background: {c['field']}; }}
    #NovaPage QLabel#NovaBadge[tone="accent"] {{ color: {accent}; background: {style.rgba(accent, 0.16)}; }}
    #NovaPage QFrame#NovaCard {{ background: transparent; border: 1px solid {c['line']}; border-radius: 14px; }}
    #NovaPage QFrame#NovaCard:hover {{ background: {c['field']}; border-color: {style.rgba(accent, 0.45)}; }}
    #NovaPage QFrame#NovaCard[active="true"] {{ background: {style.rgba(accent, 0.12)}; border-color: {accent}; }}
    #NovaPage QFrame#NovaCard[danger="true"] {{ background: {style.rgba(bad, 0.10)}; border-color: {style.rgba(bad, 0.7)}; }}
    #NovaPage QFrame#NovaRule {{ background: {c['line']}; border: 0; max-height: 1px; min-height: 1px; }}
    #NovaPage QPushButton#NovaBtn, #NovaPage QPushButton#NovaGo, #NovaPage QPushButton#NovaNo,
    #NovaPage QPushButton#NovaChip {{
        color: {c['fg']}; background: transparent; border: 1px solid {c['line']}; border-radius: 15px;
        padding: 5px 14px; font-size: 12px; font-weight: 600; min-height: 18px; }}
    #NovaPage QPushButton#NovaBtn:hover, #NovaPage QPushButton#NovaChip:hover {{
        background: {soft}; border-color: {style.rgba(accent, 0.55)}; }}
    #NovaPage QPushButton#NovaGo {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {style.rgba(accent, 0.38)}, stop:1 {style.rgba(c['b3'], 0.30)});
        border-color: {style.rgba(accent, 0.8)}; }}
    #NovaPage QPushButton#NovaGo:hover {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {style.rgba(accent, 0.55)}, stop:1 {style.rgba(c['b3'], 0.42)}); }}
    #NovaPage QPushButton#NovaNo {{ background: {style.rgba(bad, 0.16)}; border-color: {style.rgba(bad, 0.8)}; }}
    #NovaPage QPushButton#NovaNo:hover {{ background: {style.rgba(bad, 0.30)}; }}
    #NovaPage QPushButton#NovaChip {{ padding: 2px 10px; border-radius: 11px; font-size: 11px; min-height: 16px;
        color: {c['muted']}; }}
    #NovaPage QPushButton#NovaChip[set="true"] {{ color: {accent}; border-color: {style.rgba(accent, 0.6)}; }}
    #NovaPage QPushButton:disabled {{ color: {c['muted']}; border-color: {c['line']}; background: transparent; }}
    #NovaPage QToolButton#NovaIcon {{ color: {c['muted']}; background: transparent; border: 0; border-radius: 10px;
        font-size: 13px; padding: 0; }}
    #NovaPage QToolButton#NovaIcon:hover {{ color: {c['fg']}; background: {c['field']}; }}
    #NovaPage QToolButton#NovaIcon[on="true"] {{ color: {accent}; }}
    #NovaPage QToolButton#NovaIcon[bad="true"]:hover {{ color: {bad}; background: {style.rgba(bad, 0.12)}; }}
    #NovaPage QLineEdit, #NovaPage QPlainTextEdit, #NovaPage QSpinBox, #NovaPage QDoubleSpinBox {{
        color: {c['fg']}; background: {c['field']}; border: 1px solid {c['line']}; border-radius: 12px;
        padding: 6px 10px; font-size: 12px; selection-background-color: {accent}; selection-color: {c['on']}; }}
    #NovaPage QLineEdit:focus, #NovaPage QPlainTextEdit:focus, #NovaPage QSpinBox:focus,
    #NovaPage QDoubleSpinBox:focus {{ border-color: {accent}; }}
    #NovaPage QLineEdit:disabled, #NovaPage QPlainTextEdit:disabled {{ color: {c['muted']}; }}
    #NovaPage QScrollArea {{ background: transparent; border: 0; }}
    #NovaPage QScrollBar:vertical {{ background: transparent; width: 8px; margin: 4px 1px; }}
    #NovaPage QScrollBar::handle:vertical {{ background: {c['line']}; border-radius: 3px; min-height: 30px; }}
    #NovaPage QScrollBar::handle:vertical:hover {{ background: {accent}; }}
    #NovaPage QScrollBar::add-line, #NovaPage QScrollBar::sub-line,
    #NovaPage QScrollBar::add-page, #NovaPage QScrollBar::sub-page {{ height: 0; background: transparent; }}
    """


def menu_qss(c: dict) -> str:
    return f"""
    QMenu {{ background: {c['solid']}; color: {c['fg']}; border: 1px solid {c['line']}; border-radius: 12px; padding: 5px; }}
    QMenu::item {{ padding: 6px 16px 6px 12px; border-radius: 8px; font-size: 12px; }}
    QMenu::item:selected {{ background: {style.rgba(c['accent'], 0.22)}; }}
    QMenu::item:checked {{ color: {c['accent']}; font-weight: 600; }}
    QMenu::indicator {{ width: 0; }}
    """


def repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def set_flag(widget: QWidget, name: str, value) -> None:
    """Eigenschaft für das Stylesheet setzen und neu zeichnen."""
    if widget.property(name) != value:
        widget.setProperty(name, value)
        repolish(widget)


# --- Texte ------------------------------------------------------------------------------------------
def section(text: str) -> QLabel:
    """Überschrift wie .sec: klein, gesperrt, in Großbuchstaben (erst übersetzen, dann groß schreiben)."""
    label = QLabel(objectName="NovaSec")
    set_section_text(label, text)
    font = label.font()
    font.setPixelSize(10)
    font.setWeight(QFont.Weight.DemiBold)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.0)
    label.setFont(font)
    return label


def set_section_text(label: QLabel, text: str) -> None:
    label.setText(i18n.translate(text).upper())


def label(text: str = "", name: str = "NovaText", wrap: bool = False) -> QLabel:
    widget = QLabel(objectName=name)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setText(text)
    widget.setWordWrap(wrap)
    return widget


class ElidedLabel(QLabel):
    """Eine Zeile, die sich mit „…“ kürzt, statt das Layout zu sprengen. Der volle Text steht im Tooltip."""

    def __init__(self, text: str = "", name: str = "NovaText", mode=Qt.TextElideMode.ElideRight, tooltip: bool = True):
        super().__init__(objectName=name)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.mode = mode
        self.tooltip = tooltip
        self.full = ""
        self.set_full(text)

    def set_full(self, text: str) -> None:
        self.full = i18n.translate(text or "")
        if self.tooltip:
            self.setToolTip(self.full)
        self._fit()

    def minimumSizeHint(self) -> QSize:
        return QSize(20, super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (event.Type.FontChange, event.Type.StyleChange):
            self._fit()

    def _fit(self) -> None:
        shown = QFontMetrics(self.font()).elidedText(self.full, self.mode, max(20, self.width()))
        if shown != super().text():
            QLabel.setText(self, shown)

    def text(self) -> str:
        return self.full

    def setText(self, text: str) -> None:  # noqa: N802 (Qt-Name; auch die Übersetzung landet hier)
        self.set_full(text)


def empty_state(title: str, hint: str = "") -> QWidget:
    """Freundlicher leerer Zustand, mittig."""
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(8, 22, 8, 22)
    layout.setSpacing(4)
    head = label(title, "NovaEmpty")
    head.setAlignment(Qt.AlignmentFlag.AlignCenter)
    layout.addWidget(head)
    if hint:
        small = label(hint, "NovaEmptyHint", wrap=True)
        small.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(small)
    return box


# --- Knöpfe ---------------------------------------------------------------------------------------
def button(text: str, kind: str = "", slot=None) -> QPushButton:
    """kind: "" (Glas), "go" (Akzent-Verlauf), "no" (rot), "chip" (klein)."""
    names = {"": "NovaBtn", "go": "NovaGo", "no": "NovaNo", "chip": "NovaChip"}
    widget = QPushButton(text, objectName=names[kind])
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if slot is not None:
        widget.clicked.connect(lambda _checked=False: slot())
    return widget


def icon_button(glyph: str, tip: str, slot=None, bad: bool = False) -> QToolButton:
    widget = QToolButton(objectName="NovaIcon")
    widget.setText(glyph)
    widget.setToolTip(tip)
    widget.setAccessibleName(i18n.translate(tip))
    widget.setFixedSize(26, 26)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    if bad:
        widget.setProperty("bad", True)
    if slot is not None:
        widget.clicked.connect(lambda _checked=False: slot())
    return widget


def badge(text: str, tone: str = "off") -> QLabel:
    """Kleines Abzeichen; tone: good, warn, off, accent."""
    widget = label(text, "NovaBadge")
    widget.setProperty("tone", tone)
    widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return widget


def set_badge(widget: QLabel, text: str, tone: str) -> None:
    widget.setText(text)
    set_flag(widget, "tone", tone)


def search_field(placeholder: str) -> QLineEdit:
    field = QLineEdit()
    field.setPlaceholderText(placeholder)
    field.setClearButtonEnabled(True)
    return field


def stepper(box: QAbstractSpinBox) -> QWidget:
    """Zahlenfeld mit „−“ und „+“ daneben, statt der kleinen Pfeile im Feld."""
    box.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
    box.setAlignment(Qt.AlignmentFlag.AlignCenter)
    holder = QWidget()
    row = QHBoxLayout(holder)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(2)
    row.addWidget(icon_button("−", "Weniger", box.stepDown))
    row.addWidget(box)
    row.addWidget(icon_button("+", "Mehr", box.stepUp))
    return holder


def rule() -> QFrame:
    """Dünne Trennlinie zwischen Zeilen."""
    return QFrame(objectName="NovaRule")


def pick_menu(parent: QWidget, colors: dict, choices: list[tuple[str, str]], current: str, chosen) -> None:
    """Kleines Auswahlmenü unter `parent`: choices [(Wert, Text)], chosen(Wert) wird aufgerufen."""
    menu = QMenu(parent)
    menu.setStyleSheet(menu_qss(colors))
    for value, text in choices:
        action = menu.addAction(i18n.translate(text))
        action.setCheckable(True)
        action.setChecked(value == current)
        action.triggered.connect(lambda _checked=False, value=value: chosen(value))
    menu.exec(parent.mapToGlobal(parent.rect().bottomLeft()))


# --- Schalter -------------------------------------------------------------------------------------
class Switch(QAbstractButton):
    """Schalter wie .switch: Glas-Spur, Knopf springt mit Feder hinüber. `clicked(bool)` meldet nur, was der Mensch tut."""

    def __init__(self, checked: bool = False, colors: dict | None = None):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setFixedSize(46, 26)
        self.colors = colors or {}
        self._pos = 1.0 if checked else 0.0
        self._anim = QVariantAnimation(self, duration=SPRING_MS, easingCurve=SPRING)
        self._anim.valueChanged.connect(self._moved)
        self.toggled.connect(self._toggled)

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def set_on(self, on: bool) -> None:
        """Von außen setzen, ohne `clicked` (springt ohne Animation, wenn unsichtbar)."""
        self.blockSignals(True)
        self.setChecked(bool(on))
        self.blockSignals(False)
        self._toggled(bool(on))

    def _toggled(self, on: bool) -> None:
        target = 1.0 if on else 0.0
        self._anim.stop()
        if not self.isVisible():
            self._pos = target
            self.update()
            return
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(target)
        self._anim.start()

    def _moved(self, value) -> None:
        self._pos = float(value)
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(46, 26)

    def paintEvent(self, _event) -> None:
        c = self.colors or {"accent": "#8b6cff", "line": "#444", "muted": "#888", "field": "#222"}
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = max(0.0, min(1.0, self._pos))
        accent = qcolor(c["accent"])
        track = QColor(accent)
        track.setAlphaF(0.55 * on)
        edge = blend(qcolor(c["line"]), accent, on)
        if not self.isEnabled():
            track.setAlphaF(track.alphaF() * 0.4)
            painter.setOpacity(0.5)
        painter.setPen(QPen(edge, 1))
        painter.setBrush(track)
        painter.drawRoundedRect(QRectF(0.5, 0.5, 45, 25), 12.5, 12.5)
        knob = blend(qcolor(c["muted"]), QColor("#ffffff"), on)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(knob)
        painter.drawEllipse(QRectF(3 + 20 * self._pos, 3, 20, 20))
        if self.hasFocus():
            ring = QColor(accent)
            ring.setAlphaF(0.5)
            painter.setPen(QPen(ring, 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(1, 1, 44, 24), 12, 12)


class Line(QWidget):
    """Glas-Zeile wie .line: Beschriftung (und leiser Hinweis) links, Bedienelement rechts."""

    def __init__(self, text: str, control: QWidget | None = None, hint: str = ""):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 7, 0, 7)
        row.setSpacing(12)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        self.label = label(text, "NovaText", wrap=True)
        texts.addWidget(self.label)
        self.hint = label(hint, "NovaMuted", wrap=True)
        self.hint.setVisible(bool(hint))
        texts.addWidget(self.hint)
        row.addLayout(texts, 1)
        self.control = control
        if control is not None:
            row.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
            if isinstance(control, QAbstractButton) and not isinstance(control, QToolButton):
                self.label.setBuddy(control)

    def set_hint(self, text: str) -> None:
        self.hint.setText(text)
        self.hint.setVisible(bool(text))

    def mouseReleaseEvent(self, event) -> None:
        """Klick auf die Beschriftung schaltet den Schalter mit."""
        if isinstance(self.control, Switch) and self.control.isEnabled() and event.button() == Qt.MouseButton.LeftButton:
            self.control.click()
        super().mouseReleaseEvent(event)


class Card(QFrame):
    """Glas-Karte wie .mem. `set_active` hebt sie mit dem Akzent hervor, `set_danger` rot (Bestätigung)."""
    clicked = Signal()

    def __init__(self, clickable: bool = False):
        super().__init__(objectName="NovaCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.clickable = clickable
        if clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(12, 9, 8, 9)
        self.box.setSpacing(4)

    def set_active(self, active: bool) -> None:
        set_flag(self, "active", bool(active))

    def set_danger(self, danger: bool) -> None:
        set_flag(self, "danger", bool(danger))

    def mouseReleaseEvent(self, event) -> None:
        if (self.clickable and event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.position().toPoint())):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


# --- Segment-Umschalter -----------------------------------------------------------------------------
class Segment(QWidget):
    """Segment-Umschalter wie .seg: Pille mit Daumen, der mit Feder zur Wahl gleitet. `changed(Wert)` nur bei Klick."""
    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], value: str = "", colors: dict | None = None):
        super().__init__()
        self.colors = colors or {}
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 4, 4, 4)
        row.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QPushButton] = {}
        for key, text in options:
            item = QPushButton(text)
            item.setCheckable(True)
            item.setCursor(Qt.CursorShape.PointingHandCursor)
            item.setFlat(True)
            item.clicked.connect(lambda _checked=False, key=key: self._clicked(key))
            self.group.addButton(item)
            self.buttons[key] = item
            row.addWidget(item)
        self.value = ""
        self._thumb = QRectF()
        self._anim = QVariantAnimation(self, duration=SPRING_MS, easingCurve=SPRING)
        self._anim.valueChanged.connect(self._slide)
        self.set_value(value or (options[0][0] if options else ""), animate=False)
        self._dress()

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        self._dress()
        self.update()

    def _dress(self) -> None:
        c = self.colors or {"muted": "#888", "on": "#fff"}
        self.setStyleSheet(f"QPushButton {{ background: transparent; border: 0; border-radius: 14px; padding: 6px 11px;"
                           f" font-size: 12px; font-weight: 600; color: {c['muted']}; }}"
                           f" QPushButton:hover {{ color: {c.get('fg', c['muted'])}; }}"
                           f" QPushButton:checked {{ color: {c['on']}; }}")

    def _clicked(self, key: str) -> None:
        if key != self.value:
            self.set_value(key)
            self.changed.emit(key)

    def set_value(self, key: str, animate: bool = True) -> None:
        if key not in self.buttons:
            return
        self.value = key
        self.buttons[key].setChecked(True)
        target = QRectF(self.buttons[key].geometry())
        if animate and self.isVisible() and not self._thumb.isNull():
            self._anim.stop()
            self._anim.setStartValue(self._thumb)
            self._anim.setEndValue(target)
            self._anim.start()
        else:
            self._thumb = target
            self.update()

    def _slide(self, rect) -> None:
        self._thumb = QRectF(rect)
        self.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._anim.state() != QVariantAnimation.State.Running and self.value in self.buttons:
            self._thumb = QRectF(self.buttons[self.value].geometry())

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.set_value(self.value, animate=False)

    def paintEvent(self, _event) -> None:
        c = self.colors or {"accent": "#8b6cff", "line": "#444"}
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        outline = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(qcolor(c["line"]), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(outline, outline.height() / 2, outline.height() / 2)
        if self._thumb.isNull():
            return
        accent = qcolor(c["accent"])
        thumb = QRectF(self._thumb)
        painter.setPen(Qt.PenStyle.NoPen)
        for spread, alpha in ((5, 0.06), (3, 0.10), (1.5, 0.16)):  # leiser Schein wie box-shadow
            glow = QColor(accent)
            glow.setAlphaF(alpha)
            painter.setBrush(glow)
            halo = thumb.adjusted(-spread, -spread, spread, spread)
            painter.drawRoundedRect(halo, halo.height() / 2, halo.height() / 2)
        fill = QColor(accent)
        fill.setAlphaF(0.85)
        painter.setBrush(fill)
        painter.drawRoundedRect(thumb, thumb.height() / 2, thumb.height() / 2)


# --- Farbpunkt ------------------------------------------------------------------------------------
class Dot(QAbstractButton):
    """Runder Farbknopf (Persona-Farbe). Leere Farbe: Ring mit Schrägstrich („wie das Theme“)."""

    def __init__(self, color: str, tip: str = "", size: int = 22):
        super().__init__()
        self.color = color
        self.colors: dict = {}
        self.setCheckable(True)
        self.setFixedSize(size + 6, size + 6)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        if tip:
            self.setToolTip(tip)

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        inner = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        muted = qcolor(self.colors.get("muted", "#888"))
        if self.color:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.color))
            painter.drawEllipse(inner)
        else:
            painter.setPen(QPen(muted, 1.4))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(inner.adjusted(1, 1, -1, -1))
            path = QPainterPath(QPointF(inner.left() + 4, inner.bottom() - 4))
            path.lineTo(QPointF(inner.right() - 4, inner.top() + 4))
            painter.drawPath(path)
        if self.isChecked() or self.hasFocus():
            painter.setPen(QPen(qcolor(self.colors.get("fg", "#fff")), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QRectF(self.rect()).adjusted(1, 1, -1, -1))


# --- Grundlage eines Bereichs ---------------------------------------------------------------------------
class Page(QWidget):
    """Ein Bereich der Seitenleiste: scrollt bei Bedarf, Inhalt in `self.body` (QVBoxLayout)."""

    def __init__(self, ctx):
        super().__init__(objectName="NovaPage")
        self.ctx = ctx
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.viewport().setAutoFillBackground(False)
        content = QWidget(objectName="NovaPageBody")
        content.setAutoFillBackground(False)
        self.body = QVBoxLayout(content)
        self.body.setContentsMargins(16, 14, 14, 20)
        self.body.setSpacing(6)
        self.area.setWidget(content)
        outer.addWidget(self.area)
        self.colors = style.palette(ctx)

    def finish(self) -> None:
        """Am Ende des Konstruktors: Farben anwenden und den Rest nach oben schieben."""
        self.body.addStretch(1)
        self.set_colors(self.colors)

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        self.setStyleSheet(page_qss(colors))
        for child in self.findChildren(QWidget):
            if child is not self and callable(getattr(child, "set_colors", None)):
                child.set_colors(colors)

    def dress(self, widget: QWidget) -> QWidget:
        """Neu gebaute Bausteine bekommen sofort die Farben."""
        for child in [widget] + widget.findChildren(QWidget):
            if callable(getattr(child, "set_colors", None)):
                child.set_colors(self.colors)
        return widget

    def refresh(self) -> None:
        pass

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if getattr(self, "_stale", False):
            self._stale = False
            self.refresh()

    def later(self) -> None:
        """Daten haben sich geändert: sichtbar sofort neu laden, sonst beim nächsten Zeigen."""
        if self.isVisible():
            self.refresh()
        else:
            self._stale = True


def clear_layout(layout) -> None:
    """Alle Einträge eines Layouts entfernen (Widgets werden gelöscht)."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())
