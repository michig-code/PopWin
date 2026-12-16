"""Was an Nova nur Bild ist: ihr Symbol, ihr Auftritt und der Hintergrund des Classic-Aussehens."""
from __future__ import annotations

import math
import random

import shiboken6
from PySide6.QtCore import (QAbstractAnimation, QEasingCurve, QPointF, QRect, QRectF, QSize, Qt, QTimer,
                            QVariantAnimation)
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QPolygonF, QRadialGradient)
from PySide6.QtWidgets import QGraphicsOpacityEffect, QLabel, QPushButton, QStyle, QStyleOption, QWidget

ORB_SIZE = 34
ORB_TICK = 50
IDLE_STEP, BUSY_STEP = 3.0, 12.0  # Grad je Takt: eine Runde in 6 Sekunden, beim Nachdenken schneller
SPAWN_MS = 1100
SPAWN_DELAY = 0.2  # Anteil, in dem Nova noch hereinrutscht
SPARKS = 14
REACH = 300  # bis hierher reicht der Auftritt um das Symbol
CORNER = 16
AURORA_ALPHA = 0.2
STARS = 90
FRAME_MS = 33  # gut 30 Bilder pro Sekunde, nur solange etwas läuft
APPEAR_RISE = 10  # so viele Pixel steigt eine neue Nachricht beim Einblenden
WAVE_BARS = 34
VOICE_FULL = 4000.0  # Lautstärke (RMS, 16 Bit), bei der die Welle voll ausschlägt


def fade(color: str, alpha: float) -> QColor:
    result = QColor(color)
    result.setAlphaF(max(0.0, min(1.0, alpha)))
    return result


def spawn_scale(phase: float) -> float:
    """Wächst aus dem Nichts, schießt über das Ziel hinaus und federt zurück."""
    if phase < 0.45:
        return 1.2 * phase / 0.45
    if phase < 0.7:
        return 1.2 - 0.26 * (phase - 0.45) / 0.25
    return min(1.0, 0.94 + 0.06 * (phase - 0.7) / 0.3)


NOVA_COLORS = {"accent": "#8b6cff", "b2": "#00b7ff", "b3": "#ff3fa4"}


def paint_orb(painter: QPainter, colors: dict, angle: float) -> None:
    """Ring, Kern und kreisender Punkt, um den Ursprung des Malers."""
    painter.setPen(QPen(fade(colors["accent"], 0.8), 1.5))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(QPointF(0, 0), 11, 11)
    core = QRadialGradient(QPointF(0, 0), 7, QPointF(-2, -2.5))
    core.setColorAt(0, QColor("#ffffff"))
    core.setColorAt(0.55, QColor(colors["accent"]))
    core.setColorAt(1, QColor(colors["b3"]))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(core)
    painter.drawEllipse(QPointF(0, 0), 7, 7)
    painter.rotate(angle)
    painter.setBrush(QColor(colors["b2"]))
    painter.drawEllipse(QPointF(0, -11), 2.5, 2.5)


class NovaOrb(QWidget):
    """Der Ring mit dem Kern und dem kreisenden Punkt. Er läuft nur, solange man ihn sieht."""

    def __init__(self, animated: bool = True):
        super().__init__()
        self.setFixedSize(ORB_SIZE, ORB_SIZE)
        self.colors = dict(NOVA_COLORS)
        self.busy = False
        self.phase = 1.0
        self.angle = 0.0
        self.level = 0.0  # Stimme, 0 bis 1: der Kern leuchtet mit
        self.glow = 0.0
        self._clock = 0.0
        self._animated = bool(animated)
        self._timer = QTimer(self, interval=ORB_TICK)
        self._timer.timeout.connect(self._tick)

    def set_animated(self, animated: bool) -> None:
        self._animated = bool(animated)
        if self._animated and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()
            self.phase = 1.0
            self.update()

    def showEvent(self, event) -> None:
        if self._animated:
            self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def set_level(self, level: float) -> None:
        self.level = level
        if not self._timer.isActive():
            self.glow = level
            self.update()

    def _tick(self) -> None:
        self.angle = (self.angle + (BUSY_STEP if self.busy else IDLE_STEP)) % 360
        self._clock += ORB_TICK / 1000
        breath = 0.35 + 0.25 * math.sin(self._clock * 4) if self.busy else 0.0  # beim Nachdenken atmet sie
        target = max(self.level, breath)
        self.glow += (target - self.glow) * (0.5 if target > self.glow else 0.2)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(ORB_SIZE / 2, ORB_SIZE / 2)
        if self.glow > 0.02 and self.phase >= 1:
            radius = 11 + 6 * self.glow
            halo = QRadialGradient(QPointF(0, 0), radius)
            halo.setColorAt(0.45, fade(self.colors["accent"], 0.55 * self.glow))
            halo.setColorAt(1, fade(self.colors["b3"], 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(halo)
            painter.drawEllipse(QPointF(0, 0), radius, radius)
        painter.scale(*[spawn_scale(self.phase)] * 2)
        painter.rotate(-220 * (1 - self.phase))
        paint_orb(painter, self.colors, self.angle)


class NovaSpawn(QWidget):
    """Lichtblitz, Schockwelle und Funken um Novas Symbol, wenn sie erscheint."""

    def __init__(self, parent: QWidget, orb: NovaOrb):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.orb = orb
        self.colors = orb.colors
        self.value = 0.0
        pick = random.Random(7)
        self.sparks = [(pick.uniform(0, math.tau), pick.uniform(60, 190), pick.uniform(3.5, 6), pick.randrange(4))
                       for _ in range(SPARKS)]
        self._animation = QVariantAnimation(self)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.setDuration(SPAWN_MS)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.valueChanged.connect(self._step)
        self._animation.finished.connect(self.hide)
        self.hide()

    @property
    def running(self) -> bool:
        return self._animation.state() == QAbstractAnimation.State.Running

    def start(self) -> None:
        self.orb.phase = 0.0
        self.show()
        self._animation.stop()
        self._animation.start()

    def stop(self) -> None:
        self._animation.stop()
        self.orb.phase = 1.0
        self.orb.update()
        self.hide()

    def _origin(self) -> QPointF:
        return QPointF(self.orb.mapTo(self.parentWidget(), self.orb.rect().center()))

    def _step(self, value: float) -> None:
        self.value = value
        self.orb.phase = phase = max(0.0, (value - SPAWN_DELAY) / (1 - SPAWN_DELAY))
        self.orb.update()
        origin = self._origin().toPoint()
        self.update(QRect(origin.x() - REACH, origin.y() - REACH, 2 * REACH, 2 * REACH) if phase < 1 else self.rect())

    def paintEvent(self, _event) -> None:
        phase = max(0.0, (self.value - SPAWN_DELAY) / (1 - SPAWN_DELAY))
        if phase <= 0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        edge = QPainterPath()
        edge.addRoundedRect(QRectF(self.rect()), CORNER, CORNER)
        painter.setClipPath(edge)
        origin = self._origin()
        self._flash(painter, origin, phase)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(fade(self.colors["accent"], 0.9 * (1 - phase)), 3 - 2 * phase))
        radius = 16 + 150 * (1 - (1 - phase) ** 2)
        painter.drawEllipse(origin, radius, radius)
        self._sparks(painter, origin, phase)

    def _flash(self, painter: QPainter, origin: QPointF, phase: float) -> None:
        strength = 0.55 * (phase / 0.18 if phase < 0.18 else (1 - phase) / 0.82)
        light = QRadialGradient(origin, REACH)
        light.setColorAt(0, fade(self.colors["accent"], strength))
        light.setColorAt(1, fade(self.colors["accent"], 0))
        painter.fillRect(self.rect(), light)

    def _sparks(self, painter: QPainter, origin: QPointF, phase: float) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        tones = (self.colors["accent"], self.colors["b2"], self.colors["b3"], "#ffe9a0")
        travel = 1 - (1 - phase) ** 3
        for angle, distance, size, tone in self.sparks:
            painter.save()
            painter.translate(origin + QPointF(math.cos(angle), math.sin(angle)) * distance * travel)
            painter.rotate(200 * phase)
            painter.setBrush(fade(tones[tone], 1 - phase))
            arm, waist = size * (0.5 + phase), size * 0.25
            painter.drawPolygon(QPolygonF([QPointF(0, -arm), QPointF(waist, -waist), QPointF(arm, 0), QPointF(waist, waist),
                                           QPointF(0, arm), QPointF(-waist, waist), QPointF(-arm, 0), QPointF(-waist, -waist)]))
            painter.restore()


def classic_backdrop(size: QSize, ratio: float, colors: dict) -> QPixmap:
    """Tiefer Raum mit Nordlicht, Sternen und haarfeiner Farbkante. Einmal gemalt, damit Nova im Leerlauf nichts kostet."""
    pixmap = QPixmap(size * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    width, height = size.width(), size.height()
    frame = QRectF(0.5, 0.5, width - 1, height - 1)
    shape = QPainterPath()
    shape.addRoundedRect(frame, CORNER, CORNER)
    painter.fillPath(shape, QColor(colors["bg"]))
    painter.setClipPath(shape)
    for key, x, y in (("b1", 0.1, 0.05), ("b2", 1.0, 0.45), ("b3", 0.3, 1.0)):
        light = QRadialGradient(QPointF(width * x, height * y), height * 0.42)
        light.setColorAt(0, fade(colors[key], AURORA_ALPHA))
        light.setColorAt(1, fade(colors[key], 0))
        painter.fillRect(QRectF(0, 0, width, height), light)
    if QColor(colors["bg"]).lightness() < 128:
        pick = random.Random(11)
        painter.setPen(Qt.PenStyle.NoPen)
        for _ in range(STARS):
            painter.setBrush(fade("#ffffff", pick.uniform(0.15, 0.7)))
            painter.drawEllipse(QPointF(pick.uniform(0, width), pick.uniform(0, height)), *[pick.uniform(0.4, 1.0)] * 2)
    painter.setClipping(False)
    border = QLinearGradient(0, 0, width, height)
    border.setColorAt(0, fade(colors["accent"], 0.6))
    border.setColorAt(0.45, fade(colors["b2"], 0.12))
    border.setColorAt(1, fade(colors["b3"], 0.4))
    painter.setPen(QPen(border, 1))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(shape)
    painter.end()
    return pixmap


# --- Bewegung im Chat -------------------------------------------------------------------------------------------
def appear(widget: QWidget, duration: int) -> None:
    """Neue Nachricht: blendet ein und steigt ein Stück nach oben. Danach ist sie wieder ein ganz normales Widget."""
    if duration <= 0 or not shiboken6.isValid(widget):
        return
    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(0.0)
    widget.setGraphicsEffect(effect)
    margins = widget.contentsMargins()
    animation = QVariantAnimation(widget)
    animation.setDuration(duration)
    animation.setEasingCurve(QEasingCurve.Type.OutCubic)
    animation.setStartValue(0.0)
    animation.setEndValue(1.0)

    def step(value: float) -> None:
        if shiboken6.isValid(effect):
            effect.setOpacity(value)
            widget.setContentsMargins(margins.left(), margins.top() + round(APPEAR_RISE * (1 - value)),
                                      margins.right(), margins.bottom())

    def done() -> None:
        if shiboken6.isValid(widget):
            widget.setContentsMargins(margins)
            if widget.graphicsEffect() is effect:
                widget.setGraphicsEffect(None)  # sonst malt Qt die Nachricht bei jedem Rollen über einen Umweg

    animation.valueChanged.connect(step)
    animation.finished.connect(done)
    animation.finished.connect(animation.deleteLater)
    step(0.0)
    animation.start()


class Ticker(QTimer):
    """Takt für kleine Animationen: läuft nur, solange sein Widget zu sehen ist."""

    def __init__(self, widget: QWidget, step):
        super().__init__(widget, interval=FRAME_MS)
        self.clock = 0.0
        self.timeout.connect(lambda: self._step(step))

    def _step(self, step) -> None:
        self.clock += FRAME_MS / 1000
        step()


class TypingDots(QWidget):
    """Drei hüpfende Punkte: Nova denkt nach, gleich kommt ihre Antwort."""

    def __init__(self, colors: dict, animated: bool = True):
        super().__init__()
        self.colors = colors
        self.animated = animated
        self.setFixedSize(44, 22)
        self.ticker = Ticker(self, self.update)

    def showEvent(self, event) -> None:
        if self.animated:
            self.ticker.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self.ticker.stop()
        super().hideEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        tones = (self.colors["accent"], self.colors["b2"], self.colors["b3"])
        for index in range(3):
            wave = max(0.0, math.sin(self.ticker.clock * 7 - index * 0.9)) if self.animated else 0.5
            painter.setBrush(fade(tones[index], 0.45 + 0.55 * wave))
            painter.drawEllipse(QPointF(10 + index * 12, 13 - 5 * wave), 3.5, 3.5)


class LiveCard(QWidget):
    """Blase für das, was man gerade sagt: Solange sie live ist, läuft ein Farbverlauf um ihren Rand."""

    def __init__(self, colors: dict, animated: bool = True):
        super().__init__(objectName="NovaCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.colors = colors
        self.animated = animated
        self.live = False
        self.ticker = Ticker(self, self.update)

    def set_live(self, live: bool) -> None:
        self.live = live
        (self.ticker.start if live and self.animated and self.isVisible() else self.ticker.stop)()
        self.update()

    def showEvent(self, event) -> None:
        self.set_live(self.live)
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self.ticker.stop()
        super().hideEvent(event)

    def paintEvent(self, _event) -> None:
        option = QStyleOption()
        option.initFrom(self)
        painter = QPainter(self)
        self.style().drawPrimitive(QStyle.PrimitiveElement.PE_Widget, option, painter, self)
        if not self.live:
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
        ring = QConicalGradient(frame.center(), -self.ticker.clock * 240)
        for stop, key in ((0, "accent"), (0.33, "b2"), (0.66, "b3"), (1, "accent")):
            ring.setColorAt(stop, QColor(self.colors[key]))
        painter.setPen(QPen(QBrush(ring), 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(frame, 12, 12)


class VoiceWave(QWidget):
    """Statt des Eingabefelds, solange gesprochen wird: eine Welle, die mit der Stimme ausschlägt."""

    def __init__(self, source, colors: dict):
        super().__init__()
        self.source = source  # () -> Lautstärke 0 bis 1
        self.colors = colors
        self.levels = [0.0] * WAVE_BARS
        self.level = 0.0
        self.listeners = []  # bekommen jede neue Lautstärke, z. B. Novas Symbol
        self.setMinimumHeight(38)
        self.setMaximumHeight(38)
        self.ticker = Ticker(self, self._tick)

    def showEvent(self, event) -> None:
        self.levels = [0.0] * WAVE_BARS
        self.ticker.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self.ticker.stop()
        for listener in self.listeners:
            listener(0.0)
        super().hideEvent(event)

    def _tick(self) -> None:
        target = max(0.0, min(1.0, self.source()))
        self.level += (target - self.level) * (0.6 if target > self.level else 0.25)
        self.levels = self.levels[1:] + [self.level]
        for listener in self.listeners:
            listener(self.level)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = frame.height() / 2
        back = QLinearGradient(frame.topLeft(), frame.topRight())
        back.setColorAt(0, fade(self.colors["accent"], 0.16))
        back.setColorAt(1, fade(self.colors["b3"], 0.12))
        edge = QLinearGradient(frame.topLeft(), frame.topRight())
        edge.setColorAt(0, fade(self.colors["accent"], 0.75))
        edge.setColorAt(0.5, fade(self.colors["b2"], 0.45))
        edge.setColorAt(1, fade(self.colors["b3"], 0.7))
        painter.setPen(QPen(QBrush(edge), 1))
        painter.setBrush(back)
        painter.drawRoundedRect(frame, radius, radius)
        inner = frame.adjusted(radius, 6, -radius, -6)
        step = inner.width() / WAVE_BARS
        bars = QLinearGradient(inner.topLeft(), inner.topRight())
        bars.setColorAt(0, QColor(self.colors["accent"]))
        bars.setColorAt(0.5, QColor(self.colors["b2"]))
        bars.setColorAt(1, QColor(self.colors["b3"]))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(bars))
        clock = self.ticker.clock
        for index, level in enumerate(self.levels):
            idle = 0.08 + 0.06 * math.sin(clock * 3 + index * 0.45)  # auch in der Stille atmet sie leicht
            height = max(3.0, inner.height() * max(idle, level * (0.75 + 0.25 * math.sin(index * 1.7))))
            fade_in = min(1.0, (index + 1) / 6)  # links läuft die Welle weich aus
            painter.setOpacity(0.35 + 0.65 * fade_in)
            width = step * 0.55
            painter.drawRoundedRect(QRectF(inner.left() + index * step + (step - width) / 2, inner.center().y() - height / 2,
                                           width, height), width / 2, width / 2)


def voice_level(rms: float) -> float:
    """Lautstärke als 0 bis 1, so verteilt, wie man sie hört."""
    return min(1.0, math.sqrt(max(0.0, rms) / VOICE_FULL))


class ShimmerLabel(QLabel):
    """Statuszeile oben: Solange Nova etwas tut, wandert ein Lichtstreif durch den Text."""

    def __init__(self):
        super().__init__(objectName="Muted")
        self.accent = NOVA_COLORS["accent"]
        self.animated = True
        self.ticker = Ticker(self, self.update)

    def setText(self, text: str) -> None:
        super().setText(text)
        (self.ticker.start if text and self.animated else self.ticker.stop)()

    def hideEvent(self, event) -> None:
        self.ticker.stop()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        if not self.ticker.isActive():
            super().paintEvent(event)
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        base = self.palette().color(self.foregroundRole())
        width = max(1, self.width())
        center = ((self.ticker.clock * 0.7) % 1.6 - 0.3) * width
        light = QLinearGradient(center - width * 0.35, 0, center + width * 0.35, 0)
        light.setColorAt(0, base)
        light.setColorAt(0.5, QColor(self.accent).lighter(135))
        light.setColorAt(1, base)
        painter.setPen(QPen(QBrush(light), 1))
        painter.setFont(self.font())
        painter.drawText(self.contentsRect(), int(self.alignment()), self.text())


class TabStrip(QWidget):
    """Reiter mit einem Leuchtstrich darunter, der beim Wechsel zum neuen Reiter gleitet."""

    def __init__(self):
        super().__init__()
        self.tabs: list[QPushButton] = []
        self.colors = dict(NOVA_COLORS)
        self.index = 0
        self.duration = 260
        self._from = QRectF()
        self._animation = QVariantAnimation(self)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.valueChanged.connect(lambda _value: self.update())

    def _target(self) -> QRectF:
        if not self.tabs:
            return QRectF()
        tab = self.tabs[self.index]
        box = tab.geometry()
        width = min(box.width() - 8, tab.fontMetrics().horizontalAdvance(tab.text()) + 4)
        return QRectF(box.center().x() + 1 - width / 2, box.bottom() - 2, width, 3)

    def select(self, index: int) -> None:
        if index == self.index:
            return
        self._from = self._current()
        self.index = index
        self._animation.stop()
        if self.duration > 0 and self.isVisible() and not self._from.isNull():
            self._animation.setDuration(self.duration)
            self._animation.start()
        self.update()

    def _current(self) -> QRectF:
        target = self._target()
        if self._animation.state() != QAbstractAnimation.State.Running or self._from.isNull():
            return target
        value = self._animation.currentValue()
        return QRectF(self._from.x() + (target.x() - self._from.x()) * value, target.y(),
                      self._from.width() + (target.width() - self._from.width()) * value, target.height())

    def paintEvent(self, _event) -> None:
        line = self._current()
        if line.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        glow = QLinearGradient(line.topLeft(), line.topRight())
        glow.setColorAt(0, QColor(self.colors["accent"]))
        glow.setColorAt(1, QColor(self.colors["b3"]))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(glow))
        painter.drawRoundedRect(line, 1.5, 1.5)
