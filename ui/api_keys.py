"""API-Keys in den Einstellungen („KI & Modelle“): Zu sehen sind nur die Felder der gerade gewählten Anbieter.

Nutzen PopWin und Nova denselben Anbieter, steht dort eine einzige Karte. Was sonst noch einen Key braucht (Stimme und
Diktat über Gemini, Vorlese-Stimmen von OpenAI und Grok, ein eigener Gemini-Key für Nova), liegt eingeklappt unter
„Weitere Keys“. Keys ausgeblendeter Anbieter bleiben gespeichert."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from core import ai_providers, win_api
from core.nova.session import NOVA_KEY
from core.nova.voice.voices import KEY_USERS as VOICE_KEYS
from ui.base import set_prop

GEMINI_KEY = ai_providers.PROVIDERS[ai_providers.GEMINI].key_user

QSS = """
#KeyCard {
    background: rgba(128, 128, 128, 0.08);
    border: 1px solid rgba(128, 128, 128, 0.18);
    border-radius: 10px;
}
[popMode="light"] #KeyCard {
    background: rgba(255, 255, 255, 0.70);
    border: 1px solid rgba(0, 0, 0, 0.10);
}
#KeyName {
    font-size: 15px;
    font-weight: 600;
}
#KeyState {
    font-size: 11px;
    padding: 2px 8px;
    border-radius: 9px;
    background: rgba(128, 128, 128, 0.18);
}
#KeyState[saved="true"] {
    color: #7EE2A8;
    background: rgba(70, 200, 120, 0.16);
}
[popMode="light"] #KeyState[saved="true"] {
    color: #0F6B3A;
    background: rgba(20, 140, 70, 0.12);
}
#KeyMore {
    background: transparent;
    border: none;
    padding: 4px 2px;
    text-align: left;
    color: rgba(150, 150, 150, 0.95);
}
[popMode="light"] #KeyMore {
    color: rgba(0, 0, 0, 0.62);
}
#KeyMore:hover {
    text-decoration: underline;
}
"""


class KeyCard(QFrame):
    """Ein Key: Anbieter, Zustand, wofür er da ist, Eingabefeld."""

    def __init__(self, name: str, url: str, save):
        super().__init__(objectName="KeyCard")
        column = QVBoxLayout(self)
        column.setContentsMargins(14, 12, 14, 14)
        column.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(QLabel(name, objectName="KeyName"))
        self.state = QLabel(objectName="KeyState")
        head.addWidget(self.state, 0, Qt.AlignmentFlag.AlignVCenter)
        head.addStretch(1)
        column.addLayout(head)
        middle = QHBoxLayout()
        middle.setSpacing(8)
        self.role = QLabel(objectName="Muted")
        self.role.setWordWrap(True)
        middle.addWidget(self.role, 1)
        fetch = QPushButton("Key holen", objectName="Secondary")
        fetch.clicked.connect(lambda: win_api.shell_open(url))
        middle.addWidget(fetch)
        column.addLayout(middle)
        column.addStretch(1)  # stehen zwei Karten nebeneinander, bleiben die Felder auf einer Höhe
        row = QHBoxLayout()
        row.setSpacing(6)
        self.field = QLineEdit()
        self.field.setEchoMode(QLineEdit.EchoMode.Password)
        self.field.returnPressed.connect(save)
        button = QPushButton("Speichern", objectName="Primary")
        button.clicked.connect(lambda: save())
        row.addWidget(self.field, 1)
        row.addWidget(button)
        column.addLayout(row)

    def show_saved(self, saved: bool) -> None:
        self.state.setText("✓ gespeichert" if saved else "kein Key")
        self.field.setPlaceholderText("Neuen Key einfügen" if saved else "API-Key einfügen")
        set_prop(self.state, "saved", "true" if saved else "false")


class ApiKeys(QWidget):
    """`choices`: die Auswahlfelder für PopWin und Nova; jedes steht über der Karte seines Anbieters."""

    def __init__(self, config, choices: list[tuple[str, QWidget]]):
        super().__init__()
        self.config = config
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)
        self.top = self._grid(box)
        for column, (label, combo) in enumerate(choices):
            self.top.addWidget(QLabel(label), 0, column)
            self.top.addWidget(combo, 1, column)
        self.chat_only = QLabel("Mit Perplexity antwortet Nova nur mit Text, ohne Werkzeuge.", objectName="Muted")
        self.chat_only.setWordWrap(True)
        box.addWidget(self.chat_only)
        self.more = QPushButton(objectName="KeyMore")
        self.more.setCheckable(True)
        self.more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more.toggled.connect(self._show_more)
        box.addWidget(self.more, 0, Qt.AlignmentFlag.AlignLeft)
        self.extra_box = QWidget()
        self.extra = self._grid(self.extra_box)
        box.addWidget(self.extra_box)

        self.cards: dict[str, KeyCard] = {}
        for provider in ai_providers.PROVIDERS.values():
            self._add_card(provider.key_user, provider.name, provider.key_page)
        self._add_card(NOVA_KEY, "Gemini nur für Nova", ai_providers.PROVIDERS[ai_providers.GEMINI].key_page)
        self._show_more(False)
        self.refresh()

    @staticmethod
    def _grid(parent) -> QGridLayout:
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        if isinstance(parent, QWidget):
            parent.setLayout(grid)
        else:
            parent.addLayout(grid)
        return grid

    def _add_card(self, user: str, name: str, url: str) -> None:
        card = KeyCard(name, url, lambda: self.save(user))
        card.setParent(self)
        card.hide()
        self.cards[user] = card

    def _show_more(self, shown: bool) -> None:
        self.more.setText("Weitere Keys ausblenden" if shown else "Weitere Keys anzeigen")
        self.extra_box.setVisible(shown)

    # --- Welche Karte steht wo -------------------------------------------------
    def chosen(self) -> dict[str, str]:
        """Key-Name -> wofür, für die beiden gewählten Anbieter."""
        search = ai_providers.chosen(self.config, "search").key_user
        nova = ai_providers.chosen(self.config, "nova").key_user
        own = nova == GEMINI_KEY and bool(self.config.api_key(NOVA_KEY))  # Novas eigener Key geht vor
        if search == nova:
            return {search: "Für PopWin. Nova nutzt ihren eigenen Key unter „Weitere Keys“." if own else "Für PopWin und Nova"}
        return {search: "Für PopWin", NOVA_KEY if own else nova: "Für Nova"}

    def others(self) -> dict[str, str]:
        """Keys, die unabhängig von der Wahl oben etwas bewirken."""
        others = {GEMINI_KEY: "Für Stimme, Gemini Live, Diktat und Schachbrett", NOVA_KEY: "Eigener Key, den nur Nova nutzt",
                  **{user: "Für die Vorlese-Stimmen" for user in VOICE_KEYS.values()}}
        return {user: role for user, role in others.items() if user not in self.chosen()}

    def refresh(self) -> None:
        chosen, others = self.chosen(), self.others()
        for user, card in self.cards.items():
            self.top.removeWidget(card)
            self.extra.removeWidget(card)
            card.show_saved(bool(self.config.api_key(user)))
            card.role.setText(chosen.get(user) or others.get(user, ""))
        for column, user in enumerate(chosen):
            self.top.addWidget(self.cards[user], 2, column, 1, 2 if len(chosen) == 1 else 1)
        for index, user in enumerate(others):
            self.extra.addWidget(self.cards[user], index // 2, index % 2)
        for user, card in self.cards.items():
            card.setVisible(user in chosen or user in others)
        self.chat_only.setVisible(not ai_providers.chosen(self.config, "nova").tools)

    def save(self, user: str) -> None:
        card = self.cards[user]
        key = card.field.text().strip()
        ok = self.config.set_api_key(key, user)
        card.field.clear()
        self.refresh()
        if not ok:
            card.state.setText("nicht gespeichert")
            set_prop(card.state, "saved", "false")
        elif not key:
            card.state.setText("gelöscht")

    # --- Suche in den Einstellungen --------------------------------------------
    def findable(self, widget: QWidget) -> bool:
        """Karten nicht gewählter Anbieter soll die Suche nicht anbieten."""
        return not any(card.isHidden() and card.isAncestorOf(widget) for card in self.cards.values())

    def reveal(self, widget: QWidget) -> None:
        if self.extra_box.isAncestorOf(widget):
            self.more.setChecked(True)
