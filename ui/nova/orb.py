"""Der große Orb oben im Nova-Panel (wie #orb im CopilotPlus-Fenster) und die Kopfzeile mit Persona und Zustand.

Der Orb besteht aus drei weichen Farbschichten (b1/b2/b3), die mit der Stimme wabern, einem Glühen und einem hellen Kern.
Beim Nachdenken kreisen Bögen um ihn, beim Zuhören laufen Ringe nach außen.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QWidget

from ui.nova.chat import Glass, LineButton, to_color
from ui.nova.style import orb_colors
from ui.nova_visuals import spawn_scale

ORB_SIZE = 88
HEADER_ORB = 40  # Orb im schlanken Kopf
DRIFT = 0.16  # so weit wandern die Farbschichten um die Mitte (Anteil des Radius)
FRAME_MS = 33
STATES = {"bereit": "bereit", "denkt": "denkt nach", "arbeitet": "arbeitet", "pausiert": "pausiert", "hoert": "hört zu",
          "spricht": "spricht", "verbindet": "verbindet …"}
ORB_MODES = {"bereit": "idle", "denkt": "busy", "arbeitet": "busy", "pausiert": "paused", "hoert": "listen", "spricht": "speak",
             "verbindet": "busy"}
STATE_COLORS = {"bereit": "good", "denkt": "accent", "arbeitet": "warn", "pausiert": "warn", "hoert": "b2", "spricht": "b3",
                "verbindet": "muted"}
# Farbe, Größe, Phase, Wellen, Deckkraft
LAYERS = (("b1", 1.0, 0.0, 3, 0.95), ("b2", 0.86, 2.1, 4, 0.6), ("b3", 0.78, 4.2, 5, 0.55))


class BigOrb(QWidget):
    """Novas großer Orb. level_source: () -> Lautstärke 0 bis 1 (Stimme beim Sprechen oder Zuhören)."""

    def __init__(self, colors: dict, level_source=None, animated: bool = True, size: int = ORB_SIZE):
        super().__init__()
        self.setFixedSize(size, size)
        self.colors = orb_colors(colors)
        self.level_source = level_source or (lambda: 0.0)
        self.mode = "idle"  # idle, busy, listen, speak, paused
        self.phase = 1.0  # Auftritt (NovaSpawn): 0 unsichtbar, 1 fertig
        self.level = 0.0
        self.glow = 0.25
        self.clock = 0.0
        self.spin = 0.0
        self._animated = bool(animated)
        self._timer = QTimer(self, interval=FRAME_MS)
        self._timer.timeout.connect(self._tick)

    def set_colors(self, colors: dict) -> None:
        self.colors = orb_colors(colors)
        self.update()

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.update()

    def set_animated(self, animated: bool) -> None:
        self._animated = bool(animated)
        if self._animated and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()
            self.phase = 1.0
            self.update()

    def set_level(self, level: float) -> None:
        """Von außen gesetzte Lautstärke (etwa vom alten Diktat); die Quelle zählt zusätzlich."""
        self.level = max(self.level, max(0.0, min(1.0, level)))
        if not self._timer.isActive():
            self.update()

    def center_global(self) -> QPoint:
        return self.mapToGlobal(self.rect().center())

    def showEvent(self, event) -> None:
        if self._animated:
            self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self) -> None:
        self.clock += FRAME_MS / 1000 * (0.35 if self.mode == "paused" else 1.0)
        try:
            heard = float(self.level_source() or 0.0)
        except Exception:  # eine Stimme, die gerade neu startet, darf den Orb nicht anhalten
            heard = 0.0
        target = max(0.0, min(1.0, heard))
        self.level += (target - self.level) * (0.5 if target > self.level else 0.18)
        wanted = 0.25 if self.mode in ("idle", "paused") else 1.0
        self.glow += (wanted - self.glow) * 0.06
        if self.mode == "busy":
            self.spin += 0.09
        self.update()

    def _amplitude(self) -> float:
        level = self.level
        if self.mode == "speak":
            amp = 0.08 + level * 0.5
        elif self.mode == "listen":
            amp = 0.05 + level * 0.6
        elif self.mode == "busy":
            amp = 0.07
        else:
            amp = 0.035 + math.sin(self.clock * 1.2) * 0.012 + level * 0.3
        return min(0.3, amp)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = self.width()
        c = size / 2
        painter.translate(c, c)
        scale = spawn_scale(self.phase)
        if scale <= 0.01:
            return
        painter.scale(scale, scale)
        painter.rotate(-220 * (1 - self.phase))
        colors = self.colors
        base = size * 0.27
        t = self.clock if self._animated else 0.0
        amp = self._amplitude() if self._animated else 0.04
        dim = 0.55 if self.mode == "paused" else 1.0
        # Glühen
        glow = QRadialGradient(QPointF(0, 0), c)
        glow.setColorAt(0, to_color(colors["b1"], 0.55 * (0.55 + self.glow * 0.45) * dim))
        glow.setColorAt(0.55, to_color(colors["accent"], 0.24 * (0.55 + self.glow * 0.45) * dim))
        glow.setColorAt(1, to_color(colors["accent"], 0.0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QPointF(0, 0), c, c)
        # drei weiche Schichten, die wabern
        speaking = self.mode == "speak"
        for index, (key, grow, shift, waves, alpha) in enumerate(LAYERS):
            # Die Schichten kreisen leicht gegeneinander, so mischen sich die drei Farben wie bei CopilotPlus.
            wander = base * DRIFT * (index > 0) * (1 + self.level * 0.8)
            drift = QPointF(wander * math.cos(t * 0.7 + shift), wander * math.sin(t * 0.9 + shift))
            path = QPainterPath()
            steps = 72
            for step in range(steps + 1):
                angle = step / steps * math.tau
                radius = base * grow * (1 + amp * math.sin(waves * angle + t * (1.2 + index * 0.5) + shift)
                                        + amp * 0.5 * math.sin((waves + 2) * angle - t * 1.7 + shift)
                                        + (self.level * 0.12 * math.sin(9 * angle + t * 9) if speaking else 0.0))
                point = QPointF(drift.x() + radius * math.cos(angle), drift.y() + radius * math.sin(angle))
                if step:
                    path.lineTo(point)
                else:
                    path.moveTo(point)
            path.closeSubpath()
            fill = QLinearGradient(QPointF(-base, -base), QPointF(base, base))
            fill.setColorAt(0, to_color(colors[key]))
            fill.setColorAt(1, to_color(colors["b1"] if index else colors["b2"]))
            painter.setOpacity(alpha * dim)
            painter.fillPath(path, fill)
        painter.setOpacity(0.9 * dim)
        core = QRadialGradient(QPointF(-base * 0.3, -base * 0.35), base)
        core.setColorAt(0, to_color("#ffffff", 0.55))
        core.setColorAt(0.5, to_color("#ffffff", 0.0))
        painter.setBrush(core)
        painter.drawEllipse(QPointF(0, 0), base * 0.98, base * 0.98)
        painter.setOpacity(1.0)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if self.mode == "listen" and self._animated:  # Ringe laufen nach außen
            for index in range(3):
                progress = (t * 0.8 + index / 3) % 1
                painter.setPen(QPen(to_color(colors["b1"], (1 - progress) * min(1.0, 0.25 + self.level)), 1.5))
                radius = base * (1.1 + progress * 0.75 + self.level * 0.3)
                painter.drawEllipse(QPointF(0, 0), radius, radius)
        if self.mode == "busy":  # drei kreisende Bögen
            pen = QPen(to_color(colors["accent"], 0.9), 2.2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            radius = base * 1.32
            box = QRectF(-radius, -radius, 2 * radius, 2 * radius)
            for index in range(3):
                start = -math.degrees(self.spin + index * 2.09)
                painter.drawArc(box, round(start * 16), round(-57 * 16))


class StatePill(QWidget):
    """Zustand neben dem Namen: farbiger Punkt, der pulsiert, solange Nova etwas tut, und ein kurzes Wort."""

    def __init__(self, colors: dict):
        super().__init__()
        self.colors = colors
        self.state = "bereit"
        self.animated = True
        self.clock = 0.0
        self.label = QLabel(STATES["bereit"])
        box = QHBoxLayout(self)
        box.setContentsMargins(20, 2, 10, 2)
        box.addWidget(self.label)
        self._timer = QTimer(self, interval=FRAME_MS)
        self._timer.timeout.connect(self._tick)
        self._tint()

    def _tint(self) -> None:
        self.label.setStyleSheet(f"QLabel {{ color: {self.colors['muted']}; font-size: 12px; font-weight: 600; "
                                 "background: transparent; }")

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        self._tint()
        self.update()

    def set_state(self, state: str, text: str = "") -> None:
        self.state = state if state in STATES else "bereit"
        self.label.setText(text or STATES[self.state])
        (self._timer.start if self.state != "bereit" and self.animated and self.isVisible() else self._timer.stop)()
        self.update()

    def showEvent(self, event) -> None:
        self.set_state(self.state, self.label.text())
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self) -> None:
        self.clock += FRAME_MS / 1000
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(to_color(self.colors["line"]), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        color = self.colors[STATE_COLORS.get(self.state, "muted")]
        center = QPointF(11, rect.center().y())
        if self._timer.isActive():  # .pill[data-pulse] .dot
            progress = (self.clock / 1.3) % 1
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(to_color(color, 0.7 * (1 - progress)))
            painter.drawEllipse(center, 4.5 + 5 * progress, 4.5 + 5 * progress)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(to_color(color))
        painter.drawEllipse(center, 4.5, 4.5)


class OrbHeader(Glass):
    """Kopf des Panels: großer Orb, Name der Persona (Klick: andere Persona) und Zustand, rechts Neuer Chat,
    Einstellungen und Schließen."""
    new_chat = Signal()
    settings = Signal()
    closed = Signal()
    menu_toggled = Signal()

    def __init__(self, ctx, colors: dict, level_source=None, animated: bool = True):
        super().__init__(colors, radius=16)
        self.ctx = ctx
        self.classic = False
        # Schlank wie die alte Nova: eine Zeile mit Menü, kleinem Orb, Name, Zustand und den Knöpfen
        box = QHBoxLayout(self)
        box.setContentsMargins(4, 3, 4, 3)
        box.setSpacing(6)
        self.buttons = []
        self.menu = LineButton("menu", "Menü ausklappen", colors, 28)
        self.menu.clicked.connect(self.menu_toggled.emit)
        box.addWidget(self.menu, 0, Qt.AlignmentFlag.AlignVCenter)
        self.buttons.append(self.menu)
        self.orb = BigOrb(colors, level_source, animated, HEADER_ORB)
        box.addWidget(self.orb, 0, Qt.AlignmentFlag.AlignVCenter)
        self.title = QPushButton("Nova", objectName="NovaPersona")
        self.title.setFlat(True)
        self.title.setCursor(Qt.CursorShape.PointingHandCursor)
        self.title.setToolTip("Persönlichkeit wechseln")
        self.title.clicked.connect(self._persona_menu)
        box.addWidget(self.title, 0, Qt.AlignmentFlag.AlignVCenter)
        self.state = StatePill(colors)
        box.addWidget(self.state, 0, Qt.AlignmentFlag.AlignVCenter)
        box.addStretch(1)
        for kind, tip, signal in (("plus", "Neuer Chat", self.new_chat), ("settings", "Einstellungen", self.settings),
                                  ("close", "Schließen", self.closed)):
            button = LineButton(kind, tip, colors, 28)
            button.clicked.connect(signal.emit)
            box.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
            self.buttons.append(button)

    def set_menu_open(self, open_: bool) -> None:
        self.menu.set_active(False)
        self.menu.setToolTip("Menü einklappen" if open_ else "Menü ausklappen")

    def set_colors(self, colors: dict) -> None:
        super().set_colors(colors)
        self.orb.set_colors(colors)
        self.state.set_colors(colors)
        for button in self.buttons:
            button.set_colors(colors)
        self.show_persona()

    def set_animated(self, animated: bool) -> None:
        self.orb.set_animated(animated)
        self.state.animated = animated
        self.state.set_state(self.state.state, self.state.label.text())

    def set_state(self, state: str, text: str = "") -> None:
        self.state.set_state(state, text)
        self.orb.set_mode(ORB_MODES.get(state, "idle"))

    def show_persona(self) -> None:
        persona = self.ctx.nova.persona()
        name = persona.get("name") or "Nova"
        if self.classic:
            name = " ".join(name.upper())  # klassischer Look: gesperrt wie „N O V A“
        symbol = persona.get("symbol") or ""
        self.title.setText(f"{symbol} {name}" if symbol else name)
        own = persona.get("color")
        color = own if own and QColor(own).isValid() else self.colors["fg"]
        weight = 300 if self.classic else 700
        self.title.setStyleSheet(f"QPushButton#NovaPersona {{ background: transparent; border: none; padding: 0; "
                                 f"text-align: left; color: {color}; font-size: 16px; font-weight: {weight}; }}"
                                 f"QPushButton#NovaPersona:hover {{ color: {self.colors['accent']}; }}")

    def _persona_menu(self) -> None:
        nova = self.ctx.nova
        menu = QMenu(self)
        active = nova.persona()["id"]
        for persona in nova.personas():
            symbol = persona.get("symbol") or ""
            action = menu.addAction(f"{symbol} {persona['name']}" if symbol else persona["name"])
            action.setCheckable(True)
            action.setChecked(persona["id"] == active)
            action.triggered.connect(lambda _=False, pid=persona["id"]: nova.switch_persona(pid))
        menu.addSeparator()
        menu.addAction("Persönlichkeiten verwalten …", self._manage)
        menu.exec(self.title.mapToGlobal(self.title.rect().bottomLeft()))

    def _manage(self) -> None:
        panel = self.window()
        if hasattr(panel, "show_page"):
            panel.show_page("personas")
        else:
            self.ctx.open_settings_at("Persönlichkeit")
