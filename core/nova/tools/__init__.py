"""Das Werkzeug-Register der neuen Nova.

Jedes Werkzeug hat eine Beschreibung für die KI, eine Art (Rechtestufe, siehe permissions.py) und einen Text für die
Schritt-Karte (catalog.py). Ausgeführt werden die bestehenden Werkzeuge weiter von core/nova_tools.Toolbox; die neuen
(own.py) erledigt das Register selbst, Dateiänderungen immer über das Journal mit Diff und Sicherung.

Das Register importiert weder Windows noch Qt: Die Tests geben ihm eine Attrappe als Toolbox.
"""
from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass

from core.nova import permissions
from core.nova.edits import Change, EditJournal, replace_once
from core.nova.tasks import TaskList
from core.nova.tools import catalog
from core.nova.tools.own import OWN_BY_NAME, OWN_TOOLS

GRID = 1000
APPROVAL_PREVIEW = 600


@dataclass(frozen=True)
class Spec:
    name: str
    kind: str
    icon: str
    card: str
    description: str
    parameters: dict
    required: tuple[str, ...]
    needs: str
    own: bool


@dataclass
class Preview:
    detail: str  # was der Host vor dem Ja liest: immer der echte Inhalt
    dangerous: bool = False
    change: Change | None = None  # Dateiänderung mit Diff


def _available(tool, settings: dict, dev: bool) -> bool:
    if tool.needs == "optional":
        return dev
    return not tool.needs or bool(settings.get(tool.needs))


def grid_to_pixel(x: int, y: int, monitor: dict) -> tuple[int, int]:
    x, y = max(0, min(GRID, int(x))), max(0, min(GRID, int(y)))
    return (monitor["left"] + round(x / GRID * (monitor["width"] - 1)),
            monitor["top"] + round(y / GRID * (monitor["height"] - 1)))


class Toolset:
    """Alles, was die Agent-Schleife über Werkzeuge wissen muss.

    toolbox: core.nova_tools.Toolbox (oder eine Attrappe mit run, take_image, preview, preapproved, monitor).
    base_tools: core.nova_tools.TOOLS. dangerous: Funktion (name, args) -> bool aus nova_tools.
    on_point: wird mit (x, y, label) in Bildschirm-Pixeln aufgerufen, wenn Nova hinzeigt.
    """

    def __init__(self, toolbox, base_tools, journal: EditJournal, tasks: TaskList, *, dangerous=None, dev: bool = False,
                 on_point=None, on_tasks=None):
        self.toolbox = toolbox
        self.journal = journal
        self.tasks = tasks
        self.dangerous = dangerous or (lambda name, arguments: False)
        self.dev = dev
        self.on_point = on_point or (lambda x, y, label: None)
        self.on_tasks = on_tasks or (lambda: None)
        self.task_id = ""
        self.own_input_at = 0.0  # wann Nova zuletzt selbst Maus oder Tastatur benutzt hat
        self.own_input_point: tuple[int, int] | None = None
        self.steered = False  # hat Nova in dieser Aufgabe Maus oder Tastatur benutzt? Nur dann pausiert die Maus sie
        self._lock = threading.Lock()
        merged = {tool.name: tool for tool in base_tools}
        merged.update(OWN_BY_NAME)  # write_file kommt jetzt mit Diff von hier
        self.tools = merged
        self.specs = {name: self._spec(tool) for name, tool in merged.items()}

    def _spec(self, tool) -> Spec:
        known = catalog.LOOKS.get(tool.name)
        kind = known.kind if known else permissions.legacy_kind(tool.risk, tool.name)
        shown = catalog.look(tool.name, kind, tool.label)
        return Spec(tool.name, kind, shown.icon, shown.card, tool.description, tool.parameters, tuple(tool.required),
                    tool.needs, tool.name in OWN_BY_NAME)

    # --- Für die KI -----------------------------------------------------------------
    def available(self, settings: dict) -> list[Spec]:
        rules = settings.get("tool_rules") or {}
        return [spec for name, spec in self.specs.items()
                if _available(self.tools[name], settings, self.dev) and rules.get(name) != permissions.RULE_OFF]

    def declarations(self, settings: dict) -> list[dict]:
        """Nur was die Einstellungen erlauben: Was Nova nicht kennt, kann sie auch nicht versuchen."""
        result = []
        for spec in self.available(settings):
            entry = {"name": spec.name, "description": spec.description}
            if spec.parameters:
                properties = {key: {"type": kind, "description": text} for key, (kind, text) in spec.parameters.items()}
                entry["parameters"] = {"type": "OBJECT", "properties": properties, "required": list(spec.required)}
            result.append(entry)
        return [{"function_declarations": result}]

    def is_available(self, name: str, settings: dict) -> bool:
        return any(spec.name == name for spec in self.available(settings))

    def kind(self, name: str) -> str:
        spec = self.specs.get(name)
        return spec.kind if spec else permissions.COMMAND

    def detail(self, name: str, arguments: dict) -> str:
        return catalog.detail(name, arguments, self.kind(name))

    # --- Vor der Freigabe -----------------------------------------------------------
    def preview(self, name: str, arguments: dict) -> Preview:
        """Was der Host vor dem Ja sieht. Bei Dateiänderungen gibt es einen Diff, nichts ist schon geschrieben."""
        if name in ("write_file", "edit_file", "delete_file"):
            change = self._propose(name, arguments)
            return Preview(f"{change.action.capitalize()}: {change.path}", change.after is None or change.before is not None,
                           change)
        if name in OWN_BY_NAME:
            return Preview(self.detail(name, arguments))
        shown = None
        try:
            shown = self.toolbox.preview(name, arguments)
        except AttributeError:
            pass
        if shown:
            return Preview(shown[0], bool(shown[1]))
        text = "\n".join(str(value) for value in arguments.values())[:APPROVAL_PREVIEW] or self.specs[name].card
        return Preview(text, bool(self.dangerous(name, arguments)))

    def preapproved(self, name: str, arguments: dict) -> bool:
        try:
            return bool(self.toolbox.preapproved(name, arguments))
        except AttributeError:
            return False

    def _propose(self, name: str, arguments: dict) -> Change:
        path = str(arguments.get("path", "")).strip()
        if not path:
            raise ValueError("Es fehlt der Pfad.")
        full = os.path.abspath(os.path.expanduser(path))
        if name == "delete_file":
            if os.path.isdir(full):
                raise IsADirectoryError("Ordner löscht Nova nicht, nur einzelne Dateien.")
            return self.journal.propose(full, None, self.task_id)
        before = None
        if os.path.isfile(full):
            from core.nova.edits import read_text
            before, binary = read_text(full)
            if binary:
                raise ValueError("Das ist keine Textdatei.")
        if name == "edit_file":
            if before is None:
                raise FileNotFoundError(f"Gibt es nicht: {full}. Für eine neue Datei nimm write_file.")
            after = replace_once(before, str(arguments.get("old_text", "")), str(arguments.get("new_text", "")),
                                 bool(arguments.get("replace_all")))
        elif arguments.get("append"):
            after = (before or "") + str(arguments.get("content", ""))
        else:
            after = str(arguments.get("content", ""))
        return self.journal.propose(full, after, self.task_id)

    # --- Ausführen ------------------------------------------------------------------
    def run(self, name: str, arguments: dict, preview: Preview | None = None) -> dict:
        try:
            if name in OWN_BY_NAME:
                return {"ok": True, "result": self._run_own(name, arguments, preview)}
        except Exception as exc:  # jeder Fehler geht an Nova, sie sagt ihn dem Host; die Aufgabe läuft weiter
            return {"ok": False, "result": str(exc)[:400]}
        steering = self.kind(name) == permissions.INPUT
        if steering:  # schon vorher: Novas eigene Mausbewegung soll sie nicht selbst pausieren
            self.own_input_at = time.monotonic()
            self.steered = True
        result = self.toolbox.run(name, arguments)
        if steering:
            self.own_input_at = time.monotonic()
        return result

    def take_image(self) -> bytes | None:
        return self.toolbox.take_image()

    def _run_own(self, name: str, arguments: dict, preview: Preview | None) -> str:
        if name == "task_plan":
            steps = str(arguments.get("steps", "")).splitlines()
            self.tasks.plan(str(arguments.get("title", "")), steps)
            self.on_tasks()
            return "Aufgabenliste steht:\n" + self.tasks.as_text()
        if name == "task_update":
            if not self.tasks.update(arguments.get("step", ""), str(arguments.get("state", "")), str(arguments.get("note", ""))):
                raise ValueError("Diesen Schritt oder Zustand gibt es nicht. Aktuelle Liste:\n" + self.tasks.as_text())
            self.on_tasks()
            return self.tasks.as_text()
        if name in ("write_file", "edit_file", "delete_file"):
            change = preview.change if preview and preview.change else self._propose(name, arguments)
            path = self.journal.apply(change)
            verb = {"löscht": "Gelöscht (liegt in der Sicherung)", "legt an": "Angelegt", "ändert": "Geändert"}[change.action]
            return f"{verb}: {path}"
        if name == "point_at":
            monitor = getattr(self.toolbox, "monitor", None)
            if not monitor:
                raise ValueError("Schau zuerst mit look_at_screen hin.")
            x, y = grid_to_pixel(arguments.get("x", 0), arguments.get("y", 0), monitor)
            self.on_point(x, y, str(arguments.get("label", "")).strip()[:40])
            return "Die Kugel zeigt jetzt auf die Stelle."
        raise ValueError(f"Unbekanntes Werkzeug {name}")

    def note_own_input(self, point: tuple[int, int] | None = None) -> None:
        self.own_input_at = time.monotonic()
        self.own_input_point = point


__all__ = ["OWN_TOOLS", "Preview", "Spec", "Toolset", "grid_to_pixel"]
