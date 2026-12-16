"""Kurzer Hinweis unten rechts, wenn in PopWin etwas schiefgelaufen ist. Nimmt keinen Fokus und geht von selbst."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from core import i18n
from ui.animation import WindowAnimator
from ui.base import G, IconButton, ThemedWindow

SHOW_MS = 7000
EDGE = 16


class ErrorHint(ThemedWindow):
    def __init__(self, ctx):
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
        head.addWidget(QLabel(i18n.translate("Etwas ist schiefgelaufen"), objectName="PanelTitle"), 1)
        close = IconButton(G.CLOSE, i18n.translate("Schließen"))
        close.clicked.connect(self.dismiss)
        head.addWidget(close)
        box.addLayout(head)
        self.detail = QLabel(objectName="Muted", wordWrap=True)
        self.detail.setFixedWidth(320)
        box.addWidget(self.detail)
        details = QPushButton(i18n.translate("Details unter Diagnose"), objectName="Secondary")
        details.clicked.connect(self._open)
        box.addWidget(details, 0, Qt.AlignmentFlag.AlignLeft)
        self._timer = QTimer(self, singleShot=True, interval=SHOW_MS)
        self._timer.timeout.connect(self.dismiss)

    def show_error(self, message: str) -> None:
        if not self.ctx.config.get("diagnostics.hints", True) or self.ctx.is_exiting():
            return
        self.detail.setText(message)
        self.apply_theme()
        self.adjustSize()
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.move(area.right() - self.width() - EDGE, area.bottom() - self.height() - EDGE)
        self.setWindowOpacity(0)
        self.show()
        self.animator.enter(1.0, slide=10)
        self._timer.start()

    def _open(self) -> None:
        self.dismiss()
        self.ctx.open_settings_at("Diagnose")

    def dismiss(self) -> None:
        self._timer.stop()
        self.animator.leave()
