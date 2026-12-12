"""Leistungs-Prüfung: Auslastung, größte Verbraucher (beenden oder bremsen, mit Rückfrage) und eine KI-Einschätzung über
den Key der Suche. Die KI rät nur, ausgeführt wird nichts ohne Klick."""
from __future__ import annotations

import logging
import time

import psutil
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from core import i18n, perf_watch
from ui.window_frame import NativeWindow

log = logging.getLogger(__name__)
TOP = 8


class MeasureWorker(QThread):
    """Misst zweimal im Abstand von einer Sekunde, damit die CPU-Anteile stimmen."""
    measured = Signal(float, float, list)

    def run(self) -> None:
        try:
            from core.system_status import ProcessLoad
            load = ProcessLoad()
            psutil.cpu_percent(None)
            load.read(TOP)
            time.sleep(1.0)
            consumers = load.read(TOP)
            cpu = psutil.cpu_percent(None)
            ram = psutil.virtual_memory().percent
        except Exception as exc:  # noqa: BLE001 - eine Messung ist nie wichtig genug zum Abstürzen
            log.warning("Leistungs-Messung fehlgeschlagen: %s", exc)
            cpu, ram, consumers = 0.0, 0.0, []
        self.measured.emit(float(cpu), float(ram), list(consumers))


class AnalysisWorker(QThread):
    answered = Signal(str)

    def __init__(self, key: str, models: list[str], prompt: str, system: str, parent=None, provider=None):
        super().__init__(parent)
        self.key, self.models, self.prompt, self.system = key, models, prompt, system
        self.provider = provider

    def run(self) -> None:
        from core.gemini_client import friendly_error, generate
        try:
            text, _model = generate(self.key, self.models, self.prompt, self.system, self.provider)
        except Exception as exc:  # noqa: BLE001
            text = i18n.translate("Die KI-Analyse hat nicht geklappt: {}").replace("{}", friendly_error(exc))
        self.answered.emit(text.strip())


class PerfCheckWindow(NativeWindow):
    def __init__(self, ctx):
        super().__init__(ctx, i18n.translate("Leistung prüfen"))
        self._workers: set[QThread] = set()
        self.consumers: list[tuple[str, float, float, str]] = []
        lay = QVBoxLayout(self.content)
        lay.setContentsMargins(20, 12, 20, 16)
        lay.setSpacing(10)
        head = QHBoxLayout()
        self.summary = QLabel(objectName="PanelTitle")
        head.addWidget(self.summary, 1)
        self.again = QPushButton(i18n.translate("Neu messen"), objectName="Secondary")
        self.again.clicked.connect(self.measure)
        head.addWidget(self.again)
        lay.addLayout(head)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([i18n.translate("Programm"), "CPU", "RAM", ""])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        lay.addWidget(self.table, 1)
        lay.addWidget(QLabel(i18n.translate("KI-Einschätzung"), objectName="PanelTitle"))
        self.analysis = QLabel(wordWrap=True)
        self.analysis.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.analysis.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.analysis.setMinimumHeight(120)
        lay.addWidget(self.analysis)
        lay.addWidget(QLabel(i18n.translate("Teile von Windows und PopWin lassen sich hier nicht beenden. Die KI gibt "
                                            "nur Tipps, ausgeführt wird nichts ohne deinen Klick."),
                             objectName="Muted", wordWrap=True))
        self.resize(760, 620)

    # --- Messen --------------------------------------------------------------------------
    def measure(self) -> None:
        self.again.setEnabled(False)
        self.summary.setText(i18n.translate("Messe …"))
        self.analysis.setText("")
        self._start(MeasureWorker(self), "measured", self._measured)

    def _start(self, worker: QThread, signal: str, slot) -> None:
        getattr(worker, signal).connect(slot)
        worker.finished.connect(lambda w=worker: (self._workers.discard(w), w.deleteLater()))
        self._workers.add(worker)
        worker.start()

    def _measured(self, cpu: float, ram: float, consumers: list) -> None:
        self.again.setEnabled(True)
        self.cpu, self.ram, self.consumers = cpu, ram, consumers
        self.summary.setText(i18n.translate("CPU {} % · Arbeitsspeicher {} %")
                             .replace("{}", str(round(cpu)), 1).replace("{}", str(round(ram)), 1))
        self._fill()
        self._analyse()

    def _fill(self) -> None:
        self.table.setRowCount(len(self.consumers))
        for row, (name, cpu, ram, path) in enumerate(self.consumers):
            item = QTableWidgetItem(name)
            item.setToolTip(path or name)
            self.table.setItem(row, 0, item)
            self.table.setItem(row, 1, QTableWidgetItem(f"{cpu:.0f} %"))
            self.table.setItem(row, 2, QTableWidgetItem(f"{ram:.1f} %"))
            self.table.setCellWidget(row, 3, self._actions(name))

    def _actions(self, name: str) -> QWidget:
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(4, 0, 4, 0)
        slower = QPushButton(i18n.translate("Priorität senken"), objectName="Secondary")
        stop = QPushButton(i18n.translate("Beenden"), objectName="Secondary")
        protected = perf_watch.is_protected(name)
        for button in (slower, stop):
            button.setEnabled(not protected)
            if protected:
                button.setToolTip(i18n.translate("Teil von Windows oder PopWin"))
            row.addWidget(button)
        slower.clicked.connect(lambda: self._act(name, False))
        stop.clicked.connect(lambda: self._act(name, True))
        return box

    def _act(self, name: str, end: bool) -> None:
        question = (i18n.translate("„{}“ beenden? Nicht gespeicherte Arbeit darin geht verloren.") if end
                    else i18n.translate("„{}“ auf niedrigere Priorität setzen? Es läuft dann langsamer, der Rest flüssiger."))
        if QMessageBox.question(self, i18n.translate("Leistung prüfen"),
                                question.replace("{}", name)) != QMessageBox.StandardButton.Yes:
            return
        count = perf_watch.terminate(name) if end else perf_watch.lower_priority(name)
        if not count:
            QMessageBox.information(self, i18n.translate("Leistung prüfen"),
                                    i18n.translate("Das ging nicht. Vielleicht braucht es Administratorrechte."))
        if end:
            self.measure()

    # --- KI ------------------------------------------------------------------------------
    def _analyse(self) -> None:
        if not self.consumers:
            self.analysis.setText(i18n.translate("Keine Messwerte. Versuch es mit „Neu messen“."))
            return
        from core import ai_providers
        provider, key, models = ai_providers.search_setup(self.ctx.config)
        if not key:
            self.analysis.setText(i18n.translate("Für die KI-Analyse fehlt ein API-Key. Trag ihn unter Einstellungen › "
                                                 "KI & Modelle ein, dann erklärt PopWin hier, was los ist."))
            return
        self.analysis.setText(i18n.translate("KI analysiert …"))
        language = i18n.language_name(i18n.wanted_language(self.ctx.config.get("language", "system")))
        system = perf_watch.SYSTEM_PROMPT.replace("{}", language)
        prompt = perf_watch.analysis_prompt(self.cpu, self.ram, self.consumers)
        self._start(AnalysisWorker(key, models, prompt, system, self, provider),
                    "answered", self.analysis.setText)

    def present(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()
        self.measure()

    def closeEvent(self, event) -> None:
        for worker in list(self._workers):
            worker.wait(3000)
        super().closeEvent(event)
