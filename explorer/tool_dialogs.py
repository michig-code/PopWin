"""Fenster für die Explorer-Werkzeuge: doppelte Dateien finden und viele Dateien auf einmal umbenennen.
Gelöscht wird nur in den Papierkorb, und beides lässt sich mit Strg+Z im Explorer zurücknehmen."""
from __future__ import annotations

import os

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton,
    QSpinBox, QStackedWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from core import i18n, win_api
from explorer.file_tools import (
    RenameRule, all_but_newest, apply_renames, collect_files, find_duplicates, rename_plan, undo_renames,
)
from ui.window_frame import NativeWindow


def size_text(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}".replace(".", ",")
        value /= 1024
    return f"{value:.1f} TB".replace(".", ",")


class DuplicateWorker(QThread):
    progress = Signal(int, int)
    found = Signal(object)

    def __init__(self, roots: list[str], recursive: bool, parent=None):
        super().__init__(parent)
        self.roots = roots
        self.recursive = recursive
        self.stop = False

    def run(self) -> None:
        files = collect_files(self.roots, self.recursive, lambda: self.stop)
        groups = find_duplicates(files, lambda done, total: self.progress.emit(done, total), lambda: self.stop)
        if not self.stop:
            self.found.emit(groups)


class DuplicateDialog(NativeWindow):
    """Sucht im Ordner (auf Wunsch mit Unterordnern) nach Dateien mit gleichem Inhalt. Nichts geschieht automatisch."""

    def __init__(self, ctx, pane, parent=None):
        super().__init__(ctx, i18n.translate("Doppelte Dateien"), "apps/explorer")
        self.pane = pane
        self.folder = pane.path
        self.worker: DuplicateWorker | None = None
        self.resize(760, 560)
        box = QVBoxLayout(self.content)
        box.setContentsMargins(18, 14, 18, 16)
        box.setSpacing(10)
        title = QLabel(i18n.translate("Doppelte Dateien finden"), objectName="Heading")
        box.addWidget(title)
        self.info = QLabel(objectName="Muted", wordWrap=True)
        box.addWidget(self.info)
        options = QHBoxLayout()
        self.recursive = QCheckBox(i18n.translate("Unterordner einbeziehen"))
        self.recursive.setChecked(True)
        self.search = QPushButton(i18n.translate("Suchen"), objectName="Primary")
        self.search.clicked.connect(self.start)
        options.addWidget(self.recursive)
        options.addStretch(1)
        options.addWidget(self.search)
        box.addLayout(options)
        self.bar = QProgressBar()
        self.bar.hide()
        box.addWidget(self.bar)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([i18n.translate("Datei"), i18n.translate("Ordner")])
        self.tree.setColumnWidth(0, 300)
        self.tree.itemChanged.connect(lambda _item, _column: self._count())
        self.tree.itemDoubleClicked.connect(self._show_in_folder)
        box.addWidget(self.tree, 1)
        actions = QHBoxLayout()
        mark = QPushButton(i18n.translate("Alle außer der neuesten markieren"), objectName="Secondary")
        mark.clicked.connect(self._mark_all_but_newest)
        show = QPushButton(i18n.translate("Im Ordner zeigen"), objectName="Secondary")
        show.clicked.connect(lambda: self._show_in_folder(self.tree.currentItem()))
        self.delete = QPushButton(objectName="Danger")
        self.delete.clicked.connect(self._recycle)
        actions.addWidget(mark)
        actions.addWidget(show)
        actions.addStretch(1)
        actions.addWidget(self.delete)
        box.addLayout(actions)
        self.info.setText(i18n.translate("Ordner: {}").replace("{}", self.folder))
        self._count()

    def start(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        self.tree.clear()
        self.bar.setRange(0, 0)
        self.bar.show()
        self.search.setEnabled(False)
        self.worker = DuplicateWorker([self.folder], self.recursive.isChecked(), self)
        self.worker.progress.connect(lambda done, total: (self.bar.setRange(0, max(1, total)), self.bar.setValue(done)))
        self.worker.found.connect(self._show)
        self.worker.finished.connect(lambda: (self.bar.hide(), self.search.setEnabled(True)))
        self.worker.start()

    def _show(self, groups: list[list[str]]) -> None:
        self.tree.blockSignals(True)
        self.tree.clear()
        wasted = 0
        for group in groups:
            try:
                size = os.path.getsize(group[0])
            except OSError:
                continue
            wasted += size * (len(group) - 1)
            head = QTreeWidgetItem([f"{len(group)} × {size_text(size)}", ""])
            head.setFlags(Qt.ItemFlag.ItemIsEnabled)
            for path in group:
                item = QTreeWidgetItem([os.path.basename(path), os.path.dirname(path)])
                item.setData(0, Qt.ItemDataRole.UserRole, path)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(0, Qt.CheckState.Unchecked)
                head.addChild(item)
            self.tree.addTopLevelItem(head)
            head.setExpanded(True)
        self.tree.blockSignals(False)
        if groups:
            self.info.setText(i18n.translate("{} Gruppen gefunden, zusammen {} doppelt belegt.")
                              .replace("{}", str(len(groups)), 1).replace("{}", size_text(wasted), 1))
        else:
            self.info.setText(i18n.translate("Keine doppelten Dateien gefunden."))
        self._count()

    def _items(self):
        for index in range(self.tree.topLevelItemCount()):
            head = self.tree.topLevelItem(index)
            yield head, [head.child(row) for row in range(head.childCount())]

    def _marked(self) -> list[str]:
        return [item.data(0, Qt.ItemDataRole.UserRole) for _head, items in self._items() for item in items
                if item.checkState(0) == Qt.CheckState.Checked]

    def _count(self) -> None:
        marked = self._marked()
        self.delete.setText(i18n.translate("{} in den Papierkorb").replace("{}", str(len(marked))))
        self.delete.setEnabled(bool(marked))

    def _mark_all_but_newest(self) -> None:
        self.tree.blockSignals(True)
        for _head, items in self._items():
            paths = [item.data(0, Qt.ItemDataRole.UserRole) for item in items]
            older = set(all_but_newest(paths))
            for item in items:
                item.setCheckState(0, Qt.CheckState.Checked if item.data(0, Qt.ItemDataRole.UserRole) in older
                                   else Qt.CheckState.Unchecked)
        self.tree.blockSignals(False)
        self._count()

    def _show_in_folder(self, item, _column: int = 0) -> None:
        path = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        if path:
            win_api.shell_open("explorer.exe", f'/select,"{path}"')

    def _recycle(self) -> None:
        paths = self._marked()
        if not paths:
            return
        for _head, items in self._items():  # nie eine ganze Gruppe: eine Datei bleibt immer übrig
            if items and all(item.checkState(0) == Qt.CheckState.Checked for item in items):
                QMessageBox.information(self, "PopWin", i18n.translate(
                    "In jeder Gruppe muss mindestens eine Datei übrig bleiben."))
                return
        if QMessageBox.question(self, "PopWin", i18n.translate("{} Dateien in den Papierkorb verschieben?")
                                .replace("{}", str(len(paths)))) != QMessageBox.StandardButton.Yes:
            return
        if win_api.move_to_recycle_bin(paths):
            self.pane.undoable.emit(i18n.translate("Löschen von {} doppelten Dateien").replace("{}", str(len(paths))),
                                    lambda: win_api.restore_from_recycle_bin(paths))
        self.start()

    def closeEvent(self, event) -> None:
        if self.worker is not None and self.worker.isRunning():
            self.worker.stop = True
            self.worker.wait(2000)
        super().closeEvent(event)


class RenameDialog(NativeWindow):
    """Mehrere Dateien eines Ordners auf einmal umbenennen, mit Vorschau. Gesperrt, solange ein neuer Name nicht geht."""

    MODES = {"replace": "Suchen und ersetzen", "affix": "Vorne und hinten anfügen", "number": "Durchnummerieren",
             "case": "Groß- und Kleinschreibung"}

    def __init__(self, ctx, pane, paths: list[str], parent=None):
        super().__init__(ctx, i18n.translate("Mehrere Dateien umbenennen"), "apps/explorer")
        self.pane = pane
        self.folder = os.path.dirname(paths[0])
        self.names = [os.path.basename(path) for path in paths]
        self.resize(720, 560)
        box = QVBoxLayout(self.content)
        box.setContentsMargins(18, 14, 18, 16)
        box.setSpacing(10)
        box.addWidget(QLabel(i18n.translate("{} Dateien umbenennen").replace("{}", str(len(paths))), objectName="Heading"))
        form = QFormLayout()
        self.mode = QComboBox()
        for key, label in self.MODES.items():
            self.mode.addItem(i18n.translate(label), key)
        form.addRow(i18n.translate("Art"), self.mode)
        box.addLayout(form)
        self.pages = QStackedWidget()
        self.find, self.replace = QLineEdit(), QLineEdit()
        self.regex = QCheckBox(i18n.translate("Regulärer Ausdruck"))
        self.ignore_case = QCheckBox(i18n.translate("Groß/klein egal"))
        self.ignore_case.setChecked(True)
        self.prefix, self.suffix = QLineEdit(), QLineEdit()
        self.pattern = QLineEdit("{name} {n}")
        self.start = QSpinBox()
        self.start.setRange(0, 999999)
        self.start.setValue(1)
        self.case = QComboBox()
        for key, label in (("lower", "kleinschreibung"), ("upper", "GROSSSCHREIBUNG"), ("title", "Wörter Groß")):
            self.case.addItem(label, key)
        self.keep_extension = QCheckBox(i18n.translate("Dateiendung nicht ändern"))
        self.keep_extension.setChecked(True)
        for rows in ((("Suchen", self.find), ("Ersetzen durch", self.replace), ("", self.regex), ("", self.ignore_case)),
                     (("Vorne", self.prefix), ("Hinten", self.suffix)),
                     (("Muster", self.pattern), ("Beginnen bei", self.start)),
                     (("Schreibweise", self.case),)):
            page = QWidget()
            page_form = QFormLayout(page)
            page_form.setContentsMargins(0, 0, 0, 0)
            for label, widget in rows:
                page_form.addRow(i18n.translate(label) if label else "", widget)
            self.pages.addWidget(page)
        box.addWidget(self.pages)
        hint = QLabel(i18n.translate("Im Muster steht {name} für den alten Namen und {n} für die Nummer, {n:03} mit drei Stellen."),
                      objectName="Muted", wordWrap=True)
        box.addWidget(hint)
        box.addWidget(self.keep_extension)
        self.preview = QTreeWidget()
        self.preview.setHeaderLabels([i18n.translate("Vorher"), i18n.translate("Nachher"), ""])
        self.preview.setColumnWidth(0, 250)
        self.preview.setColumnWidth(1, 250)
        box.addWidget(self.preview, 1)
        actions = QHBoxLayout()
        actions.addStretch(1)
        cancel = QPushButton(i18n.translate("Abbrechen"), objectName="Secondary")
        cancel.clicked.connect(self.close)
        self.apply = QPushButton(i18n.translate("Umbenennen"), objectName="Primary")
        self.apply.clicked.connect(self._apply)
        actions.addWidget(cancel)
        actions.addWidget(self.apply)
        box.addLayout(actions)
        self.mode.currentIndexChanged.connect(lambda index: (self.pages.setCurrentIndex(index), self._update()))
        for field in (self.find, self.replace, self.prefix, self.suffix, self.pattern):
            field.textChanged.connect(self._update)
        for check in (self.regex, self.ignore_case, self.keep_extension):
            check.toggled.connect(self._update)
        self.start.valueChanged.connect(self._update)
        self.case.currentIndexChanged.connect(self._update)
        self._update()

    def rule(self) -> RenameRule:
        return RenameRule(mode=self.mode.currentData(), find=self.find.text(), replace=self.replace.text(),
                          regex=self.regex.isChecked(), ignore_case=self.ignore_case.isChecked(),
                          prefix=self.prefix.text(), suffix=self.suffix.text(), pattern=self.pattern.text(),
                          start=self.start.value(), case=self.case.currentData(),
                          keep_extension=self.keep_extension.isChecked())

    def _existing(self) -> list[str]:
        try:
            return os.listdir(self.folder)
        except OSError:
            return list(self.names)

    def _update(self) -> None:
        self.plan = rename_plan(self.names, self.rule(), self._existing())
        self.preview.clear()
        for old, new in self.plan.pairs:
            problem = i18n.translate(self.plan.problems.get(new, ""))
            item = QTreeWidgetItem([old, new, problem])
            if problem:
                item.setForeground(2, Qt.GlobalColor.red)
            self.preview.addTopLevelItem(item)
        self.apply.setEnabled(self.plan.ok)

    def _apply(self) -> None:
        if not self.plan.ok:
            return
        try:
            done = apply_renames(self.folder, self.plan.pairs)
        except OSError as exc:
            QMessageBox.warning(self, "PopWin", i18n.translate("Umbenennen nicht möglich: {}").replace("{}", str(exc)))
            self._update()
            return
        folder = self.folder
        self.pane.undoable.emit(i18n.translate("Umbenennen von {} Dateien").replace("{}", str(len(done))),
                                lambda: undo_renames(folder, done))
        self.close()
