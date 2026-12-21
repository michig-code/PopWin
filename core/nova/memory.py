"""Novas Gedächtnis: einzelne Fakten über den Host. Im Bereich 🧠 kann man sie ansehen, bearbeiten und löschen.

Daten aus CopilotPlus werden nicht mehr übernommen.
"""
from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path


def _read_list(path: Path) -> list | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, list) else None


def _write_json(path: Path, data: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


class Memory:
    """Einzelne Fakten über den Host: {id, text, ts}."""

    def __init__(self, path: Path):
        self.path = path
        self._facts: list[dict] | None = None

    @property
    def facts(self) -> list[dict]:
        if self._facts is None:  # erst beim ersten Gebrauch: PopWin soll beim Start keine Daten anfassen
            self._facts = [f for f in _read_list(self.path) or [] if isinstance(f, dict) and "text" in f]
        return self._facts

    def add(self, text: str) -> int:
        text = text.strip()
        for fact in self.facts:
            if fact["text"].lower() == text.lower():
                return fact["id"]
        number = max((fact["id"] for fact in self.facts), default=0) + 1
        self.facts.append({"id": number, "text": text, "ts": date.today().isoformat()})
        _write_json(self.path, self.facts)
        return number

    def remove(self, key: str) -> int:
        """Löscht per Nummer oder Textteil und sagt, wie viele Fakten weg sind."""
        key = str(key).strip().lower()
        kept = [fact for fact in self.facts
                if (fact["id"] != int(key) if key.isdigit() else key not in fact["text"].lower())]
        removed = len(self.facts) - len(kept)
        if removed:
            self._facts = kept
            _write_json(self.path, kept)
        return removed

    def edit(self, number: int, text: str) -> bool:
        """Bearbeiten im Bereich Gedächtnis: neuer Text für einen Fakt, leer löscht ihn."""
        text = " ".join(text.split())
        for fact in self.facts:
            if fact["id"] == int(number):
                if not text:
                    self.remove(str(number))
                else:
                    fact["text"] = text
                    _write_json(self.path, self.facts)
                return True
        return False

    def clear(self) -> None:
        self._facts = []
        _write_json(self.path, [])

    def as_prompt(self) -> str:
        return "\n".join(f"- [{fact['id']}] {fact['text']}" for fact in self.facts)


