"""Kleine Meldung unten rechts mit eigenen Knöpfen. Nimmt keinen Fokus, fällt also auch keinem Spiel ins Vollbild.
Kommen mehrere, stapeln sie sich nach oben."""
from __future__ import annotations

import shiboken6
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from core import i18n, win_api
from ui.animation import WindowAnimator
from ui.base import G, IconButton, ThemedWindow

SHOW_MS = 12000
EDGE = 16
GAP = 10


class Hint(ThemedWindow):
    closed = Signal()
    _open: list["Hint"] = []

    def __init__(self, ctx, title: str, text: str, buttons: list[tuple[str, object, bool]] = (), show_ms: int = SHOW_MS):
        """buttons: (Beschriftung, Aktion, hervorgehoben). show_ms 0: bleibt, bis jemand klickt."""
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                 | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.NoDropShadowWindowHint)
        super().__init__(ctx, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.animator = WindowAnimator(ctx, self)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        panel = QWidget(self, objectName="Panel")
        panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        outer.addWidget(panel)
        box = QVBoxLayout(panel)
        box.setContentsMargins(14, 10, 10, 12)
        head = QHBoxLayout()
        self.title = QLabel(title, objectName="PanelTitle", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        head.addWidget(self.title, 1)
        close = IconButton(G.CLOSE, i18n.translate("Schließen"))
        close.clicked.connect(self.dismiss)
        head.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        box.addLayout(head)
        # Titel und Text kommen auch aus fremden Fenstern: nie als HTML deuten
        self.detail = QLabel(text, objectName="Muted", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.detail.setFixedWidth(320)
        box.addWidget(self.detail)
        if buttons:
            row = QHBoxLayout()
            for label, action, primary in buttons:
                button = QPushButton(label, objectName="Primary" if primary else "Secondary")
                button.clicked.connect(lambda _=False, run=action: (self.dismiss(), run and run()))
                row.addWidget(button)
            row.addStretch(1)
            box.addLayout(row)
        self._timer = QTimer(self, singleShot=True, interval=max(1, show_ms))
        self._timer.timeout.connect(self.dismiss)
        self._stays = show_ms <= 0

    def present(self, sound: bool = False) -> "Hint":
        if self.ctx.is_exiting():
            self.deleteLater()
            return self
        Hint._open = [hint for hint in Hint._open if shiboken6.isValid(hint)]
        self.apply_theme()
        self.adjustSize()
        area = QGuiApplication.primaryScreen().availableGeometry()
        used = sum(hint.height() + GAP for hint in Hint._open)
        self.move(area.right() - self.width() - EDGE, max(area.top(), area.bottom() - self.height() - EDGE - used))
        Hint._open.append(self)
        self.setWindowOpacity(0)
        self.show()
        self.animator.enter(1.0, slide=10)
        if not self._stays:
            self._timer.start()
        if sound:
            win_api.alert_sound()
        return self

    def dismiss(self) -> None:
        if self not in Hint._open:
            return
        Hint._open.remove(self)
        self._timer.stop()
        self.closed.emit()
        self.animator.leave()
        QTimer.singleShot(1000, lambda: shiboken6.isValid(self) and self.deleteLater())  # erst nach dem Ausblenden
