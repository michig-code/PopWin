"""Bereich 🔧 Werkzeuge und Rechte: Freigabe-Modus, Arbeitsordner, Grenzen pro Aufgabe, Zugriffe und eine Regel pro
Werkzeug. Die Entscheidung selbst fällt in core/nova/permissions.py; hier wird nur eingestellt."""
from __future__ import annotations

import unicodedata
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDoubleSpinBox, QFileDialog, QGridLayout, QHBoxLayout, QSpinBox, QWidget

from core import i18n
from core.nova import permissions
from ui.nova import widgets as w

KIND_ORDER = (permissions.READ, permissions.WRITE, permissions.DELETE, permissions.OPEN, permissions.CHANGE,
              permissions.INPUT, permissions.COMMAND, permissions.FREE)
SWITCHES = (("allow_screen", "Bildschirm ansehen", "Nova darf Bildschirmfotos machen."),
            ("allow_input", "Maus und Tastatur steuern", "Klicken, tippen und Fenster bedienen."),
            ("allow_memory", "Gedächtnis benutzen", "Fakten über dich merken und nutzen."))
NEEDS_NAMES = {key: name for key, name, _hint in SWITCHES}
FREE_RULES = ((permissions.RULE_MODE, "An"), (permissions.RULE_OFF, "Aus"))
SHORT_RULES = {permissions.RULE_MODE: "Wie der Modus", permissions.RULE_ALLOW: "Immer erlauben",
               permissions.RULE_ASK: "Immer fragen", permissions.RULE_OFF: "Aus"}
DESCRIPTION_LENGTH = 90


def sort_key(text: str) -> str:
    """Umlaute wie ihr Grundbuchstabe: „Ändert“ steht bei A, nicht hinter Z."""
    return "".join(char for char in unicodedata.normalize("NFKD", i18n.translate(text)) if not unicodedata.combining(char)).casefold()


def short(text: str, length: int = DESCRIPTION_LENGTH) -> str:
    """Erster Satz, höchstens `length` Zeichen."""
    line = " ".join((text or "").split())
    first = line.split(". ")[0].rstrip(".")
    first = first if len(first) <= length else first[:length - 1].rstrip() + "…"
    return first


def badge_for(spec, settings: dict, available: bool) -> tuple[str, str]:
    """(Text, Ton) des Abzeichens: läuft das Werkzeug jetzt ohne Nachfrage?"""
    rule = (settings.get("tool_rules") or {}).get(spec.name, permissions.RULE_MODE)
    if not available or rule == permissions.RULE_OFF:
        return "aus", "off"
    if rule == permissions.RULE_ALLOW:
        return "frei", "good"
    if rule == permissions.RULE_ASK:
        return "fragt", "warn"
    action = permissions.mode_default(spec.kind, settings.get("approval_mode", permissions.ASK), {},
                                      permissions.work_folder(settings))
    return ("frei", "good") if action == permissions.ALLOW else ("fragt", "warn")


class ToolRow(QWidget):
    """Ein Werkzeug: Symbol, Karten-Text, kurze Beschreibung, Abzeichen frei/fragt und die eigene Regel."""

    def __init__(self, page: "ToolsPage", spec):
        super().__init__()
        self.page = page
        self.spec = spec
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 7, 0, 7)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(2)
        icon = w.label(spec.icon or "•", "NovaTitle")
        icon.setFixedWidth(22)
        icon.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        grid.addWidget(icon, 0, 0, 2, 1)
        self.card = w.ElidedLabel(spec.card or spec.name, "NovaText")
        grid.addWidget(self.card, 0, 1)
        self.badge = w.badge("frei", "good")
        grid.addWidget(self.badge, 0, 2, Qt.AlignmentFlag.AlignRight)
        self.description = w.ElidedLabel(short(spec.description), "NovaMuted", tooltip=False)
        grid.addWidget(self.description, 1, 1)
        self.rule = w.button("", "chip", self._pick)
        grid.addWidget(self.rule, 1, 2, Qt.AlignmentFlag.AlignRight)
        grid.setColumnStretch(1, 1)
        tip = f"{i18n.translate(spec.description)}\n\n{spec.name}"
        for item in (self, self.card, self.description):
            item.setToolTip(tip)

    def show_state(self, settings: dict, available: set[str]) -> None:
        rule = (settings.get("tool_rules") or {}).get(self.spec.name, permissions.RULE_MODE)
        names = dict(FREE_RULES) if self.spec.kind == permissions.FREE else SHORT_RULES
        self.rule.setText(i18n.translate(names.get(rule, names[permissions.RULE_MODE])) + "  ▾")
        w.set_flag(self.rule, "set", rule != permissions.RULE_MODE)
        text, tone = badge_for(self.spec, settings, self.spec.name in available)
        w.set_badge(self.badge, text, tone)
        need = self.spec.needs
        blocked = need and need != "optional" and not settings.get(need)
        self.badge.setToolTip(i18n.translate("Braucht „{}“.").replace("{}", i18n.translate(NEEDS_NAMES.get(need, need)))
                              if blocked else "")

    def _pick(self) -> None:
        settings = self.page.settings()
        current = (settings.get("tool_rules") or {}).get(self.spec.name, permissions.RULE_MODE)
        if self.spec.kind == permissions.FREE:
            choices = list(FREE_RULES)
        else:
            choices = [(rule, permissions.RULE_NAMES[rule]) for rule in permissions.RULES]
        w.pick_menu(self.rule, self.page.colors, choices, current, lambda rule: self.page.set_rule(self.spec.name, rule))


class ToolsPage(w.Page):
    """Freigabe-Modus, Arbeitsordner, Grenzen, Zugriffe, Werkzeuge mit Regeln und „Alles rückgängig“."""

    def __init__(self, ctx):
        super().__init__(ctx)
        self.nova = ctx.nova
        self.config = ctx.config
        self._undo_note = ""  # Ergebnis des letzten „Alles rückgängig“
        self._own = False  # eigene Änderung: config.changed nicht noch einmal auswerten

        self.body.addWidget(w.section("Freigabe"))
        self.mode = w.Segment([(mode, permissions.MODE_NAMES[mode]) for mode in permissions.MODES], self.nova.mode())
        self.mode.changed.connect(self.nova.set_mode)
        self.body.addWidget(self.mode, 0, Qt.AlignmentFlag.AlignLeft)
        self.mode_hint = w.label("", "NovaMuted", wrap=True)
        self.mode_hint.setContentsMargins(4, 2, 0, 0)
        self.body.addWidget(self.mode_hint)

        self.body.addWidget(self._gap(w.section("Arbeitsordner")))
        self.folder = w.ElidedLabel("", "NovaText", Qt.TextElideMode.ElideMiddle)
        self.body.addWidget(self.folder)
        self.folder_hint = w.label("", "NovaMuted", wrap=True)
        self.body.addWidget(self.folder_hint)
        folder_row = QHBoxLayout()
        folder_row.setSpacing(6)
        folder_row.setContentsMargins(0, 4, 0, 0)
        folder_row.addWidget(w.button("Ändern …", "", self.choose_folder))
        folder_row.addWidget(w.button("Öffnen", "", self.open_folder))
        self.folder_reset = w.button("Standard", "", lambda: self._set("work_folder", ""))
        folder_row.addWidget(self.folder_reset)
        folder_row.addStretch(1)
        self.body.addLayout(folder_row)

        self.body.addWidget(self._gap(w.section("Grenzen pro Aufgabe")))
        self.steps = QSpinBox()
        self.steps.setRange(5, 500)
        self.steps.setSingleStep(5)
        self.steps.setFixedWidth(64)
        self.steps.valueChanged.connect(lambda value: self._set("max_steps", int(value)))
        self.body.addWidget(w.Line("Schritte", w.stepper(self.steps), "Danach fragt Nova, ob sie weitermachen soll."))
        self.cost = QDoubleSpinBox()
        self.cost.setRange(0.05, 20.0)
        self.cost.setDecimals(2)
        self.cost.setSingleStep(0.05)
        self.cost.setSuffix(" €")
        self.cost.setFixedWidth(76)
        self.cost.valueChanged.connect(lambda value: self._set("max_cost", round(float(value), 2)))
        self.body.addWidget(w.Line("Kosten", w.stepper(self.cost), "Geschätzt, pro Aufgabe."))
        for box in (self.steps, self.cost):
            box.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            box.installEventFilter(self)

        self.body.addWidget(self._gap(w.section("Zugriff")))
        self.switches: dict[str, w.Switch] = {}
        for key, name, hint in SWITCHES:
            switch = w.Switch()
            switch.clicked.connect(lambda on, key=key: self._set(key, bool(on)))
            self.switches[key] = switch
            self.body.addWidget(w.Line(name, switch, hint))

        head = QHBoxLayout()
        head.setContentsMargins(0, 16, 0, 4)
        head.addWidget(w.section("Werkzeuge"), 1)
        self.body.addLayout(head)
        self.search = w.search_field("Werkzeuge suchen …")
        self.search.textChanged.connect(lambda _text: self._filter())
        self.body.addWidget(self.search)
        self.rows: list[ToolRow] = []
        self.groups: list[tuple[QWidget, list[ToolRow]]] = []
        self._build_tools()

        self.body.addWidget(self._gap(w.section("Rückgängig")))
        undo_row = QHBoxLayout()
        self.undo = w.button("Alles rückgängig (letzte Aufgabe)", "", self.undo_task)
        undo_row.addWidget(self.undo)
        undo_row.addStretch(1)
        self.body.addLayout(undo_row)
        self.undo_hint = w.label("", "NovaMuted", wrap=True)
        self.body.addWidget(self.undo_hint)

        self.finish()
        self.refresh()
        self.nova.mode_changed.connect(lambda _mode: self.later())
        self.nova.busy_changed.connect(lambda _busy: self._new_activity())
        self.nova.change.connect(lambda _data: self._new_activity())
        self.config.changed.connect(self._config_changed)

    @staticmethod
    def _gap(widget):
        widget.setContentsMargins(0, 16, 0, 2)
        return widget

    def eventFilter(self, watched, event) -> bool:
        """Mausrad über einem Zahlenfeld scrollt den Bereich, solange es keinen Fokus hat."""
        if event.type() == event.Type.Wheel and not watched.hasFocus():
            event.ignore()
            return True
        return super().eventFilter(watched, event)

    # --- Einstellungen ------------------------------------------------------------------------
    def settings(self) -> dict:
        return dict(self.config.get("nova") or {})

    def _set(self, key: str, value) -> None:
        if self.config.get(f"nova.{key}") == value:
            return
        self._own = True
        try:
            self.config.set(f"nova.{key}", value)
        finally:
            self._own = False
        self.refresh()

    def set_rule(self, name: str, rule: str) -> None:
        """Eigene Regel für ein Werkzeug; „Wie der Modus“ entfernt den Eintrag."""
        rules = dict(self.config.get("nova.tool_rules") or {})
        if rule:
            rules[name] = rule
        else:
            rules.pop(name, None)
        self._own = True
        try:
            self.config.set("nova.tool_rules", rules)
        finally:
            self._own = False
        self.refresh()

    def _config_changed(self, key: str) -> None:
        if not self._own and (key == "nova" or key.startswith("nova.")):
            self.later()

    # --- Aufbau ---------------------------------------------------------------------------------
    def _build_tools(self) -> None:
        specs = [spec for spec in self.nova.toolset.specs.values()
                 if spec.needs != "optional" or self.nova.toolset.dev]
        for kind in KIND_ORDER + tuple(sorted({s.kind for s in specs} - set(KIND_ORDER))):
            group = [spec for spec in specs if spec.kind == kind]
            if not group:
                continue
            header = w.label(permissions.KIND_NAMES.get(kind, kind), "NovaSub")
            header.setContentsMargins(0, 10, 0, 0)
            self.body.addWidget(header)
            rows = []
            for spec in sorted(group, key=lambda spec: sort_key(spec.card or spec.name)):
                row = ToolRow(self, spec)
                self.body.addWidget(row)
                rows.append(row)
            self.rows += rows
            self.groups.append((header, rows))

    def _filter(self) -> None:
        query = " ".join(self.search.text().split()).casefold()
        for header, rows in self.groups:
            visible = 0
            for row in rows:
                spec = row.spec
                hay = f"{spec.name} {i18n.translate(spec.card)} {i18n.translate(spec.description)}".casefold()
                row.setVisible(not query or query in hay)
                visible += row.isVisibleTo(self)
            header.setVisible(bool(visible))

    def refresh(self) -> None:
        settings = self.settings()
        mode = self.nova.mode()
        self.mode.set_value(mode)
        self.mode_hint.setText(permissions.MODE_HINTS.get(mode, ""))
        chosen = str(settings.get("work_folder") or "").strip()
        self.folder.set_full(str(permissions.work_folder(settings)))
        self.folder_hint.setText("Hier darf Nova frei schreiben; außerhalb fragt sie vor dem Überschreiben." if not chosen
                                 else "Eigener Ordner. Außerhalb fragt Nova vor dem Überschreiben.")
        self.folder_reset.setVisible(bool(chosen))
        for box, key, fallback in ((self.steps, "max_steps", 40), (self.cost, "max_cost", 0.5)):
            box.blockSignals(True)
            box.setValue(settings.get(key) or fallback)
            box.blockSignals(False)
        for key, switch in self.switches.items():
            switch.set_on(bool(settings.get(key)))
        available = {spec.name for spec in self.nova.toolset.available(dict(settings, tool_rules={}))}
        for row in self.rows:
            row.show_state(settings, available)
        self._filter()
        self._show_undo()

    def _show_undo(self) -> None:
        task = getattr(self.nova, "task_id", "")
        count = len(self.nova.journal.applied(task)) if task else 0
        busy = bool(getattr(self.nova, "busy", False))
        self.undo.setEnabled(count > 0 and not busy)
        if busy:
            text = "Geht, sobald Nova fertig ist."
        elif self._undo_note:
            text = self._undo_note
        elif count > 1:
            text = i18n.translate("Nimmt {} Dateiänderungen der letzten Aufgabe zurück.").replace("{}", str(count))
        elif count == 1:
            text = "Nimmt die Dateiänderung der letzten Aufgabe zurück."
        else:
            text = "Keine Dateiänderungen zum Zurücknehmen."
        self.undo_hint.setText(text)

    def _new_activity(self) -> None:
        self._undo_note = ""
        self._show_undo()

    # --- Knöpfe ---------------------------------------------------------------------------------
    def choose_folder(self) -> None:
        start = str(permissions.work_folder(self.settings()))
        chosen = QFileDialog.getExistingDirectory(self, i18n.translate("Arbeitsordner wählen"), start)
        if chosen:
            self._set("work_folder", str(Path(chosen)))

    def open_folder(self) -> None:
        folder = permissions.work_folder(self.settings())
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def undo_task(self) -> None:
        count = self.nova.undo_task()
        if count == 1:
            text = "1 Änderung zurückgenommen."
        elif count:
            text = i18n.translate("{} Änderungen zurückgenommen.").replace("{}", str(count))
        else:
            text = "Nichts zurückzunehmen."
        self._undo_note = i18n.translate(text)
        self._show_undo()
