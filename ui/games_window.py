"""Spiele-Bibliothek: Kachel-Raster mit Covern, Suche, Sortierung. Doppelklick oder Enter startet, Rechtsklick: Ordner, ausblenden."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
    QPushButton, QVBoxLayout,
)

from core import game_library as lib
from core import i18n, win_api
from ui.window_frame import NativeWindow

COVER = QSize(150, 200)
_cache: dict[str, QPixmap] = {}


def tile_pixmap(game: lib.Game) -> QPixmap:
    """Cover zugeschnitten auf 3:4, mit Quell-Abzeichen; ohne Cover eine Farbfläche mit dem Namen."""
    key = f"{game.id}|{game.cover}"
    if key in _cache:
        return _cache[key]
    canvas = QPixmap(COVER)
    source = QPixmap(game.cover) if game.cover else QPixmap()
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if source.isNull():
        painter.fillRect(canvas.rect(), QColor(lib.placeholder_color(game.name)).darker(180))
        painter.setPen(QColor("white"))
        font = painter.font()
        font.setBold(True)
        font.setPointSize(11)
        painter.setFont(font)
        painter.drawText(canvas.rect().adjusted(10, 10, -10, -10),
                         Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, game.name)
    else:
        scaled = source.scaled(COVER, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
        painter.drawPixmap((COVER.width() - scaled.width()) // 2, (COVER.height() - scaled.height()) // 2, scaled)
    label = lib.SOURCE_NAMES.get(game.source, game.source)
    width = painter.fontMetrics().horizontalAdvance(label) + 12
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(lib.SOURCE_COLORS.get(game.source, "#444")))
    painter.drawRoundedRect(6, 6, width, 18, 6, 6)
    painter.setPen(QColor("white"))
    painter.drawText(6, 6, width, 18, Qt.AlignmentFlag.AlignCenter, label)
    painter.end()
    if len(_cache) > 400:
        _cache.clear()
    _cache[key] = canvas
    return canvas


class GamesWindow(NativeWindow):
    def __init__(self, ctx):
        super().__init__(ctx, i18n.translate("Spiele"))
        self.library: lib.GameLibrary = ctx.games
        self.resize(900, 640)
        root = QVBoxLayout(self.content)
        root.setContentsMargins(14, 10, 14, 12)
        root.setSpacing(8)
        top = QHBoxLayout()
        self.search = QLineEdit(objectName="TitleSearch")
        self.search.setPlaceholderText("Spiele suchen")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedHeight(34)
        self.search.textChanged.connect(self.fill)
        self.sort = QComboBox()
        self.sort.addItem("Nach Name", "name")
        self.sort.addItem("Zuletzt gespielt", "recent")
        self.sort.setCurrentIndex(1 if ctx.config.get("game_library.sort") == "recent" else 0)
        self.sort.currentIndexChanged.connect(self._sort_changed)
        add = QPushButton("Spiel hinzufügen", objectName="Secondary")
        add.setFixedHeight(34)
        add.clicked.connect(self._add)
        self.hidden_button = QPushButton("Ausgeblendete", objectName="Secondary")
        self.hidden_button.setFixedHeight(34)
        self.hidden_button.clicked.connect(self._hidden_menu)
        top.addWidget(self.search, 1)
        top.addWidget(self.sort)
        top.addWidget(add)
        top.addWidget(self.hidden_button)
        root.addLayout(top)
        self.grid = QListWidget()
        self.grid.setViewMode(QListWidget.ViewMode.IconMode)
        self.grid.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.grid.setMovement(QListWidget.Movement.Static)
        self.grid.setIconSize(COVER)
        self.grid.setGridSize(QSize(COVER.width() + 22, COVER.height() + 52))
        self.grid.setWordWrap(True)
        self.grid.setUniformItemSizes(True)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.itemActivated.connect(self._start)  # Doppelklick und Enter
        self.grid.customContextMenuRequested.connect(self._menu)
        root.addWidget(self.grid, 1)
        self.empty = QLabel("Keine Spiele gefunden. Mit „Spiel hinzufügen“ lässt sich eine .exe von Hand ergänzen.",
                            objectName="Muted")
        self.empty.setWordWrap(True)
        self.empty.hide()
        root.addWidget(self.empty)
        self.library.changed.connect(self.fill)

    def present(self) -> None:
        self.fill()
        self.apply_theme()
        self.showNormal() if self.isMinimized() else self.show()
        win_api.bring_to_front(int(self.winId()))
        self.raise_()
        self.activateWindow()
        self.search.setFocus()
        self.library.refresh()  # Neu-Scan im Hintergrund; changed füllt das Raster nach

    def fill(self, *_args) -> None:
        mode = self.sort.currentData()
        games = self.library.shown(self.search.text(), mode)
        current = self.grid.currentItem().data(Qt.ItemDataRole.UserRole).id if self.grid.currentItem() else ""
        self.grid.setUpdatesEnabled(False)
        self.grid.clear()
        for game in games:
            item = QListWidgetItem(QIcon(tile_pixmap(game)), game.name)
            item.setData(Qt.ItemDataRole.UserRole, game)
            item.setToolTip(game.name)
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
            self.grid.addItem(item)
            if game.id == current:
                self.grid.setCurrentItem(item)
        if self.grid.count() and not self.grid.currentItem():
            self.grid.setCurrentRow(0)
        self.grid.setUpdatesEnabled(True)
        self.empty.setVisible(not games and not self.search.text())
        self.hidden_button.setVisible(bool(self.library.hidden_games()))

    def _sort_changed(self) -> None:
        self.ctx.config.set("game_library.sort", self.sort.currentData())
        self.fill()

    def _game(self, item) -> lib.Game | None:
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _start(self, item) -> None:
        game = self._game(item)
        if game:
            self.library.start(game)

    def _menu(self, position) -> None:
        game = self._game(self.grid.itemAt(position))
        if not game:
            return
        menu = QMenu(self)
        menu.addAction(i18n.translate("Starten"), lambda: self.library.start(game))
        menu.addAction(i18n.translate("Ordner öffnen"), lambda: self.library.open_folder(game)).setEnabled(bool(game.folder))
        menu.addAction(i18n.translate("Ausblenden"), lambda: self.library.hide(game))
        if game.source == lib.MANUAL:
            menu.addAction(i18n.translate("Aus der Liste entfernen"), lambda: self.library.remove_manual(game))
        menu.exec(self.grid.viewport().mapToGlobal(position))

    def _hidden_menu(self) -> None:
        menu = QMenu(self)
        for game in self.library.hidden_games():
            menu.addAction(i18n.translate("Einblenden: {}").replace("{}", game.name), lambda g=game: self.library.hide(g, False))
        menu.exec(self.hidden_button.mapToGlobal(self.hidden_button.rect().bottomLeft()))

    def _add(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, i18n.translate("Spiel hinzufügen"), "", "Programme (*.exe)")
        if path:
            self.library.add_manual(path.replace("/", "\\"))
