"""Ablage in der Taskbar: der Knopf, auf den man etwas zieht, und das Fenster, aus dem man es wieder herauszieht."""
from __future__ import annotations

import os

import shiboken6
from PySide6.QtCore import QFileInfo, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QDrag, QFont, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication, QFileIconProvider, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from core import i18n, win_api
from core.shelf import FILE, Entry
from ui.base import G, IconButton, PopupPanel, set_prop

GLYPH = "\uE7B8"  # Paket
WIDTH, LIST_HEIGHT = 320, 300
THUMB = 36
PICTURES = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")
MAX_PICTURE = 30 * 1024 ** 2  # größere Bilder bekommen nur ihr Symbol


def thumbnail(entry: Entry, ratio: float) -> QPixmap:
    side = round(THUMB * ratio)
    if entry.kind != FILE:
        return QPixmap()
    try:
        small = entry.value.lower().endswith(PICTURES) and os.path.getsize(entry.value) <= MAX_PICTURE
    except OSError:
        small = False
    if small:
        reader = QImageReader(entry.value)
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid():
            reader.setScaledSize(size.scaled(QSize(side, side), Qt.AspectRatioMode.KeepAspectRatio))
        picture = QPixmap.fromImage(reader.read())
        if not picture.isNull():
            picture.setDevicePixelRatio(ratio)
            return picture
    return QFileIconProvider().icon(QFileInfo(entry.value)).pixmap(QSize(THUMB, THUMB))


class DragSource(QWidget):
    """Fläche, an der man Einträge herauszieht."""

    def __init__(self, panel: "ShelfPanel", entries: list[Entry], name: str):
        super().__init__(objectName=name)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.panel, self.entries = panel, entries
        self._press = None

    def mousePressEvent(self, event) -> None:
        self._press = event.position().toPoint() if event.button() == Qt.MouseButton.LeftButton else None

    def mouseMoveEvent(self, event) -> None:
        if self._press is None or not event.buttons() & Qt.MouseButton.LeftButton:
            return
        if (event.position().toPoint() - self._press).manhattanLength() >= QApplication.startDragDistance():
            self._press = None
            self.panel.drag(self.entries)

    def mouseReleaseEvent(self, _event) -> None:
        self._press = None

    def mouseDoubleClickEvent(self, _event) -> None:
        if len(self.entries) == 1 and self.entries[0].kind == FILE:
            win_api.shell_open(self.entries[0].value)


class ShelfPanel(PopupPanel):
    UNDER_ANCHOR = True

    def __init__(self, ctx):
        super().__init__(ctx)
        self.shelf = ctx.shelf
        self.dragging = False
        self.setFixedWidth(WIDTH)
        self.setAcceptDrops(True)
        head = QHBoxLayout()
        head.addWidget(QLabel(i18n.translate("Ablage"), objectName="PanelTitle"), 1)
        self.wipe = QPushButton(i18n.translate("Leeren"), objectName="Secondary")
        self.wipe.setToolTip(i18n.translate("Nimmt alles aus der Ablage. Deine Dateien bleiben, wo sie sind."))
        self.wipe.clicked.connect(self.shelf.clear)
        head.addWidget(self.wipe)
        self.body.addLayout(head)
        self.empty = QLabel(i18n.translate("Zieh Dateien, Bilder oder Text auf den Knopf in der Taskbar. "
                                           "Hier sammelst du sie und legst sie zusammen woanders ab."),
                            objectName="Muted", wordWrap=True)
        self.body.addWidget(self.empty)
        self.area = QScrollArea(widgetResizable=True)
        self.area.setFrameShape(QScrollArea.Shape.NoFrame)
        self.area.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.area.viewport().setAutoFillBackground(False)  # sonst liegt eine helle Fläche hinter den Zeilen
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.addWidget(self.area)
        self.all = DragSource(self, [], "PreviewCard")
        row = QHBoxLayout(self.all)
        self.all_label = QLabel(objectName="PanelTitle")
        self.all_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.all_label)
        self.body.addWidget(self.all)
        self.shelf.changed.connect(lambda: self.isVisible() and QTimer.singleShot(0, self.rebuild))

    def show_at(self, anchor: QWidget, bar_gap: int = 0) -> None:
        self.rebuild()
        super().show_at(anchor, bar_gap)

    def rebuild(self) -> None:
        if not shiboken6.isValid(self):
            return
        entries = self.shelf.present()
        host = QWidget()
        column = QVBoxLayout(host)
        column.setContentsMargins(0, 0, 4, 0)
        column.setSpacing(4)
        for entry in reversed(entries):  # neueste oben
            column.addWidget(self._row(entry))
        column.addStretch(1)
        self.area.setWidget(host)
        host.setAutoFillBackground(False)  # setWidget schaltet es ein
        self.area.setFixedHeight(min(LIST_HEIGHT, host.sizeHint().height() + 4))
        self.area.setVisible(bool(entries))
        self.empty.setVisible(not entries)
        self.wipe.setVisible(bool(self.shelf.entries))
        self.all.setVisible(len(entries) > 1)
        self.all.entries = entries
        self.all_label.setText(i18n.translate("Alle {} hier herausziehen").replace("{}", str(len(entries))))
        self.adjustSize()

    def _row(self, entry: Entry) -> QWidget:
        source = DragSource(self, [entry], "PreviewCard")
        row = QHBoxLayout(source)
        row.setContentsMargins(8, 4, 4, 4)
        picture = QLabel()
        picture.setFixedSize(THUMB, THUMB)
        picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if entry.kind == FILE:
            picture.setPixmap(thumbnail(entry, self.devicePixelRatioF()))
        else:
            picture.setText("T")
        row.addWidget(picture)
        label = QLabel(textFormat=Qt.TextFormat.PlainText)
        label.setText(label.fontMetrics().elidedText(entry.title, Qt.TextElideMode.ElideMiddle, WIDTH - 130))
        source.setToolTip(entry.value[:400])
        row.addWidget(label, 1)
        close = IconButton(G.CLOSE, i18n.translate("Aus der Ablage nehmen"))
        close.clicked.connect(lambda: self.shelf.remove([entry]))
        row.addWidget(close)
        return source

    def drag(self, entries: list[Entry]) -> None:
        entries = [entry for entry in entries if entry in self.shelf.present()]
        if not entries:
            return
        drag = QDrag(self)
        drag.setMimeData(self.shelf.mime(entries))
        drag.setPixmap(self._drag_picture(len(entries)))
        self.dragging = True  # beim Loslassen in einem anderen Fenster soll die Ablage nicht mitten im Ziehen zugehen
        try:
            action = drag.exec(Qt.DropAction.CopyAction)
        finally:
            self.dragging = False
        if action != Qt.DropAction.IgnoreAction and drag.target() is not self:
            self.shelf.remove(entries)
            if not self.shelf.entries:
                self.dismiss()

    def _drag_picture(self, count: int) -> QPixmap:
        ratio = self.devicePixelRatioF()
        picture = QPixmap(round(44 * ratio), round(44 * ratio))
        picture.setDevicePixelRatio(ratio)
        picture.fill(Qt.GlobalColor.transparent)
        painter = QPainter(picture)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(40, 44, 54, 230))
        painter.drawRoundedRect(QRectF(1, 1, 42, 42), 10, 10)
        painter.setPen(QColor("white"))
        font = QFont(self.font())
        font.setPixelSize(18)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(QRectF(0, 0, 44, 44), Qt.AlignmentFlag.AlignCenter, str(count))
        painter.end()
        return picture

    def _deactivated(self) -> None:
        if not self.dragging:
            super()._deactivated()

    # Auch ins offene Fenster lässt sich etwas ablegen
    def dragEnterEvent(self, event) -> None:
        if not self.dragging and self.shelf.accepts(event.mimeData()):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()

    def dropEvent(self, event) -> None:
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self.shelf.add_mime(event.mimeData())


class ShelfButton(IconButton):
    """Nimmt alles an, was man darauf fallen lässt, und zählt mit."""

    def __init__(self, ctx):
        super().__init__(GLYPH, i18n.translate("Ablage"), name="Trash")
        self.ctx = ctx
        self.setAcceptDrops(True)
        self.clicked.connect(lambda: ctx.toggle_shelf(self))
        ctx.shelf.changed.connect(self.update)

    def dragEnterEvent(self, event) -> None:
        if self.ctx.shelf.accepts(event.mimeData()):
            set_prop(self, "dropping", True)
            event.setDropAction(Qt.DropAction.CopyAction)  # die Quelle behält ihr Original
            event.accept()

    def dragMoveEvent(self, event) -> None:
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()

    def dragLeaveEvent(self, _event) -> None:
        set_prop(self, "dropping", False)

    def dropEvent(self, event) -> None:
        set_prop(self, "dropping", False)
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self.ctx.shelf.add_mime(event.mimeData())

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        count = len(self.ctx.shelf.entries)
        if not count:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = 15
        circle = QRectF(self.width() - size - 1, 1, size, size)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#2F7DF6"))
        painter.drawEllipse(circle)
        font = QFont(self.font())
        font.setPixelSize(9)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("white"))
        painter.drawText(circle, Qt.AlignmentFlag.AlignCenter, str(count) if count < 100 else "99")
