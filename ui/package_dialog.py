"""„Paket importieren“: Vorschau, Prüfung der Herkunft, Wahl bei selbst geänderten Dateien, dann Import und Neustart."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)

from core import i18n, package_import
from core.paths import FROZEN, PACKAGE_BACKUPS
from ui.task_panel import CenteredPanel

KIND_TEXT = {"new": "neu", "update": "wird aktualisiert", "local": "von dir geändert", "delete": "wird gelöscht"}
TAKE, KEEP = "take", "keep"


def pick_package(parent, start: str = "") -> str:
    path, _ = QFileDialog.getOpenFileName(parent, i18n.translate("Paket importieren"), start or str(Path.home()),
                                          i18n.translate("PopWin-Pakete") + " (*.popwinpkg *.zip)")
    return path


class DiffView(CenteredPanel):
    """Unterschiede zwischen der eigenen Datei und dem Paketstand."""

    def __init__(self, ctx, title: str, text: str):
        super().__init__(ctx)
        self.body.addWidget(QLabel(title, objectName="PanelTitle"))
        view = QPlainTextEdit(readOnly=True)
        view.setPlainText(text)
        view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        view.setMinimumHeight(380)
        self.body.addWidget(view)
        close = QPushButton(i18n.translate("Schließen"), objectName="Secondary")
        close.clicked.connect(self.dismiss)
        self.body.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)


class PackageDialog(CenteredPanel):
    def __init__(self, ctx, package: package_import.Package):
        super().__init__(ctx)
        self.package = package
        self.root = package_import.target_root()
        self.changes = package_import.plan(package, self.root)
        self.choices: dict[str, QComboBox] = {}
        self._views: list[DiffView] = []

        self.body.addWidget(QLabel(i18n.translate("Paket importieren"), objectName="PanelTitle"))
        self.body.addWidget(QLabel(package.name, objectName="Heading", wordWrap=True))
        self.origin = QLabel(wordWrap=True)
        self.body.addWidget(self.origin)
        if package.changelog:
            self.body.addWidget(QLabel("\n".join(f"• {line}" for line in package.changelog), wordWrap=True))

        listing = QWidget()
        rows = QVBoxLayout(listing)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(4)
        visible = [change for change in self.changes if change.kind != "same"]
        for change in visible:
            rows.addLayout(self._row(change))
        if not visible:
            rows.addWidget(QLabel(i18n.translate("Alles aus diesem Paket ist schon da."), objectName="Muted"))
        rows.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        listing.setObjectName("PackageFiles")
        listing.setStyleSheet("#PackageFiles { background: transparent; }")  # sonst heller Kasten hinter heller Schrift
        scroll.viewport().setAutoFillBackground(False)
        scroll.setStyleSheet("QScrollArea { background: transparent; }")
        scroll.setWidget(listing)
        scroll.setMinimumHeight(min(320, 34 * max(1, len(visible)) + 10))
        self.body.addWidget(scroll)

        self.trust = QCheckBox(i18n.translate("Ich vertraue der Quelle dieses Pakets"))
        self.trust.toggled.connect(self._update_button)
        self.body.addWidget(self.trust)
        self.remove = QCheckBox(i18n.translate("Original-Paket nach dem Import löschen"))
        self.remove.setChecked(bool(ctx.config.get("packages.delete_source", False)))
        self.remove.toggled.connect(lambda on: ctx.config.set("packages.delete_source", on))
        self.body.addWidget(self.remove)
        if FROZEN:
            self.body.addWidget(QLabel(i18n.translate("Die Änderungen gelten bis zum nächsten Update von PopWin."),
                                       objectName="Muted", wordWrap=True))

        buttons = QHBoxLayout()
        cancel = QPushButton(i18n.translate("Abbrechen"), objectName="Secondary")
        cancel.clicked.connect(self.dismiss)
        self.go = QPushButton(i18n.translate("Importieren und neu starten"), objectName="Primary")
        self.go.clicked.connect(self._import)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(self.go)
        self.body.addLayout(buttons)
        self._show_origin()
        self._update_button()

    # --- Aufbau ---------------------------------------------------------------------
    def _row(self, change: package_import.Change) -> QHBoxLayout:
        row = QHBoxLayout()
        name = QLabel(change.path)
        name.setToolTip(change.path)
        row.addWidget(name, 1)
        row.addWidget(QLabel(i18n.translate(KIND_TEXT[change.kind]),
                             objectName="Danger" if change.kind == "local" else "Muted"))
        if change.kind == "local":
            choice = QComboBox()
            choice.addItem(i18n.translate("Bitte wählen"), "")
            choice.addItem(i18n.translate("Paketstand übernehmen (meine Änderung geht verloren, Sicherung bleibt)"), TAKE)
            choice.addItem(i18n.translate("Meine Datei behalten (Paketänderung fehlt dann)"), KEEP)
            choice.setFixedWidth(230)  # lange Texte stehen im Tooltip; sonst schiebt die Wahl den Unterschied-Knopf hinaus
            for index in range(choice.count()):
                choice.setItemData(index, choice.itemText(index), Qt.ItemDataRole.ToolTipRole)
            choice.currentIndexChanged.connect(lambda _index: self._update_button())
            self.choices[change.path] = choice
            row.addWidget(choice)
            show = QPushButton(i18n.translate("Unterschiede zeigen"), objectName="Secondary")
            show.clicked.connect(lambda _=False, c=change: self._show_diff(c))
            row.addWidget(show)
        return row

    def _show_origin(self) -> None:
        package = self.package
        if package.bad_signature:
            self.origin.setObjectName("Danger")
            self.origin.setText(i18n.translate("Die Signatur passt nicht: Dieses Paket wurde nach dem Signieren verändert. "
                                               "Es lässt sich nicht importieren."))
        elif package.signer:
            self.origin.setObjectName("Muted")
            self.origin.setText("✓ " + i18n.translate("Von PopWin signiert. Die Dateien sind unverändert."))
        else:
            self.origin.setObjectName("Danger")
            self.origin.setText(i18n.translate("Nicht signiert. Ein Paket ändert PopWin selbst und darf alles, was PopWin "
                                               "darf. Importiere es nur, wenn du der Quelle vertraust."))
        self.trust.setVisible(not package.signer and not package.bad_signature)

    def _show_diff(self, change: package_import.Change) -> None:
        view = DiffView(self.ctx, change.path, package_import.diff_text(change))
        self._views.append(view)
        view.present(760)

    def _update_button(self) -> None:
        chosen = all(choice.currentData() for choice in self.choices.values())
        trusted = bool(self.package.signer) or self.trust.isChecked()
        work = any(change.kind != "same" for change in self.changes)
        self.go.setEnabled(chosen and trusted and work and not self.package.bad_signature)

    # --- Import -----------------------------------------------------------------------
    def _import(self) -> None:
        keep = {path for path, choice in self.choices.items() if choice.currentData() == KEEP}
        try:
            package_import.apply(self.package, self.changes, keep, self.root, PACKAGE_BACKUPS)
        except OSError as exc:
            QMessageBox.warning(self, "PopWin", i18n.translate("Der Import ist fehlgeschlagen, nichts wurde geändert: {}")
                                .replace("{}", str(exc)))
            return
        if FROZEN:
            from core import overlay
            overlay.mark_version()
        package_import.clear_backups(PACKAGE_BACKUPS)
        if self.remove.isChecked():
            package_import.remove_source(self.package.source)
        self.dismiss()
        self.ctx.restart_ui()


def open_package(ctx, parent=None, path: str = "") -> None:
    """Fragt nach einer Paketdatei (oder nimmt `path`) und zeigt die Vorschau."""
    path = path or pick_package(parent)
    if not path:
        return
    try:
        package = package_import.read(Path(path))
    except package_import.PackageError as exc:
        QMessageBox.warning(parent, "PopWin", i18n.translate(str(exc)))
        return
    dialog = PackageDialog(ctx, package)
    ctx._package_dialog = dialog  # am Leben halten, solange es offen ist
    dialog.present(720)


def undo_last(ctx, parent=None) -> None:
    record = package_import.last_record(PACKAGE_BACKUPS)
    if record is None:
        QMessageBox.information(parent, "PopWin", i18n.translate("Es gibt keinen Import, der sich rückgängig machen lässt."))
        return
    question = i18n.translate("Den Import „{}“ rückgängig machen? PopWin startet danach neu.").replace("{}", record.name)
    if QMessageBox.question(parent, "PopWin", question) != QMessageBox.StandardButton.Yes:
        return
    try:
        package_import.undo(record)
    except OSError as exc:
        QMessageBox.warning(parent, "PopWin", str(exc))
        return
    ctx.restart_ui()
