"""Musik-Verlauf als Widget: niedrig die zuletzt gehörten Songs, hoch die Wochenstatistik mit Top-Songs und -Künstlern.
Es liest nur beim Anzeigen und wenn ein Song gespeichert wurde (Signal), nie in einem Takt."""
from __future__ import annotations

from ui.base import G
from ui.music_history_view import HistoryView
from ui.widgets.base import DeskletWindow

STATS_HEIGHT = 300  # ab dieser Höhe zeigt das Widget die Wochenstatistik statt der Liste


class MusicHistoryWidget(DeskletWindow):
    TITLE = "Musik-Verlauf"
    GLYPH = G.MUSIC
    DESCRIPTION = "Zuletzt gehörte Songs, hoch gezogen die Wochenstatistik"
    DEFAULT_WIDTH = 300
    DEFAULT_HEIGHT = 260

    def build(self) -> None:
        self.add_title()
        self.view = None
        self._mode = ""
        self._set_mode("list")

    def options_changed(self) -> None:
        height = self.option("height")
        self._set_mode("stats" if height >= STATS_HEIGHT else "list")

    def _set_mode(self, mode: str) -> None:
        if mode == self._mode:
            return
        self._mode = mode
        if self.view is not None:
            self.body.removeWidget(self.view)
            self.view.hide()
            self.view.deleteLater()
        self.view = HistoryView(self.ctx, dark=False, mode=mode, parent=self.frame)
        self.view.setMinimumHeight(100)
        self.body.addWidget(self.view, 1)
