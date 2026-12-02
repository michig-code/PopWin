"""Medien-Controller als eigenes Widget. Läuft Musik mit Songtext, zeigt es ihn je nach Größe: niedrig nur die gesungene
Zeile, mittel ein paar Zeilen, hoch die ganze Liste. Bei Videos und Podcasts bleibt es beim Player."""
from __future__ import annotations

from PySide6.QtWidgets import QLabel

from ui.base import G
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

    def build(self) -> None:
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
        if not self.option("height"):
            self.adjustSize()

    def _sync(self, media: dict | None) -> None:
        self.idle.setVisible(not (media and media["title"]))
