"""Die Aufgabenliste: Bei Aufgaben mit mehreren Schritten legt Nova eine Liste an und hakt sie live ab.

Nova pflegt sie selbst über die Werkzeuge task_plan und task_update. Ändert sich der Plan, schreibt sie die Liste neu;
schon erledigte Schritte mit gleichem Text bleiben dabei erledigt.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field

PENDING, RUNNING, DONE, FAILED, SKIPPED = "offen", "laeuft", "erledigt", "fehlgeschlagen", "uebersprungen"
STATES = (PENDING, RUNNING, DONE, FAILED, SKIPPED)
SYMBOLS = {PENDING: "○", RUNNING: "●", DONE: "✔", FAILED: "✖", SKIPPED: "–"}
MAX_ITEMS = 30
ALIASES = {"open": PENDING, "pending": PENDING, "todo": PENDING, "running": RUNNING, "in_progress": RUNNING, "läuft": RUNNING,
           "active": RUNNING, "done": DONE, "completed": DONE, "fertig": DONE, "ok": DONE, "failed": FAILED, "error": FAILED,
           "fehler": FAILED, "skipped": SKIPPED, "übersprungen": SKIPPED, "skip": SKIPPED}


@dataclass
class Item:
    text: str
    state: str = PENDING
    note: str = ""


def norm_state(state: str) -> str:
    state = (state or "").strip().lower()
    return state if state in STATES else ALIASES.get(state, "")


@dataclass
class TaskList:
    title: str = ""
    items: list[Item] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def plan(self, title: str, steps: list[str]) -> None:
        """Neue oder geänderte Liste. Erledigtes mit gleichem Text bleibt erledigt."""
        known = {item.text.strip().lower(): item for item in self.items}
        clean = [step.strip(" -*•\t") for step in steps if step and step.strip(" -*•\t")][:MAX_ITEMS]
        with self._lock:
            self.title = (title or self.title).strip()
            self.items = [Item(text, known[text.lower()].state, known[text.lower()].note) if text.lower() in known else Item(text)
                          for text in clean]
            if self.items and not any(item.state == RUNNING for item in self.items):
                first = next((item for item in self.items if item.state == PENDING), None)
                if first is not None:
                    first.state = RUNNING

    def find(self, step) -> int:
        """Nummer ab 1 oder ein Textteil; -1, wenn es den Schritt nicht gibt."""
        text = str(step).strip()
        if text.isdigit():
            index = int(text) - 1
            return index if 0 <= index < len(self.items) else -1
        lowered = text.lower()
        for index, item in enumerate(self.items):
            if item.text.lower() == lowered:
                return index
        return next((index for index, item in enumerate(self.items) if lowered and lowered in item.text.lower()), -1)

    def update(self, step, state: str, note: str = "") -> bool:
        index = self.find(step)
        state = norm_state(state)
        if index < 0 or not state:
            return False
        with self._lock:
            item = self.items[index]
            item.state = state
            if note:
                item.note = note.strip()[:200]
            if state in (DONE, SKIPPED) and not any(i.state == RUNNING for i in self.items):
                following = next((i for i in self.items[index + 1:] if i.state == PENDING), None)
                if following is not None:
                    following.state = RUNNING
        return True

    def stop_running(self) -> None:
        """Nach STOPP oder Fehler läuft nichts mehr."""
        with self._lock:
            for item in self.items:
                if item.state == RUNNING:
                    item.state = PENDING

    def clear(self) -> None:
        with self._lock:
            self.title, self.items = "", []

    @property
    def open_items(self) -> list[Item]:
        return [item for item in self.items if item.state in (PENDING, RUNNING)]

    @property
    def finished(self) -> bool:
        return bool(self.items) and not self.open_items

    def snapshot(self) -> dict:
        with self._lock:
            return {"title": self.title, "items": [{"text": i.text, "state": i.state, "note": i.note} for i in self.items]}

    def as_text(self) -> str:
        lines = [f"{SYMBOLS[item.state]} {number}. {item.text}" + (f" ({item.note})" if item.note else "")
                 for number, item in enumerate(self.items, 1)]
        return "\n".join(([self.title] if self.title else []) + lines) or "Es gibt keine Aufgabenliste."
