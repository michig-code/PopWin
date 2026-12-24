"""„Paket importieren“: Vorschau, Prüfung der Herkunft, Wahl bei selbst geänderten Dateien, dann Import und Neustart."""
from __future__ import annotations

from pathlib import Path

import shiboken6
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)

from core import i18n, package_check, package_import
from core.paths import FROZEN, PACKAGE_BACKUPS
from ui.animation import WindowAnimator
from ui.base import G, IconButton, ThemedWindow
from ui.task_panel import CenteredPanel

KIND_TEXT = {"new": "neu", "update": "wird aktualisiert", "local": "von dir geändert", "delete": "wird gelöscht"}
TAKE, KEEP = "take", "keep"


def pick_packages(parent, start: str = "") -> list[str]:
    paths, _ = QFileDialog.getOpenFileNames(parent, i18n.translate("Paket importieren"), start or str(Path.home()),
                                            i18n.translate("PopWin-Pakete") + " (*.popwinpkg *.zip)")
    return paths


def pick_package(parent, start: str = "") -> str:
    paths = pick_packages(parent, start)
    return paths[0] if paths else ""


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


def origin_text(package: package_import.Package) -> tuple[str, bool]:
    """(Text zur Herkunft, ist es eine Warnung?)"""
    if package.bad_signature:
        return i18n.translate("Die Signatur passt nicht: Dieses Paket wurde nach dem Signieren verändert. "
                              "Es lässt sich nicht importieren."), True
    if package.manifest.get("origin") == "build_sync":  # Abgleich zweier eigener Devbuilds
        return "✓ " + i18n.translate("Vom anderen Devbuild: {}").replace("{}", str(package.source)), False
    if package.signer:
        return "✓ " + i18n.translate("Von PopWin signiert. Die Dateien sind unverändert."), False
    return i18n.translate("Nicht signiert. Ein Paket ändert PopWin selbst und darf alles, was PopWin "
                          "darf. Importiere es nur, wenn du der Quelle vertraust."), True


class PackageDialog(CenteredPanel):
    """Ein oder mehrere Pakete: Vorschau in Integrationsreihenfolge, dann importieren und gleich oder später neu
    starten. Weitere Pakete kommen per „Hinzufügen …“, Doppelklick oder Ziehen auf den Dialog dazu."""

    def __init__(self, ctx, packages: list[package_import.Package] | package_import.Package):
        super().__init__(ctx)
        self.root = package_import.target_root()
        self.packages: list[package_import.Package] = []
        self.decisions: dict[tuple[str, str], str] = {}  # (Paketdatei, Pfad) -> TAKE/KEEP, bleibt beim Umsortieren
        self.choices: dict[tuple[str, str], QComboBox] = {}
        self.plans: list[list[package_import.Change]] = []
        self._views: list[DiffView] = []
        self.older = package_import.older_states(PACKAGE_BACKUPS, self.root)
        self.after_import = None  # Aufruf mit den importierten Paketen, vor einem Neustart (Build-Abgleich)
        self.setAcceptDrops(True)

        self.title = QLabel(objectName="PanelTitle")
        self.body.addWidget(self.title)
        self.listing = QWidget(objectName="PackageFiles")
        self.listing.setStyleSheet("#PackageFiles { background: transparent; }")  # sonst heller Kasten hinter heller Schrift
        self.rows = QVBoxLayout(self.listing)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(4)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.viewport().setAutoFillBackground(False)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; }")
        self.scroll.setWidget(self.listing)
        self.body.addWidget(self.scroll)

        more = QHBoxLayout()
        add = QPushButton(i18n.translate("Weitere Pakete hinzufügen …"), objectName="Secondary")
        add.clicked.connect(lambda: self.add_paths(pick_packages(self)))
        more.addWidget(add)
        more.addWidget(QLabel(i18n.translate("oder hierher ziehen"), objectName="Muted"), 1)
        self.body.addLayout(more)

        self.trust = QCheckBox(i18n.translate("Ich vertraue der Quelle dieses Pakets"))
        self.trust.toggled.connect(self._update_buttons)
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
        self.later = QPushButton(i18n.translate("Importieren, später neu starten"), objectName="Secondary")
        self.later.clicked.connect(lambda: self._import(restart=False))
        self.go = QPushButton(i18n.translate("Importieren und neu starten"), objectName="Primary")
        self.go.clicked.connect(lambda: self._import(restart=True))
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(self.later)
        buttons.addWidget(self.go)
        self.body.addLayout(buttons)
        self.add_packages(packages if isinstance(packages, list) else [packages])

    # --- Warteschlange ----------------------------------------------------------------
    @property
    def package(self) -> package_import.Package:
        return self.packages[0]

    @property
    def changes(self) -> list[package_import.Change]:
        return self.plans[0] if self.plans else []

    def add_paths(self, paths: list[str]) -> None:
        found = []
        for path in paths:
            try:
                found.append(package_import.read(Path(path)))
            except package_import.PackageError as exc:
                QMessageBox.warning(self, "PopWin", f"{Path(path).name}: {i18n.translate(str(exc))}")
        self.add_packages(found)

    def add_packages(self, packages: list[package_import.Package]) -> None:
        known = {package_import.canonical(p.manifest) for p in self.packages}
        fresh = [p for p in packages if package_import.canonical(p.manifest) not in known]
        if not fresh and self.packages:
            return
        self.packages = package_import.chain_order(self.packages + fresh)
        self._rebuild()

    def shift(self, index: int, step: int) -> None:
        target = index + step
        if 0 <= index < len(self.packages) and 0 <= target < len(self.packages):
            self.packages[index], self.packages[target] = self.packages[target], self.packages[index]
            self._rebuild()

    def drop(self, index: int) -> None:
        if len(self.packages) > 1:
            del self.packages[index]
            self._rebuild()

    def dragEnterEvent(self, event) -> None:
        if any(url.toLocalFile().lower().endswith((package_import.SUFFIX, ".zip")) for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        self.add_paths([url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()])
        event.acceptProposedAction()

    # --- Aufbau ---------------------------------------------------------------------
    def _rebuild(self) -> None:
        while self.rows.count():
            item = self.rows.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
            elif item.layout() is not None:
                _clear_layout(item.layout())
        self.choices = {}
        self.plans = []
        count = len(self.packages)
        self.title.setText(i18n.translate("Paket importieren") if count == 1
                           else i18n.translate("{} Pakete importieren").replace("{}", str(count)))
        pending: dict[str, bytes | None] = {}
        older = self.older
        visible_rows = 0
        for index, package in enumerate(self.packages):
            changes = package_import.plan(package, self.root, pending, older)
            self.plans.append(changes)
            self.rows.addWidget(self._header(index, package, count))
            visible = [change for change in changes if change.kind != "same"]
            for change in visible:
                self.rows.addLayout(self._row(package, change))
            if not visible:
                self.rows.addWidget(QLabel(i18n.translate("Alles aus diesem Paket ist schon da."), objectName="Muted"))
            visible_rows += max(1, len(visible)) + 3
            keep = {c.path for c in changes if self.decisions.get((str(package.source), c.path)) == KEEP}
            pending = package_import.after(changes, keep, pending)
            older = package_import.older_after(older, package, keep)
        self.rows.addStretch(1)
        # Platz für Kopf, Häkchen und Knöpfe lassen: Die Liste scrollt, die Knöpfe bleiben immer sichtbar.
        room = self.work_area().height() - 2 * self.MARGIN - 300
        self.scroll.setMinimumHeight(max(120, min(440, 30 * visible_rows + 10, room)))
        if self.isVisible():
            QTimer.singleShot(0, self.fit_on_screen)
        self.trust.setVisible(any(not p.signer and not p.bad_signature for p in self.packages))
        self._update_buttons()

    def _header(self, index: int, package: package_import.Package, count: int) -> QWidget:
        box = QWidget()
        lines = QVBoxLayout(box)
        lines.setContentsMargins(0, 8 if index else 0, 0, 2)
        lines.setSpacing(2)
        top = QHBoxLayout()
        name = QLabel((f"{index + 1}. " if count > 1 else "") + package.name, objectName="Heading", wordWrap=True)
        top.addWidget(name, 1)
        if count > 1:
            for glyph, tip, action, enabled in (("↑", "Früher importieren", lambda: self.shift(index, -1), index > 0),
                                               ("↓", "Später importieren", lambda: self.shift(index, 1), index < count - 1),
                                               ("✕", "Aus der Liste nehmen", lambda: self.drop(index), True)):
                button = QPushButton(glyph, objectName="Secondary")
                button.setFixedWidth(34)
                button.setToolTip(i18n.translate(tip))
                button.setEnabled(enabled)
                button.clicked.connect(action)
                top.addWidget(button)
        lines.addLayout(top)
        text, warning = origin_text(package)
        origin = QLabel(text, objectName="Danger" if warning else "Muted", wordWrap=True)
        lines.addWidget(origin)
        if index == 0:
            self.origin = origin  # für Tests und den Einzelfall wie bisher
        newer = package_import.superseded_by(package, PACKAGE_BACKUPS, self.root)
        if newer:
            lines.addWidget(QLabel(i18n.translate("Älter als das schon importierte „{}“. Der Import würde dessen "
                                                  "Änderungen überschreiben.").replace("{}", newer),
                                   objectName="Danger", wordWrap=True))
        older = sum(change.older for change in self.plans[index])
        if older:
            lines.addWidget(QLabel(i18n.translate("{} Dateien in diesem Paket sind älter als deine. Behalte dort besser deine Dateien.")
                                   .replace("{}", str(older)), objectName="Danger", wordWrap=True))
        if package.changelog:
            lines.addWidget(QLabel("\n".join(f"• {line}" for line in package.changelog), wordWrap=True))
        return box

    def _row(self, package: package_import.Package, change: package_import.Change) -> QHBoxLayout:
        row = QHBoxLayout()
        name = QLabel(change.path)
        name.setToolTip(change.path)
        row.addWidget(name, 1)
        row.addWidget(QLabel(i18n.translate("älter als deine Datei" if change.older else KIND_TEXT[change.kind]),
                             objectName="Danger" if change.kind == "local" else "Muted"))
        if change.kind == "local":
            key = (str(package.source), change.path)
            choice = QComboBox()
            choice.addItem(i18n.translate("Bitte wählen"), "")
            choice.addItem(i18n.translate("Paketstand übernehmen (meine Änderung geht verloren, Sicherung bleibt)"), TAKE)
            choice.addItem(i18n.translate("Meine Datei behalten (Paketänderung fehlt dann)"), KEEP)
            choice.setFixedWidth(230)  # lange Texte stehen im Tooltip; sonst schiebt die Wahl den Unterschied-Knopf hinaus
            for number in range(choice.count()):
                choice.setItemData(number, choice.itemText(number), Qt.ItemDataRole.ToolTipRole)
            if key in self.decisions:
                choice.setCurrentIndex(choice.findData(self.decisions[key]))
            choice.currentIndexChanged.connect(lambda _i, k=key, c=choice: self._decide(k, c.currentData()))
            self.choices[key] = choice
            row.addWidget(choice)
            show = QPushButton(i18n.translate("Unterschiede zeigen"), objectName="Secondary")
            show.clicked.connect(lambda _=False, c=change: self._show_diff(c))
            row.addWidget(show)
        return row

    def _decide(self, key: tuple[str, str], value: str) -> None:
        if value:
            self.decisions[key] = value
        else:
            self.decisions.pop(key, None)
        self._update_buttons()

    def _show_diff(self, change: package_import.Change) -> None:
        view = DiffView(self.ctx, change.path, package_import.diff_text(change))
        self._views.append(view)
        view.present(760)

    def _update_buttons(self) -> None:
        chosen = all(choice.currentData() for choice in self.choices.values())
        trusted = all(p.signer for p in self.packages) or self.trust.isChecked()
        work = any(change.kind != "same" for changes in self.plans for change in changes)
        bad = any(p.bad_signature for p in self.packages)
        ready = bool(self.packages) and chosen and trusted and work and not bad
        self.go.setEnabled(ready)
        self.later.setEnabled(ready)

    # --- Import -----------------------------------------------------------------------
    def _kept(self, package: package_import.Package) -> set[str]:
        return {path for (source, path), value in self.decisions.items()
                if source == str(package.source) and value == KEEP}

    def _still_fits(self) -> bool:
        """Vor dem Schreiben: Passen die Programmteile danach noch zusammen? Sonst entscheidet der Mensch."""
        pending: dict[str, bytes | None] = {}
        for package in self.packages:
            pending = package_import.after(package_import.plan(package, self.root, pending), self._kept(package), pending)
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)  # liest viele Dateien, dauert ein paar Sekunden
        try:
            problems = package_check.new_problems(self.root, pending, FROZEN)
        finally:
            QGuiApplication.restoreOverrideCursor()
        if not problems:
            return True
        lines = [f"• {path}: {' / '.join(part for part in (module, name) if part) or i18n.translate('Datei ist beschädigt')}"
                 for path, name, module in problems[:6]]
        if len(problems) > 6:
            lines.append(f"• … (+{len(problems) - 6})")
        box = QMessageBox(QMessageBox.Icon.Warning, "PopWin", i18n.translate(
            "Danach passen Teile von PopWin nicht mehr zusammen, es startet dann vielleicht nicht mehr. Meist ist ein "
            "Paket älter als ein anderes. Noch wurde nichts geändert."), parent=self)
        box.setInformativeText(i18n.translate("Das würde fehlen:") + "\n" + "\n".join(lines))
        anyway = box.addButton(i18n.translate("Trotzdem importieren"), QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(i18n.translate("Abbrechen"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is anyway

    def _import(self, restart: bool = True) -> None:
        if not self._still_fits():
            return
        done: list[package_import.Package] = []
        for package in self.packages:
            changes = package_import.plan(package, self.root)  # jetzt gegen die Platte: Vorgänger sind schon drin
            keep = self._kept(package)
            try:
                package_import.apply(package, changes, keep, self.root, PACKAGE_BACKUPS)
            except OSError as exc:
                text = i18n.translate("Der Import ist fehlgeschlagen, nichts wurde geändert: {}").replace("{}", str(exc))
                if done:
                    text += "\n\n" + i18n.translate("Schon importiert: {}").replace("{}", ", ".join(p.name for p in done))
                QMessageBox.warning(self, "PopWin", text)
                break
            done.append(package)
        if not done:
            return
        if FROZEN:
            from core import overlay
            overlay.mark_version()
        package_import.clear_backups(PACKAGE_BACKUPS, keep=max(10, len(done) + 5))
        if self.remove.isChecked():
            for package in done:
                if package.source.is_file():  # ein Abgleich hat als Quelle den Ordner des anderen Builds
                    package_import.remove_source(package.source)
        if self.after_import is not None:
            self.after_import(done)
        self.dismiss()
        if restart:
            self.ctx.restart_ui()
        else:
            package_import.mark_restart_pending(PACKAGE_BACKUPS, [p.name for p in done])
            show_restart_hint(self.ctx)


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget() is not None:
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


class PackageHint(ThemedWindow):
    """Unten rechts: Hinweis zu importierten Paketen mit einem Knopf."""

    def __init__(self, ctx, title: str, button: str, action):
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
        head.addWidget(QLabel(i18n.translate(title), objectName="PanelTitle", wordWrap=True), 1)
        close = IconButton(G.CLOSE, i18n.translate("Später"))
        close.clicked.connect(self.animator.leave)
        head.addWidget(close)
        box.addLayout(head)
        self.detail = QLabel(objectName="Muted", wordWrap=True)
        self.detail.setFixedWidth(320)
        box.addWidget(self.detail)
        now = QPushButton(i18n.translate(button), objectName="Primary")
        now.clicked.connect(lambda: (self.animator.leave(), action()))
        box.addWidget(now, 0, Qt.AlignmentFlag.AlignLeft)

    def show_text(self, text: str) -> None:
        self.detail.setText(text)
        self.apply_theme()
        self.adjustSize()
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.move(area.right() - self.width() - 16, area.bottom() - self.height() - 16)
        self.setWindowOpacity(0)
        self.show()
        self.animator.enter(1.0, slide=10)


def show_restart_hint(ctx) -> None:
    names = package_import.restart_pending(PACKAGE_BACKUPS)
    if not names:
        return
    hint = getattr(ctx, "_restart_hint", None)
    if hint is None:
        hint = ctx._restart_hint = PackageHint(ctx, "Neustart ausstehend", "Jetzt neu starten", lambda: ctx.restart_ui())
    hint.show_text(i18n.translate("Importiert, wirkt nach dem Neustart von PopWin: {}").replace("{}", ", ".join(names)))


def show_reset_hint(ctx, notice: dict) -> None:
    """`notice` aus start_guard.take_notice: PopWin kam nach einem Import nicht hoch und hat ihn zurückgenommen."""
    def details() -> None:
        text = f"{notice['error']}\n\n{i18n.translate('Die Dateien von davor liegen hier:')}\n{notice['saved']}"
        ctx._reset_details = DiffView(ctx, i18n.translate("Paket-Import zurückgenommen"), text.strip())
        ctx._reset_details.present(760)
    ctx._reset_hint = PackageHint(ctx, "Paket-Import zurückgenommen", "Details zeigen", details)
    ctx._reset_hint.show_text(i18n.translate("PopWin startete nach dem Import nicht. Deshalb läuft wieder der Stand davor, ohne: {}")
                              .replace("{}", ", ".join(notice["names"])))


def open_package(ctx, parent=None, path: str | list[str] = "") -> None:
    """Fragt nach Paketdateien (oder nimmt `path`) und zeigt die Vorschau. Ist der Dialog schon offen, kommen die
    Pakete dort in die Warteschlange (Doppelklick auf ein weiteres Paket)."""
    paths = [path] if isinstance(path, str) and path else list(path or []) or pick_packages(parent)
    if not paths:
        return
    open_dialog = getattr(ctx, "_package_dialog", None)
    if open_dialog is not None and shiboken6.isValid(open_dialog) and open_dialog.isVisible():
        open_dialog.add_paths(paths)
        open_dialog.raise_()
        open_dialog.activateWindow()
        return
    packages = []
    for one in paths:
        try:
            packages.append(package_import.read(Path(one)))
        except package_import.PackageError as exc:
            QMessageBox.warning(parent, "PopWin", f"{Path(one).name}: {i18n.translate(str(exc))}")
    if not packages:
        return
    dialog = PackageDialog(ctx, packages)
    ctx._package_dialog = dialog  # am Leben halten, solange es offen ist
    dialog.present(760 if len(packages) > 1 else 720)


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
