"""Die schmale Seitenleiste im Nova-Panel: Chat, Verlauf, Gedächtnis, Werkzeuge, Personas und unten die Artefakte.

Der aktive Bereich trägt eine leuchtende Akzent-Fläche, die beim Wechsel weich zum neuen Symbol gleitet.
"""
from __future__ import annotations

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

from ui.nova.chat import LineButton, glass_edge, paint_glass, to_color

WIDTH = 44
BUTTON = 36
SECTIONS = (("chat", "💬", "Chat"), ("history", "🕘", "Verlauf"), ("memory", "🧠", "Gedächtnis"), ("recipes", "📖", "Rezepte"),
            ("tools", "🔧", "Werkzeuge und Rechte"), ("personas", "🎭", "Personas und Look"))
ARTIFACTS = "artifacts"
SLIDE_MS = 380
GAP = 6  # Abstand zwischen Seitenleiste und Inhalt
FOLD_MS = 220


class SectionButton(QPushButton):
    """Ein Symbol der Leiste. Die Fläche des aktiven Bereichs malt die Leiste selbst, damit sie gleiten kann."""

    def __init__(self, symbol: str, tooltip: str):
        super().__init__(symbol, objectName="NovaSection")
        self.setFixedSize(BUTTON, BUTTON)
        self.setToolTip(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCheckable(True)
        self.symbol_font = QFont(self.font())  # eigene Schrift: Der Stil des Themes soll die Symbole nicht verkleinern
        self.symbol_font.setPixelSize(18)
        self.colors: dict = {}
        self.badge = 0

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.underMouse() and not self.isChecked():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(to_color(self.colors.get("accent", "#8b6cff"), 0.12))
            painter.drawRoundedRect(rect, 12, 12)
        painter.setOpacity(1.0 if self.isChecked() or self.underMouse() else 0.62)
        painter.setFont(self.symbol_font)
        painter.setPen(to_color(self.colors.get("fg", "#ffffff")))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())
        painter.setOpacity(1.0)
        if self.badge:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(to_color(self.colors.get("b3", "#ff3fa4")))
            painter.drawEllipse(QRectF(rect.right() - 9, rect.top() + 1, 8, 8))

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)


class Sidebar(QWidget):
    """Signal chosen(str) mit dem Schlüssel des Bereichs: chat, history, memory, tools, personas oder artifacts."""
    chosen = Signal(str)

    def __init__(self, colors: dict, animated: bool = True):
        super().__init__(objectName="NovaSidebar")
        self.colors = colors
        self.animated = animated
        self.current = "chat"
        self.setFixedWidth(WIDTH)
        self.buttons: dict[str, QPushButton] = {}
        box = QVBoxLayout(self)
        box.setContentsMargins(4, 6, 4, 6)
        box.setSpacing(4)
        for key, symbol, tip in SECTIONS:
            button = SectionButton(symbol, tip)
            button.clicked.connect(lambda _on=False, key=key: self._clicked(key))
            box.addWidget(button, 0, Qt.AlignmentFlag.AlignHCenter)
            self.buttons[key] = button
        box.addStretch(1)
        self.artifacts = LineButton("box", "Artefakte", colors, BUTTON)
        self.artifacts.clicked.connect(lambda: self._clicked(ARTIFACTS))
        box.addWidget(self.artifacts, 0, Qt.AlignmentFlag.AlignHCenter)
        self.buttons[ARTIFACTS] = self.artifacts
        self._from = QRectF()
        self._animation = QVariantAnimation(self)
        self._animation.setEasingCurve(QEasingCurve.Type.OutBack)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.valueChanged.connect(lambda _value: self.update())
        self.set_colors(colors)
        self.buttons["chat"].setChecked(True)

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        for key, button in self.buttons.items():
            if isinstance(button, SectionButton):
                button.colors = colors
                button.update()
        self.artifacts.set_colors(colors)
        self.update()

    def set_artifacts_visible(self, visible: bool) -> None:
        self.artifacts.setVisible(visible)

    def set_artifact_count(self, count: int) -> None:
        self.artifacts.setToolTip(f"Artefakte · {count}" if count else "Artefakte")

    def set_badge(self, key: str, on: bool) -> None:
        button = self.buttons.get(key)
        if isinstance(button, SectionButton):
            button.badge = int(bool(on))
            button.update()

    def _clicked(self, key: str) -> None:
        self.select(key)
        self.chosen.emit(key)

    def select(self, key: str) -> None:
        """Markiert den Bereich, ohne chosen zu senden. Die Akzent-Fläche gleitet dorthin."""
        if key not in self.buttons:
            return
        for name, button in self.buttons.items():
            if isinstance(button, SectionButton):
                button.setChecked(name == key)
        self.artifacts.set_active(key == ARTIFACTS)
        if key == self.current:
            return
        self._from = self._current_rect()
        self.current = key
        self._animation.stop()
        if self.animated and self.isVisible() and not self._from.isNull():
            self._animation.setDuration(SLIDE_MS)
            self._animation.start()
        self.update()

    def _target(self) -> QRectF:
        button = self.buttons.get(self.current)
        if button is None or not button.isVisible() or self.current == ARTIFACTS:
            return QRectF()
        return QRectF(button.geometry()).adjusted(0.5, 0.5, -0.5, -0.5)

    def _current_rect(self) -> QRectF:
        target = self._target()
        if self._animation.state() != QAbstractAnimation.State.Running or self._from.isNull() or target.isNull():
            return target
        value = self._animation.currentValue()
        top = self._from.top() + (target.top() - self._from.top()) * value
        return QRectF(target.left(), top, target.width(), target.height())

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        shape = QPainterPath()
        shape.addRoundedRect(frame, 20, 20)
        paint_glass(painter, shape, frame, self.colors)
        rect = self._current_rect()
        if rect.isNull():
            return
        colors = self.colors
        glow = QLinearGradient(rect.topLeft(), rect.bottomRight())
        glow.setColorAt(0, to_color(colors["accent"], 0.34))
        glow.setColorAt(1, to_color(colors["b3"], 0.22))
        painter.setPen(QPen(glass_edge(rect, colors, 1.4), 1))
        painter.setBrush(glow)
        painter.drawRoundedRect(rect, 12, 12)
        bar = QRectF(frame.left() + 1, rect.top() + 9, 3, rect.height() - 18)  # Leuchtstrich am Rand (.tabs .ink)
        for spread, alpha in ((4, 0.18), (2, 0.3), (0, 1.0)):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(to_color(colors["accent"], alpha))
            painter.drawRoundedRect(bar.adjusted(-spread / 2, -spread, spread, spread), 2 + spread, 2 + spread)


class SidebarSlot(QWidget):
    """Hält die Seitenleiste und klappt sie weich ein und aus. Eingeklappt ist sie 0 Pixel breit, damit der Chat den
    ganzen Platz bekommt; die Leiste gleitet dabei nach links heraus, statt gequetscht zu werden."""
    toggled = Signal(bool)

    def __init__(self, sidebar: Sidebar, open_: bool = False, animated: bool = True):
        super().__init__(objectName="NovaSidebarSlot")
        self.sidebar = sidebar
        self.animated = animated
        self.opened = open_
        sidebar.setParent(self)
        self._fold = QVariantAnimation(self)
        self._fold.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fold.valueChanged.connect(self._apply)
        self.setMinimumWidth(0)
        self._apply(1.0 if open_ else 0.0)

    @staticmethod
    def full_width() -> int:
        return WIDTH + GAP

    def _apply(self, value) -> None:
        value = float(value)
        width = round(self.full_width() * value)
        self.setFixedWidth(width)
        self.sidebar.setVisible(width > 0)
        self._place()

    def _place(self) -> None:
        self.sidebar.setGeometry(self.width() - self.full_width(), 0, WIDTH, self.height())

    def resizeEvent(self, event) -> None:
        self._place()
        super().resizeEvent(event)

    def set_open(self, open_: bool, animate: bool = True) -> None:
        if open_ == self.opened and self._fold.state() != QAbstractAnimation.State.Running:
            return
        self.opened = open_
        start = self.width() / self.full_width()
        end = 1.0 if open_ else 0.0
        self._fold.stop()
        if animate and self.animated and self.isVisible():
            self._fold.setDuration(FOLD_MS)
            self._fold.setStartValue(start)
            self._fold.setEndValue(end)
            self._fold.start()
        else:
            self._apply(end)
        self.toggled.emit(open_)

    def toggle(self) -> None:
        self.set_open(not self.opened)
