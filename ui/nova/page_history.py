"""Bereich 🕘 Verlauf: frühere Chats weiterführen, umbenennen, anheften und löschen."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QStackedWidget, QVBoxLayout, QWidget

from core import i18n
from ui.nova import widgets as w


def when_text(stamp: str, now: datetime | None = None) -> str:
    """„14:32“ für heute, „gestern“, sonst das Datum."""
    try:
        moment = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return ""
    now = now or datetime.now()
    days = (now.date() - moment.date()).days
    if days == 0:
        return moment.strftime("%H:%M")
    if days == 1:
        return i18n.translate("gestern")
    return moment.strftime("%d.%m.%Y")


def amount_text(count: int) -> str:
    if count == 1:
        return i18n.translate("1 Nachricht")
    return i18n.translate("{} Nachrichten").replace("{}", str(count))


def matches(chat: dict, query: str) -> bool:
    """Suche im Titel und in den Nachrichten, ohne Groß/klein."""
    if not query:
        return True
    if query in (chat.get("title") or "").casefold():
        return True
    return any(query in message.get("text", "").casefold() for message in chat.get("messages", []))


class ChatRow(w.Card):
    """Ein Chat als Glas-Karte. Klick führt ihn weiter; Stift benennt um (in der Zeile), Nadel heftet an, ✕ fragt kurz."""
    open_wanted = Signal(str)
    rename_wanted = Signal(str, str)
    pin_wanted = Signal(str, bool)
    delete_wanted = Signal(str)

    def __init__(self, chat: dict, active: bool, speaker: str = ""):
        super().__init__(clickable=True)
        self.chat_id = chat["id"]
        self.title = chat.get("title") or i18n.translate("Chat ohne Titel")
        self.pinned = bool(chat.get("pinned"))
        self.set_active(active)
        self.stack = QStackedWidget()
        self.box.setContentsMargins(12, 8, 6, 8)
        self.box.addWidget(self.stack)

        # Seite 0: normal
        normal = QWidget()
        row = QHBoxLayout(normal)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        self.name_stack = QStackedWidget()
        self.name = w.ElidedLabel(self.title, "NovaTitle")
        self.name.setToolTip(self.title)
        self.name_stack.addWidget(self.name)
        self.editor = QLineEdit()
        self.editor.setMaxLength(120)
        self.editor.returnPressed.connect(self._rename_done)
        self.editor.installEventFilter(self)
        self.name_stack.addWidget(self.editor)
        self.name_stack.setFixedHeight(self.editor.sizeHint().height())
        texts.addWidget(self.name_stack)
        facts = [when_text(chat.get("updated", "")), amount_text(len(chat.get("messages", [])))]
        if speaker:  # mit einer anderen Persona als Nova geführt
            facts.append(speaker)
        if active:
            facts.append(i18n.translate("offen"))
        self.meta = w.ElidedLabel(" · ".join(part for part in facts if part), "NovaMuted", tooltip=False)
        texts.addWidget(self.meta)
        row.addLayout(texts, 1)
        self.pin = w.icon_button("📌", "Lösen" if self.pinned else "Anheften",
                                 lambda: self.pin_wanted.emit(self.chat_id, not self.pinned))
        self.pin.setProperty("on", self.pinned)
        self.rename = w.icon_button("✎", "Umbenennen", self.start_rename)
        self.delete = w.icon_button("✕", "Löschen", self.ask_delete, bad=True)
        for item in (self.pin, self.rename, self.delete):
            row.addWidget(item, 0, Qt.AlignmentFlag.AlignVCenter)
        self.stack.addWidget(normal)

        # Seite 1: kurze Bestätigung in der Zeile
        confirm = QWidget()
        line = QHBoxLayout(confirm)
        line.setContentsMargins(0, 0, 2, 0)
        line.setSpacing(6)
        question = w.ElidedLabel(i18n.translate("„{}“ löschen?").replace("{}", self.title), "NovaText")
        line.addWidget(question, 1)
        line.addWidget(w.button("Nein", "", self.cancel_delete))
        line.addWidget(w.button("Löschen", "no", lambda: self.delete_wanted.emit(self.chat_id)))
        self.stack.addWidget(confirm)
        self.clicked.connect(self._clicked)

    def _clicked(self) -> None:
        if self.stack.currentIndex() == 0 and self.name_stack.currentIndex() == 0:
            self.open_wanted.emit(self.chat_id)

    def start_rename(self) -> None:
        self.editor.setText(self.name.full)
        self.name_stack.setCurrentIndex(1)
        self.editor.setFocus()
        self.editor.selectAll()

    def _rename_done(self) -> None:
        title = " ".join(self.editor.text().split())
        self.name_stack.setCurrentIndex(0)
        if title and title != self.name.full:
            self.name.set_full(title)
            self.rename_wanted.emit(self.chat_id, title)

    def cancel_rename(self) -> None:
        self.name_stack.setCurrentIndex(0)

    def ask_delete(self) -> None:
        self.stack.setCurrentIndex(1)
        self.set_danger(True)

    def cancel_delete(self) -> None:
        self.stack.setCurrentIndex(0)
        self.set_danger(False)

    def eventFilter(self, watched, event) -> bool:
        if watched is self.editor:
            if event.type() == event.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                self.cancel_rename()
                return True
            if event.type() == event.Type.FocusOut and self.name_stack.currentIndex() == 1:
                QTimer.singleShot(0, self._rename_done)  # wegklicken speichert wie Enter
        return super().eventFilter(watched, event)


class HistoryPage(w.Page):
    """Liste aller Chats, angeheftete oben, mit Suche. `opened` meldet, dass ein Chat aufgemacht wurde."""
    opened = Signal()

    def __init__(self, ctx):
        super().__init__(ctx)
        self.nova = ctx.nova
        top = QHBoxLayout()
        top.setSpacing(8)
        self.search = w.search_field("Chats suchen …")
        self.search.textChanged.connect(lambda _text: self.refresh())
        top.addWidget(self.search, 1)
        self.new_button = w.button("+ Neuer Chat", "go", self.new_chat)
        top.addWidget(self.new_button)
        self.body.addLayout(top)
        self.list = QVBoxLayout()
        self.list.setContentsMargins(0, 4, 0, 0)
        self.list.setSpacing(6)
        self.body.addLayout(self.list)
        self.bottom = QHBoxLayout()
        self.bottom.setContentsMargins(0, 14, 0, 0)
        self.bottom.addStretch(1)
        self.clear_all = w.button("Alle Chats löschen", "", self._ask_clear_all)
        self.bottom.addWidget(self.clear_all)
        self.clear_question = w.label("Alle Chats löschen? Das lässt sich nicht rückgängig machen.", "NovaMuted", wrap=True)
        self.clear_no = w.button("Nein", "", self._cancel_clear_all)
        self.clear_yes = w.button("Alle löschen", "no", self._clear_all)
        for item in (self.clear_question, self.clear_no, self.clear_yes):
            item.hide()
            self.bottom.addWidget(item)
        self.bottom.setStretchFactor(self.clear_question, 1)
        self.body.addLayout(self.bottom)
        self.rows: list[ChatRow] = []
        self.finish()
        self.refresh()
        self.nova.history_changed.connect(self.later)
        self.nova.persona_changed.connect(self.later)

    def refresh(self) -> None:
        w.clear_layout(self.list)
        self.rows = []
        chats = self.nova.log.chats()
        query = " ".join(self.search.text().split()).casefold()
        shown = [chat for chat in chats if matches(chat, query)]
        names = {p["id"]: p["name"] for p in self.nova.personas()}
        active = self.nova.log.active_id
        pinned = [chat for chat in shown if chat.get("pinned")]
        rest = [chat for chat in shown if not chat.get("pinned")]
        for title, group in (("Angeheftet", pinned), ("Chats", rest)):
            if not group:
                continue
            if pinned:  # Überschriften nur, wenn es zwei Gruppen geben kann
                header = w.section(title)
                header.setContentsMargins(2, 8 if group is rest else 2, 0, 0)
                self.list.addWidget(header)
            for chat in group:
                speaker = names.get(chat.get("persona") or "", "") if chat.get("persona") else ""
                row = ChatRow(chat, chat["id"] == active, speaker)
                row.open_wanted.connect(self._open)
                row.rename_wanted.connect(self.nova.rename_chat)
                row.pin_wanted.connect(self.nova.pin_chat)
                row.delete_wanted.connect(self.nova.delete_chat)
                self.list.addWidget(self.dress(row))
                self.rows.append(row)
        if not chats:
            self.list.addWidget(w.empty_state("Noch keine Chats", "Mit „+ Neuer Chat“ beginnt ein neuer, der alte bleibt hier."))
        elif not shown:
            self.list.addWidget(w.empty_state("Nichts gefunden", "Anderes Suchwort?"))
        self.clear_all.setEnabled(bool(chats))
        self._cancel_clear_all()

    def row(self, chat_id: str) -> ChatRow | None:
        return next((row for row in self.rows if row.chat_id == chat_id), None)

    def _open(self, chat_id: str) -> None:
        self.nova.open_chat(chat_id)
        self.opened.emit()

    def new_chat(self) -> None:
        self.nova.new_chat()
        self.opened.emit()

    def _ask_clear_all(self) -> None:
        self.clear_all.hide()
        for item in (self.clear_question, self.clear_no, self.clear_yes):
            item.show()

    def _cancel_clear_all(self) -> None:
        for item in (self.clear_question, self.clear_no, self.clear_yes):
            item.hide()
        self.clear_all.show()

    def _clear_all(self) -> None:
        self._cancel_clear_all()
        self.nova.forget_all_chats()
