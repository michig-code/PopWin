"""Einstellungsseite „Profile“: anlegen aus den aktuellen Einstellungen, Bereiche und Auslöser festlegen, Reihenfolge ziehen."""
from __future__ import annotations

import copy
from pathlib import Path

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QFileDialog, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QWidget,
)

from core import i18n, profiles
from core.monitor_manager import screen_key

DAYS = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")


class ProfilePage(QWidget):
    def __init__(self, ctx, page, check):
        super().__init__()
        self.ctx = ctx
        self._loading = False
        form = page.group("Profile", full=True)
        form.addRow(check("profiles.enabled", "Profile verwenden"))
        self.active = QLabel(objectName="Muted")
        form.addRow(self.active)
        self.listing = QListWidget()
        self.listing.setFixedHeight(140)
        self.listing.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)  # oben gewinnt
        self.listing.model().rowsMoved.connect(lambda *_args: self._store_order())
        self.listing.currentRowChanged.connect(lambda _row: self._show_selected())
        form.addRow(self.listing)
        row = QHBoxLayout()
        for label, handler, kind in (("Neues Profil …", self._create, "Primary"), ("Jetzt verwenden", self._use, "Secondary"),
                                     ("Kein Profil", lambda: self.ctx.profiles.choose(""), "Secondary"),
                                     ("Löschen", self._delete, "Secondary")):
            button = QPushButton(i18n.translate(label), objectName=kind)
            button.clicked.connect(handler)
            row.addWidget(button)
        form.addRow(row)
        row = QHBoxLayout()
        for label, handler in (("Dauerhaft übernehmen", self._apply_permanently), ("Exportieren …", self._export),
                               ("Importieren …", self._import)):
            button = QPushButton(i18n.translate(label), objectName="Secondary")
            button.clicked.connect(handler)
            row.addWidget(button)
        form.addRow(row)
        page.note("Die Reihenfolge zählt: Treffen mehrere Profile zu, gilt das oberste. Ziehen ändert sie. Ein Wechsel von Hand "
                  "hält, bis sich bei einem Auslöser etwas ändert. Ohne passendes Profil stellt PopWin den Ausgangsstand wieder her.")
        page.note("Ein Profil ohne Auslöser gilt nur, wenn du es wählst. Mit „Alle Einstellungen“ ersetzt es die früheren "
                  "Presets. „Dauerhaft übernehmen“ setzt seine Werte fest, ohne später zurückzuschalten.")

        form = page.group("Ausgewähltes Profil", full=True)
        self.area_boxes: dict[str, QCheckBox] = {}
        grid = QGridLayout()
        for index, (area, (label, _paths)) in enumerate(profiles.AREAS.items()):
            box = QCheckBox(i18n.translate(label))
            box.toggled.connect(lambda _on, a=area: self._toggle_area(a))
            self.area_boxes[area] = box
            grid.addWidget(box, index // 2, index % 2)
        form.addRow(i18n.translate("Ändert"), self._wrap(grid))
        recapture = QPushButton(i18n.translate("Aktuelle Einstellungen übernehmen"), objectName="Secondary")
        recapture.clicked.connect(self._recapture)
        form.addRow("", recapture)
        self.apps = QLineEdit(placeholderText=i18n.translate("z. B. steam.exe, valorant.exe"))
        self.apps.editingFinished.connect(self._store_triggers)
        form.addRow(i18n.translate("Wenn diese Apps laufen"), self.apps)
        self.day_boxes = []
        days = QHBoxLayout()
        for day in DAYS:
            box = QCheckBox(i18n.translate(day))
            box.toggled.connect(lambda _on: self._store_triggers())
            self.day_boxes.append(box)
            days.addWidget(box)
        self.time_from = QLineEdit(placeholderText="09:00")
        self.time_to = QLineEdit(placeholderText="17:00")
        for field in (self.time_from, self.time_to):
            field.setFixedWidth(70)
            field.editingFinished.connect(self._store_triggers)
        days.addWidget(QLabel(i18n.translate("von")))
        days.addWidget(self.time_from)
        days.addWidget(QLabel(i18n.translate("bis")))
        days.addWidget(self.time_to)
        days.addStretch(1)
        form.addRow(i18n.translate("Zu diesen Zeiten"), self._wrap(days))
        self.screens = QCheckBox(i18n.translate("Mit genau den Bildschirmen, die jetzt angeschlossen sind"))
        self.screens.toggled.connect(lambda _on: self._store_triggers())
        form.addRow(i18n.translate("Bildschirme"), self.screens)
        self.editor = form
        ctx.config.changed.connect(lambda key: key.startswith("profiles") and not self._loading and self.fill())
        self.fill()

    @staticmethod
    def _wrap(layout) -> QWidget:
        host = QWidget()
        host.setLayout(layout)
        layout.setContentsMargins(0, 0, 0, 0)
        return host

    # --- Daten -------------------------------------------------------------------
    def _list(self) -> list[dict]:
        return copy.deepcopy(self.ctx.config.get("profiles.list") or [])

    def _store(self, items: list[dict]) -> None:
        self._loading = True
        try:
            self.ctx.config.set("profiles.list", items)
        finally:
            self._loading = False

    def _selected(self) -> tuple[int, dict | None]:
        row = self.listing.currentRow()
        items = self._list()
        return (row, items[row]) if 0 <= row < len(items) else (row, None)

    def fill(self) -> None:
        current = self.listing.currentRow()
        self.listing.blockSignals(True)
        self.listing.clear()
        active = self.ctx.config.get("profiles.active", "")
        for profile in self._list():
            marker = "  ●" if profile["name"] == active else ""
            QListWidgetItem(f"{profile['name']}{marker}", self.listing)
        self.listing.setCurrentRow(min(max(0, current), self.listing.count() - 1))
        self.listing.blockSignals(False)
        self.active.setText(i18n.translate("Aktives Profil: {}").replace("{}", active or i18n.translate("kein Profil")))
        self._show_selected()

    def _show_selected(self) -> None:
        _row, profile = self._selected()
        self._loading = True
        try:
            enabled = profile is not None
            for box in [*self.area_boxes.values(), *self.day_boxes, self.screens]:
                box.setEnabled(enabled)
            self.apps.setEnabled(enabled)
            if profile is None:
                return
            areas = set(profile.get("areas") or [])
            for area, box in self.area_boxes.items():
                box.setChecked(area in areas)
            triggers = profile.get("triggers") or {}
            self.apps.setText(", ".join(triggers.get("apps") or []))
            schedule = (triggers.get("schedule") or [{}])[0]
            days = set(schedule.get("days") or [])
            for index, box in enumerate(self.day_boxes):
                box.setChecked(index in days)
            self.time_from.setText(schedule.get("from", ""))
            self.time_to.setText(schedule.get("to", ""))
            self.screens.setChecked(bool(triggers.get("screens")))
        finally:
            self._loading = False

    # --- Bearbeiten ----------------------------------------------------------------
    def _create(self) -> None:
        name, ok = QInputDialog.getText(self, "PopWin", i18n.translate("Name des Profils, z. B. „Arbeit“ oder „Gaming“:"))
        if not ok:
            return
        items = self._list()
        areas = ["theme", "mode", "wallpaper"]
        profile = {"name": profiles.unique_name(name, items), "enabled": True, "areas": areas,
                   "values": self.ctx.profiles.capture(areas), "triggers": {}}  # weitere Bereiche merkt es beim Ankreuzen
        self._store(items + [profile])
        self.fill()
        self.listing.setCurrentRow(len(items))

    def _recapture(self) -> None:
        row, profile = self._selected()
        if profile is None:
            return
        items = self._list()
        items[row]["values"] = self.ctx.profiles.capture(list(items[row].get("areas") or []))
        self._store(items)
        QMessageBox.information(self, "PopWin", i18n.translate("Das Profil merkt sich jetzt die aktuellen Einstellungen."))

    def _toggle_area(self, area: str) -> None:
        row, profile = self._selected()
        if profile is None or self._loading:
            return
        items = self._list()
        wanted = [name for name, box in self.area_boxes.items() if box.isChecked()]
        items[row]["areas"] = wanted
        values = items[row].setdefault("values", {})
        if area in wanted and area not in values:
            values.update(self.ctx.profiles.capture([area]))
        self._store(items)

    def _store_triggers(self) -> None:
        row, profile = self._selected()
        if profile is None or self._loading:
            return
        items = self._list()
        apps = [app.strip().lower() for app in self.apps.text().replace(";", ",").split(",") if app.strip()]
        days = [index for index, box in enumerate(self.day_boxes) if box.isChecked()]
        schedule = []
        if days and self.time_from.text().strip() and self.time_to.text().strip():
            schedule.append({"days": days, "from": self.time_from.text().strip(), "to": self.time_to.text().strip()})
        screens = sorted(screen_key(screen) for screen in QGuiApplication.screens()) if self.screens.isChecked() else []
        old = items[row].get("triggers") or {}
        if self.screens.isChecked() and old.get("screens"):
            screens = old["screens"]  # einmal gemerkt, bleibt der Aufbau, auch wenn gerade andere Bildschirme dran sind
        items[row]["triggers"] = {"apps": apps, "schedule": schedule, "screens": screens}
        self._store(items)

    def _store_order(self) -> None:
        names = [self.listing.item(index).text().replace("  ●", "") for index in range(self.listing.count())]
        by_name = {profile["name"]: profile for profile in self._list()}
        self._store([by_name[name] for name in names if name in by_name])

    def _use(self) -> None:
        _row, profile = self._selected()
        if profile is not None:
            self.ctx.profiles.choose(profile["name"])

    def _apply_permanently(self) -> None:
        _row, profile = self._selected()
        if profile is None:
            return
        if QMessageBox.question(self, "PopWin", i18n.translate("Die Werte von „{}“ fest übernehmen? Deine jetzigen Einstellungen "
                                                               "in diesen Bereichen werden dabei ersetzt.").replace("{}", profile["name"])) \
                != QMessageBox.StandardButton.Yes:
            return
        self.ctx.profiles.apply_permanently(profile["name"])

    def _export(self) -> None:
        _row, profile = self._selected()
        if profile is None:
            return
        target, _ = QFileDialog.getSaveFileName(self, i18n.translate("Profil exportieren"),
                                                str(Path.home() / f"PopWin {profile['name']}.json"), "PopWin (*.json)")
        if target:
            try:
                self.ctx.profiles.export(profile["name"], Path(target))
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, "PopWin", str(exc))

    def _import(self) -> None:
        source, _ = QFileDialog.getOpenFileName(self, i18n.translate("Profil importieren"), str(Path.home()), "PopWin (*.json)")
        if not source:
            return
        try:
            name = self.ctx.profiles.import_file(Path(source))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "PopWin", str(exc))
            return
        self.fill()
        names = [item["name"] for item in self._list()]
        if name in names:
            self.listing.setCurrentRow(names.index(name))

    def _delete(self) -> None:
        row, profile = self._selected()
        if profile is None:
            return
        items = self._list()
        del items[row]
        if self.ctx.config.get("profiles.active") == profile["name"]:
            self.ctx.profiles.choose("")
        self._store(items)
        self.fill()
