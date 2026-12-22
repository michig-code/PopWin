"""Fenster mit dem Verlauf der Zwischenablage, geht an der Maus auf. Klick fügt den Eintrag dort ein, wo man gerade war."""
from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt, QTimer
from PySide6.QtGui import QCursor, QGuiApplication, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget

from core import i18n, win_api
from core.quick_answers import clip_label
from ui.base import G, IconButton, PopupPanel

WIDTH, HEIGHT = 380, 460
PICTURE = QSize(300, 96)
PASTE_MS = 160  # erst muss das Fenster von vorhin den Fokus wirklich haben
CONFIG_KEY = "privacy.clipboard_history"


class ClipRow(QWidget):
    def __init__(self, panel: "ClipPanel", clip):
        super().__init__(objectName="PreviewCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.panel, self.clip = panel, clip
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 6, 4, 6)
        label = QLabel()
        if clip.image is not None:
            ratio = panel.devicePixelRatioF()
            picture = QPixmap.fromImage(clip.image.scaled(PICTURE * ratio, Qt.AspectRatioMode.KeepAspectRatio,
                                                          Qt.TransformationMode.SmoothTransformation))
            picture.setDevicePixelRatio(ratio)
            label.setPixmap(picture)
        else:
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setText(clip_label(clip.text, 42))
            label.setToolTip(clip_label(clip.text, 600))
        row.addWidget(label, 1)
        pin = IconButton("\uE77A" if clip.pinned else "\uE718", i18n.translate("Lösen" if clip.pinned else "Anheften"))
        pin.clicked.connect(lambda: panel.pin(clip))
        close = IconButton(G.CLOSE, i18n.translate("Entfernen"))
        close.clicked.connect(lambda: panel.remove(clip))
        for button in (pin, close):
            row.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.panel.use(self.clip)


class ClipPanel(PopupPanel):
    def __init__(self, ctx):
        super().__init__(ctx)
        self.before = 0  # Fenster, in das eingefügt wird
        self.setFixedWidth(WIDTH)
        head = QHBoxLayout()
        head.addWidget(QLabel(i18n.translate("Zwischenablage"), objectName="PanelTitle"), 1)
        self.wipe = QPushButton(i18n.translate("Alles löschen"), objectName="Secondary")
        self.wipe.clicked.connect(self._wipe)
        head.addWidget(self.wipe)
        self.body.addLayout(head)
        self.search = QLineEdit()
        self.search.setPlaceholderText(i18n.translate("Suchen"))
        self.search.textChanged.connect(self.rebuild)
        self.search.returnPressed.connect(self._use_first)
        self.body.addWidget(self.search)
        self.empty = QLabel(objectName="Muted", wordWrap=True)
        self.body.addWidget(self.empty)
        self.enable = QPushButton(i18n.translate("Verlauf einschalten"), objectName="Primary")
        self.enable.clicked.connect(self._enable)
        self.body.addWidget(self.enable)
        self.area = QScrollArea(widgetResizable=True)
        self.area.setFrameShape(QScrollArea.Shape.NoFrame)
        self.area.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.area.viewport().setAutoFillBackground(False)  # sonst liegt eine helle Fläche hinter den Zeilen
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.addWidget(self.area, 1)

    def toggle(self) -> None:
        if self.isVisible() and not self.animator.closing:
            self.dismiss()
            return
        front = win_api.foreground_window()
        self.before = 0 if not front or win_api.own_window(front) else front
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._take_over()
        self.apply_theme()
        self.rebuild()
        self.resize(WIDTH, HEIGHT)
        cursor = QCursor.pos()
        area = (QGuiApplication.screenAt(cursor) or QGuiApplication.primaryScreen()).availableGeometry()
        rect = QRect(cursor.x() - 20, cursor.y() + 12, self.width(), self.height())
        rect.moveRight(min(rect.right(), area.right() - 8))
        rect.moveBottom(min(rect.bottom(), area.bottom() - 8))
        self.move(max(rect.x(), area.x() + 8), max(rect.y(), area.y() + 8))
        self.setWindowOpacity(0)
        self.show()
        win_api.force_foreground(int(self.winId()))
        self.activateWindow()
        self.search.setFocus()
        self.animator.enter(1.0, slide=8)

    def rebuild(self) -> None:
        on = bool(self.ctx.config.get(CONFIG_KEY))
        clips = self.ctx.clips.shown(self.search.text()) if on else []
        host = QWidget()
        column = QVBoxLayout(host)
        column.setContentsMargins(0, 0, 4, 0)
        column.setSpacing(6)
        for clip in clips:
            column.addWidget(ClipRow(self, clip))
        column.addStretch(1)
        self.area.setWidget(host)
        host.setAutoFillBackground(False)  # setWidget schaltet es ein
        self.area.setVisible(bool(clips))
        self.search.setVisible(on)
        self.wipe.setVisible(on)
        self.enable.setVisible(not on)
        self.empty.setVisible(not clips)
        self.empty.setText(i18n.translate("Noch nichts da. Kopiere etwas, dann steht es hier." if on else
                                          "Der Verlauf ist aus. Ist er an, merkt sich PopWin kopierte Texte und Bilder, bis du "
                                          "es beendest. Was ein Passwort-Manager als geheim markiert, lässt es aus."))

    def _enable(self) -> None:
        self.ctx.config.set(CONFIG_KEY, True)
        self.rebuild()

    def _wipe(self) -> None:
        self.ctx.clips.clear()
        self.rebuild()

    def pin(self, clip) -> None:
        clip.pinned = not clip.pinned
        QTimer.singleShot(0, self.rebuild)  # erst muss der Klick auf den Knopf der Zeile vorbei sein

    def remove(self, clip) -> None:
        self.ctx.clips.remove(clip)
        QTimer.singleShot(0, self.rebuild)

    def _use_first(self) -> None:
        clips = self.ctx.clips.shown(self.search.text())
        if clips:
            self.use(clips[0])

    def use(self, clip) -> None:
        board = QGuiApplication.clipboard()
        if clip.image is not None:
            board.setImage(clip.image)
        else:
            board.setText(clip.text)
        before = self.before
        self.dismiss()
        if before and win_api.is_window(before):
            win_api.force_foreground(before)
            QTimer.singleShot(PASTE_MS, lambda: self._paste(before))

    @staticmethod
    def _paste(before: int) -> None:
        if win_api.foreground_window() == before and not win_api.modifiers_down():  # sonst liegt es nur bereit
            win_api.send_internal_keys(0x11, ord("V"))
