"""Was die Schritt-Karte zu jedem Werkzeug zeigt und welcher Art es ist (siehe core/nova/permissions.py).

Die Werkzeuge selbst stehen in core/nova_tools.py (Bildschirm, Fenster, Dateien, PowerShell, Artefakte …) und in
core/nova/tools/own.py (Aufgabenliste, Diff-Bearbeiten, Löschen, Hinzeigen). Hier steht nur ihr Auftritt:
Symbol, kurzer Text für die Karte und welche Angabe die Karte als Detail zeigt.
"""
from __future__ import annotations

from dataclasses import dataclass

from core.nova.permissions import CHANGE, COMMAND, DELETE, FREE, INPUT, OPEN, READ, WRITE


@dataclass(frozen=True)
class Look:
    kind: str
    icon: str
    card: str  # kurzer Text, etwa „Liest Datei“
    detail: str = ""  # Name der Angabe, die rechts daneben steht, etwa „path“


LOOKS: dict[str, Look] = {
    "look_at_screen": Look(FREE, "👁", "Schaut auf den Bildschirm"),
    "read_chess_board": Look(FREE, "♟", "Liest das Schachbrett"),
    "list_windows": Look(FREE, "🪟", "Sieht die offenen Fenster durch"),
    "remember": Look(FREE, "🧠", "Merkt sich etwas", "text"),
    "forget": Look(FREE, "🧠", "Vergisst etwas", "id_or_text"),
    "popwin_settings": Look(FREE, "⚙", "Liest die PopWin-Einstellungen"),
    "voices_list": Look(FREE, "🔊", "Sieht ihre Stimmen durch"),
    "set_voice": Look(FREE, "🔊", "Ändert ihre Stimme", "voice"),
    "personas_list": Look(FREE, "🎭", "Sieht die Personas durch"),
    "switch_persona": Look(FREE, "🎭", "Wechselt die Persona", "name"),
    "name_chat": Look(FREE, "🏷", "Benennt den Chat", "title"),
    "open_target": Look(OPEN, "🚀", "Öffnet", "target"),
    "focus_window": Look(INPUT, "🪟", "Holt ein Fenster nach vorn", "title"),
    "read_file": Look(READ, "📄", "Liest", "path"),
    "list_folder": Look(READ, "📁", "Sieht in den Ordner", "path"),
    "clipboard_get": Look(READ, "📋", "Liest die Zwischenablage"),
    "clipboard_set": Look(CHANGE, "📋", "Füllt die Zwischenablage"),
    "change_popwin_setting": Look(CHANGE, "⚙", "Ändert eine Einstellung", "key"),
    "click": Look(INPUT, "🖱", "Klickt"),
    "type_text": Look(INPUT, "⌨", "Tippt", "text"),
    "press_key": Look(INPUT, "⌨", "Drückt", "keys"),
    "run_command": Look(COMMAND, "⚡", "PowerShell", "command"),
    "write_file": Look(WRITE, "✏", "Schreibt", "path"),
    "artifact_create": Look(FREE, "📌", "Legt ein Artefakt an", "title"),
    "connection_request": Look(FREE, "🔌", "Richtet eine Verbindung ein", "name"),
    "connection_list": Look(FREE, "🔌", "Sieht die Verbindungen durch"),
    "artifact_list": Look(FREE, "📌", "Sieht die Artefakte durch"),
    "artifact_read": Look(FREE, "📌", "Liest ein Artefakt", "id"),
    "artifact_update": Look(FREE, "📌", "Pflegt ein Artefakt", "id"),
    "artifact_delete": Look(CHANGE, "📌", "Löscht ein Artefakt", "id"),
    "artifact_schedule": Look(CHANGE, "⏰", "Plant eine Überwachung", "id"),
    "artifact_run_tool": Look(COMMAND, "🐍", "Führt ein Werkzeug aus", "id"),
    # eigene Werkzeuge der neuen Nova (core/nova/tools/own.py)
    "task_plan": Look(FREE, "🗒", "Plant die Aufgabe", "title"),
    "task_update": Look(FREE, "🗒", "Hakt ab", "step"),
    "edit_file": Look(WRITE, "✏", "Bearbeitet", "path"),
    "delete_file": Look(DELETE, "🗑", "Löscht", "path"),
    "point_at": Look(FREE, "✨", "Zeigt hin", "label"),
}
KIND_ICONS = {FREE: "•", READ: "📄", WRITE: "✏", DELETE: "🗑", INPUT: "🖱", OPEN: "🚀", CHANGE: "⚙", COMMAND: "⚡"}
DETAIL_LENGTH = 90


def look(name: str, kind: str = "", label: str = "") -> Look:
    """Auch Werkzeuge ohne Eintrag bekommen eine Karte: das Symbol ihrer Art und ihr Text aus nova_tools."""
    known = LOOKS.get(name)
    if known is not None:
        return known
    kind = kind or CHANGE
    return Look(kind, KIND_ICONS.get(kind, "•"), label or name)


def detail(name: str, arguments: dict, kind: str = "") -> str:
    """Die eine Angabe, die auf der zugeklappten Karte steht: Pfad, Befehl, Name …"""
    shown = look(name, kind)
    if name == "click":
        return f"{arguments.get('x')}, {arguments.get('y')}"
    value = arguments.get(shown.detail, "") if shown.detail else ""
    text = " ".join(str(value).split())
    return text if len(text) <= DETAIL_LENGTH else text[:DETAIL_LENGTH - 1] + "…"
