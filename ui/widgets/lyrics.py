"""Songtext als eigenes Widget: der ganze Text zum laufenden Song, mit Hintergrund aus den Cover-Farben."""
from __future__ import annotations

from PySide6.QtWidgets import QLabel

from ui.base import G
from ui.lyrics_view import LyricsView
from ui.widgets.base import DeskletWindow, Option


class LyricsWidget(DeskletWindow):
    TITLE = "Songtext"
    GLYPH = G.MUSIC
    DESCRIPTION = "Der Text zum laufenden Song, die gesungene Zeile hervorgehoben"
    DEFAULT_WIDTH = 340
    DEFAULT_HEIGHT = 420
    OPTIONS = (Option("backdrop", "Hintergrund aus den Cover-Farben", "bool", True),)

    def build(self) -> None:
        self.body.setContentsMargins(6, 6, 6, 6)
        self.song = QLabel(objectName="Muted")
        self.view = LyricsView(self.ctx, "full", backdrop=True, parent=self.frame)
        self.view.setMinimumHeight(120)
        self.body.addWidget(self.song)
        self.body.addWidget(self.view, 1)
        self.ctx.media.updated.connect(self._sync)
        self._sync(self.ctx.last_media)

    def options_changed(self) -> None:
        self.view.backdrop = bool(self.option("backdrop"))
        self.view.update()

    def _sync(self, media: dict | None) -> None:
        media = media or {}
        text = " · ".join(part for part in (media.get("title"), media.get("artist")) if part)
        self.song.setText(text)
        self.song.setVisible(bool(text))
