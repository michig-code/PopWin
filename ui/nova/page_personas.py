"""Bereich 🎭 Personas und Look: wer antwortet (Name, Charakter, Symbol, Farbe), mit welcher Stimme und in welchem Look
(PopWin-Theme oder eines der Classic-Themes, Akzentfarbe). Jede Änderung wirkt sofort."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QColorDialog, QGridLayout, QHBoxLayout, QLineEdit,
                               QPlainTextEdit, QToolButton, QVBoxLayout, QWidget)

from core import i18n, nova_brain
from core.taskbar_folders import COLORS, SYMBOLS
from core.theme_manager import NOVA_CLASSICS
from ui.nova import style
from ui.nova import widgets as w

POPWIN = "popwin"
LOOK_NAMES = {POPWIN: "PopWin", "nacht": "Nacht", "ozean": "Ozean", "neon": "Neon", "amber": "Amber", "sakura": "Sakura",
              "hell": "Hell"}


class _LookConfig:
    """Config, die für `nova.look` immer „popwin“ sagt: So zeigt die PopWin-Kachel ihre echten Farben."""

    def __init__(self, config):
        self._config = config

    def get(self, key, default=None):
        return POPWIN if key == "nova.look" else self._config.get(key, default)


class _PopwinCtx:
    def __init__(self, ctx):
        self._ctx = ctx
        self.config = _LookConfig(ctx.config)

    def __getattr__(self, name):
        return getattr(self._ctx, name)


def look_colors(ctx, key: str) -> dict:
    """bg, fg, b1, b2, b3 für eine Kachel."""
    if key in NOVA_CLASSICS:
        return dict(NOVA_CLASSICS[key])
    return style.palette(_PopwinCtx(ctx))


def persona_line(persona: dict) -> str:
    if not persona.get("id"):
        return i18n.translate("Eingebaut")
    text = " ".join((persona.get("text") or "").split())
    return text or i18n.translate("Noch ohne Charakter")


# --- Bausteine ----------------------------------------------------------------------------------------
class Avatar(QWidget):
    """Runder Punkt in der Persona-Farbe mit Symbol oder Anfangsbuchstaben."""

    def __init__(self, persona: dict, size: int = 34):
        super().__init__()
        self.persona = persona
        self.colors: dict = {}
        self.setFixedSize(size, size)

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        own = self.persona.get("color") or ""
        color = QColor(own) if own and QColor(own).isValid() else w.qcolor(self.colors.get("accent", "#8b6cff"))
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        fill = QColor(color)
        fill.setAlphaF(0.28)
        painter.setPen(QPen(color, 1.4))
        painter.setBrush(fill)
        painter.drawEllipse(rect)
        glyph = self.persona.get("symbol") or (self.persona.get("name") or "?")[:1].upper()
        font = painter.font()
        font.setPixelSize(int(self.height() * 0.42))
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(w.qcolor(self.colors.get("fg", "#ffffff")))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, glyph)


class PersonaCard(w.Card):
    """Persona in der Liste: Klick wechselt zu ihr, Stift öffnet den Editor."""
    edit_wanted = Signal(str)

    def __init__(self, persona: dict, active: bool):
        super().__init__(clickable=True)
        self.persona_id = persona["id"]
        self.set_active(active)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(Avatar(persona))
        texts = QVBoxLayout()
        texts.setSpacing(1)
        texts.addWidget(w.ElidedLabel(persona.get("name") or nova_brain.NOVA_NAME, "NovaTitle"))
        texts.addWidget(w.ElidedLabel(persona_line(persona), "NovaMuted", tooltip=False))
        row.addLayout(texts, 1)
        if active:
            row.addWidget(w.badge("aktiv", "accent"), 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(w.icon_button("✎", "Bearbeiten", lambda: self.edit_wanted.emit(self.persona_id)), 0,
                      Qt.AlignmentFlag.AlignVCenter)
        self.box.setContentsMargins(10, 8, 6, 8)
        self.box.addLayout(row)


class ThemeTile(QAbstractButton):
    """Kachel wie .sw: Hintergrund des Themes, drei Farbpunkte, Name; hebt sich beim Darüberfahren mit Feder."""

    def __init__(self, key: str, look: dict):
        super().__init__()
        self.key = key
        self.look = look
        self.colors: dict = {}
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setFixedHeight(68)
        self.setMinimumWidth(80)
        self.setToolTip(LOOK_NAMES.get(key, key))
        self.setAccessibleName(i18n.translate(LOOK_NAMES.get(key, key)))
        self._lift = 0.0
        self._anim = QVariantAnimation(self, duration=w.SPRING_MS, easingCurve=w.SPRING)
        self._anim.valueChanged.connect(self._lifted)

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def set_look(self, look: dict) -> None:
        self.look = look
        self.update()

    def _lifted(self, value) -> None:
        self._lift = float(value)
        self.update()

    def _hover(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._lift)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self._hover(True)

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._hover(False)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        tile = QRectF(self.rect()).adjusted(3, 4 - 3 * self._lift, -3, -2 - 3 * self._lift)
        accent = w.qcolor(self.colors.get("accent", "#8b6cff"))
        if self.isChecked():
            for spread, alpha in ((4, 0.10), (2, 0.20)):
                glow = QColor(accent)
                glow.setAlphaF(alpha)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(glow)
                painter.drawRoundedRect(tile.adjusted(-spread, -spread, spread, spread), 16 + spread, 16 + spread)
        painter.setBrush(QColor(self.look.get("bg", "#0b0d14")))
        edge = accent if self.isChecked() else w.qcolor(self.colors.get("line", "#444444"))
        painter.setPen(QPen(edge, 2 if self.isChecked() else 1))
        painter.drawRoundedRect(tile, 16, 16)
        for index, key in enumerate(("b1", "b2", "b3")):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.look.get(key, "#888888")))
            painter.drawEllipse(QRectF(tile.left() + 9 + 17 * index, tile.top() + 9, 13, 13))
        font = painter.font()
        font.setPixelSize(11)
        font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(QColor(self.look.get("fg", "#eceef7")))
        painter.drawText(tile.adjusted(9, 0, -6, -6), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom,
                         i18n.translate(LOOK_NAMES.get(self.key, self.key)))
        if self.hasFocus():
            painter.setPen(QPen(accent, 1, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(tile.adjusted(2, 2, -2, -2), 14, 14)


class PersonaEditor(w.Card):
    """Name, Symbol, Farbe und Charakter einer Persona. Speichert wie die Einstellungen (nova.personas)."""
    closed = Signal()

    def __init__(self, page: "PersonasPage"):
        super().__init__()
        self.page = page
        self.persona_id = ""
        self.set_active(True)
        self.box.setContentsMargins(12, 10, 10, 12)
        self.box.setSpacing(6)
        head = QHBoxLayout()
        self.title = w.section("Bearbeiten")
        head.addWidget(self.title, 1)
        self.duplicate = w.icon_button("⧉", "Duplizieren", self._duplicate)
        self.delete = w.icon_button("🗑", "Löschen", self._delete, bad=True)
        head.addWidget(self.duplicate)
        head.addWidget(self.delete)
        self.box.addLayout(head)
        self.name = QLineEdit()
        self.name.setMaxLength(40)
        self.name.setPlaceholderText("Name")
        self.box.addWidget(self.name)
        self.name_hint = w.label("Nova heißt Nova. Für einen anderen Namen leg eine eigene Persona an.", "NovaMuted", wrap=True)
        self.box.addWidget(self.name_hint)

        self.box.addWidget(w.label("Symbol", "NovaSub"))
        symbols = QGridLayout()
        symbols.setSpacing(2)
        self.symbol_group = QButtonGroup(self)
        self.symbol_buttons: dict[str, QToolButton] = {}
        for index, symbol in enumerate(("",) + SYMBOLS):
            item = w.icon_button(symbol or "–", "Keins" if not symbol else symbol)
            item.setCheckable(True)
            item.setFixedSize(30, 28)
            item.toggled.connect(lambda on, item=item: w.set_flag(item, "on", bool(on)))
            self.symbol_group.addButton(item)
            self.symbol_buttons[symbol] = item
            symbols.addWidget(item, index // 7, index % 7)
        symbols.setColumnStretch(7, 1)
        self.box.addLayout(symbols)

        self.box.addWidget(w.label("Farbe", "NovaSub"))
        colors = QHBoxLayout()
        colors.setSpacing(0)
        self.color_group = QButtonGroup(self)
        self.color_dots: dict[str, w.Dot] = {}
        for color in ("",) + COLORS:
            dot = w.Dot(color, "Wie das Theme" if not color else color)
            self.color_group.addButton(dot)
            self.color_dots[color] = dot
            colors.addWidget(dot)
        self.own_dot = w.Dot("#ffffff", "Eigene Farbe …")
        self.own_dot.setCheckable(True)
        self.own_dot.clicked.connect(self._own_color)
        self.color_group.addButton(self.own_dot)
        colors.addWidget(self.own_dot)
        colors.addStretch(1)
        self.box.addLayout(colors)
        self.own_color = ""

        texts = QHBoxLayout()
        texts.addWidget(w.label("Charakter", "NovaSub"), 1)
        self.reset = w.button("Standard", "chip", self._reset_text)
        texts.addWidget(self.reset)
        self.box.addLayout(texts)
        self.text = QPlainTextEdit()
        self.text.setFixedHeight(120)
        self.text.setPlaceholderText("Wer ist sie oder er, wie spricht sie, was ist ihr wichtig …")
        self.box.addWidget(self.text)
        self.confirm = w.label("", "NovaMuted", wrap=True)
        self.confirm.hide()
        self.box.addWidget(self.confirm)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 4, 0, 0)
        buttons.addStretch(1)
        self.cancel = w.button("Abbrechen", "", self.close_editor)
        self.save_button = w.button("Speichern", "go", self.save)
        buttons.addWidget(self.cancel)
        buttons.addWidget(self.save_button)
        self.box.addLayout(buttons)
        self._deleting = False

    def open(self, persona: dict) -> None:
        self.persona_id = persona["id"]
        own = bool(self.persona_id)
        w.set_section_text(self.title, i18n.translate("Bearbeiten") + " · " + (persona.get("name") or ""))
        self.name.setText(persona.get("name", ""))
        self.name.setEnabled(own)
        self.name_hint.setVisible(not own)
        symbol = persona.get("symbol") or ""
        (self.symbol_buttons.get(symbol) or self.symbol_buttons[""]).setChecked(True)
        color = persona.get("color") or ""
        self.own_color = color if color and color not in self.color_dots else ""
        self._show_own_dot()
        (self.color_dots.get(color) or (self.own_dot if self.own_color else self.color_dots[""])).setChecked(True)
        self.text.setPlainText(persona.get("text", "") if own else nova_brain.load_persona())
        self.reset.setVisible(not own and nova_brain.is_custom_persona())
        self.delete.setVisible(own)
        self._cancel_delete()
        self.show()

    def _show_own_dot(self) -> None:
        self.own_dot.color = self.own_color or ""
        self.own_dot.setToolTip(self.own_color or i18n.translate("Eigene Farbe …"))
        self.own_dot.update()

    def _own_color(self) -> None:
        start = QColor(self.own_color or self.page.colors["accent"])
        chosen = QColorDialog.getColor(start, self, i18n.translate("Farbe wählen"))
        if chosen.isValid():
            self.own_color = chosen.name()
            self._show_own_dot()
            self.own_dot.setChecked(True)

    def chosen_symbol(self) -> str:
        return next((symbol for symbol, item in self.symbol_buttons.items() if item.isChecked()), "")

    def chosen_color(self) -> str:
        if self.own_dot.isChecked():
            return self.own_color
        return next((color for color, dot in self.color_dots.items() if dot.isChecked()), "")

    def _reset_text(self) -> None:
        self.text.setPlainText(nova_brain.default_persona())

    def save(self) -> None:
        config = self.page.ctx.config
        settings = config.get("nova")
        symbol, color = self.chosen_symbol(), self.chosen_color()
        if self.persona_id:
            personas = [dict(p) for p in settings.get("personas") or []]
            for persona in personas:
                if persona["id"] == self.persona_id:
                    persona.update(symbol=symbol, color=color, name=self.name.text().strip() or persona["name"],
                                   text=self.text.toPlainText().strip())
            config.set("nova.personas", personas)
        else:
            text = self.text.toPlainText().strip()
            if text != nova_brain.load_persona():
                nova_brain.save_custom_persona(text)
            config.set("nova.nova_symbol", symbol)
            config.set("nova.nova_color", color)
        self.page.announce()
        self.close_editor()

    def _duplicate(self) -> None:
        persona = next((p for p in self.page.ctx.nova.personas() if p["id"] == self.persona_id), None)
        if persona is not None:
            self.page.new_persona(persona)

    def _delete(self) -> None:
        if not self.persona_id:
            return  # Nova bleibt immer
        if not self._deleting:
            self._deleting = True
            self.confirm.setText(i18n.translate("„{}“ löschen? Noch einmal tippen.").replace("{}", self.name.text()))
            self.confirm.show()
            self.set_danger(True)
            return
        self.page.delete_persona(self.persona_id)
        self.close_editor()

    def _cancel_delete(self) -> None:
        self._deleting = False
        self.confirm.hide()
        self.set_danger(False)

    def close_editor(self) -> None:
        self._cancel_delete()
        self.hide()
        self.persona_id = ""
        self.closed.emit()


# --- Bereich ------------------------------------------------------------------------------------------
class PersonasPage(w.Page):
    """Personas (wechseln, anlegen, bearbeiten, löschen), Stimme und Look (Theme-Kacheln, Akzentfarbe)."""

    def __init__(self, ctx):
        super().__init__(ctx)
        self.nova = ctx.nova
        head = QHBoxLayout()
        head.addWidget(w.section("Personas"), 1)
        head.addWidget(w.button("+ Neue Persona", "chip", self.new_persona))
        self.body.addLayout(head)
        self.list = QVBoxLayout()
        self.list.setSpacing(6)
        self.list.setContentsMargins(0, 4, 0, 0)
        self.body.addLayout(self.list)
        self.editor = PersonaEditor(self)
        self.editor.hide()
        self.body.addWidget(self.editor)
        self.cards: list[PersonaCard] = []

        self.body.addWidget(self._gap(w.section("Stimme")))
        try:
            from ui.nova.voice_grid import VoiceGrid
        except ImportError:
            self.voice = w.label("Stimmen folgen.", "NovaMuted", wrap=True)
        else:
            self.voice = VoiceGrid(ctx)
        self.body.addWidget(self.voice)

        self.body.addWidget(self._gap(w.section("Look")))
        tiles = QGridLayout()
        tiles.setSpacing(6)
        self.tile_group = QButtonGroup(self)
        self.tiles: dict[str, ThemeTile] = {}
        for index, key in enumerate((POPWIN,) + tuple(NOVA_CLASSICS)):
            tile = ThemeTile(key, look_colors(ctx, key))
            tile.clicked.connect(lambda _checked=False, key=key: self.set_look(key))
            self.tile_group.addButton(tile)
            self.tiles[key] = tile
            tiles.addWidget(tile, index // 3, index % 3)
        self.body.addLayout(tiles)

        accent = QHBoxLayout()
        accent.setSpacing(6)
        self.accent_dot = w.Dot("", "Akzentfarbe", 20)
        self.accent_dot.setCheckable(False)
        self.accent_dot.clicked.connect(self.choose_accent)
        accent.addWidget(self.accent_dot)
        self.accent_button = w.button("Ändern …", "", self.choose_accent)
        accent.addWidget(self.accent_button)
        self.accent_reset = w.button("Wie das Theme", "", lambda: self.set_accent(""))
        accent.addWidget(self.accent_reset)
        accent_box = QWidget()
        accent_box.setLayout(accent)
        self.accent_line = w.Line("Akzentfarbe", accent_box)
        self.accent_line.setContentsMargins(0, 8, 0, 0)
        self.body.addWidget(self.accent_line)

        self.finish()
        self.refresh()
        self.nova.persona_changed.connect(self.later)
        ctx.config.changed.connect(self._config_changed)
        theme_changed = getattr(getattr(ctx, "theme", None), "changed", None)
        if theme_changed is not None:
            theme_changed.connect(self.later)

    @staticmethod
    def _gap(widget):
        widget.setContentsMargins(0, 16, 0, 2)
        return widget

    def _config_changed(self, key: str) -> None:
        if key == "nova" or key in ("nova.personas", "nova.persona", "nova.look", "nova.nova_color", "nova.nova_symbol"):
            self.later()

    def refresh(self) -> None:
        w.clear_layout(self.list)
        self.cards = []
        personas = self.nova.personas()
        active = self.nova.persona()
        for persona in personas:
            card = PersonaCard(persona, persona["id"] == active["id"])
            card.clicked.connect(lambda persona_id=persona["id"]: self.switch(persona_id))
            card.edit_wanted.connect(self.edit)
            self.list.addWidget(self.dress(card))
            self.cards.append(card)
        if self.editor.isVisibleTo(self) and not any(p["id"] == self.editor.persona_id for p in personas):
            self.editor.close_editor()
        if callable(getattr(self.voice, "refresh", None)):
            self.voice.refresh()
        look = style.look(self.ctx) or POPWIN
        for key, tile in self.tiles.items():
            tile.set_look(look_colors(self.ctx, key))
            tile.setChecked(key == look)
        own = active.get("color") or ""
        classic = look != POPWIN
        self.accent_dot.color = self.colors["accent"]
        self.accent_dot.update()
        self.accent_reset.setVisible(bool(own) and not classic)
        for item in (self.accent_dot, self.accent_button):
            item.setEnabled(not classic)
        name = active.get("name") or nova_brain.NOVA_NAME
        self.accent_line.set_hint("Classic-Themes bringen ihre eigenen Farben mit." if classic else
                                  i18n.translate("Farbe von {}.").replace("{}", name))

    def set_colors(self, colors: dict) -> None:
        super().set_colors(colors)
        if hasattr(self, "accent_dot"):
            self.accent_dot.color = colors["accent"]
            self.accent_dot.update()

    # --- Personas -------------------------------------------------------------------------------
    def switch(self, persona_id: str) -> None:
        if persona_id != self.nova.persona()["id"]:
            self.nova.switch_persona(persona_id)
        self.refresh()

    def edit(self, persona_id: str) -> None:
        persona = next((p for p in self.nova.personas() if p["id"] == persona_id), None)
        if persona is not None:
            self.editor.open(persona)
            self.dress(self.editor)
            self.area.ensureWidgetVisible(self.editor)
            if persona_id:
                self.editor.name.setFocus()

    def new_persona(self, base: dict | None = None) -> None:
        config = self.ctx.config
        personas = list(config.get("nova.personas") or [])
        persona = nova_brain.new_persona(i18n.translate("Neue Persönlichkeit"), personas)
        if base:
            persona.update({key: value for key, value in base.items() if key != "id"}, name=f"{base['name']} 2")
        config.set("nova.personas", personas + [persona])
        self.refresh()
        self.edit(persona["id"])
        self.editor.name.selectAll()

    def delete_persona(self, persona_id: str) -> None:
        if not persona_id:
            return
        if self.nova.persona()["id"] == persona_id:
            self.nova.switch_persona("")
        personas = [p for p in self.ctx.config.get("nova.personas") or [] if p.get("id") != persona_id]
        self.ctx.config.set("nova.personas", personas)
        self.announce()

    def announce(self) -> None:
        """Name, Farbe und Symbol oben im Panel gleich anpassen."""
        self.nova.persona_changed.emit()

    # --- Look -----------------------------------------------------------------------------------
    def set_look(self, key: str) -> None:
        if (self.ctx.config.get("nova.look") or POPWIN) != key:
            self.ctx.config.set("nova.look", key)
        self.refresh()

    def choose_accent(self) -> None:
        start = QColor(self.colors["accent"])
        chosen = QColorDialog.getColor(start, self, i18n.translate("Akzentfarbe wählen"))
        if chosen.isValid():
            self.set_accent(chosen.name())

    def set_accent(self, color: str) -> None:
        """Farbe der aktiven Persona: bei Nova selbst nova.nova_color, sonst ihr Feld in nova.personas."""
        config = self.ctx.config
        active = self.nova.persona()
        if not active["id"]:
            config.set("nova.nova_color", color)
        else:
            personas = [dict(p) for p in config.get("nova.personas") or []]
            for persona in personas:
                if persona.get("id") == active["id"]:
                    persona["color"] = color
            config.set("nova.personas", personas)
        self.announce()
