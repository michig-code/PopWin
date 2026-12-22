"""Fenster „Problem melden“: beschreiben, alles ansehen, dann auf GitHub melden, kopieren oder als ZIP sichern."""
from __future__ import annotations

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout

from core import ai_providers, diagnostics, i18n, problem_report
from core.paths import LOG_DIR
from core.version import REPO
from ui.perf_check import AnalysisWorker
from ui.window_frame import NativeWindow


class ReportWindow(NativeWindow):
    def __init__(self, ctx):
        super().__init__(ctx, i18n.translate("Problem melden"))
        self._workers: set = set()
        self.technical = ""
        self._own_text = False  # hat jemand den fertigen Bericht von Hand geändert? Dann nicht mehr überschreiben
        box = QVBoxLayout(self.content)
        box.setContentsMargins(20, 12, 20, 16)
        box.setSpacing(10)
        box.addWidget(QLabel(i18n.translate("Was ist passiert?"), objectName="PanelTitle"))
        self.description = QPlainTextEdit()
        self.description.setPlaceholderText(i18n.translate("Zum Beispiel: Die Taskbar hing, als ich Discord geöffnet habe."))
        self.description.setFixedHeight(80)
        self.description.textChanged.connect(self._compose)
        box.addWidget(self.description)
        row = QHBoxLayout()
        self.ask = QPushButton(i18n.translate("KI fasst zusammen"), objectName="Secondary")
        self.ask.clicked.connect(self._summarize)
        self.state = QLabel(objectName="Muted", wordWrap=True)
        row.addWidget(self.ask)
        row.addWidget(self.state, 1)
        box.addLayout(row)
        box.addWidget(QLabel(i18n.translate("Das wird gemeldet"), objectName="PanelTitle"))
        self.report = QPlainTextEdit()
        self.report.textChanged.connect(self._edited)
        box.addWidget(self.report, 1)
        box.addWidget(QLabel(i18n.translate("Namen, Ordner deines Benutzers und Schlüssel sind entfernt. Meldungen auf GitHub "
                                            "sind öffentlich und brauchen dort ein Konto. Lies den Text vorher durch, "
                                            "gesendet wird erst im Browser."), objectName="Muted", wordWrap=True))
        buttons = QHBoxLayout()
        for label, action, name in (("Auf GitHub melden", self._github, "Primary"), ("Text kopieren", self._copy, "Secondary"),
                                    ("Log speichern", self._save_log, "Secondary")):
            button = QPushButton(i18n.translate(label), objectName=name)
            button.clicked.connect(action)
            buttons.addWidget(button)
        buttons.addStretch(1)
        box.addLayout(buttons)
        self.resize(680, 640)

    def present(self) -> None:
        hub = getattr(self.ctx, "diagnostics", None)
        watch = getattr(self.ctx, "freeze_watch", None)
        problems = diagnostics.last_session_problems(LOG_DIR) + (list(hub.records) if hub is not None else [])
        self.technical = problem_report.facts(self.ctx.settings._diagnostic_info(), problems,
                                              watch.report() if watch is not None else [])
        self.summary = ""
        self._own_text = False
        self.state.clear()
        self._compose()
        self.show()
        self.raise_()
        self.activateWindow()
        self.description.setFocus()

    def _compose(self) -> None:
        if self._own_text:
            return
        self.report.blockSignals(True)
        self.report.setPlainText(problem_report.body(self.description.toPlainText(), self.summary, self.technical))
        self.report.blockSignals(False)

    def _edited(self) -> None:
        self._own_text = True

    def _summarize(self) -> None:
        provider, key, models = ai_providers.search_setup(self.ctx.config)
        if not key:
            self.state.setText(i18n.translate("Dafür fehlt ein API-Key (Einstellungen › KI & Modelle)."))
            return
        self.ask.setEnabled(False)
        self.state.setText(i18n.translate("KI analysiert …"))
        worker = AnalysisWorker(key, models, problem_report.ai_prompt(self.description.toPlainText(), self.technical),
                                problem_report.SYSTEM_PROMPT, self, provider)
        worker.answered.connect(self._summarized)
        worker.finished.connect(lambda: (self._workers.discard(worker), worker.deleteLater()))
        self._workers.add(worker)
        worker.start()

    def _summarized(self, text: str) -> None:
        self.ask.setEnabled(True)
        self.state.clear()
        self.summary = text
        if self._own_text:  # eigene Änderungen bleiben, die Zusammenfassung kommt nach oben
            self.report.setPlainText(problem_report.clean(text) + "\n\n" + self.report.toPlainText())
        else:
            self._compose()

    def _github(self) -> None:
        url = problem_report.issue_url(REPO, problem_report.title(self.description.toPlainText()), self.report.toPlainText())
        QDesktopServices.openUrl(QUrl.fromEncoded(url.encode("ascii")))

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.report.toPlainText())
        self.state.setText(i18n.translate("Kopiert."))

    def _save_log(self) -> None:
        self.ctx.settings._export_diagnostics()

    def closeEvent(self, event) -> None:
        for worker in list(self._workers):
            worker.wait(3000)
        super().closeEvent(event)
