"""Einstellungsseite „Tastenkürzel“: Aktionen, Apps und Textbausteine frei belegen, mit sofortiger Konflikt-Anzeige."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton, QWidget,
)

from core import i18n, shortcuts
from ui.base import G, IconButton

KEY_NAMES = {
    Qt.Key.Key_Left: "left", Qt.Key.Key_Right: "right", Qt.Key.Key_Up: "up", Qt.Key.Key_Down: "down",
    Qt.Key.Key_PageUp: "pageup", Qt.Key.Key_PageDown: "pagedown", Qt.Key.Key_Home: "home", Qt.Key.Key_End: "end",
    Qt.Key.Key_Insert: "insert", Qt.Key.Key_Delete: "delete", Qt.Key.Key_Space: "space", Qt.Key.Key_Return: "enter",
    Qt.Key.Key_Enter: "enter", Qt.Key.Key_Tab: "tab", Qt.Key.Key_Plus: "plus", Qt.Key.Key_Minus: "minus",
    Qt.Key.Key_Comma: "comma", Qt.Key.Key_Period: "period",
    **{getattr(Qt.Key, f"Key_F{number}"): f"f{number}" for number in range(1, 13)},
}
MODIFIER_KEYS = (Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_Shift, Qt.Key.Key_Meta, Qt.Key.Key_AltGr)


def combo_text(modifiers, key: int) -> str:
    """Tastendruck als Kürzel-Text wie „ctrl+alt+r“; leer, wenn nur Umschalttasten gedrückt sind."""
    if key in MODIFIER_KEYS:
        return ""
    if Qt.Key.Key_A <= key <= Qt.Key.Key_Z or Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
        name = chr(key).lower()
    else:
        name = KEY_NAMES.get(Qt.Key(key), "")
    if not name:
        return ""
    parts = [label for flag, label in ((Qt.KeyboardModifier.ControlModifier, "ctrl"), (Qt.KeyboardModifier.AltModifier, "alt"),
                                       (Qt.KeyboardModifier.ShiftModifier, "shift"), (Qt.KeyboardModifier.MetaModifier, "win"))
             if modifiers & flag]
    if not parts and not name.startswith("f"):
        return ""  # ein einzelner Buchstabe ohne Strg/Alt/Win würde jede Eingabe abfangen
    return "+".join(parts + [name])


def pretty(keys: str) -> str:
    names = {"ctrl": "Strg", "alt": "Alt", "shift": "Umschalt", "win": "Win", "left": "←", "right": "→", "up": "↑",
             "down": "↓", "space": "Leertaste", "pageup": "Bild ↑", "pagedown": "Bild ↓", "delete": "Entf", "insert": "Einfg",
             "home": "Pos1", "end": "Ende", "enter": "Enter", "plus": "+", "minus": "-", "comma": ",", "period": "."}
    return " + ".join(names.get(part, part.upper()) for part in keys.split("+")) if keys else ""


class KeyField(QLineEdit):
    """Feld, das die nächste Tastenkombination aufnimmt. Entf/Rücktaste allein leert es, Esc bricht ab."""
    picked = Signal(str)

    def __init__(self, keys: str = "", parent=None):
        super().__init__(parent)
        self.keys = shortcuts.normalize(keys)
        self.setReadOnly(True)
        self.setPlaceholderText(i18n.translate("Klicken und Kürzel drücken"))
        self.setText(pretty(self.keys))
        self.setMinimumWidth(170)

    def set_keys(self, keys: str) -> None:
        self.keys = shortcuts.normalize(keys)
        self.setText(pretty(self.keys))

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.clearFocus()
            return
        if key in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete) and not event.modifiers():
            self.set_keys("")
            self.picked.emit("")
            return
        text = combo_text(event.modifiers(), key)
        if text:
            self.set_keys(text)
            self.picked.emit(self.keys)
            self.clearFocus()


class ShortcutPage(QWidget):
    """Lebt auf einer Seite der Einstellungen; die Felder schreiben direkt in die Einstellung `shortcuts`."""

    def __init__(self, ctx, page):
        super().__init__()
        self.ctx = ctx
        self.problems: dict[str, QLabel] = {}
        self.fields: dict[str, KeyField] = {}
        form = page.group("Tastenkürzel", full=True)
        enabled = QCheckBox(i18n.translate("Eigene Tastenkürzel verwenden"))
        enabled.setChecked(bool(self._settings().get("enabled", True)))
        enabled.toggled.connect(lambda on: self._store("enabled", on))
        form.addRow(enabled)
        page.note("Klick in ein Feld und drück die gewünschte Kombination. Entf leert es. Kombinationen mit der Windows-Taste "
                  "gehen auch; belegt Windows oder ein anderes Programm sie schon, steht das daneben.")
        self._own_keys(page)
        bindings = self._settings().get("bindings") or {}
        for group in shortcuts.GROUPS:
            box = page.group(group, full=True)
            for action, (label, action_group) in shortcuts.ACTIONS.items():
                if action_group != group:
                    continue
                field = KeyField(bindings.get(action, ""))
                field.picked.connect(lambda keys, a=action: self._bind(a, keys))
                self.fields[action] = field
                box.addRow(i18n.translate(label), self._with_problem(field))
        self.apps = self._list_section(page, "Apps starten", "apps", "Programm, Ordner oder Webseite", "target")
        self.snippets = self._list_section(page, "Textbausteine", "snippets", "Text, der getippt wird", "text")
        self.show_problems()

    def _own_keys(self, page) -> None:
        """Kürzel für Suche und Nova; standen früher auf deren eigenen Seiten. Gelten auch ohne „Eigene Tastenkürzel“."""
        form = page.group("Suche und Nova", full=True)
        for path, label in (("launcher.hotkey", "Suche öffnen (Launcher)"), ("nova.hotkey", "Nova öffnen")):
            field = KeyField(self.ctx.config.get(path) or "")
            field.picked.connect(lambda keys, p=path: self._store_own(p, keys))
            form.addRow(i18n.translate(label), field)
            if path == "launcher.hotkey":
                self.launcher_status = QLabel(objectName="Muted")
                self.launcher_status.setWordWrap(True)
                form.addRow(self.launcher_status)

    def _store_own(self, path: str, keys: str) -> None:
        self.ctx.config.set(path, keys)
        self.show_problems()

    # --- Einstellungen ------------------------------------------------------------
    def _settings(self) -> dict:
        return dict(self.ctx.config.get("shortcuts") or {})

    def _store(self, field: str, value) -> None:
        self.ctx.config.set(f"shortcuts.{field}", value)

    def _bind(self, action: str, keys: str) -> None:
        bindings = dict(self._settings().get("bindings") or {})
        if keys:
            bindings[action] = keys
        else:
            bindings.pop(action, None)
        self._store("bindings", bindings)
        self.show_problems()

    def _with_problem(self, field: KeyField) -> QWidget:
        host = QWidget()
        row = QHBoxLayout(host)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(field)
        problem = QLabel(objectName="Muted")
        problem.setStyleSheet("color: #E5484D;")
        row.addWidget(problem, 1)
        self.problems[id(field)] = problem
        return host

    # --- Apps und Textbausteine -------------------------------------------------------
    def _list_section(self, page, title: str, field: str, hint: str, value_key: str) -> QListWidget:
        form = page.group(title, full=True)
        listing = QListWidget()
        listing.setFixedHeight(110)
        form.addRow(listing)
        keys = KeyField()
        value = QLineEdit(placeholderText=i18n.translate(hint))
        add = QPushButton(i18n.translate("Hinzufügen"), objectName="Primary")
        remove = IconButton(G.TRASH, i18n.translate("Entfernen"))
        row = QHBoxLayout()
        row.addWidget(keys)
        row.addWidget(value, 1)
        row.addWidget(add)
        row.addWidget(remove)
        form.addRow(row)

        def fill() -> None:
            listing.clear()
            for item in self._settings().get(field) or []:
                text = item.get(value_key, "").replace("\n", " ⏎ ")
                listing.addItem(f"{pretty(shortcuts.normalize(item.get('keys', '')))}  →  {text[:70]}")

        def adding() -> None:
            if not keys.keys or not value.text().strip():
                return
            items = [item for item in self._settings().get(field) or []
                     if shortcuts.normalize(item.get("keys", "")) != keys.keys]
            self._store(field, items + [{"keys": keys.keys, value_key: value.text().strip()}])
            keys.set_keys("")
            value.clear()
            fill()
            self.show_problems()

        def removing() -> None:
            items = list(self._settings().get(field) or [])
            if 0 <= listing.currentRow() < len(items):
                del items[listing.currentRow()]
                self._store(field, items)
                fill()
                self.show_problems()

        add.clicked.connect(adding)
        remove.clicked.connect(removing)
        fill()
        return listing

    # --- Konflikte ---------------------------------------------------------------------
    def show_problems(self) -> None:
        """Doppelt vergebene, von PopWin selbst genutzte und von Windows belegte Kürzel neben den Feldern anzeigen."""
        found = shortcuts.entries(self._settings() | {"enabled": True})
        problems = shortcuts.conflicts(found, self.ctx.reserved_hotkeys())
        for keys, reason in (getattr(self.ctx, "shortcut_problems", {}) or {}).items():
            problems.setdefault(keys, reason)
        for field in self.fields.values():
            label = self.problems.get(id(field))
            if label is not None:
                reason = problems.get(field.keys, "") if field.keys else ""
                label.setText(i18n.translate(reason[:1].upper() + reason[1:]) if reason else "")
