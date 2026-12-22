"""Nova-Rezepte: eine gut gelöste Aufgabe merken und später mit einem Klick oder Kürzel wieder machen lassen.

Ein Rezept ist die Aufgabe in Worten und der Weg, der geklappt hat. Nova führt es wie jede Aufgabe aus, mit denselben
Freigaben: Ein Rezept darf nie mehr, als sie sonst dürfte."""
from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from core.nova.history import chat_title
from core.nova.tasks import DONE

log = logging.getLogger(__name__)
MAX_RECIPES = 60
MAX_STEPS = 30
MAX_TEXT = 4000


@dataclass
class Recipe:
    name: str
    task: str
    steps: list[str] = field(default_factory=list)
    keys: str = ""
    id: str = ""
    used: int = 0

    def prompt(self) -> str:
        if not self.steps:
            return self.task
        way = "\n".join(f"{number}. {step}" for number, step in enumerate(self.steps, 1))
        return (f"{self.task}\n\nSo hat es beim letzten Mal geklappt:\n{way}\n"
                "Nimm denselben Weg, aber sieh vorher nach, ob heute noch alles passt.")


def steps_of(snapshot: dict) -> list[str]:
    """Nur erledigte Schritte: Was schiefging oder übersprungen wurde, gehört nicht ins Rezept."""
    return [item["text"] for item in snapshot.get("items", []) if item.get("state") == DONE][:MAX_STEPS]


class RecipeBook(QObject):
    changed = Signal()

    def __init__(self, path: Path, parent=None):
        super().__init__(parent)
        self.path = path
        self.recipes: list[Recipe] = self._load()

    def _load(self) -> list[Recipe]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as exc:
            log.warning("Rezepte nicht lesbar: %s", exc)
            return []
        found = []
        for item in data if isinstance(data, list) else []:
            if isinstance(item, dict) and item.get("name") and item.get("task"):
                found.append(Recipe(str(item["name"]), str(item["task"]), [str(step) for step in item.get("steps") or []],
                                    str(item.get("keys") or ""), str(item.get("id") or os.urandom(4).hex()),
                                    int(item.get("used") or 0)))
        return found

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps([asdict(recipe) for recipe in self.recipes], ensure_ascii=False, indent=1),
                                 encoding="utf-8")
            temporary.replace(self.path)
        except OSError as exc:
            log.warning("Rezepte nicht gespeichert: %s", exc)
        self.changed.emit()

    def add(self, task: str, steps: list[str], name: str = "") -> Recipe | None:
        task = task.strip()[:MAX_TEXT]
        if not task or len(self.recipes) >= MAX_RECIPES:
            return None
        recipe = Recipe(self._free_name(name.strip() or chat_title(task)), task, steps[:MAX_STEPS],
                        id=datetime.now().strftime("%y%m%d%H%M%S") + os.urandom(2).hex())
        self.recipes.insert(0, recipe)
        self._save()
        return recipe

    def _free_name(self, name: str, skip: Recipe | None = None) -> str:
        taken = {recipe.name for recipe in self.recipes if recipe is not skip}
        free, number = name, 2
        while free in taken:
            free, number = f"{name} ({number})", number + 1
        return free

    def get(self, recipe_id: str) -> Recipe | None:
        return next((recipe for recipe in self.recipes if recipe.id == recipe_id), None)

    def edit(self, recipe: Recipe, name: str | None = None, task: str | None = None, keys: str | None = None) -> None:
        if name is not None and name.strip():
            recipe.name = self._free_name(name.strip()[:80], recipe)
        if task is not None and task.strip():
            recipe.task = task.strip()[:MAX_TEXT]
        if keys is not None:
            recipe.keys = keys
        self._save()

    def remove(self, recipe: Recipe) -> None:
        if recipe in self.recipes:
            self.recipes.remove(recipe)
            self._save()

    def count_use(self, recipe: Recipe) -> None:
        recipe.used += 1
        self._save()

    def shortcuts(self) -> list[tuple[str, str]]:
        return [(recipe.keys, recipe.id) for recipe in self.recipes if recipe.keys]

    def search(self, query: str, limit: int = 3) -> list[Recipe]:
        words = query.lower().split()
        if not words or len(query.strip()) < 2:
            return []
        return [recipe for recipe in self.recipes if all(word in recipe.name.lower() for word in words)][:limit]
