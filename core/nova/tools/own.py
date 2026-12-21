"""Werkzeuge, die es erst mit der neuen Nova gibt: Aufgabenliste, Bearbeiten mit Diff, Löschen mit Sicherung, Hinzeigen.

write_file kommt ebenfalls von hier: Es geht jetzt über das Journal (core/nova/edits.py), damit jede Änderung einen Diff
und ein Rückgängig hat. Die Beschreibungen sind für die KI, die Karten-Texte stehen in catalog.py.
"""
from __future__ import annotations

from dataclasses import dataclass

STRING, NUMBER, BOOL = "STRING", "INTEGER", "BOOLEAN"


@dataclass(frozen=True)
class OwnTool:
    """Wie core.nova_tools.Tool, damit beide in dieselbe Liste passen."""
    name: str
    risk: str
    label: str
    description: str
    parameters: dict
    required: tuple[str, ...] = ()
    needs: str = ""


OWN_TOOLS = (
    OwnTool("task_plan", "frei", "Plant die Aufgabe",
            "Legt die Aufgabenliste an oder schreibt sie neu, sobald eine Aufgabe mehr als zwei Schritte hat. Der Host sieht sie "
            "live. Ändert sich dein Plan, ruf es mit der neuen Liste auf; Erledigtes mit gleichem Text bleibt erledigt.",
            {"title": (STRING, "Kurzer Titel der Aufgabe, etwa „Ordner aufräumen“"),
             "steps": (STRING, "Die Schritte, einer pro Zeile, kurz und konkret")}, ("steps",)),
    OwnTool("task_update", "frei", "Hakt ab",
            "Setzt den Zustand eines Schritts der Aufgabenliste. Hake jeden Schritt ab, sobald er fertig ist, und setze den "
            "nächsten auf laeuft.",
            {"step": (STRING, "Nummer ab 1 oder Text des Schritts"),
             "state": (STRING, "offen, laeuft, erledigt, fehlgeschlagen oder uebersprungen"),
             "note": (STRING, "Kurzer Hinweis, etwa warum etwas fehlschlug")}, ("step", "state")),
    OwnTool("write_file", "immer fragen", "Schreibt eine Datei",
            "Schreibt eine Textdatei (neu oder ganz ersetzt) oder hängt an. Der Host sieht vorher oder danach den Diff und kann "
            "ihn zurücknehmen. Für kleine Änderungen an bestehenden Dateien nimm edit_file.",
            {"path": (STRING, "Dateipfad"), "content": (STRING, "Inhalt"), "append": (BOOL, "Anhängen statt ersetzen")},
            ("path", "content")),
    OwnTool("edit_file", "immer fragen", "Bearbeitet eine Datei",
            "Ersetzt in einer bestehenden Textdatei genau die Stelle old_text durch new_text. Lies die Datei vorher mit "
            "read_file. old_text muss genau einmal vorkommen (oder replace_all setzen).",
            {"path": (STRING, "Dateipfad"), "old_text": (STRING, "Genauer Text, der ersetzt wird"),
             "new_text": (STRING, "Neuer Text"), "replace_all": (BOOL, "Alle Vorkommen ersetzen")},
            ("path", "old_text", "new_text")),
    OwnTool("delete_file", "immer fragen", "Löscht eine Datei",
            "Löscht eine Datei. Sie wandert in Novas Sicherung, der Host kann es rückgängig machen.",
            {"path": (STRING, "Dateipfad")}, ("path",)),
    OwnTool("point_at", "frei", "Zeigt hin",
            "Zeigt dem Host eine Stelle auf dem Bildschirm: Eine leuchtende Kugel fliegt hin, umkreist sie und zeigt ein kurzes "
            "Label. Schau vorher mit look_at_screen hin; x und y sind im Raster 0 bis 1000 dieses Bildschirmfotos. Nimm das "
            "bei Fragen wie „Wo finde ich …?“.",
            {"x": (NUMBER, "0 bis 1000 von links"), "y": (NUMBER, "0 bis 1000 von oben"),
             "label": (STRING, "Ganz kurzes Label, zwei bis vier Wörter")}, ("x", "y"), needs="allow_screen"),
)
OWN_BY_NAME = {tool.name: tool for tool in OWN_TOOLS}
