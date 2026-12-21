"""Die leuchtende Mini-Kugel, die sich aus dem Orb im Panel löst, zu einer Stelle des Bildschirms fliegt und sie umkreist.

Aufbau: pro betroffenem Bildschirm ein durchsichtiges Fenster, das Klicks durchlässt (Schweif, Ring, Label), und ein kleines
Fenster nur für die Kugel selbst: Ein Klick darauf bricht ab. Die Zeitplanung steckt in core.nova.pointer.
"""
from __future__ import annotations

import time
from collections import deque

from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from core.nova import pointer as logic
from ui.animation import duration_of
from ui.nova.style import orb_colors, palette
from ui.nova_visuals import fade, paint_orb

ORB_PX = 22  # Durchmesser der Kugel
ORB_WINDOW = 72  # Fenster der Kugel (Platz fürs Glühen)
FRAME_MS = 16
TRAIL_S = 0.4
TRAIL_MAX = 24
LABEL_H = 30
LABEL_MAX_W = 320
OVERLAY_FLAGS = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint
                 | Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus
                 | Qt.WindowType.NoDropShadowWindowHint)


def qt_monitors():
    """Liste (physisches Rechteck, logisches Rechteck, Faktor) aller Bildschirme, wie logic.physical_to_logical sie braucht.

    Qt behält die linke obere Ecke in Windows-Pixeln und rechnet nur die Größe um.
    """
    out = []
    for screen in QGuiApplication.screens():
        g = screen.geometry()
        f = screen.devicePixelRatio() or 1.0
        out.append(((g.x(), g.y(), g.width() * f, g.height() * f), (g.x(), g.y(), g.width(), g.height()), f))
    return out


class _Overlay(QWidget):
    """Durchsichtiges, klickdurchlässiges Fenster auf (einem Teil von) einem Bildschirm."""

    def __init__(self, owner: "PointerOrb"):
        super().__init__(None, OVERLAY_FLAGS)
        self.owner = owner
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(-self.x(), -self.y())
        self.owner.paint_scene(painter)


class _OrbWindow(QWidget):
    """Nur die Kugel: klickbar (Klick = abbrechen), sonst durchsichtig."""

    def __init__(self, owner: "PointerOrb"):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.NoDropShadowWindowHint)
        self.owner = owner
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setFixedSize(ORB_WINDOW, ORB_WINDOW)
        self.scale = 0.0
        self.angle = 0.0
        self.colors: dict = {}

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.owner.cancel()

    def paintEvent(self, _event) -> None:
        if self.scale <= 0.01 or not self.colors:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(ORB_WINDOW / 2, ORB_WINDOW / 2)
        painter.scale(self.scale, self.scale)
        glow = QRadialGradient(QPointF(0, 0), ORB_WINDOW / 2 - 2)
        glow.setColorAt(0.0, fade(self.colors["accent"], 0.55))
        glow.setColorAt(0.35, fade(self.colors["b2"], 0.22))
        glow.setColorAt(1.0, fade(self.colors["b2"], 0.0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QPointF(0, 0), ORB_WINDOW / 2 - 2, ORB_WINDOW / 2 - 2)
        paint_orb(painter, self.colors, self.angle)


class PointerOrb(QObject):
    """Hinzeigen: `fly_to(x, y, label, origin)`, `cancel()`; Signal `returned`, wenn die Kugel wieder im Orb ist."""

    returned = Signal()

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self._clock = time.monotonic
        self._plan = None
        self._t0 = 0.0
        self._pos = (0.0, 0.0)
        self._home = (0.0, 0.0)
        self._target = None
        self._label = ""
        self._label_size = (0, LABEL_H)
        self._side = 1
        self._region = QRect()
        self._trail: deque = deque(maxlen=TRAIL_MAX)
        self._colors: dict = {}
        self._overlays: dict = {}
        self._orb = _OrbWindow(self)
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)

    @property
    def active(self) -> bool:
        return self._plan is not None

    def _animated(self) -> bool:
        return duration_of(self.ctx.config, 1.0) > 0

    # ---------- Steuerung ----------
    def fly_to(self, x: float, y: float, label: str, origin: QPoint) -> None:
        """Zum Ziel (physische Bildschirm-Pixel) fliegen. Läuft schon ein Flug, geht es direkt zum neuen Ziel."""
        target = logic.physical_to_logical(x, y, qt_monitors())
        self._colors = orb_colors(palette(self.ctx))
        self._label = (label or "").strip()
        self._side = -self._side
        font = self._label_font()
        width = QFontMetrics(font).horizontalAdvance(self._label) + 26 if self._label else 0
        self._label_size = (min(LABEL_MAX_W, width), LABEL_H)
        animated = self._animated()
        if self.active:
            start = self._pos
            plan = logic.Plan(start, target, self._home, lift=0.0, animated=animated, side=self._side)
        else:
            self._home = (float(origin.x()), float(origin.y()))
            start = self._home
            self._trail.clear()
            plan = logic.Plan(start, target, self._home, animated=animated, side=self._side)
        self._target = target
        self._plan = plan
        self._home = plan.home
        self._region = self._region.united(self._region_for(start, self._home, target)) if self.active and not self._region.isNull() \
            else self._region_for(start, self._home, target)
        self._t0 = self._clock()
        self._pos = plan.position(0.0)
        self._orb.colors = self._colors
        self._place_overlays()
        self._frame(0.0)
        self._orb.show()
        self._orb.raise_()
        self._timer.start()

    def cancel(self) -> None:
        """Abbrechen: schnell zurück in den Orb und ausblenden."""
        plan = self._plan
        if plan is None or plan.target is None:
            return
        name = plan.phase_at(self._clock() - self._t0)[0]
        if name in ("back", "dive"):
            return
        if not plan.animated:
            self._finish()
            return
        self._target = None
        self._plan = logic.Plan(self._pos, None, self._home, fast=True)
        self._t0 = self._clock()

    # ---------- Ablauf ----------
    def _tick(self) -> None:
        self._frame(self._clock() - self._t0)

    def render_at(self, t: float) -> None:
        """Für Prüfungen: Zustand zur Zeit t (Sekunden seit dem Start des Plans) zeichnen, ohne Zeitgeber."""
        self._timer.stop()
        self._frame(t)
        for overlay in self._overlays.values():
            overlay.repaint()
        self._orb.repaint()

    def _frame(self, t: float) -> None:
        plan = self._plan
        if plan is None:
            return
        if plan.is_done(t):
            self._finish()
            return
        self._pos = plan.position(t)
        scale = plan.scale(t)
        if scale > 0.05:
            self._trail.append((self._pos, t))
        while self._trail and t - self._trail[0][1] > TRAIL_S:
            self._trail.popleft()
        self._t = t
        self._ring = plan.ring_strength(t)
        self._ring_time = plan.orbit_time(t)
        self._orb.scale = scale
        self._orb.angle = (t * 360.0 / 1.4) % 360.0
        self._orb.move(round(self._pos[0] - ORB_WINDOW / 2), round(self._pos[1] - ORB_WINDOW / 2))
        self._orb.update()
        for overlay in self._overlays.values():
            overlay.update()

    def _finish(self) -> None:
        self._timer.stop()
        self._plan = None
        self._target = None
        self._trail.clear()
        self._region = QRect()
        self._orb.hide()
        for overlay in self._overlays.values():
            overlay.hide()
        self.returned.emit()

    # ---------- Fenster ----------
    def _region_for(self, start, home, target) -> QRect:
        """Rechteck, das Weg, Ziel, Ring und Label umfasst (logische Koordinaten)."""
        xs = [start[0], home[0], target[0]]
        ys = [start[1], home[1], target[1]]
        pad_x, pad_y = max(self._label_size[0], 80) + 80, 160
        return QRect(int(min(xs) - pad_x), int(min(ys) - pad_y), int(max(xs) - min(xs) + 2 * pad_x), int(max(ys) - min(ys) + 2 * pad_y))

    def _place_overlays(self) -> None:
        """Ein Fenster pro Bildschirm, nur der Teil, den der Flug berührt."""
        for screen in QGuiApplication.screens():
            part = screen.geometry().intersected(self._region)
            overlay = self._overlays.get(screen)
            if part.isEmpty():
                if overlay is not None:
                    overlay.hide()
                continue
            if overlay is None:
                overlay = self._overlays[screen] = _Overlay(self)
                overlay.setScreen(screen)
            overlay.setGeometry(part)
            overlay.show()

    def _label_font(self) -> QFont:
        font = QFont()
        font.setPointSizeF(10.0)
        font.setWeight(QFont.Weight.DemiBold)
        return font

    # ---------- Zeichnen ----------
    def paint_scene(self, painter: QPainter) -> None:
        """Schweif, Ring und Label in globalen logischen Koordinaten (der Maler ist schon verschoben)."""
        if self._plan is None or not self._colors:
            return
        colors = self._colors
        painter.setPen(Qt.PenStyle.NoPen)
        count = len(self._trail)
        for i, ((x, y), when) in enumerate(self._trail):
            age = 1.0 - (self._t - when) / TRAIL_S
            if age <= 0:
                continue
            radius = ORB_PX / 2 * (0.25 + 0.6 * i / max(1, count))
            painter.setBrush(fade(colors["b2"] if i % 2 else colors["accent"], 0.4 * age))
            painter.drawEllipse(QPointF(x, y), radius, radius)
        if self._target is None or self._ring <= 0.01:
            return
        tx, ty = self._target
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for radius, alpha in logic.ring_pulses(self._ring_time):
            painter.setPen(QPen(fade(colors["accent"], 1.0 * alpha * self._ring), 2.4))
            painter.drawEllipse(QPointF(tx, ty), radius, radius)
        painter.setPen(QPen(fade(colors["b2"], 0.7 * self._ring), 1.5))
        painter.drawEllipse(QPointF(tx, ty), logic.ORBIT_RADIUS * 0.4, logic.ORBIT_RADIUS * 0.4)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fade(colors["accent"], 0.9 * self._ring))
        painter.drawEllipse(QPointF(tx, ty), 3, 3)
        if self._label:
            self._paint_label(painter)

    def _paint_label(self, painter: QPainter) -> None:
        colors = self._colors
        screen = QGuiApplication.screenAt(QPoint(round(self._target[0]), round(self._target[1]))) or QGuiApplication.primaryScreen()
        g = screen.geometry()
        w, h = self._label_size
        x, y, side = logic.label_placement(self._target, (w, h), (g.x(), g.y(), g.width(), g.height()))
        rise = (1 - self._ring) * 8 * (1 if side == "oben" else -1 if side == "unten" else 0)
        rect = QRectF(x, y + rise, w, h)
        painter.setPen(QPen(fade(colors["accent"], 0.6 * self._ring), 1.2))
        glass = QColor(colors["solid"])
        glass.setAlphaF(0.9 * self._ring)
        painter.setBrush(glass)
        painter.drawRoundedRect(rect, h / 2, h / 2)
        painter.setFont(self._label_font())
        painter.setPen(fade(colors["fg"], self._ring))
        text = QFontMetrics(self._label_font()).elidedText(self._label, Qt.TextElideMode.ElideRight, int(w - 20))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
