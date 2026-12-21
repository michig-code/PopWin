"""Stimmen-Raster wie im CopilotPlus-Fenster (.vgrid, .vc, .play, .eq): alle Stimmen aller Anbieter als Karten.

Ein Klick auf die Karte wählt die Stimme, ohne etwas zu kosten. Der runde Knopf spielt die gespeicherte Hörprobe
(core/nova/voice/samples.py); fehlt sie, holt er sie („Probe holen“). Oben: Filter nach Anbieter und Suche.
"""
from __future__ import annotations

import hashlib
import math

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from core import i18n
from core.nova.voice import voices
from ui.nova import style
from ui.nova import widgets as w

ALL = "alle"
CARD_HEIGHT = 58
CARD_MIN_WIDTH = 138
PLAY = 24
GRID_HEIGHT = 330  # das Raster scrollt in sich, die Seite bleibt übersichtlich
TICK_MS = 50


def avatar_hue(name: str) -> int:
    """Jede Stimme hat ihre eigene Farbe, immer dieselbe."""
    return int(hashlib.md5(name.encode("utf-8")).hexdigest()[:4], 16) % 360


def matches(voice: voices.Voice, provider: str, query: str) -> bool:
    if provider != ALL and voice.provider != provider:
        return False
    query = query.strip().lower()
    if not query:
        return True
    haystack = " ".join((voice.title, voice.name, i18n.translate(voice.trait) if voice.trait else "",
                         voices.PROVIDERS.get(voice.provider, ""))).lower()
    return all(word in haystack for word in query.split())


class VoiceCard(QWidget):
    """Eine Stimme: Farbkreis, Name, wonach sie klingt, Abspielknopf. Zustände: aktiv, spielt, nimmt auf, ohne Probe."""
    chosen = Signal(object)
    play_clicked = Signal(object)

    def __init__(self, voice: voices.Voice, colors: dict):
        super().__init__()
        self.voice = voice
        self.colors = colors
        self.active = False
        self.playing = False
        self.recording = False
        self.has_sample = False
        self.usable = True
        self.phase = 0.0
        self._hover = False
        self._hover_play = False
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(CARD_HEIGHT)
        self.setMinimumWidth(CARD_MIN_WIDTH)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(f"{voice.title} ({voices.PROVIDERS.get(voice.provider, voice.provider)})")
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def sizeHint(self) -> QSize:
        return QSize(CARD_MIN_WIDTH + 20, CARD_HEIGHT)

    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        self.update()

    def set_state(self, active: bool, has_sample: bool, usable: bool, playing: bool, recording: bool) -> None:
        state = (bool(active), bool(has_sample), bool(usable), bool(playing), bool(recording))
        if state != (self.active, self.has_sample, self.usable, self.playing, self.recording):
            self.active, self.has_sample, self.usable, self.playing, self.recording = state
            self.setToolTip(self._tip())
            self.update()

    def _tip(self) -> str:
        if self.recording:
            return i18n.translate("Hörprobe wird aufgenommen …")
        if self.has_sample:
            return i18n.translate("Hörprobe anhören")
        if self.usable:
            return i18n.translate("Probe holen")
        return i18n.translate("Für diese Stimme fehlt der API-Key.")

    def animated(self) -> bool:
        return self.playing or self.recording

    def tick(self) -> None:
        self.phase += TICK_MS / 1000.0
        self.update()

    def play_rect(self) -> QRectF:
        return QRectF(self.width() - PLAY - 8, (self.height() - PLAY) / 2, PLAY, PLAY)

    # --- Maus ------------------------------------------------------------------------------
    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = self._hover_play = False
        self.update()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event) -> None:
        over = self.play_rect().adjusted(-4, -4, 4, 4).contains(event.position())
        if over != self._hover_play:
            self._hover_play = over
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            if self.play_rect().adjusted(-4, -4, 4, 4).contains(event.position()):
                self.play_clicked.emit(self.voice)
            else:
                self.chosen.emit(self.voice)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.chosen.emit(self.voice)
        elif event.key() == Qt.Key.Key_Space:
            self.play_clicked.emit(self.voice)
        else:
            super().keyPressEvent(event)

    # --- Zeichnen ----------------------------------------------------------------------------
    def paintEvent(self, _event) -> None:
        c = self.colors
        accent = QColor(c.get("accent", "#8b6cff"))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(rect, 16, 16)
        fill = w.qcolor(c.get("field", "rgba(255,255,255,0.06)"))
        if self.active:
            fill = QColor(accent.red(), accent.green(), accent.blue(), 34)
        elif self._hover:
            fill = QColor(accent.red(), accent.green(), accent.blue(), 22)
        painter.fillPath(path, fill)
        if self.active:
            painter.setPen(QPen(accent, 2))
        elif self._hover or self.hasFocus():
            painter.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 120), 1))
        else:
            painter.setPen(QPen(w.qcolor(c.get("line", "rgba(255,255,255,0.1)")), 1))
        painter.drawPath(path)

        # Farbkreis wie .av
        size = 28
        circle = QRectF(8, (self.height() - size) / 2, size, size)
        hue = avatar_hue(self.voice.key)
        base = QColor.fromHsl(hue, 150, 130 if c.get("light") else 120)
        glow = QRadialGradient(circle.center().x() - 6, circle.top() + 8, size)
        glow.setColorAt(0.0, base.lighter(150))
        glow.setColorAt(0.55, base)
        glow.setColorAt(1.0, base.darker(170))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(circle)
        painter.setPen(QColor(255, 255, 255, 230))
        initial = QFont(self.font())
        initial.setPixelSize(13)
        initial.setWeight(QFont.Weight.Bold)
        painter.setFont(initial)
        if self.playing:  # Pegel wie .eq, solange die Probe spielt
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 235))
            for index in range(4):
                height = 4 + 10 * (0.5 + 0.5 * math.sin(self.phase * 9 + index * 1.3))
                painter.drawRoundedRect(QRectF(circle.center().x() - 9.5 + index * 5, circle.center().y() + 6 - height, 3.5,
                                               height), 1.5, 1.5)
        else:
            painter.drawText(circle, Qt.AlignmentFlag.AlignCenter, self.voice.title[:1].upper())

        # Name, AKTIV, Zeile darunter
        play = self.play_rect()
        left = circle.right() + 7
        right = play.left() - 4
        name_font = QFont(self.font())
        name_font.setPixelSize(12)
        name_font.setWeight(QFont.Weight.DemiBold)
        small = QFont(self.font())
        small.setPixelSize(10)
        fg, muted = QColor(c.get("fg", "#eceef7")), QColor(c.get("muted", "#8d93ab"))
        pill_text = i18n.translate("AKTIV")
        pill_font = QFont(small)
        pill_font.setPixelSize(8)
        pill_font.setWeight(QFont.Weight.ExtraBold)
        pill_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.6)
        width = right - left
        metrics = QFontMetrics(name_font)
        name = metrics.elidedText(self.voice.title, Qt.TextElideMode.ElideRight, int(width))
        top = self.height() / 2 - 15
        painter.setFont(name_font)
        painter.setPen(fg)
        painter.drawText(QRectF(left, top, width, 17), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
        line_left = left
        if self.active:  # wie .vc.cur: kleines AKTIV vor der zweiten Zeile
            good = QColor(c.get("good", "#3ddc97"))
            pill = QRectF(left, top + 18.5, QFontMetrics(pill_font).horizontalAdvance(pill_text) + 10, 12)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(good.red(), good.green(), good.blue(), 60))
            painter.drawRoundedRect(pill, 6, 6)
            painter.setPen(good)
            painter.setFont(pill_font)
            painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, pill_text)
            line_left = pill.right() + 5
        if self.recording:
            line, tone = i18n.translate("nimmt auf …"), accent
        elif not self.has_sample and self.usable:
            line, tone = i18n.translate("Probe holen"), accent
        elif not self.usable:
            line, tone = i18n.translate("ohne Key"), muted
        else:
            trait = i18n.translate(self.voice.trait) if self.voice.trait else voices.PROVIDERS.get(self.voice.provider, "")
            line, tone = trait, muted
        painter.setFont(small)
        painter.setPen(tone)
        line = QFontMetrics(small).elidedText(line, Qt.TextElideMode.ElideRight, int(right - line_left))
        painter.drawText(QRectF(line_left, top + 17, right - line_left, 14),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, line)

        # Abspielknopf wie .play
        grow = 2 if self._hover_play and (self.usable or self.has_sample) else 0
        button = play.adjusted(-grow, -grow, grow, grow)
        painter.setPen(Qt.PenStyle.NoPen)
        if self.recording:
            painter.setBrush(fill.darker(110) if c.get("light") else fill.lighter(130))
            painter.drawEllipse(button)
            painter.setPen(QPen(w.qcolor(c.get("line", "rgba(255,255,255,0.1)")), 3))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            inner = button.adjusted(6, 6, -6, -6)
            painter.drawEllipse(inner)
            painter.setPen(QPen(accent, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(inner, int(-self.phase * 360 * 16 * 1.25) % (360 * 16), 90 * 16)
        else:
            enabled = self.has_sample or self.usable
            if self.has_sample:
                painter.setBrush(accent)
            else:
                painter.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 60 if enabled else 25))
            painter.drawEllipse(button)
            on = QColor(c.get("on", "#ffffff")) if self.has_sample else (accent if enabled else muted)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(on)
            center = button.center()
            if self.playing:
                painter.drawRoundedRect(QRectF(center.x() - 5, center.y() - 5, 10, 10), 2, 2)
            elif self.has_sample:
                triangle = QPainterPath()
                triangle.moveTo(center.x() - 4, center.y() - 6)
                triangle.lineTo(center.x() + 7, center.y())
                triangle.lineTo(center.x() - 4, center.y() + 6)
                triangle.closeSubpath()
                painter.drawPath(triangle)
            else:  # Probe holen: Pfeil nach unten
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(on, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                painter.drawLine(int(center.x()), int(center.y() - 6), int(center.x()), int(center.y() + 4))
                arrow = QPainterPath()
                arrow.moveTo(center.x() - 4, center.y())
                arrow.lineTo(center.x(), center.y() + 4)
                arrow.lineTo(center.x() + 4, center.y())
                painter.drawPath(arrow)
        painter.end()


class VoiceGrid(QWidget):
    """Alle Stimmen aller Anbieter. VoiceGrid(ctx); set_colors(farben), refresh()."""

    def __init__(self, ctx):
        super().__init__(objectName="NovaVoiceGrid")
        self.ctx = ctx
        self.nova = ctx.nova
        self.samples = getattr(getattr(self.nova, "voice", None), "samples", None)
        self.colors = style.palette(ctx)
        self.cards: list[VoiceCard] = []
        self.columns = 2
        provider, _name = voices.chosen(ctx.config.get("nova") or {})
        self.provider = provider if provider in voices.PROVIDERS else ALL
        self._timer = QTimer(self, interval=TICK_MS)
        self._timer.timeout.connect(self._tick)

        box = QVBoxLayout(self)
        box.setContentsMargins(0, 2, 0, 0)
        box.setSpacing(8)
        self.filter = w.Segment(self._filter_options(), self.provider, self.colors)
        self.filter.changed.connect(self._filtered)
        box.addWidget(self.filter)
        self.search = w.search_field("Stimme suchen …")
        self.search.textChanged.connect(lambda _text: self.refresh())
        box.addWidget(self.search)
        status = QHBoxLayout()
        status.setContentsMargins(2, 0, 0, 0)
        status.setSpacing(6)
        self.status = w.label("", "NovaMuted", wrap=True)
        status.addWidget(self.status, 1)
        self.status_button = w.button("Abbrechen", "chip", self._status_clicked)
        status.addWidget(self.status_button)
        self.status_row = QWidget()
        self.status_row.setLayout(status)
        box.addWidget(self.status_row)
        self.hint = w.label("", "NovaMuted", wrap=True)
        box.addWidget(self.hint)

        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.viewport().setAutoFillBackground(False)
        holder = QWidget(objectName="NovaPageBody")
        holder.setAutoFillBackground(False)
        self.grid = QGridLayout(holder)
        self.grid.setContentsMargins(0, 0, 4, 0)
        self.grid.setHorizontalSpacing(6)
        self.grid.setVerticalSpacing(6)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.area.setWidget(holder)
        box.addWidget(self.area)
        self.empty = w.label("Keine Stimme passt zur Suche.", "NovaMuted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.empty)

        if self.samples is not None:
            self.samples.changed.connect(lambda _key: self._update_states())
            self.samples.recording.connect(lambda _key: self._update_states())
            self.samples.playing.connect(lambda _key: self._update_states())
            self.samples.progress.connect(lambda _done, _total: self._show_status())
        changed = getattr(ctx.config, "changed", None)
        if changed is not None:
            changed.connect(self._config_changed)
        self.refresh()

    # --- Daten --------------------------------------------------------------------------------
    def all_voices(self) -> list[voices.Voice]:
        return self.samples.voices() if self.samples is not None else voices.all_voices()

    def _filter_options(self) -> list[tuple[str, str]]:
        present = {voice.provider for voice in self.all_voices()}
        return [(ALL, "Alle")] + [(key, name) for key, name in voices.PROVIDERS.items() if key in present]

    def active_key(self) -> str:
        return voices.voice_key(*voices.chosen(self.ctx.config.get("nova") or {}))

    def shown(self) -> list[voices.Voice]:
        query = self.search.text()
        return [voice for voice in self.all_voices() if matches(voice, self.provider, query)]

    # --- Aufbau ---------------------------------------------------------------------------------
    def set_colors(self, colors: dict) -> None:
        self.colors = colors
        self.filter.set_colors(colors)
        for card in self.cards:
            card.set_colors(colors)

    def refresh(self) -> None:
        for card in self.cards:
            card.hide()
            card.deleteLater()
        self.cards = []
        for voice in self.shown():
            card = VoiceCard(voice, self.colors)
            card.chosen.connect(self.choose)
            card.play_clicked.connect(self.play)
            self.cards.append(card)
        self._place()
        self._update_states()
        self._show_status()
        self._show_hint()

    def _place(self) -> None:
        while self.grid.count():
            self.grid.takeAt(0)
        for index, card in enumerate(self.cards):
            self.grid.addWidget(card, index // self.columns, index % self.columns)
        for column in range(3):
            self.grid.setColumnStretch(column, 1 if column < self.columns else 0)
        rows = math.ceil(len(self.cards) / self.columns) if self.cards else 0
        self.area.setFixedHeight(min(GRID_HEIGHT, rows * (CARD_HEIGHT + 6)))
        self.area.setVisible(bool(self.cards))
        self.empty.setVisible(not self.cards)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        columns = max(1, min(3, (self.width() - 4) // (CARD_MIN_WIDTH + 8)))
        if columns != self.columns:
            self.columns = columns
            self._place()

    def _update_states(self) -> None:
        active = self.active_key()
        samples = self.samples
        ready = samples.providers_ready() if samples is not None else set()
        playing = samples.now_playing if samples is not None else ""
        recording = samples.current if samples is not None else ""
        for card in self.cards:
            voice = card.voice
            card.set_state(voice.key == active, samples is not None and samples.has(voice), voice.provider in ready,
                           voice.key == playing, voice.key == recording)
        animate = any(card.animated() for card in self.cards)
        if animate and not self._timer.isActive():
            self._timer.start()
        elif not animate:
            self._timer.stop()
        self._show_status()

    def _tick(self) -> None:
        for card in self.cards:
            if card.animated():
                card.tick()

    def _show_status(self) -> None:
        samples = self.samples
        if samples is None:
            self.status_row.hide()
            return
        if samples.busy:
            self.status.setText(i18n.translate("Hörproben werden aufgenommen: noch {}").format(len(samples.missing())))
            self.status_button.setText(i18n.translate("Abbrechen"))
            self.status_row.show()
            return
        missing = len(samples.missing())
        if missing:
            self.status.setText(i18n.translate("{} Hörproben fehlen noch.").format(missing))
            self.status_button.setText(i18n.translate("Fehlende holen"))
            self.status_row.show()
        else:
            self.status_row.hide()

    def _show_hint(self) -> None:
        if self.provider in (ALL, voices.WINDOWS) or self.samples is None:
            self.hint.hide()
            return
        if self.provider in self.samples.providers_ready():
            self.hint.hide()
            return
        name = voices.PROVIDERS.get(self.provider, self.provider)
        self.hint.setText(i18n.translate("Für die {}-Stimmen fehlt noch der API-Key. Auswählen geht trotzdem; bis dahin "
                                         "liest eine andere Stimme vor.").format(name))
        self.hint.show()

    # --- Aktionen ---------------------------------------------------------------------------------
    def _filtered(self, provider: str) -> None:
        self.provider = provider
        self.refresh()

    def choose(self, voice: voices.Voice) -> None:
        """Nur auswählen: kostet nichts. Gilt ab der nächsten Antwort (und für die aktive Persona)."""
        config = self.ctx.config
        config.set("nova.voice_provider", voice.provider, notify=False)
        config.set("nova.voice", voice.name if voice.provider == voices.GEMINI else voice.key)  # Gemini wie früher ohne Präfix
        self._update_states()

    def play(self, voice: voices.Voice) -> None:
        samples = self.samples
        if samples is None:
            return
        if samples.has(voice) or samples.now_playing == voice.key:
            samples.play(voice)
        elif voices.usable(self.nova, voice.provider):
            samples.fetch(voice)
        self._update_states()

    def _status_clicked(self) -> None:
        samples = self.samples
        if samples is None:
            return
        if samples.busy:
            samples.cancel()
        else:
            samples.start()
        self._show_status()

    def _config_changed(self, key: str) -> None:
        if key in ("nova", "nova.voice", "nova.voice_provider", "nova.persona"):
            self._update_states()
