"""Musik-Verlauf als Ansicht: Kurzstatistik und die zuletzt gehörten Songs. Wird von der Player-Karte und vom Widget
„Musik-Verlauf“ benutzt. Geladen wird nur beim Öffnen, beim Wechsel des Zeitraums und wenn ein Song gespeichert wurde."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from core import i18n, music_history

PERIODS = (("today", "Heute"), ("week", "Woche"), ("month", "Monat"))
MAX_ROWS = 60  # mehr Zeilen braucht keine Liste; hält den Aufbau kurz



def clear_layout(layout) -> None:
    """Leert ein Layout samt verschachtelter Zeilen-Layouts; sonst blieben deren Labels sichtbar liegen."""
    while layout.count():
        item = layout.takeAt(0)
        if item.widget() is not None:
            item.widget().deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())
            item.layout().deleteLater()

class ElidedLabel(QLabel):
    """Einzeiliger Text, der hinten mit „…“ abgekürzt wird, statt das Layout zu weiten."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def minimumSizeHint(self):
        size = super().minimumSizeHint()
        size.setWidth(0)
        return size

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setFont(self.font())
        painter.setPen(self.palette().color(self.foregroundRole()))
        text = QFontMetrics(self.font()).elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width())
        painter.drawText(self.rect(), int(self.alignment()), text)
        painter.end()


def stats_line(info: dict) -> str:
    """„42 Min. · 11 Songs · Top: Künstler“; leer, wenn nichts gehört wurde."""
    if not info["plays"]:
        return ""
    parts = [i18n.translate("{} Min.").replace("{}", str(info["minutes"])),
             i18n.translate("{} Songs").replace("{}", str(info["plays"]))]
    if info["artists"]:
        parts.append(i18n.translate("Top: {}").replace("{}", info["artists"][0][0]))
    return " · ".join(parts)


def time_text(started: float, period: str) -> str:
    stamp = datetime.fromtimestamp(started)
    return stamp.strftime("%H:%M" if period == "today" else "%d.%m. %H:%M")


class HistoryView(QWidget):
    """Umschalter, Statistik und Liste. `dark` = weiße Schrift für die Player-Karte; sonst gilt das Thema des Widgets.
    `mode`: „list“ (Zeitraum-Umschalter, Statistik, Liste) oder „stats“ (Wochen-Statistik mit Top-Songs und -Künstlern)."""

    def __init__(self, ctx, dark: bool = False, mode: str = "list", parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.dark = dark
        self.mode = mode
        self.period = "week" if mode == "stats" else "today"
        self._buttons: dict[str, QPushButton] = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)
        if mode == "list":
            tabs = QHBoxLayout()
            tabs.setSpacing(6)
            for key, label in PERIODS:
                button = QPushButton(i18n.translate(label), self)
                button.setCheckable(True)
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                button.setStyleSheet(self._tab_style())
                button.clicked.connect(lambda _checked=False, value=key: self.set_period(value))
                self._buttons[key] = button
                tabs.addWidget(button)
            tabs.addStretch(1)
            outer.addLayout(tabs)
        self.stats = QLabel(self)
        self.stats.setStyleSheet(self._muted(bold=True))
        self.stats.setWordWrap(True)
        outer.addWidget(self.stats)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        self.content = QWidget()
        self.rows = QVBoxLayout(self.content)
        self.rows.setContentsMargins(0, 0, 4, 0)
        self.rows.setSpacing(4)
        self.scroll.setWidget(self.content)
        outer.addWidget(self.scroll, 1)
        history = getattr(ctx, "music_history", None)
        if history is not None:
            history.saved.connect(self.reload)
        self._sync_tabs()
        self.reload()

    # --- Aussehen -----------------------------------------------------------
    def _muted(self, bold: bool = False) -> str:
        color = "rgba(255, 255, 255, 0.78)" if self.dark else ""
        return (f"color: {color}; " if color else "") + f"font-size: 12px;{' font-weight: 600;' if bold else ''}"

    def _tab_style(self) -> str:
        if not self.dark:
            return ("QPushButton { padding: 3px 10px; border-radius: 10px; } "
                    "QPushButton:checked { font-weight: 600; }")
        return ("QPushButton { color: #FFFFFF; background: transparent; border: none; border-radius: 12px;"
                " padding: 4px 12px; font-size: 12px; } QPushButton:hover { background: rgba(255, 255, 255, 0.16); }"
                " QPushButton:checked { background: rgba(255, 255, 255, 0.28); font-weight: 600; }")

    def _label(self, text: str, size: int = 13, bold: bool = False, muted: bool = False, elide: bool = True) -> QLabel:
        label = ElidedLabel(text) if elide else QLabel(text)
        color = ("rgba(255, 255, 255, 0.7)" if muted else "#FFFFFF") if self.dark else ""
        label.setStyleSheet((f"color: {color}; " if color else "") + f"font-size: {size}px;"
                            + (" font-weight: 600;" if bold else ""))
        if muted and not self.dark:
            label.setObjectName("Muted")
        return label

    # --- Inhalt -------------------------------------------------------------
    def set_period(self, period: str) -> None:
        self.period = period
        self._sync_tabs()
        self.reload()

    def _sync_tabs(self) -> None:
        for key, button in self._buttons.items():
            button.setChecked(key == self.period)

    def reload(self) -> None:
        """Liest den Zeitraum aus der Datenbank; Fehler zeigen einfach eine leere Liste."""
        if not self.isVisible() and getattr(self, "_loaded", False):
            self._stale = True  # unsichtbar: erst beim nächsten Zeigen neu lesen
            return
        self._loaded, self._stale = True, False
        try:
            plays = music_history.load(music_history.period_start(self.period))
        except Exception:
            plays = []
        info = music_history.summary(plays)
        self.stats.setText(stats_line(info))
        self.stats.setVisible(bool(info["plays"]))
        clear_layout(self.rows)
        if not plays:
            self.rows.addWidget(self._label(i18n.translate("Noch nichts gehört"), 12, muted=True, elide=False))
        elif self.mode == "stats":
            self._stats_rows(info)
        else:
            for play in plays[:MAX_ROWS]:
                self.rows.addLayout(self._play_row(play))
        self.rows.addStretch(1)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if getattr(self, "_stale", False):
            self.reload()

    def _play_row(self, play: music_history.Play) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        clock = self._label(time_text(play.started, self.period), 11, muted=True, elide=False)
        clock.setMinimumWidth(QFontMetrics(clock.font()).horizontalAdvance("00.00. 00:00") if self.period != "today"
                              else QFontMetrics(clock.font()).horizontalAdvance("00:00") + 2)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        texts.addWidget(self._label(play.title, 13, bold=True))
        if play.artist:
            texts.addWidget(self._label(play.artist, 11, muted=True))
        row.addWidget(clock, 0, Qt.AlignmentFlag.AlignTop)
        row.addLayout(texts, 1)
        return row

    def _stats_rows(self, info: dict) -> None:
        self._heading("Top-Songs")
        for title, artist, count in info["songs"]:
            self.rows.addLayout(self._rank_row(title + (f" – {artist}" if artist else ""), count))
        if info["artists"]:
            self._heading("Top-Künstler")
            for artist, count in info["artists"]:
                self.rows.addLayout(self._rank_row(artist, count))

    def _heading(self, text: str) -> None:
        self.rows.addWidget(self._label(i18n.translate(text), 11, bold=True, muted=True, elide=False))

    def _rank_row(self, text: str, count: int) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self._label(text, 12), 1)
        row.addWidget(self._label(f"{count}×", 11, muted=True, elide=False))
        return row
