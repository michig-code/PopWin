"""Tab „Verlauf“ im Nova-Panel: frühere Chats öffnen, umbenennen, anheften und löschen."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QInputDialog, QLabel, QMessageBox, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from core import i18n
from ui.base import set_prop, themed_menu
from ui.notification_panel import plain_label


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


class ChatRow(QFrame):
    """Ein Chat im Verlauf. Klick öffnet ihn, Rechtsklick zeigt Umbenennen, Anheften und Löschen."""
    clicked = Signal(str)
    menu_wanted = Signal(str)

    def __init__(self, chat: dict, active: bool, speaker: str = ""):
        super().__init__(objectName="NovaChatRow")
        self.chat_id = chat["id"]
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        set_prop(self, "active", active)
        box = QVBoxLayout(self)
        box.setContentsMargins(10, 6, 10, 6)
        box.setSpacing(2)
        title = chat.get("title") or i18n.translate("Chat ohne Titel")
        name = QLabel(("📌 " if chat.get("pinned") else "") + title, objectName="MediaTitle")
        name.setTextFormat(Qt.TextFormat.PlainText)
        name.setToolTip(title)
        box.addWidget(name)
        count = len(chat.get("messages", []))
        amount = i18n.translate("1 Nachricht") if count == 1 else i18n.translate("{} Nachrichten").replace("{}", str(count))
        facts = f"{when_text(chat.get('updated', ''))} · {amount}"
        if speaker:  # mit einer anderen KI-Persönlichkeit als Nova geführt
            facts += f" · {speaker}"
        if active:
            facts += " · " + i18n.translate("offen")
        box.addWidget(plain_label(facts, "Muted"))

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(self.chat_id)
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:
        self.menu_wanted.emit(self.chat_id)
        event.accept()


class HistoryView(QWidget):
    """Liste aller Chats, angeheftete zuerst. `opened` meldet, dass ein Chat aufgemacht wurde."""
    opened = Signal()

    def __init__(self, ctx, nova):
        super().__init__()
        self.ctx, self.nova = ctx, nova
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)
        self.content = QWidget()
        self.rows = QVBoxLayout(self.content)
        self.rows.setContentsMargins(0, 0, 8, 0)
        self.rows.setSpacing(4)
        self.rows.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        area.setWidget(self.content)
        outer.addWidget(area, 1)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.clear_all = QPushButton("Alle Chats löschen", objectName="Secondary")
        self.clear_all.clicked.connect(self._delete_all)
        bottom.addWidget(self.clear_all)
        outer.addLayout(bottom)
        nova.history_changed.connect(self._changed)

    def _changed(self) -> None:
        if self.isVisible():
            self.rebuild()

    def rebuild(self) -> None:
        while self.rows.count() > 1:
            item = self.rows.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        chats = self.nova.log.chats()
        names = {p["id"]: p["name"] for p in self.nova.personas()} if hasattr(self.nova, "personas") else {}
        for chat in chats:
            row = ChatRow(chat, chat["id"] == self.nova.log.active_id, names.get(chat.get("persona") or "", "") if chat.get("persona") else "")
            row.clicked.connect(self._open)
            row.menu_wanted.connect(self._menu)
            self.rows.insertWidget(self.rows.count() - 1, row)
        if not chats:
            self.rows.insertWidget(0, plain_label("Noch keine Chats. Mit dem Plus beginnt ein neuer, der alte bleibt hier.",
                                                  "Muted"))
        self.clear_all.setEnabled(bool(chats))

    def _find(self, chat_id: str) -> dict | None:
        return next((chat for chat in self.nova.log.chats() if chat["id"] == chat_id), None)

    def _open(self, chat_id: str) -> None:
        self.nova.open_chat(chat_id)
        self.opened.emit()

    def _menu(self, chat_id: str) -> None:
        chat = self._find(chat_id)
        if chat is None:
            return
        menu = themed_menu(self.ctx, self)
        menu.addAction(i18n.translate("Öffnen"), lambda: self._open(chat_id))
        menu.addAction(i18n.translate("Umbenennen …"), lambda: self._rename(chat))
        menu.addAction(i18n.translate("Lösen") if chat.get("pinned") else i18n.translate("Anheften"),
                       lambda: self.nova.pin_chat(chat_id, not chat.get("pinned")))
        menu.addSeparator()
        menu.addAction(i18n.translate("Löschen"), lambda: self._delete(chat))
        from PySide6.QtGui import QCursor
        menu.exec(QCursor.pos())

    def _rename(self, chat: dict) -> None:
        title, ok = QInputDialog.getText(self, "Nova", i18n.translate("Neuer Name für den Chat:"),
                                         text=chat.get("title", ""))
        if ok and title.strip():
            self.nova.rename_chat(chat["id"], title.strip())

    def _delete(self, chat: dict) -> None:
        question = i18n.translate("Den Chat „{}“ löschen?").replace("{}", chat.get("title") or "…")
        if QMessageBox.question(self, "Nova", question) == QMessageBox.StandardButton.Yes:
            self.nova.delete_chat(chat["id"])

    def _delete_all(self) -> None:
        question = i18n.translate("Alle Chats mit Nova löschen? Das lässt sich nicht rückgängig machen.")
        if QMessageBox.question(self, "Nova", question) == QMessageBox.StandardButton.Yes:
            self.nova.forget_all_chats()
