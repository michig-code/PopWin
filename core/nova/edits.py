"""Diff, Sicherung und Rückgängig: Jede Dateiänderung von Nova lässt sich nachvollziehen und zurücknehmen.

Ablauf: Ein Werkzeug schlägt eine Änderung vor (`propose`). Je nach Freigabe-Modus fragt das Panel vorher mit der
Diff-Karte (Annehmen wendet sie an, Nein verwirft sie) oder die Änderung wird gleich angewendet und die Karte bietet
„Rückgängig“. Vor dem Anwenden sichert `apply` die alte Datei; gelöschte Dateien wandern ebenfalls in die Sicherung.
"""
from __future__ import annotations

import difflib
import json
import logging
import os
import shutil
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

PENDING, APPLIED, REJECTED, UNDONE = "vorgeschlagen", "angewendet", "abgelehnt", "zurueckgenommen"
MAX_TEXT = 2_000_000  # größere Dateien zeigt der Diff nicht mehr Zeile für Zeile
MAX_DIFF_LINES = 400
KEEP = 300  # so viele Änderungen merkt sich das Journal


@dataclass
class Change:
    id: str
    path: str
    before: str | None  # None: Die Datei gab es vorher nicht
    after: str | None  # None: Die Datei wird gelöscht
    task: str = ""
    state: str = PENDING
    backup: str = ""  # gesicherte alte Fassung
    created: float = field(default_factory=time.time)
    binary: bool = False
    existed: bool = True  # gab es die Datei vorher? Bleibt auch nach einem Neustart bekannt

    @property
    def action(self) -> str:
        if self.after is None:
            return "löscht"
        return "legt an" if self.before is None else "ändert"

    @property
    def name(self) -> str:
        return os.path.basename(self.path) or self.path


def read_text(path: str) -> tuple[str | None, bool]:
    """Inhalt als Text und ob es eine Binärdatei ist. (None, False) heißt: gibt es nicht."""
    if not os.path.isfile(path):
        return None, False
    with open(path, "rb") as file:
        data = file.read(MAX_TEXT + 1)
    if len(data) > MAX_TEXT or b"\x00" in data[:8192]:
        return "", True
    try:
        return data.decode("utf-8"), False
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace"), False


def diff_lines(change: Change, context: int = 3) -> list[str]:
    """Unified Diff ohne Kopfzeilen; Zeilen beginnen mit '+', '-', ' ' oder '@'."""
    if change.binary:
        return ["@ Binärdatei, kein Textvergleich möglich"]
    before = (change.before or "").splitlines()
    after = (change.after or "").splitlines()
    lines = [line for line in difflib.unified_diff(before, after, lineterm="", n=context)][2:]
    if len(lines) > MAX_DIFF_LINES:
        rest = len(lines) - MAX_DIFF_LINES
        lines = lines[:MAX_DIFF_LINES] + [f"@ … {rest} weitere Zeilen"]
    return lines


def counts(change: Change) -> tuple[int, int]:
    """Hinzugefügte und entfernte Zeilen."""
    added = removed = 0
    for line in diff_lines(change, 0):
        if line.startswith("+"):
            added += 1
        elif line.startswith("-"):
            removed += 1
    return added, removed


def replace_once(text: str, old: str, new: str, replace_all: bool = False) -> str:
    """Für edit_file: ersetzt genau eine Stelle (oder alle), sonst ein klarer Fehler für die KI."""
    if not old:
        raise ValueError("old_text ist leer. Für eine neue Datei nimm write_file.")
    found = text.count(old)
    if not found:
        raise ValueError("old_text kommt in der Datei nicht vor. Lies sie mit read_file und nimm den genauen Text.")
    if found > 1 and not replace_all:
        raise ValueError(f"old_text kommt {found}-mal vor. Nimm mehr Umgebung dazu oder setze replace_all.")
    return text.replace(old, new) if replace_all else text.replace(old, new, 1)


class EditJournal:
    """Merkt sich alle Änderungen samt Sicherung. Thread-sicher: Das Werkzeug läuft im Hintergrund, die Karte im Hauptthread."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.changes: dict[str, Change] = {}
        self._lock = threading.RLock()
        self._load()

    # --- Speichern ------------------------------------------------------------------
    @property
    def _index(self) -> Path:
        return self.folder / "journal.json"

    def _load(self) -> None:
        try:
            items = json.loads(self._index.read_text(encoding="utf-8"))
            for item in items:
                change = Change(**{k: v for k, v in item.items() if k in Change.__dataclass_fields__})
                change.before = change.after = None  # Inhalte bleiben nicht im Index, die Sicherung liegt daneben
                self.changes[change.id] = change
        except (OSError, ValueError, TypeError):
            pass

    def _save(self) -> None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            kept = sorted(self.changes.values(), key=lambda c: c.created)[-KEEP:]
            items = [{**asdict(c), "before": None, "after": None} for c in kept if c.state == APPLIED]
            tmp = self._index.with_suffix(".tmp")
            tmp.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._index)
        except OSError as exc:
            log.warning("Nova-Journal nicht gespeichert: %s", exc)

    # --- Ablauf ---------------------------------------------------------------------
    def propose(self, path: str, after: str | None, task: str = "") -> Change:
        full = os.path.abspath(os.path.expanduser(path))
        before, binary = read_text(full)
        if after is None and before is None and not os.path.exists(full):
            raise FileNotFoundError(f"Gibt es nicht: {full}")
        change = Change(uuid.uuid4().hex[:12], full, before, after, task, binary=binary, existed=before is not None or binary)
        with self._lock:
            self.changes[change.id] = change
        return change

    def get(self, change_id: str) -> Change | None:
        return self.changes.get(change_id)

    def apply(self, change: Change) -> str:
        with self._lock:
            if change.state == APPLIED:
                return change.path
            if os.path.exists(change.path):
                self.folder.mkdir(parents=True, exist_ok=True)
                backup = self.folder / f"{change.id}-{change.name}"
                if change.after is None:
                    shutil.move(change.path, backup)
                else:
                    shutil.copy2(change.path, backup)
                change.backup = str(backup)
            if change.after is not None:
                os.makedirs(os.path.dirname(change.path) or ".", exist_ok=True)
                with open(change.path, "w", encoding="utf-8", newline="") as file:
                    file.write(change.after)
            change.state = APPLIED
            self._save()
        return change.path

    def reject(self, change: Change) -> None:
        with self._lock:
            if change.state == APPLIED:
                self.undo(change)
            change.state = REJECTED

    def undo(self, change: Change) -> bool:
        """Stellt die Fassung vor der Änderung wieder her."""
        with self._lock:
            if change.state != APPLIED:
                return False
            if change.backup and os.path.exists(change.backup):
                os.makedirs(os.path.dirname(change.path) or ".", exist_ok=True)
                shutil.copy2(change.backup, change.path)
            elif not change.existed and os.path.exists(change.path):  # neu angelegt: wieder weg
                os.remove(change.path)
            else:
                return False
            change.state = UNDONE
            self._save()
            return True

    def undo_task(self, task: str) -> int:
        """„Alles rückgängig“ für eine Aufgabe, neueste Änderung zuerst."""
        with self._lock:
            done = [c for c in self.changes.values() if c.task == task and c.state == APPLIED]
            return sum(self.undo(change) for change in sorted(done, key=lambda c: c.created, reverse=True))

    def applied(self, task: str = "") -> list[Change]:
        return [c for c in self.changes.values() if c.state == APPLIED and (not task or c.task == task)]
