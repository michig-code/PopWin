"""Equalizer: Einstellungsseite (10 Regler, Presets, Installation von Equalizer APO) und kleiner Schnellzugang."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QInputDialog, QLabel, QProgressBar, QPushButton,
                               QSlider, QVBoxLayout, QWidget)

from core import equalizer, i18n


def _label(band: int) -> str:
    return f"{band // 1000} k" if band >= 1000 else str(band)


def _fill_presets(combo: QComboBox, controller) -> None:
    """Presets in die Auswahl; „Eigene Einstellung“ steht vorn, wenn die Regler zu keinem Preset passen."""
    combo.blockSignals(True)
    combo.clear()
    current = controller.settings().get("preset", "")
    names = list(controller.presets())
    if current not in names:
        combo.addItem(i18n.translate("Eigene Einstellung"), "")
    for name in names:
        combo.addItem(i18n.translate(name), name)
    combo.setCurrentIndex(max(0, combo.findData(current)))
    combo.blockSignals(False)


class EqualizerPage(QWidget):
    def __init__(self, ctx, page, check):
        super().__init__()
        self.ctx = ctx
        self.eq = ctx.equalizer
        # Installation
        form = page.group("Equalizer APO", full=True)
        self.status = QLabel(objectName="Muted")
        self.status.setWordWrap(True)
        form.addRow(self.status)
        row = QHBoxLayout()
        self.install = QPushButton(i18n.translate("Equalizer APO installieren"), objectName="Primary")
        self.install.clicked.connect(self._install)
        self.recheck = QPushButton(i18n.translate("Erneut prüfen"), objectName="Secondary")
        self.recheck.clicked.connect(self.eq.refresh)
        row.addWidget(self.install)
        row.addWidget(self.recheck)
        row.addStretch(1)
        form.addRow(row)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.hide()
        form.addRow(self.progress)
        self.explain = page.text(i18n.translate(
            "Der Equalizer wirkt auf den ganzen PC-Ton und braucht dafür den kostenlosen Audiotreiber Equalizer APO. "
            "PopWin lädt den offiziellen Installer von SourceForge, prüft ihn und startet ihn sichtbar mit Admin-Rechten, "
            "nie im Hintergrund. Wähle im Installer die Audiogeräte aus, auf denen der Equalizer wirken soll "
            "(zum Beispiel deine Lautsprecher oder dein Headset); danach kann ein Neustart nötig sein."))
        form.addRow(self.explain)

        # Regler
        form = page.group("Equalizer", full=True)
        self.enabled = QCheckBox(i18n.translate("Equalizer verwenden"))
        self.enabled.toggled.connect(lambda on: self.ctx.config.set("equalizer.enabled", on))
        form.addRow(self.enabled)
        row = QHBoxLayout()
        self.combo = QComboBox()
        self.combo.activated.connect(lambda _i: self.eq.apply_preset(self.combo.currentData() or ""))
        save = QPushButton(i18n.translate("Als Preset speichern …"), objectName="Secondary")
        save.clicked.connect(self._save)
        self.delete = QPushButton(i18n.translate("Preset löschen"), objectName="Secondary")
        self.delete.clicked.connect(self._delete)
        row.addWidget(self.combo, 1)
        row.addWidget(save)
        row.addWidget(self.delete)
        form.addRow(row)
        bands = QHBoxLayout()
        self.sliders: list[QSlider] = []
        self.values: list[QLabel] = []
        for index, band in enumerate(equalizer.BANDS):
            column = QVBoxLayout()
            value = QLabel("0", alignment=Qt.AlignmentFlag.AlignHCenter)
            slider = QSlider(Qt.Orientation.Vertical)
            slider.setRange(-24, 24)  # halbe dB
            slider.setFixedHeight(150)
            slider.setTickInterval(12)
            slider.setTickPosition(QSlider.TickPosition.TicksBothSides)
            slider.valueChanged.connect(lambda v, i=index: self._moved(i, v / 2))
            name = QLabel(_label(band), objectName="Muted", alignment=Qt.AlignmentFlag.AlignHCenter)
            column.addWidget(value)
            column.addWidget(slider, 1, Qt.AlignmentFlag.AlignHCenter)
            column.addWidget(name)
            bands.addLayout(column, 1)
            self.sliders.append(slider)
            self.values.append(value)
        form.addRow(bands)
        self.preamp = QLabel(objectName="Muted")
        form.addRow(self.preamp)
        self.error = QLabel(objectName="Muted")
        self.error.setWordWrap(True)
        form.addRow(self.error)
        page.note("Zehn Bänder von 32 Hz bis 16 kHz, je ±12 dB. PopWin senkt die Gesamtlautstärke automatisch ab, "
                  "wenn Bänder angehoben werden, damit der Ton nicht übersteuert. Ausgeschaltet bleibt der Ton unverändert.")

        self.eq.status_changed.connect(self.show_state)
        self.eq.download_progress.connect(self._progress)
        self.eq.install_finished.connect(self._finished)
        ctx.config.changed.connect(lambda key: key.startswith("equalizer.") and self.show_state())
        self.show_state()

    def _moved(self, index: int, value: float) -> None:
        if abs(self.eq.gains()[index] - value) > 1e-9:
            self.eq.set_band(index, value)

    def _save(self) -> None:
        name, ok = QInputDialog.getText(self, "PopWin", i18n.translate("Name des Presets:"))
        if ok and name.strip():
            if not self.eq.save_custom(name):
                self.error.setText(i18n.translate("Dieser Name ist nicht möglich (leer oder ein eingebautes Preset)."))

    def _delete(self) -> None:
        self.eq.delete_custom(self.combo.currentData() or "")

    def _install(self) -> None:
        self.install.setEnabled(False)
        self.progress.setValue(0)
        self.progress.show()
        self.error.setText("")
        self.eq.install()

    def _progress(self, percent: int) -> None:
        self.progress.setValue(percent)

    def _finished(self, ok: bool, message: str) -> None:
        self.progress.hide()
        self.install.setEnabled(not self.eq.installed)
        self.status.setText(i18n.translate(message))

    def show_state(self) -> None:
        eq = self.eq
        if eq.installed:
            self.status.setText(i18n.translate("Equalizer APO ist installiert."))
        elif not eq.installing:
            self.status.setText(i18n.translate("Equalizer APO ist nicht installiert."))
        self.install.setVisible(not eq.installed)
        self.recheck.setVisible(not eq.installed)
        self.explain.setVisible(not eq.installed)
        if not eq.installing:
            self.install.setEnabled(True)
        gains = eq.gains()
        for slider, value, gain in zip(self.sliders, self.values, gains):
            if slider.value() != round(gain * 2) and not slider.isSliderDown():
                slider.blockSignals(True)
                slider.setValue(round(gain * 2))
                slider.blockSignals(False)
            value.setText(f"{gain:+g}" if gain else "0")
        self.enabled.blockSignals(True)
        self.enabled.setChecked(eq.enabled())
        self.enabled.blockSignals(False)
        _fill_presets(self.combo, eq)
        self.delete.setEnabled(self.combo.currentData() in (eq.settings().get("custom") or {}))
        self.preamp.setText(i18n.translate("Automatische Absenkung gegen Übersteuern:") + f" {equalizer.auto_preamp(gains):g} dB")
        self.error.setText(i18n.translate(eq.error) if eq.error else "")
        for widget in (self.enabled, self.combo, *self.sliders):
            widget.setEnabled(eq.installed)


class QuickEqualizer(QWidget):
    """Für die Schnelleinstellungen: An/Aus und Preset-Auswahl. Ohne Equalizer APO bleibt der Block weg."""

    def __init__(self, ctx):
        super().__init__()
        self.eq = ctx.equalizer
        self.ctx = ctx
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        column.addWidget(QLabel(i18n.translate("Equalizer"), objectName="PanelTitle"))
        row = QHBoxLayout()
        self.check = QCheckBox(i18n.translate("An"))
        self.check.toggled.connect(lambda on: ctx.config.set("equalizer.enabled", on))
        self.combo = QComboBox()
        self.combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.combo.activated.connect(lambda _i: self.eq.apply_preset(self.combo.currentData() or ""))
        row.addWidget(self.check)
        row.addWidget(self.combo, 1)
        column.addLayout(row)
        self.refresh()

    def refresh(self) -> None:
        self.setVisible(self.eq.installed)
        self.check.blockSignals(True)
        self.check.setChecked(self.eq.enabled())
        self.check.blockSignals(False)
        _fill_presets(self.combo, self.eq)
