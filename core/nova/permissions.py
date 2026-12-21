"""Freigabe-Modi: Was Nova ohne Nachfrage darf. Die Entscheidung liegt hier und nie bei der KI.

Drei Modi, umschaltbar in der Statusleiste des Panels:

- Fragen: Jede Aktion mit Nebenwirkung wird abgefragt.
- Bearbeiten erlaubt: Dateien lesen und schreiben ohne Frage.
- Auto: alles ohne Frage, außer PowerShell (und anderem Code), Löschen und Überschreiben außerhalb des Arbeitsordners.

Das frühere Drei-Stufen-System pro Werkzeug (frei, fragen, immer fragen) steckt in der Art des Werkzeugs (`kind`):
Was früher frei war, bleibt frei. Pro Werkzeug kann man im Bereich „Werkzeuge und Rechte“ eine eigene Regel setzen,
die den Modus übersteuert: immer erlauben, immer fragen oder aus.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ASK, EDITS, AUTO = "fragen", "bearbeiten", "auto"
MODES = (ASK, EDITS, AUTO)
MODE_NAMES = {ASK: "Fragen", EDITS: "Bearbeiten erlaubt", AUTO: "Auto"}
MODE_HINTS = {
    ASK: "Jede Aktion mit Nebenwirkung wird abgefragt.",
    EDITS: "Dateien lesen und schreiben ohne Frage.",
    AUTO: "Alles ohne Frage, außer PowerShell, Löschen und Überschreiben außerhalb des Arbeitsordners.",
}

# Arten von Werkzeugen. FREE hat keine Nebenwirkung außerhalb von Nova (merken, hinsehen, Aufgabenliste …).
FREE, READ, WRITE, DELETE, INPUT, OPEN, CHANGE, COMMAND = (
    "frei", "lesen", "schreiben", "loeschen", "eingabe", "oeffnen", "aendern", "befehl")
KIND_NAMES = {FREE: "Ohne Nebenwirkung", READ: "Liest", WRITE: "Schreibt Dateien", DELETE: "Löscht", INPUT: "Maus und Tastatur",
              OPEN: "Öffnet Programme", CHANGE: "Ändert Einstellungen", COMMAND: "Führt Code aus"}

# Eigene Regel pro Werkzeug (config nova.tool_rules): leer folgt dem Modus.
RULE_MODE, RULE_ALLOW, RULE_ASK, RULE_OFF = "", "erlauben", "fragen", "aus"
RULES = (RULE_MODE, RULE_ALLOW, RULE_ASK, RULE_OFF)
RULE_NAMES = {RULE_MODE: "Wie der Modus", RULE_ALLOW: "Immer erlauben", RULE_ASK: "Immer fragen", RULE_OFF: "Aus"}

ALLOW, QUESTION, DENY = "allow", "ask", "deny"


@dataclass(frozen=True)
class Verdict:
    action: str  # ALLOW, QUESTION oder DENY
    dangerous: bool = False  # rot hervorheben: löscht, überschreibt oder führt riskanten Code aus
    reason: str = ""
    for_chat: bool = True  # darf „für diesen Chat erlauben“ angeboten werden

    @property
    def allowed(self) -> bool:
        return self.action == ALLOW


def default_work_folder() -> Path:
    return Path.home() / "Documents" / "Nova"


def work_folder(settings: dict) -> Path:
    chosen = str(settings.get("work_folder") or "").strip()
    return Path(os.path.expanduser(chosen)) if chosen else default_work_folder()


def inside(path: str | Path, folder: str | Path) -> bool:
    """Liegt der Pfad im Ordner? Groß- und Kleinschreibung zählt unter Windows nicht."""
    try:
        target = os.path.normcase(os.path.abspath(os.path.expanduser(str(path))))
        base = os.path.normcase(os.path.abspath(os.path.expanduser(str(folder))))
    except (TypeError, ValueError):
        return False
    return target == base or target.startswith(base.rstrip("\\/") + os.sep)


def target_path(arguments: dict) -> str:
    return str(arguments.get("path") or arguments.get("target") or "")


def overwrites(kind: str, arguments: dict) -> bool:
    """Schreibt das Werkzeug über eine Datei, die es schon gibt (anhängen zählt nicht)?"""
    if kind != WRITE or arguments.get("append"):
        return False
    path = target_path(arguments)
    return bool(path) and os.path.exists(os.path.expanduser(path))


def mode_default(kind: str, mode: str, arguments: dict, folder: Path) -> str:
    """Was der Modus allein sagt, ohne eigene Regeln."""
    if kind == FREE:
        return ALLOW
    if mode not in MODES:
        mode = ASK
    if mode == ASK:
        return QUESTION
    outside_overwrite = overwrites(kind, arguments) and not inside(target_path(arguments), folder)
    if mode == EDITS:
        if kind == READ or (kind == WRITE and not outside_overwrite):
            return ALLOW
        return QUESTION
    # Auto
    if kind in (COMMAND, DELETE) or outside_overwrite:
        return QUESTION
    return ALLOW


def decide(name: str, kind: str, arguments: dict, settings: dict, *, allowed_now: set[str] | frozenset = frozenset(),
           preapproved: bool = False, dangerous: bool = False) -> Verdict:
    """Darf Nova dieses Werkzeug mit diesen Angaben jetzt ohne Nachfrage benutzen?

    settings ist der Bereich config["nova"]: approval_mode, tool_rules und work_folder.
    allowed_now: Werkzeuge, die der Host für diesen Chat erlaubt hat. preapproved: schon geprüfter Code (Artefakt-Werkzeug).
    """
    rules = settings.get("tool_rules") or {}
    rule = rules.get(name, RULE_MODE)
    folder = work_folder(settings)
    risky = dangerous or kind == DELETE or overwrites(kind, arguments) and not inside(target_path(arguments), folder)
    for_chat = kind not in (COMMAND, DELETE)
    if rule == RULE_OFF:
        return Verdict(DENY, reason="Dieses Werkzeug ist ausgeschaltet.")
    if rule == RULE_ALLOW or preapproved:
        return Verdict(ALLOW, risky)
    if rule == RULE_ASK:
        return Verdict(QUESTION, risky, for_chat=False)
    if name in allowed_now and for_chat and not risky:
        return Verdict(ALLOW)
    action = mode_default(kind, settings.get("approval_mode", ASK), arguments, folder)
    if action == ALLOW and dangerous:  # riskanter Code fragt immer, egal welcher Modus
        action = QUESTION
    return Verdict(action, risky, for_chat=for_chat)


def legacy_kind(risk: str, name: str) -> str:
    """Art für ein Werkzeug, das nur die alte Stufe kennt (etwa aus dem optionalen Zusatzmodul)."""
    if risk == "frei":
        return FREE
    if risk == "immer fragen":
        return COMMAND
    return CHANGE
