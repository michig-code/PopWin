"""Erweiterung KeyStack: eigene globale Tastenkürzel, auch gestapelt (Strg+M → P). Die Logik steht in
`extensions/keystack_core.py` und wird erst beim Einschalten geladen."""
from __future__ import annotations

import logging

from PySide6.QtWidgets import QLabel, QPushButton

from extensions import Extension

log = logging.getLogger(__name__)


class KeyStackExtension(Extension):
    key = "keystack"
    title = "KeyStack"
    description = ("Eigene Tastenkürzel für ganz Windows, auch gestapelt wie „Strg+M → P“: Programme starten oder "
                   "nach vorne holen, Webseiten, Medientasten, Tastenkombinationen, Text einfügen, Befehle.")

    def __init__(self, ctx):
        super().__init__(ctx)
        self.service = None

    @property
    def running(self) -> bool:
        return self.service is not None

    def start(self) -> None:
        if self.service is None:
            from extensions.keystack_core import KeyStackService
            self.service = KeyStackService(self.ctx)

    def stop(self) -> None:
        if self.service is not None:
            service, self.service = self.service, None
            service.stop()

    def open_window(self) -> None:
        """Öffnet das KeyStack-Fenster; ist die Erweiterung aus, wird sie dafür eingeschaltet."""
        if self.service is None:
            self.ctx.extensions.set_enabled(self.key, True)
            self.start()
        self.service.show_window()

    def settings(self, form, _window) -> None:
        button = QPushButton("KeyStack öffnen", objectName="Secondary")
        button.clicked.connect(self.open_window)
        form.addRow(button)
        count = self.service.active_count() if self.service is not None else 0
        form.addRow(QLabel(f"{count} Kürzel aktiv" if self.service is not None else "Aus: Kürzel wirken nicht.",
                           objectName="Muted"))
