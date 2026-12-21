"""Bereich 🧠 Gedächtnis: Was Nova sich über den Host gemerkt hat, ansehen, bearbeiten, löschen und ergänzen."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QPlainTextEdit, QVBoxLayout, QWidget

from core import i18n
from ui.nova import widgets as w

MEMORY_KEY = "nova.allow_memory"


def fact_date(stamp: str) -> str:
    """„2026-12-21“ als „21.12.2026“."""
    parts = str(stamp or "").split("-")
    return ".".join(reversed(parts)) if len(parts) == 3 else str(stamp or "")


class FactEditor(QPlainTextEdit):
    """Mehrzeiliges Feld: Enter speichert, Umschalt+Enter macht eine neue Zeile, Esc bricht ab."""
    done = Signal()
    cancelled = Signal()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.done.emit()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
            return
        super().keyPressEvent(event)


class FactCard(w.Card):
    """Ein Fakt als Karte wie .mem: Text, darunter Nummer und Datum; Stift bearbeitet in der Karte, ✕ löscht."""
    edited = Signal(int, str)
    removed = Signal(int)

    def __init__(self, fact: dict):
        super().__init__()
        self.fact_id = int(fact["id"])
        self.text = fact["text"]
        view = self.view = QWidget()
        row = QHBoxLayout(view)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.label = w.label(self.text, "NovaText", wrap=True)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        texts.addWidget(self.label)
        texts.addWidget(w.label(f"#{self.fact_id} · {fact_date(fact.get('ts', ''))}", "NovaMuted"))
        row.addLayout(texts, 1)
        self.edit_button = w.icon_button("✎", "Bearbeiten", self.start_edit)
        self.remove_button = w.icon_button("✕", "Löschen", lambda: self.removed.emit(self.fact_id), bad=True)
        for item in (self.edit_button, self.remove_button):
            row.addWidget(item, 0, Qt.AlignmentFlag.AlignTop)
        self.box.addWidget(view)
        edit = self.edit_box = QWidget()
        column = QVBoxLayout(edit)
        column.setContentsMargins(0, 0, 4, 0)
        column.setSpacing(6)
        self.editor = FactEditor()
        self.editor.setFixedHeight(70)
        self.editor.done.connect(self.save)
        self.editor.cancelled.connect(self.cancel)
        column.addWidget(self.editor)
        buttons = QHBoxLayout()
        buttons.addWidget(w.label("Leer gespeichert löscht den Fakt.", "NovaMuted", wrap=True), 1)
        buttons.addWidget(w.button("Abbrechen", "", self.cancel))
        buttons.addWidget(w.button("Speichern", "go", self.save))
        column.addLayout(buttons)
        edit.hide()
        self.box.addWidget(edit)

    def start_edit(self) -> None:
        self.editor.setPlainText(self.text)
        self.view.hide()
        self.edit_box.show()
        self.set_active(True)
        self.editor.setFocus()
        self.editor.selectAll()

    def cancel(self) -> None:
        self.edit_box.hide()
        self.view.show()
        self.set_active(False)

    def save(self) -> None:
        text = " ".join(self.editor.toPlainText().split())
        self.cancel()
        if text != self.text:
            self.edited.emit(self.fact_id, text)


class MemoryPage(w.Page):
    """Fakten aus ctx.nova.memory als Karten, Schalter „Gedächtnis benutzen“, neuer Fakt, Suche und „Alles vergessen“."""

    def __init__(self, ctx):
        super().__init__(ctx)
        self.memory = ctx.nova.memory
        self.use = w.Switch(bool(ctx.config.get(MEMORY_KEY, True)))
        self.use.clicked.connect(lambda on: ctx.config.set(MEMORY_KEY, bool(on)))
        self.use_line = w.Line("Gedächtnis benutzen", self.use)
        self.body.addWidget(self.use_line)

        self.body.addWidget(self._spaced(w.section("Neuer Fakt")))
        add_row = QHBoxLayout()
        add_row.setSpacing(8)
        self.new_field = w.search_field("Etwa: Ich trinke lieber Tee als Kaffee.")
        self.new_field.setClearButtonEnabled(False)
        self.new_field.returnPressed.connect(self.add)
        add_row.addWidget(self.new_field, 1)
        add_row.addWidget(w.button("Merken", "go", self.add))
        self.body.addLayout(add_row)

        head = QHBoxLayout()
        self.count = w.section("Gemerkt")
        head.addWidget(self.count, 1)
        self.body.addLayout(head)
        head.setContentsMargins(0, 14, 0, 2)
        self.search = w.search_field("Fakten suchen …")
        self.search.textChanged.connect(lambda _text: self.refresh())
        self.body.addWidget(self.search)
        self.list = QVBoxLayout()
        self.list.setContentsMargins(0, 4, 0, 0)
        self.list.setSpacing(8)
        self.body.addLayout(self.list)

        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 12, 0, 0)
        bottom.setSpacing(6)
        bottom.addStretch(1)
        self.forget = w.button("Alles vergessen", "", self._ask_forget)
        self.question = w.label("", "NovaMuted", wrap=True)
        self.no = w.button("Nein", "", self._cancel_forget)
        self.yes = w.button("Vergessen", "no", self._forget_all)
        bottom.addWidget(self.forget)
        for item in (self.question, self.no, self.yes):
            item.hide()
            bottom.addWidget(item)
        bottom.setStretchFactor(self.question, 1)
        self.body.addLayout(bottom)
        self.cards: list[FactCard] = []
        self.finish()
        self.refresh()
        ctx.config.changed.connect(self._config_changed)
        ctx.nova.finished.connect(lambda _data: self.later())  # Nova kann sich während einer Aufgabe etwas merken

    @staticmethod
    def _spaced(widget):
        widget.setContentsMargins(0, 12, 0, 2)
        return widget

    def _config_changed(self, key: str) -> None:
        if key in (MEMORY_KEY, "nova"):
            self._show_use()

    def _show_use(self) -> None:
        on = bool(self.ctx.config.get(MEMORY_KEY, True))
        self.use.set_on(on)
        self.use_line.set_hint("Nova merkt sich Wichtiges über dich und nutzt es in jedem Chat." if on else
                               "Aus: Nova liest und merkt sich nichts. Gemerktes bleibt hier.")

    def refresh(self) -> None:
        self._show_use()
        w.clear_layout(self.list)
        facts = sorted(self.memory.facts, key=lambda fact: fact["id"], reverse=True)  # neueste oben
        query = " ".join(self.search.text().split()).casefold()
        shown = [fact for fact in facts if query in fact["text"].casefold()] if query else facts
        title = i18n.translate("Gemerkt") + (f" · {len(facts)}" if facts else "")
        self.count.setText(title.upper())
        self.cards = []
        for fact in shown:
            card = FactCard(fact)
            card.edited.connect(self.edit)
            card.removed.connect(self.remove)
            self.list.addWidget(self.dress(card))
            self.cards.append(card)
        if not facts:
            self.list.addWidget(w.empty_state("Noch nichts gemerkt", "Sag Nova „Merk dir …“ oder trag oben etwas ein."))
        elif not shown:
            self.list.addWidget(w.empty_state("Nichts gefunden", "Anderes Suchwort?"))
        self.search.setVisible(len(facts) > 3 or bool(query))
        self.forget.setEnabled(bool(facts))
        self._cancel_forget()

    def add(self) -> None:
        text = " ".join(self.new_field.text().split())
        if not text:
            return
        self.memory.add(text)
        self.new_field.clear()
        self.search.clear()
        self.refresh()

    def edit(self, fact_id: int, text: str) -> None:
        self.memory.edit(fact_id, text)
        self.refresh()

    def remove(self, fact_id: int) -> None:
        self.memory.remove(str(fact_id))
        self.refresh()

    def _ask_forget(self) -> None:
        count = len(self.memory.facts)
        self.question.setText(i18n.translate("1 Fakt vergessen?") if count == 1 else
                              i18n.translate("Alle {} Fakten vergessen?").replace("{}", str(count)))
        self.forget.hide()
        for item in (self.question, self.no, self.yes):
            item.show()

    def _cancel_forget(self) -> None:
        for item in (self.question, self.no, self.yes):
            item.hide()
        self.forget.show()

    def _forget_all(self) -> None:
        self.memory.clear()
        self.refresh()
