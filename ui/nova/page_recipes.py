"""Bereich 📖 Rezepte: gemerkte Aufgaben starten, umbenennen, ändern, mit einem Kürzel belegen oder löschen."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPlainTextEdit, QVBoxLayout, QWidget

from core import i18n, shortcuts
from ui.nova import widgets as w
from ui.shortcut_page import KeyField, pretty


class RecipeCard(w.Card):
    started = Signal(object)

    def __init__(self, page: "RecipesPage", recipe):
        super().__init__()
        self.page, self.recipe = page, recipe
        view = self.view = QWidget()
        row = QHBoxLayout(view)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        title = w.label(recipe.name, "NovaText", wrap=True)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setToolTip(recipe.prompt()[:1200])
        texts.addWidget(title)
        texts.addWidget(w.label(self._summary(), "NovaMuted"))
        row.addLayout(texts, 1)
        self.run_button = w.button("Starten", "go", lambda: self.started.emit(recipe))
        row.addWidget(self.run_button, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(w.icon_button("✎", "Bearbeiten", self.start_edit), 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(w.icon_button("✕", "Löschen", lambda: page.book.remove(recipe), bad=True), 0, Qt.AlignmentFlag.AlignTop)
        self.box.addWidget(view)
        edit = self.edit_box = QWidget()
        column = QVBoxLayout(edit)
        column.setContentsMargins(0, 0, 4, 0)
        column.setSpacing(6)
        self.name = QLineEdit(recipe.name)
        self.name.setMaxLength(80)
        self.task = QPlainTextEdit(recipe.task)
        self.task.setFixedHeight(80)
        self.keys = KeyField(recipe.keys)
        for item in (self.name, self.task, self.keys):
            column.addWidget(item)
        self.problem = w.label("", "NovaMuted", wrap=True)
        self.problem.hide()
        column.addWidget(self.problem)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(w.button("Abbrechen", "", self.cancel))
        buttons.addWidget(w.button("Speichern", "go", self.save))
        column.addLayout(buttons)
        edit.hide()
        self.box.addWidget(edit)

    def _summary(self) -> str:
        parts = []
        if self.recipe.steps:
            count = len(self.recipe.steps)
            parts.append(i18n.translate("1 Schritt" if count == 1 else "{} Schritte").replace("{}", str(count)))
        if self.recipe.keys:
            parts.append(pretty(self.recipe.keys))
        parts.append(i18n.translate("{}× benutzt").replace("{}", str(self.recipe.used)))
        return " · ".join(parts)

    def start_edit(self) -> None:
        self.view.hide()
        self.edit_box.show()
        self.name.setFocus()

    def cancel(self) -> None:
        self.edit_box.hide()
        self.view.show()

    def save(self) -> None:
        keys = self.keys.keys
        problem = self.page.key_problem(self.recipe, keys)
        if problem:
            self.problem.setText(problem)
            self.problem.show()
            return
        self.page.book.edit(self.recipe, self.name.text(), self.task.toPlainText(), keys)


class RecipesPage(w.Page):
    opened = Signal()  # ein Rezept läuft: Das Panel zeigt den Chat

    def __init__(self, ctx):
        super().__init__(ctx)
        self.book = ctx.recipes
        self.body.addWidget(w.section("Rezepte"))
        self.body.addWidget(w.label("Hat Nova etwas gut gelöst, klick unter der Antwort auf „Als Rezept merken“. Hier startest du "
                                    "es wieder. Nova fragt dabei genauso nach Freigaben wie sonst.", "NovaMuted", wrap=True))
        self.list = QVBoxLayout()
        self.list.setContentsMargins(0, 8, 0, 0)
        self.list.setSpacing(8)
        self.body.addLayout(self.list)
        self.cards: list[RecipeCard] = []
        self.finish()
        self.refresh()
        self.book.changed.connect(self.later)

    def refresh(self) -> None:
        w.clear_layout(self.list)
        self.cards = []
        if not self.book.recipes:
            self.list.addWidget(self.dress(w.empty_state("Noch keine Rezepte", "Gib Nova eine Aufgabe, danach kannst du sie merken.")))
        for recipe in self.book.recipes:
            card = RecipeCard(self, recipe)
            card.started.connect(self._run)
            self.list.addWidget(self.dress(card))
            self.cards.append(card)

    def _run(self, recipe) -> None:
        self.opened.emit()
        self.ctx.run_recipe(recipe.id)

    def key_problem(self, recipe, keys: str) -> str:
        """Warum das Kürzel nicht geht; leer, wenn es frei ist."""
        if not keys:
            return ""
        taken = [entry[0] for entry in shortcuts.entries(self.ctx.config.get("shortcuts") or {})]
        taken += [shortcuts.normalize(key) for key in (self.ctx.reserved_hotkeys() or {})]
        taken += [other.keys for other in self.book.recipes if other is not recipe]
        return i18n.translate("Dieses Kürzel ist schon belegt.") if keys in taken else ""
