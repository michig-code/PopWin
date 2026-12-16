"""„Mit anderem Build abgleichen“ (Dev-Menü): Ordner des anderen Builds wählen, ankreuzen was mit soll, ein Knopf.

Holt Code über die Paket-Vorschau, schickt Code und Nova-Daten direkt (mit Sicherung) und Einstellungen in den
Eingang des anderen Builds. Siehe core/build_sync.py."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton

from core import build_sync, i18n
from core.paths import ROOT
from ui.task_panel import CenteredPanel

LABELS = {"features": "Features (Code)", "settings": "Einstellungen", "nova": "Nova-Daten"}


def this_build() -> build_sync.Build:
    return build_sync.Build(ROOT)


class BuildSyncDialog(CenteredPanel):
    def __init__(self, ctx):
        super().__init__(ctx)
        self.plan: build_sync.Plan | None = None
        self.body.addWidget(QLabel(i18n.translate("Mit anderem Build abgleichen"), objectName="PanelTitle"))
        self.body.addWidget(QLabel(i18n.translate("Ordner des anderen Devbuilds, z. B. über Google Drive:"),
                                   objectName="Muted", wordWrap=True))
        row = QHBoxLayout()
        self.folder = QLineEdit(readOnly=True)
        self.folder.setText(ctx.config.get("dev_sync.folder", "") or "")
        row.addWidget(self.folder, 1)
        pick = QPushButton(i18n.translate("Ordner wählen …"), objectName="Secondary")
        pick.clicked.connect(self._pick)
        row.addWidget(pick)
        self.body.addLayout(row)
        self.boxes: dict[str, QCheckBox] = {}
        for kind in build_sync.KINDS:
            box = QCheckBox(i18n.translate(LABELS[kind]))
            box.setChecked(bool(ctx.config.get(f"dev_sync.{kind}", True)))
            box.toggled.connect(lambda on, k=kind: (ctx.config.set(f"dev_sync.{k}", on), self.refresh()))
            self.boxes[kind] = box
            self.body.addWidget(box)
        self.summary = QLabel(wordWrap=True)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.body.addWidget(self.summary)
        self.body.addWidget(QLabel(i18n.translate("Ändern beide Builds dasselbe, gewinnt die neuere Änderung. "
                                                  "Überschriebenes wird vorher gesichert."), objectName="Muted",
                                   wordWrap=True))
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton(i18n.translate("Abbrechen"), objectName="Secondary")
        cancel.clicked.connect(self.dismiss)
        self.go = QPushButton(i18n.translate("Abgleichen"), objectName="Primary")
        self.go.clicked.connect(self.run)
        buttons.addWidget(cancel)
        buttons.addWidget(self.go)
        self.body.addLayout(buttons)
        self.refresh()

    # --- Vorbereiten ------------------------------------------------------------------
    def kinds(self) -> tuple[str, ...]:
        return tuple(kind for kind, box in self.boxes.items() if box.isChecked())

    def other(self) -> build_sync.Build | None:
        folder = Path(self.folder.text()) if self.folder.text() else None
        if folder is None or not build_sync.is_build(folder):
            return None
        if folder.resolve() == ROOT.resolve():
            return None
        return build_sync.Build(folder)

    def _pick(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, i18n.translate("Ordner des anderen Builds"),
                                                  self.folder.text() or str(Path.home()))
        if not chosen:
            return
        if not build_sync.is_build(Path(chosen)) or Path(chosen).resolve() == ROOT.resolve():
            QMessageBox.warning(self, "PopWin", i18n.translate("In diesem Ordner liegt kein anderer PopWin-Build "
                                                               "(main.py und core/ fehlen)."))
            return
        self.folder.setText(chosen)
        self.ctx.config.set("dev_sync.folder", chosen)
        self.refresh()

    def refresh(self) -> None:
        other = self.other()
        if other is None or not self.kinds():
            self.plan = None
            self.summary.setText(i18n.translate("Erst den Ordner des anderen Builds wählen.") if other is None else "")
            self.go.setEnabled(False)
            return
        self.plan = build_sync.compare(this_build(), other, self.kinds())
        lines = []
        for kind in self.plan.kinds:
            get = self.plan.count(kind, build_sync.PULL) + self.plan.count(kind, build_sync.DELETE_HERE)
            give = self.plan.count(kind, build_sync.PUSH) + self.plan.count(kind, build_sync.DELETE_THERE)
            lines.append(i18n.translate("{}: {} holen, {} senden").replace("{}", i18n.translate(LABELS[kind]), 1)
                         .replace("{}", str(get), 1).replace("{}", str(give), 1))
        if not self.plan.base:
            lines.append(i18n.translate("Erster Abgleich: Bei Unterschieden gewinnt die neuere Datei."))
        self.summary.setText("\n".join(lines))
        self.go.setEnabled(any(self.plan.actions.values()))

    # --- Abgleichen ------------------------------------------------------------------
    def run(self) -> None:
        plan = self.plan
        if plan is None:
            return
        sent, restart_here = [], False
        try:
            if "features" in plan.kinds:
                count = build_sync.push_features(plan)
                if count:
                    sent.append(i18n.translate("{} Code-Dateien").replace("{}", str(count)))
            if "nova" in plan.kinds:
                pulled, pushed = build_sync.sync_nova(plan)
                restart_here = restart_here or bool(pulled)
                if pushed:
                    sent.append(i18n.translate("{} Nova-Dateien").replace("{}", str(pushed)))
            if "settings" in plan.kinds:
                incoming, outgoing = build_sync.settings_changes(plan)
                for path, value in incoming.items():
                    self.ctx.config.set(path, value)
                if outgoing:
                    sent.append(i18n.translate("{} Einstellungen").replace("{}", str(len(outgoing))))
            else:
                outgoing = {}
            if sent or outgoing:
                build_sync.send_to_inbox(plan.there, outgoing, ", ".join(sent))
        except OSError as exc:
            QMessageBox.warning(self, "PopWin", i18n.translate("Abgleich abgebrochen: {}").replace("{}", str(exc)))
            return
        package = build_sync.pull_package(plan) if "features" in plan.kinds else None
        if package is None:
            build_sync.save_base(plan.here, plan.there, build_sync.agreed_base(plan))
            self.dismiss()
            if restart_here and QMessageBox.question(
                    None, "PopWin", i18n.translate("Nova-Daten übernommen. PopWin jetzt neu starten?")) \
                    == QMessageBox.StandardButton.Yes:
                self.ctx.restart_ui()
            return
        # Code holen: Vorschau wie beim Paket-Import; der neue Stand zählt erst, wenn wirklich importiert wurde
        skipped = {"features": {path for action, path in plan.actions.get("features", [])
                                if action in (build_sync.PULL, build_sync.DELETE_HERE)}}
        build_sync.save_base(plan.here, plan.there, build_sync.agreed_base(plan, skipped))
        self.dismiss()
        from ui.package_dialog import PackageDialog
        dialog = PackageDialog(self.ctx, [package])
        dialog.after_import = lambda _done: build_sync.save_base(plan.here, plan.there, build_sync.agreed_base(plan))
        self.ctx._package_dialog = dialog
        dialog.present(720)


def open_build_sync(ctx) -> None:
    dialog = BuildSyncDialog(ctx)
    ctx._build_sync_dialog = dialog  # am Leben halten
    dialog.present(560)
