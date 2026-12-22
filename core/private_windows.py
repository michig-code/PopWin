"""„Beim Streamen unsichtbar“: Benachrichtigungen, Nova, Hinweise und Live-Bilder fehlen in Streams, Aufnahmen und
Screenshots, auf dem eigenen Bildschirm bleiben sie zu sehen. Das macht Windows selbst (ab Windows 10 2004).

Die Markierung hängt am Fenster von Windows. Qt baut es manchmal neu, deshalb sieht ein ruhiger Takt nach."""
from __future__ import annotations

import logging

import shiboken6
from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication

from core import win_api

log = logging.getLogger(__name__)
CONFIG_KEY = "privacy.hide_in_capture"
SWEEP_MS = 1000
# Klassennamen statt Importe: So hängt dieses Modul an keinem Fenster, und fehlende stören nicht.
PRIVATE = frozenset({"NotificationPanel", "NovaPanel", "ErrorHint", "Hint", "LiveView", "LiveBar", "ClipPanel", "_OrbWindow"})


class PrivateWindows(QObject):
    def __init__(self, ctx):
        super().__init__(ctx)
        self.ctx = ctx
        self._marked = False
        self._failed: set[str] = set()
        self._timer = QTimer(self, interval=SWEEP_MS)
        self._timer.timeout.connect(self.sweep)
        ctx.config.changed.connect(lambda key: key == CONFIG_KEY and self.sync())

    @property
    def wanted(self) -> bool:
        return bool(self.ctx.config.get(CONFIG_KEY)) and win_api.can_hide_from_capture()

    def sync(self) -> None:
        if self.wanted:
            self._timer.start()
            self.sweep()
        else:
            self._timer.stop()
            if self._marked:
                self.sweep()
                self._marked = False

    def sweep(self) -> None:
        hide = self.wanted
        for window in QApplication.topLevelWidgets():
            if type(window).__name__ in PRIVATE:
                self.mark(window, hide)
        self._marked = self._marked or hide

    def mark(self, window, hide: bool | None = None) -> None:
        """Auch unsichtbare Fenster bekommen die Markierung, damit beim Aufgehen nichts aufblitzt. Ein Fenster, das
        Windows noch gar nicht kennt, wird dafür nicht eigens angelegt."""
        if not shiboken6.isValid(window) or not window.internalWinId():
            return
        hide = self.wanted if hide is None else hide
        name = type(window).__name__
        if not win_api.set_hidden_from_capture(int(window.internalWinId()), hide) and hide and name not in self._failed:
            self._failed.add(name)
            log.warning("%s lässt sich im Stream nicht verstecken", name)
