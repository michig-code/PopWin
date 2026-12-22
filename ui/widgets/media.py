"""Medien-Controller als eigenes Widget. Läuft Musik mit Songtext, zeigt es ihn je nach Größe: niedrig nur die gesungene
Zeile, mittel ein paar Zeilen, hoch die ganze Liste. Bei Videos und Podcasts bleibt es beim Player.

Ohne eigene Fläche (Eigenschaft „bare“) malt auch ui/glass.py (Theme „Liquid“) keine."""
from __future__ import annotations

from PySide6.QtWidgets import QLabel

from ui.base import G, set_prop
from ui.lyrics_view import LyricsView
from ui.taskbar import MediaBox
from ui.widgets.base import DeskletWindow, Option

LINE_HEIGHT, LINES_HEIGHT = 46, 96  # Höhe des Songtexts in den kleinen Größen


def lyrics_mode(height: int) -> str:
    """Welche Songtext-Größe zur Widget-Höhe passt (0 = automatisch: ein paar Zeilen)."""
    if not height:
        return "lines"
    if height < 260:
        return "line"
    return "lines" if height < 380 else "full"


class MediaWidget(DeskletWindow):
    TITLE = "Medien"
    GLYPH = G.MUSIC
    DESCRIPTION = "Was gerade läuft, mit Steuerung und Songtext"
    DEFAULT_WIDTH = 300
    OPTIONS = (Option("lyrics", "Songtext zeigen", "bool", True),)

    # Läuft etwas ohne Songtext, ist der Player selbst die Karte: kein Widget-Rahmen drumherum.
    BARE_STYLE = '#Desklet[bare="true"] { background: transparent; border: none; }'

    def build(self) -> None:
        self.frame.setStyleSheet(self.BARE_STYLE)
        self.idle = QLabel("Gerade läuft nichts", objectName="Muted")
        self.box = MediaBox(self.ctx, width=self.DEFAULT_WIDTH - 24, tall=True)
        self.lyrics = LyricsView(self.ctx, "lines", parent=self.frame)
        self.lyrics.available_changed.connect(lambda _on: self._show_lyrics())
        self.body.addWidget(self.idle)
        self.body.addWidget(self.box)
        self.body.addWidget(self.lyrics, 1)
        self.ctx.media.updated.connect(self._sync)
        self._sync(self.ctx.last_media)

    def options_changed(self) -> None:
        self.box.setFixedWidth(self.option("width") - 24)
        self._show_lyrics()

    def _show_lyrics(self) -> None:
        mode = lyrics_mode(self.option("height"))
        self.lyrics.set_mode(mode)
        if mode == "full":
            self.lyrics.setMinimumHeight(LINES_HEIGHT)
            self.lyrics.setMaximumHeight(16777215)
        else:
            self.lyrics.setFixedHeight(LINE_HEIGHT if mode == "line" else LINES_HEIGHT)
        self.lyrics.setVisible(bool(self.option("lyrics")) and self.lyrics.available)
        self._frame_look()

    def _sync(self, media: dict | None) -> None:
        self._playing = bool(media and media["title"])
        self.idle.setVisible(not self._playing)
        self._frame_look()

    def _frame_look(self) -> None:
        """Nur der Player: Er füllt das Widget ohne Rand. Mit Songtext bleibt der Rahmen, der Text braucht einen Grund."""
        bare = getattr(self, "_playing", False) and self.lyrics.isHidden()
        set_prop(self.frame, "bare", bare)
        self.body.setContentsMargins(*((0, 0, 0, 0) if bare else (12, 10, 12, 10)))
        self.box.setFixedWidth(self.option("width") - (0 if bare else 24))
        if not self.option("height"):
            self.adjustSize()
