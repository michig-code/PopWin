"""Die Statusleiste unten im Nova-Panel, immer sichtbar: Modell, Mikrofon, Freigabe-Modus, Kosten heute und STOPP.

Modell ▾ setzt die erste Stelle der Modellkette (config nova.models bei Gemini, sonst ai.models.<anbieter>.nova).
Modus ▾ wählt Fragen, Bearbeiten erlaubt oder Auto (core/nova/permissions). STOPP erscheint nur, solange Nova arbeitet.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton

from core import ai_providers
from core.nova import permissions
from core.nova.providers import euro
from ui.nova.chat import Glass, _icon, to_color

MODEL_WIDTH = 110  # so viele Pixel darf der Modellname höchstens breit sein
MODE_SHORT = {permissions.ASK: "Fragen", permissions.EDITS: "Bearbeiten", permissions.AUTO: "Auto"}
GLOW_MS = 2400
FRAME_MS = 40


def chain_key(provider) -> str:
    """Wo die Modellkette von Nova für diesen Anbieter steht."""
    return "nova.models" if provider.api == "gemini" else f"ai.models.{provider.id}.nova"


def model_choices(config, provider) -> list[str]:
    """Die eigene Kette zuerst, danach die Vorschläge des Anbieters, ohne Doppelte."""
    chosen = ai_providers.models_for(config, provider, "nova")
    if provider.api == "gemini":
        from config.config_manager import DEFAULTS
        extra = DEFAULTS.get("nova", {}).get("models", "")
    else:
        extra = provider.nova
    seen = list(chosen)
    for model in (part.strip() for part in extra.split(",")):
        if model and model not in seen:
            seen.append(model)
    return seen


class StopButton(QPushButton):
    """■ STOPP: rot, mit einem Glühen, das langsam an- und abschwillt (.btn.stop)."""

    def __init__(self, colors: dict):
        super().__init__("STOPP")
        self.colors = colors
        self.animated = True
        self.clock = 0.0
        self.setToolTip("Nova sofort anhalten")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # Eigene Schrift, die kein Stil (etwa ein Classic-Theme) vergrößern kann: Der Knopf hat eine feste Breite.
        self.label_font = QFont(self.font())
        self.label_font.setPixelSize(12)
        self.label_font.setBold(True)
        self.label_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.6)
        self.setFixedSize(QFontMetrics(self.label_font).horizontalAdvance(self.text()) + 46, 32)
        self._timer = QTimer(self, interval=FRAME_MS)
        self._timer.timeout.connect(self._tick)

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def showEvent(self, event) -> None:
        self.setFixedWidth(QFontMetrics(self.label_font).horizontalAdvance(self.text()) + 46)  # auch übersetzt
        if self.animated:
            self._timer.start()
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
        bad = self.colors["bad"]
        rect = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        pulse = 0.5 - 0.5 * math.cos(self.clock / (GLOW_MS / 1000) * math.tau) if self.animated else 0.4
        for spread in (4, 3, 2, 1):  # das Glühen
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(to_color(bad, 0.09 * pulse * (5 - spread) / 2))
            glow = rect.adjusted(-spread, -spread, spread, spread)
            painter.drawRoundedRect(glow, glow.height() / 2, glow.height() / 2)
        shape = QPainterPath()
        shape.addRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        fill = to_color(bad)
        if self.underMouse():
            fill = fill.lighter(112)
        if self.isDown():
            fill = fill.darker(112)
        painter.fillPath(shape, fill)
        painter.save()
        painter.translate(rect.left() + 15, rect.center().y())
        pen = QPen(to_color("#ffffff"), 1.5)
        painter.setPen(pen)
        _icon(painter, "stop", 20)
        painter.restore()
        painter.setPen(to_color("#ffffff"))
        painter.setFont(self.label_font)
        painter.drawText(rect.adjusted(24, 0, -8, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)


class StatusBar(Glass):
    """Signal stopped(): STOPP wurde gedrückt (ctx.nova.abort() ist schon aufgerufen)."""
    stopped = Signal()

    def __init__(self, ctx, colors: dict):
        super().__init__(colors, radius=20)
        self.ctx = ctx
        self.nova = ctx.nova
        self.setObjectName("NovaStatusBar")
        box = QHBoxLayout(self)
        box.setContentsMargins(8, 4, 6, 4)
        box.setSpacing(5)
        self.model = self._chip("Modell wählen")
        self.model.clicked.connect(self._model_menu)
        box.addWidget(self.model)
        self.voice = getattr(self.nova, "voice", None)
        self.mic = self._chip("Mikrofon an oder aus")
        self.mic.clicked.connect(self._toggle_mic)
        box.addWidget(self.mic)
        self.mode = self._chip("Freigabe-Modus: was Nova ohne Nachfrage darf")
        self.mode.clicked.connect(self._mode_menu)
        box.addWidget(self.mode)
        box.addStretch(1)
        self.cost = QLabel()
        self.cost.setToolTip("Geschätzte Kosten heute")
        box.addWidget(self.cost)
        self.stop = StopButton(colors)
        self.stop.clicked.connect(self._stop)
        self.stop.hide()
        box.addWidget(self.stop)
        # Modell, Mikrofon und Modus stehen in den Einstellungen (Nova → Chat → Arbeiten); hier bleiben STOPP und Kosten
        has_mic = False
        for chip in (self.model, self.mic, self.mode):
            chip.setVisible(False)
        if has_mic and hasattr(self.voice, "mic_changed"):
            self.voice.mic_changed.connect(lambda _on: self.show_mic())
        self.nova.mode_changed.connect(lambda _mode: self.show_mode())
        self.nova.cost_changed.connect(self.show_cost)
        self.nova.busy_changed.connect(self.set_busy)
        ctx.config.changed.connect(self._on_config)
        self.set_colors(colors)
        self.refresh()

    def _chip(self, tooltip: str) -> QPushButton:
        chip = QPushButton(objectName="NovaChip")
        chip.setToolTip(tooltip)
        chip.setCursor(Qt.CursorShape.PointingHandCursor)
        chip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return chip

    def set_colors(self, colors: dict) -> None:
        super().set_colors(colors)
        self.stop.set_colors(colors)
        accent = colors["accent"]
        self.setStyleSheet(
            f"QPushButton#NovaChip {{ background: transparent; border: 1px solid {colors['line']}; border-radius: 10px; "
            f"padding: 3px 8px; min-height: 18px; color: {colors['fg']}; font-size: 12px; font-weight: 500; }}"
            f"QPushButton#NovaChip:hover {{ background: {_rgba(accent, 0.14)}; border-color: {_rgba(accent, 0.55)}; }}"
            f"QPushButton#NovaChip[warn=\"true\"] {{ color: {colors['warn']}; border-color: {_rgba(colors['warn'], 0.55)}; }}"
            f"QPushButton#NovaChip[off=\"true\"] {{ color: {colors['muted']}; }}"
            f"QLabel {{ color: {colors['muted']}; font-size: 12px; background: transparent; padding: 0 4px; }}")

    def set_animated(self, animated: bool) -> None:
        self.stop.animated = animated

    def refresh(self) -> None:
        self.show_model()
        self.show_mic()
        self.show_mode()
        self.show_cost(self.nova.cost_today())
        self.set_busy(self.nova.busy)

    def _on_config(self, key: str) -> None:
        if key.startswith(("nova.models", "ai.")):
            self.show_model()
        elif key == "nova.approval_mode":
            self.show_mode()

    # --- Modell ---------------------------------------------------------------------------
    def show_model(self) -> None:
        provider = self.nova.provider()
        chain = ai_providers.models_for(self.ctx.config, provider, "nova")
        name = chain[0] if chain else provider.name
        self.model_name = name
        self.model.setText(self.model.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, MODEL_WIDTH) + "  ▾")
        self._fit_model()
        self.model.setToolTip(f"{provider.name}: {', '.join(chain)}" if chain else provider.name)

    def _model_menu(self) -> None:
        config = self.ctx.config
        provider = self.nova.provider()
        chain = ai_providers.models_for(config, provider, "nova")
        menu = QMenu(self)
        menu.addSection(provider.name)
        for model in model_choices(config, provider):
            action = menu.addAction(model)
            action.setCheckable(True)
            action.setChecked(bool(chain) and chain[0] == model)
            action.triggered.connect(lambda _=False, model=model: self.choose_model(model))
        others = menu.addMenu("Anbieter")
        for pid, name in ai_providers.names().items():
            action = others.addAction(name)
            action.setCheckable(True)
            action.setChecked(pid == provider.id)
            action.triggered.connect(lambda _=False, pid=pid: config.set("ai.nova_provider", pid))
        menu.addSeparator()
        menu.addAction("KI und Modelle …", lambda: self.ctx.open_settings_at("Nova"))
        menu.exec(self.model.mapToGlobal(self.model.rect().topLeft()) - _above(menu))

    def choose_model(self, model: str) -> None:
        """Das gewählte Modell kommt an die erste Stelle, die anderen bleiben als Rückfall dahinter."""
        provider = self.nova.provider()
        chain = ai_providers.models_for(self.ctx.config, provider, "nova")
        self.ctx.config.set(chain_key(provider), ",".join([model, *[other for other in chain if other != model]]))
        self.show_model()

    # --- Mikrofon ---------------------------------------------------------------------------
    def show_mic(self) -> None:
        if not self.mic.isVisibleTo(self) and not (self.voice is not None and hasattr(self.voice, "mic_enabled")):
            return
        on = bool(self.voice.mic_enabled())
        self.mic.setText("🎤 an" if on else "🎤 aus")
        self.mic.setProperty("off", not on)
        self.mic.style().unpolish(self.mic)
        self.mic.style().polish(self.mic)

    def _toggle_mic(self) -> None:
        self.voice.set_mic_enabled(not self.voice.mic_enabled())
        self.show_mic()

    # --- Modus -------------------------------------------------------------------------------
    def show_mode(self) -> None:
        mode = self.nova.mode()
        self.mode.setText(f"{MODE_SHORT.get(mode, mode)}  ▾")
        self.mode.setToolTip(f"Modus: {permissions.MODE_NAMES[mode]}\n{permissions.MODE_HINTS[mode]}")
        self.mode.setProperty("warn", mode == permissions.AUTO)
        self.mode.style().unpolish(self.mode)
        self.mode.style().polish(self.mode)

    def _mode_menu(self) -> None:
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        current = self.nova.mode()
        for mode in permissions.MODES:
            action = menu.addAction(permissions.MODE_NAMES[mode])
            action.setCheckable(True)
            action.setChecked(mode == current)
            action.setToolTip(permissions.MODE_HINTS[mode])
            action.triggered.connect(lambda _=False, mode=mode: self.nova.set_mode(mode))
        menu.addSeparator()
        menu.addAction("Werkzeuge und Rechte …", self._open_tools)
        menu.exec(self.mode.mapToGlobal(self.mode.rect().topLeft()) - _above(menu))

    def _open_tools(self) -> None:
        panel = self.window()
        if hasattr(panel, "show_page"):
            panel.show_page("tools")

    # --- Kosten und STOPP ----------------------------------------------------------------------
    def show_cost(self, amount: float) -> None:
        self.cost_text = euro(amount)
        self.cost.setText(self.cost_text if self.stop.isVisibleTo(self) else f"{self.cost_text} heute")
        self._fit_model()

    def set_busy(self, busy: bool) -> None:
        self.stop.setVisible(bool(busy))
        self.setVisible(bool(busy))  # schlank: die Leiste gibt es nur, solange Nova arbeitet (STOPP)
        self.show_cost(self.nova.cost_today())  # neben STOPP nur der Betrag, „heute“ steht im Tooltip

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_model()

    def _fit_model(self) -> None:
        """Der Modellname bekommt, was in der Leiste übrig bleibt (mit STOPP ist es weniger)."""
        if not getattr(self, "model_name", ""):
            return
        box = self.layout()
        margins = box.contentsMargins()
        shown = [widget for widget in (self.mic, self.mode, self.cost, self.stop) if widget.isVisibleTo(self)]
        others = sum(max(widget.sizeHint().width(), widget.minimumWidth()) + box.spacing() for widget in shown)
        chrome = self.model.sizeHint().width() - self.model.fontMetrics().horizontalAdvance(self.model.text())
        room = self.width() - margins.left() - margins.right() - others - chrome - box.spacing() - 6
        room = max(40, min(MODEL_WIDTH, room))
        text = self.model.fontMetrics().elidedText(self.model_name, Qt.TextElideMode.ElideMiddle, room) + "  ▾"
        if text != self.model.text():
            self.model.setText(text)

    def _stop(self) -> None:
        self.nova.abort()
        self.stopped.emit()


def _rgba(color: str, alpha: float) -> str:
    c = to_color(color)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha:.3f})"


def _above(menu: QMenu):
    """Menüs der Statusleiste öffnen nach oben, sie sitzt ganz unten am Bildschirm."""
    return QPoint(0, menu.sizeHint().height() + 4)
