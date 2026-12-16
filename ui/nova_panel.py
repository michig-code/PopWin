"""Der Chat mit Nova am Bildschirmrand. Er bleibt offen, solange man mit ihr arbeitet."""
from __future__ import annotations

import math

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QTextOption
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy,
                               QMenu, QStackedWidget, QTextBrowser, QVBoxLayout, QWidget)

from core import win_api
from core.monitor_manager import native_rect, screen_key
from core.nova_controller import is_key_error
from core.theme_manager import NOVA_CLASSICS
from ui.animation import is_reduced
from ui.base import G, IconButton, PopupPanel, set_prop
from ui.notification_panel import EDGE_GAP, plain_label
from ui.nova_artifacts_view import ArtifactsView, ConnectionForm, NovaNotice
from ui.nova_history_view import HistoryView
from ui.nova_visuals import (LiveCard, NovaOrb, NovaSpawn, ShimmerLabel, TabStrip, TypingDots, VoiceWave, appear,
                             classic_backdrop, voice_level)
from ui.search_actions import VoiceInput

STAGES = {"verbindet": "verbindet …", "hört zu": "hört zu", "denkt nach": "denkt nach", "spricht": "spricht"}
TAB_STYLE = """
QPushButton#NovaTab { background: transparent; border: none; border-bottom: 2px solid transparent; padding: 4px 10px;
                       color: rgba(255, 255, 255, 0.6); font-weight: 600; }
QPushButton#NovaTab:hover { color: rgba(255, 255, 255, 0.9); }
QPushButton#NovaTab:checked { color: #ffffff; }
"""
HISTORY_STYLE = """
#NovaChatRow {{ background: transparent; border-radius: 8px; }}
#NovaChatRow:hover {{ background: rgba(255, 255, 255, 0.07); }}
#NovaChatRow[active="true"] {{ background: rgba(255, 255, 255, 0.10); border-left: 2px solid {accent}; }}
"""
CHAT, ARTIFACTS, HISTORY = 0, 1, 2

KEY_PAGE = "https://aistudio.google.com/apikey"
SLIDE_MS = 420
SPACE_MESSAGE = 0x8000 + 0x51  # WM_APP; Nova reagiert auf nichts, Windows verlangt nur eine Nummer
PLACE_SETTINGS = ("nova.side", "nova.screen", "nova.width", "nova.reserve_space", "nova.keep_open")
RENDER_MS = 60  # Beim Streamen nicht jedes Stück einzeln neu setzen
BOTTOM_TOLERANCE = 24
USER_WIDTH = 0.82
PANEL_PADDING = 48  # Abstände von Panel, Liste und Rollbalken
CARD_PADDING = 20
MAX_LINES = 6
FIELD_CHROME = 14  # Rand und Innenabstand des Eingabefelds, in allen Themes höchstens so viel
GREETING = "Na, was steht an?"
APPEAR_MS = 320  # neue Nachrichten blenden so lange ein
TYPE_MS = 33  # Takt, in dem Novas Antwort Buchstabe für Buchstabe nachläuft
TYPE_CATCH_UP = 7  # je Takt ein Siebtel des Rückstands, mindestens TYPE_MIN Zeichen
TYPE_MIN = 3
PARTIAL_EVERY = 0.9  # beim Diktat so oft zeigen, was schon verstanden wurde


class StreamedText:
    """Novas Antwort läuft weich nach, statt in Brocken zu springen, wie sie aus dem Netz kommen."""

    def __init__(self, view: "ChatText", smooth: bool):
        self.view = view
        self.target = ""
        self.shown = 0
        self.smooth = smooth
        self.done = False
        self.timer = QTimer(view, interval=TYPE_MS if smooth else RENDER_MS)
        self.timer.timeout.connect(self._step)
        view.stream = self  # lebt so lange wie die Blase, auch wenn schon die nächste Antwort läuft

    def set(self, text: str) -> None:
        self.target = text
        if not self.timer.isActive():
            self.timer.start()

    def finish(self) -> None:
        """Kommt nichts mehr nach: zu Ende tippen, dann ruht der Takt."""
        self.done = True
        if not self.smooth:
            self._show(len(self.target))
            self.timer.stop()

    def _step(self) -> None:
        backlog = len(self.target) - self.shown
        if backlog <= 0:
            self.timer.stop()
            return
        self._show(self.shown + max(TYPE_MIN, backlog // TYPE_CATCH_UP) if self.smooth else len(self.target))

    def _show(self, count: int) -> None:
        self.shown = min(count, len(self.target))
        try:
            self.view.setMarkdown(self.target[:self.shown])
        except RuntimeError:  # die Blase ist schon weg, etwa nach „Neuer Chat“
            self.timer.stop()


class ChatText(QTextBrowser):
    """Text, der so hoch wird wie sein Inhalt. Auswählbar, und lange Pfade brechen um, statt den Chat zu sprengen."""

    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setStyleSheet("QTextBrowser { background: transparent; border: none; padding: 0; }")
        self.setOpenLinks(False)
        self.anchorClicked.connect(self._open_link)
        self.document().setDocumentMargin(0)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)

    @staticmethod
    def _open_link(url) -> None:
        if url.scheme() in ("http", "https"):
            win_api.shell_open(url.toString())

    def _fit(self) -> None:
        self.setFixedHeight(math.ceil(self.document().size().height()))

    def wheelEvent(self, event) -> None:
        event.ignore()  # gehört dem Chat, nicht dem einzelnen Text

    def ideal_width(self, limit: int) -> int:
        lines = self.toPlainText().splitlines() or [""]
        return min(limit, max(self.fontMetrics().horizontalAdvance(line) for line in lines) + 6)


class Composer(QPlainTextEdit):
    """Eingabe: Enter schickt ab, Umschalt+Enter macht eine neue Zeile. Sie wächst mit dem Text."""
    submitted = Signal()

    def __init__(self):
        super().__init__()
        self.setPlaceholderText("Schreib Nova")
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTabChangesFocus(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(0)  # sonst fehlen unten vier Pixel und der Text wird abgeschnitten
        self.document().documentLayout().documentSizeChanged.connect(lambda _size: self._fit())
        self._fit()

    def _fit(self) -> None:
        count = round(self.document().size().height())
        lines = max(1, min(MAX_LINES, count))
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if count > MAX_LINES
                                        else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFixedHeight(lines * self.fontMetrics().lineSpacing() + FIELD_CHROME)

    def keyPressEvent(self, event) -> None:
        enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        if enter and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.submitted.emit()
        else:
            super().keyPressEvent(event)


class ApprovalCard(QWidget):
    """Nova fragt, bevor sie handelt. Zu lesen ist der echte Befehl, nicht ihre Zusammenfassung."""

    def __init__(self, panel: "NovaPanel", number: int, title: str, detail: str, dangerous: bool, for_chat: bool):
        super().__init__(objectName="NovaCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.panel = panel
        self.number = number
        self.title = title
        box = QVBoxLayout(self)
        box.setContentsMargins(10, 8, 10, 10)
        box.setSpacing(6)
        box.addWidget(plain_label(f"{panel.nova.persona()['name']} möchte: {title}", "MediaTitle"))
        if dangerous:
            box.addWidget(plain_label("Das kann Daten verändern oder löschen.", "Muted"))
        text = ChatText()
        text.setPlainText(detail)
        box.addWidget(text)
        row = QHBoxLayout()
        row.setSpacing(6)
        allow = QPushButton("Erlauben", objectName="Primary")
        allow.clicked.connect(lambda: self.answer(True))
        row.addWidget(allow)
        if for_chat:
            always = QPushButton("In diesem Chat immer", objectName="Secondary")
            always.clicked.connect(lambda: self.answer(True, True))
            row.addWidget(always)
        deny = QPushButton("Ablehnen", objectName="Secondary")
        deny.clicked.connect(lambda: self.answer(False))
        row.addWidget(deny)
        row.addStretch(1)
        box.addLayout(row)

    def answer(self, allowed: bool, for_chat: bool = False) -> None:
        self.panel.ctx.nova.resolve(self.number, allowed, for_chat)
        self.panel.settle_card(self, "Erlaubt" if allowed else "Abgelehnt")


class NovaPanel(PopupPanel):
    ANIM_SCALE = 1.6
    ANIM_MAX_REDUCED = 90
    ANIM_MAX_DURATION = SLIDE_MS

    def __init__(self, ctx):
        # Nur der Inhalt rutscht, das Fenster steht schon am Ziel: Es würde sonst über den Nachbarmonitor ziehen.
        super().__init__(ctx, shift=self._slide)
        self.nova = ctx.nova
        self.reply: ChatText | None = None
        self.reply_text = ""
        self.stream: StreamedText | None = None
        self.thinking: QWidget | None = None  # die hüpfenden Punkte, bis Novas Antwort kommt
        self.live: LiveCard | None = None  # Blase für das, was man gerade sagt
        self._adopt: LiveCard | None = None  # diktierte Blase, die gleich zur echten Nachricht wird
        self.greeting: QLabel | None = None
        self.summary_note: QLabel | None = None
        self.cards: list[ApprovalCard] = []
        self._loaded = False
        self._stick = True
        self._built_width = 0
        self._built_look = ""
        self._backdrop = None
        self._reserved = False
        self.voice = VoiceInput(ctx, self.nova.gemini_key, self._listen_options)  # Diktat läuft immer über Gemini
        self._voice_timer = QTimer(self, interval=150)
        self._voice_timer.timeout.connect(self.voice.check_limit)
        self.heard_text = ""  # was Nova im Gespräch gerade vom Host hört
        self.notice = NovaNotice(self.colors)
        self.notice.clicked.connect(self.show_artifact)

        self.body.addWidget(self._header())
        self.body.addWidget(self._tab_row())
        self.spawn = NovaSpawn(self.panel, self.orb)
        self.panel.installEventFilter(self)
        self.content = QWidget()
        self.list = QVBoxLayout(self.content)
        self.list.setContentsMargins(0, 0, 8, 0)
        self.list.setSpacing(10)
        self.list.addStretch(1)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        self.area.setWidget(self.content)
        bar = self.area.verticalScrollBar()
        bar.rangeChanged.connect(self._follow)
        bar.valueChanged.connect(self._track)
        self.artifacts = ArtifactsView(self.nova, self.colors)
        self.artifacts.count_changed.connect(self._count_artifacts)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.area)
        self.pages.addWidget(self.artifacts)
        self.history = HistoryView(ctx, self.nova)
        self.history.opened.connect(lambda: self.show_page(CHAT))
        self.pages.addWidget(self.history)
        self.body.addWidget(self.pages, 1)
        self.key_card = self._key_card()
        self.body.addWidget(self.key_card)
        self.body.addLayout(self._input_row())

        self.nova.text.connect(self._on_text)
        self.nova.tool.connect(self._on_tool)
        self.nova.approval.connect(self._on_approval)
        self.nova.failed.connect(self._on_failed)
        self.nova.user_message.connect(self._on_user)
        self.nova.busy_changed.connect(self._on_busy)
        self.nova.cleared.connect(self._on_cleared)
        self.nova.summary_changed.connect(self._show_summary)
        self.voice.state_changed.connect(self._on_recording)
        self.voice.text_ready.connect(self._dictated)
        self.voice.partial.connect(self._on_partial)
        self.voice.failed.connect(self._on_voice_failed)
        self.nova.heard.connect(self._on_heard)
        self.nova.stage.connect(self._on_stage)
        self.nova.listening.connect(self._on_listening)
        self.nova.notice.connect(self._on_notice)
        self.nova.connection_wanted.connect(self._ask_connection)
        self.nova.persona_changed.connect(self._on_persona)
        ctx.config.changed.connect(self._on_config)
        self.composer.textChanged.connect(lambda: set_prop(self.send_button, "ready", bool(self.composer.toPlainText().strip())))

    def _orb_animated(self) -> bool:
        settings = self.ctx.config.get("animations")
        return (bool(settings and settings.get("enabled", True) and not is_reduced(settings))
                and self.ctx.config.get("performance.level", "balanced") != "saver")

    def _motion(self, duration: int) -> int:
        """Dauer einer Bewegung im Chat; 0 heißt: Animationen sind aus oder sollen sparsam sein."""
        return duration if self._orb_animated() else 0

    def _header(self) -> QWidget:
        head = QWidget(objectName="NovaHead")
        head.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.head_box = header = QHBoxLayout(head)
        header.setContentsMargins(0, 0, 0, 0)
        self.orb = NovaOrb(animated=self._orb_animated())
        header.addWidget(self.orb)
        self.title = QPushButton("Nova", objectName="PanelTitle")  # Klick: andere KI-Persönlichkeit wählen
        self.title.setFlat(True)
        self.title.setCursor(Qt.CursorShape.PointingHandCursor)
        self.title.setToolTip("Persönlichkeit wechseln")
        self.title.setStyleSheet("QPushButton#PanelTitle { background: transparent; border: none; padding: 0; text-align: left; }")
        self.title.clicked.connect(self._persona_menu)
        header.addWidget(self.title)
        self.status = ShimmerLabel()
        header.addWidget(self.status)
        header.addStretch(1)
        fresh = IconButton(G.ADD, "Neuer Chat")
        fresh.clicked.connect(self.nova.new_chat)
        settings = IconButton(G.SETTINGS, "Einstellungen")
        settings.clicked.connect(lambda: self.ctx.open_settings_at("Nova"))
        close = IconButton(G.CLOSE, "Schließen")
        close.clicked.connect(self.dismiss)
        for button in (fresh, settings, close):
            header.addWidget(button)
        return head

    def _tab_row(self) -> QWidget:
        """Chat, Artefakte und Verlauf: Seiten im selben Panel."""
        row_widget = TabStrip()
        row = QHBoxLayout(row_widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.tabs = []
        for index, label in enumerate(("Chat", "Artefakte", "Verlauf")):
            tab = QPushButton(label, objectName="NovaTab")
            tab.setCheckable(True)
            tab.setChecked(index == 0)
            tab.setCursor(Qt.CursorShape.PointingHandCursor)
            tab.clicked.connect(lambda _on, index=index: self.show_page(index))
            row.addWidget(tab)
            self.tabs.append(tab)
        row.addStretch(1)
        row_widget.tabs = self.tabs
        self.tab_row = row_widget
        return row_widget

    def show_page(self, index: int) -> None:
        changed = self.pages.currentIndex() != index
        self.pages.setCurrentIndex(index)
        for number, tab in enumerate(self.tabs):
            tab.setChecked(number == index)
        self.tab_row.duration = self._motion(260)
        self.tab_row.select(index)
        if changed:
            appear(self.pages.currentWidget(), self._motion(220))
        if index == ARTIFACTS:
            self.artifacts.rebuild()
        elif index == HISTORY:
            self.history.rebuild()

    def show_artifact(self, artifact_id: str) -> None:
        """Vom Hinweis aus: Nova öffnen und gleich das Artefakt zeigen, das etwas gefunden hat."""
        self.reveal()
        self.show_page(1)
        self.artifacts.open_artifact(artifact_id)

    def _count_artifacts(self, count: int) -> None:
        self.tabs[1].setText(f"Artefakte · {count}" if count else "Artefakte")

    def _ask_connection(self, name: str) -> None:
        """Nova braucht Keys: Die Felder erscheinen im Chat, eingetippt wird hier und nicht bei ihr."""
        self._end_reply()
        form = ConnectionForm(self.nova.connections, name, compact=True)
        form.saved.connect(lambda saved: self.nova.connections.ready(saved) and self._add_note(f"Verbindung {saved} ist eingerichtet."))
        self._add(form)

    def _on_notice(self, title: str, text: str, artifact_id: str) -> None:
        if self.ctx.config.get("nova.artifacts_notify"):
            self.notice.show_notice(title, text, artifact_id)

    def _key_card(self) -> QWidget:
        card = QWidget(objectName="NovaCard")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        box = QVBoxLayout(card)
        box.setContentsMargins(10, 8, 10, 10)
        box.setSpacing(6)
        self.key_title = plain_label("Mir fehlt noch ein Gemini API-Key", "MediaTitle")
        box.addWidget(self.key_title)
        self.key_hint = plain_label("Er ist kostenlos und bleibt auf diesem PC im Windows-Anmeldespeicher.", "Muted")
        box.addWidget(self.key_hint)
        self.key_field = QLineEdit()
        self.key_field.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_field.setPlaceholderText("API-Key einfügen")
        self.key_field.returnPressed.connect(self._save_key)
        box.addWidget(self.key_field)
        row = QHBoxLayout()
        save = QPushButton("Speichern", objectName="Primary")
        save.clicked.connect(self._save_key)
        fetch = QPushButton("Key holen", objectName="Secondary")
        fetch.clicked.connect(lambda: win_api.shell_open(self.nova.provider().key_page or KEY_PAGE))
        row.addWidget(save)
        row.addWidget(fetch)
        row.addStretch(1)
        box.addLayout(row)
        card.hide()
        return card

    def _input_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(4)
        self.composer = Composer()
        self.composer.submitted.connect(self._send)
        self.mic = IconButton(G.MIC, "Sprechen")
        self.mic.setProperty("kind", "mic")
        self.mic.clicked.connect(self._mic_clicked)
        self.send_button = IconButton(G.SEND, "Senden")
        self.send_button.setProperty("kind", "send")
        self.send_button.clicked.connect(self._send_or_stop)
        self.wave = VoiceWave(self._voice_level, self.colors())
        self.wave.listeners.append(lambda level: self.orb.set_level(level))
        self.wave.hide()
        row.addWidget(self.composer, 1)
        row.addWidget(self.wave, 1)
        row.addWidget(self.mic, 0, Qt.AlignmentFlag.AlignBottom)
        row.addWidget(self.send_button, 0, Qt.AlignmentFlag.AlignBottom)
        return row

    # --- Aussehen --------------------------------------------------------------
    def look(self) -> str:
        """Der Name der Classic-Farben, leer heißt: Nova folgt dem PopWin-Theme."""
        look = self.ctx.config.get("nova.look")
        return look if look in NOVA_CLASSICS else ""

    def colors(self) -> dict:
        look = self.look()
        if look:
            return NOVA_CLASSICS[look]
        color = self.nova.persona().get("color")
        if color and QColor(color).isValid():  # eigene Farbe der Persönlichkeit
            base = QColor(color)
            return {"accent": base.name(), "b2": base.lighter(130).name(), "b3": base.name()}
        meta = self.ctx.theme.meta()
        light = "_light" if self.ctx.theme.mode == "light" else ""
        return {"accent": meta[f"ind{light}"], "b2": meta[f"ind_active{light}"], "b3": meta[f"ind{light}"]}

    # --- KI-Persönlichkeit: Name oben, Wechsel per Klick ---------------------------------------
    def _show_persona(self) -> None:
        persona = self.nova.persona()
        name = persona.get("name") or "Nova"
        if self.look():
            name = " ".join(name.upper())  # klassischer Look: gesperrt wie „N O V A“
        symbol = persona.get("symbol") or ""
        self.title.setText(f"{symbol} {name}" if symbol else name)
        color = persona.get("color")
        self.title.setStyleSheet("QPushButton#PanelTitle { background: transparent; border: none; padding: 0; "
                                 "text-align: left;" + (f" color: {color};" if color and QColor(color).isValid() else "")
                                 + " }")

    def _on_persona(self) -> None:
        self._show_persona()
        self._tint()
        self.orb.update()

    def _tint(self) -> None:
        """Alles Bewegte nimmt Novas Farben: Symbol, Auftritt, Reiter, Welle, Punkte und Live-Blase."""
        colors = self.colors()
        self.orb.colors = self.spawn.colors = self.tab_row.colors = self.wave.colors = colors
        self.status.accent = colors["accent"]
        for widget in (self.thinking, self.live):
            if widget is not None:
                for part in [widget, *widget.findChildren(QWidget)]:
                    if isinstance(part, (TypingDots, LiveCard)):
                        part.colors = colors
        self.tab_row.update()

    def _persona_menu(self) -> None:
        menu = QMenu(self)
        active = self.nova.persona()["id"]
        for persona in self.nova.personas():
            symbol = persona.get("symbol") or ""
            action = menu.addAction(f"{symbol} {persona['name']}" if symbol else persona["name"])
            action.setCheckable(True)
            action.setChecked(persona["id"] == active)
            action.triggered.connect(lambda _=False, pid=persona["id"]: self.nova.switch_persona(pid))
        menu.addSeparator()
        menu.addAction("Persönlichkeiten verwalten …", lambda: self.ctx.open_settings_at("Persönlichkeit"))
        menu.exec(self.title.mapToGlobal(self.title.rect().bottomLeft()))

    def apply_theme(self) -> None:
        super().apply_theme()
        look = self.look()
        if look:
            self.setStyleSheet(self.ctx.theme.nova_classic(look))
            win_api.set_blur(int(self.winId()), "none")
            win_api.set_rounded(int(self.winId()), False)
        self._show_persona()
        self.head_box.setContentsMargins(*((10, 4, 8, 4) if look else (0, 0, 0, 0)))
        self._tint()
        self.status.animated = self._orb_animated()
        self._backdrop = classic_backdrop(self.size(), self.devicePixelRatio(), self.colors()) if look else None
        accent = self.colors()["accent"]
        self.tab_row.setStyleSheet(TAB_STYLE)
        self.history.setStyleSheet(HISTORY_STYLE.format(accent=accent))
        artifacts = bool(self.ctx.config.get("nova.artifacts_tab"))  # Chat und Verlauf sind immer da
        self.tabs[ARTIFACTS].setVisible(artifacts)
        if not artifacts and self.pages.currentIndex() == ARTIFACTS:
            self.show_page(CHAT)
        self.panel.update()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.panel and event.type() == QEvent.Type.Paint and self._backdrop is not None:
            QPainter(self.panel).drawPixmap(0, 0, self._backdrop)  # liegt auf dem Panel, damit er mitrutscht
        return super().eventFilter(watched, event)

    def _on_config(self, section: str) -> None:
        if section.startswith("animations"):
            animated = self._orb_animated()
            self.orb.set_animated(animated)
            if not animated:
                self.spawn.stop()
        elif section.startswith("nova") and self.isVisible():
            if section in PLACE_SETTINGS:
                self._place()
            self.apply_theme()
            if self._built_look != self.look():
                self._rebuild()

    def _slide(self, offset: int) -> None:
        self.panel.move(offset, 0)

    # --- Öffnen ----------------------------------------------------------------
    def event(self, event) -> bool:
        if event.type() == event.Type.WindowDeactivate and self.ctx.config.get("nova.keep_open"):
            return super(PopupPanel, self).event(event)  # Nova soll zusehen können, während man woanders arbeitet
        return super().event(event)

    def toggle(self) -> None:
        if self.isVisible() and not self.animator.closing and self.isActiveWindow():
            self.dismiss()
        else:
            self.reveal()

    def reveal(self) -> None:
        if not self.isVisible() or self.animator.closing:
            self._open()
        win_api.force_foreground(int(self.winId()))
        self.activateWindow()
        self.composer.setFocus()

    def _open(self) -> None:
        settings = self.ctx.config.get("nova")
        if not settings["keep_open"]:
            self._take_over()
        left = self._place()
        self.apply_theme()
        if not self._loaded or self._built_width != settings["width"] or self._built_look != self.look():
            self._rebuild()
        missing = not self.nova.api_key()
        if missing:
            self._name_key_card()
        self.key_card.setVisible(missing)
        self.orb.set_animated(self._orb_animated())
        self.show()
        self.spawn.setGeometry(self.rect())
        self.spawn.raise_()
        self._arrive(-self.width() - EDGE_GAP if left else self.width() + EDGE_GAP)

    def target_screen(self):
        choice = self.ctx.config.get("nova.screen")
        if choice == "primary":
            return QGuiApplication.primaryScreen()
        chosen = next((screen for screen in QGuiApplication.screens() if screen_key(screen) == choice), None)
        return chosen or QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()

    def _place(self) -> bool:
        """Setzt Nova an ihren Rand und liefert, ob das links ist. Erst danach schafft Windows ihr dort Platz."""
        settings = self.ctx.config.get("nova")
        self._release_space()
        screen = self.target_screen()
        area = screen.availableGeometry()
        self.setFixedSize(settings["width"], area.height() - 2 * EDGE_GAP)
        left = settings["side"] == "left"
        x = area.left() + EDGE_GAP if left else area.right() - settings["width"] - EDGE_GAP + 1
        self.move(x, area.top() + EDGE_GAP)
        # Über einem Spiel oder Video keinen Platz reservieren: Windows passt sonst maximierte Vollbild-Fenster
        # an den kleineren Arbeitsbereich an, und das Spiel rutscht unter die Topbar.
        if settings["reserve_space"] and settings["keep_open"] and not win_api.fullscreen_on(native_rect(screen)):
            hwnd = int(self.winId())
            win_api.appbar_register(hwnd, SPACE_MESSAGE)
            self._reserved = True
            thickness = round((settings["width"] + 2 * EDGE_GAP) * screen.devicePixelRatio())
            win_api.appbar_set_pos(hwnd, "left" if left else "right", native_rect(screen), thickness)
        return left

    def _release_space(self) -> None:
        if self._reserved:
            self._reserved = False
            win_api.appbar_remove(int(self.winId()))

    def hideEvent(self, event) -> None:
        self._release_space()  # Fenster dürfen wieder bis zum Rand
        super().hideEvent(event)

    def _arrive(self, distance: int) -> None:
        self.animator.enter(1.0, slide=distance)
        if self.animator.duration() and not is_reduced(self.ctx.config.get("animations")):
            self.spawn.start()

    def _rebuild(self) -> None:
        """Der gespeicherte Chat entsteht erst beim Öffnen; PopWin startet dadurch nicht langsamer."""
        self._clear_rows()
        self._loaded = True
        self._built_width = self.ctx.config.get("nova.width")
        self._built_look = self.look()
        self._show_summary()
        for message in self.nova.log.messages:
            if message["role"] == "user":
                self._add_user(message["text"])
            else:
                self._add_nova(message["text"])
        if not self.nova.log.messages:
            self.greeting = plain_label(GREETING, "Muted")
            self.greeting.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            font = self.greeting.font()
            font.setPointSizeF(font.pointSizeF() * 1.35)
            self.greeting.setFont(font)
            self.greeting.setContentsMargins(0, 24, 0, 0)
            self._add(self.greeting)
            appear(self.greeting, self._motion(600))

    def _show_summary(self) -> None:
        """Oben im Chat: Hinweis, dass Nova den älteren Teil nur noch als Zusammenfassung kennt."""
        summary = self.nova.log.chat.get("summary", "")
        if not summary or not self._loaded:
            return
        if self.summary_note is None:
            self.summary_note = plain_label("Ältere Nachrichten sind zusammengefasst", "Muted")
            self.summary_note.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.list.insertWidget(0, self.summary_note)
        self.summary_note.setToolTip(summary)

    def _clear_rows(self) -> None:
        if self.stream is not None:
            self.stream.timer.stop()
        self.reply = self.greeting = self.summary_note = self.stream = self.thinking = self.live = self._adopt = None
        self.cards = []
        while self.list.count() > 1:
            item = self.list.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()

    # --- Inhalt ----------------------------------------------------------------
    def _add(self, widget: QWidget, animate: bool = False) -> None:
        """Neues kommt unten an, aber immer über die Denk-Punkte, die bleiben das Letzte im Chat."""
        at = self.list.count() - 1
        if self.thinking is not None and self.list.indexOf(self.thinking) >= 0:
            at = self.list.indexOf(self.thinking)
        self.list.insertWidget(at, widget)
        if animate:
            appear(widget, self._motion(APPEAR_MS))

    def _add_note(self, text: str) -> None:
        note = plain_label(text, "Muted")
        note.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._add(note, animate=True)

    def _show_thinking(self) -> None:
        """Drei Punkte, solange Nova an ihrer Antwort sitzt."""
        if self.thinking is not None:
            return
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        bubble = QWidget(objectName="NovaReply")  # wie eine Antwort, nur noch ohne Worte
        bubble.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        inner = QHBoxLayout(bubble)
        inner.setContentsMargins(*((8, 4, 8, 4) if self.look() else (0, 0, 0, 0)))
        inner.addWidget(TypingDots(self.colors(), self._orb_animated()))
        line.addWidget(bubble)
        line.addStretch(1)
        self.list.insertWidget(self.list.count() - 1, row)
        self.thinking = row
        appear(row, self._motion(APPEAR_MS))

    def _hide_thinking(self) -> None:
        row, self.thinking = self.thinking, None
        if row is not None:
            row.hide()
            row.deleteLater()

    def _add_nova(self, markdown: str, animate: bool = False) -> ChatText:
        text = ChatText()
        text.setMarkdown(markdown)
        bubble = QWidget(objectName="NovaReply")  # nur Classic gibt ihr einen Hintergrund
        bubble.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        box = QVBoxLayout(bubble)
        box.setContentsMargins(*((12, 8, 12, 8) if self.look() else (0, 0, 0, 0)))
        box.addWidget(text)
        self._add(bubble, animate)
        return text

    def _add_user(self, message: str, animate: bool = False, live: bool = False) -> LiveCard:
        text = ChatText()
        text.setPlainText(message)
        card = LiveCard(self.colors(), self._orb_animated())
        card.setProperty("who", "user")
        card.text = text
        box = QVBoxLayout(card)
        box.setContentsMargins(10, 6, 10, 6)
        box.addWidget(text)
        card.dots = TypingDots(self.colors(), self._orb_animated())  # solange live noch nichts verstanden ist
        card.dots.setVisible(live and not message)
        box.addWidget(card.dots, 0, Qt.AlignmentFlag.AlignRight)
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.addStretch(1)
        line.addWidget(card)
        self._add(row, animate)
        card.row = row
        card.set_live(live)
        self._fit_user(card)
        return card

    def _fit_user(self, card: LiveCard) -> None:
        limit = round((self._built_width - PANEL_PADDING) * USER_WIDTH)
        text = card.text
        text.ensurePolished()  # erst im Panel hat der Text seine echte Schrift, davor wäre die Blase zu schmal
        width = text.ideal_width(limit - CARD_PADDING) if text.toPlainText() else 0
        card.setFixedWidth(max(width, card.dots.width() if card.dots.isVisible() else 0) + CARD_PADDING)

    def _follow(self, _low: int, high: int) -> None:
        if self._stick:
            self.area.verticalScrollBar().setValue(high)

    def _track(self, value: int) -> None:
        self._stick = value >= self.area.verticalScrollBar().maximum() - BOTTOM_TOLERANCE

    def _on_user(self, text: str) -> None:
        self._stick = True
        if self.greeting is not None:
            self.greeting.hide()
            self.greeting.deleteLater()
            self.greeting = None
        adopt, self._adopt = self._adopt, None
        if adopt is not None:  # das Diktierte steht schon da und wird jetzt zur Nachricht
            self._settle_live(adopt, text)
            return
        self._add_user(text, animate=True)

    def _on_text(self, chunk: str) -> None:
        self._hide_thinking()
        if self.live is not None and self.live.text.toPlainText():
            self.live.set_live(False)  # Nova antwortet: Was man gesagt hat, steht fest
        if self.reply is None:
            self.reply_text = ""
            self.reply = self._add_nova("", animate=True)
            self.stream = StreamedText(self.reply, bool(self._motion(1)))
        self.reply_text += chunk
        self.stream.set(self.reply_text)

    def _end_reply(self) -> None:
        if self.stream is not None:
            self.stream.finish()
        self.reply = self.stream = None

    def _on_tool(self, label: str) -> None:
        self._end_reply()
        self._hide_thinking()
        self._add_note(label)
        self._show_thinking()  # nach dem Werkzeug denkt sie weiter

    def _on_approval(self, number: int, title: str, detail: str, dangerous: bool, for_chat: bool) -> None:
        self._end_reply()
        self._hide_thinking()
        card = ApprovalCard(self, number, title, detail, dangerous, for_chat)
        self.cards.append(card)
        self._add(card, animate=True)
        self.reveal()

    def settle_card(self, card: ApprovalCard, verdict: str) -> None:
        """Die Entscheidung bleibt als kurze Zeile im Chat stehen."""
        self.cards.remove(card)
        self.list.replaceWidget(card, plain_label(f"{verdict}: {card.title}", "Muted"))
        card.hide()
        card.deleteLater()

    def _on_failed(self, message: str) -> None:
        self._end_reply()
        self._hide_thinking()
        self._add_note(message)
        if is_key_error(message):
            self.key_hint.setText("Dieser Key funktioniert nicht. Trag bitte einen gültigen ein.")
            self.key_card.show()

    def _on_busy(self, busy: bool) -> None:
        self.send_button.setText(G.STOP if busy else G.SEND)
        self.send_button.setToolTip("Stoppen" if busy else "Senden")
        self.status.setText("denkt nach" if busy else "")
        self.orb.busy = busy
        if busy:
            self._show_thinking()
        else:
            self._hide_thinking()
            self._end_live()  # das Gesprochene steht jetzt fertig im Chat
            self._set_voice(self.voice.recording)
            self._end_reply()
            for card in list(self.cards):  # eine abgebrochene Antwort wartet auf nichts mehr
                self.settle_card(card, "Abgebrochen")

    def _on_cleared(self) -> None:
        self._rebuild()

    def _on_recording(self, recording: bool) -> None:
        """Diktat: Die Welle ersetzt das Feld, und das Verstandene wächst live in einer eigenen Blase."""
        self._set_mic(recording)
        self.status.setText("hört zu" if recording else "")
        (self._voice_timer.start if recording else self._voice_timer.stop)()
        self._set_voice(recording)
        if recording:
            self.composer.clear()
            self._start_live()
        elif self.live is not None:
            self.status.setText("denkt nach")  # die letzte Fassung kommt gleich
            QTimer.singleShot(0, self._check_dictation)

    def _check_dictation(self) -> None:
        """Wird nichts mehr abgeschrieben (etwa sofort wieder gestoppt), wartet die Blase auf nichts."""
        worker = self.voice._worker
        if self.live is not None and not self.voice.recording and not (worker is not None and worker.isRunning()):
            self._end_live_now()

    def _set_voice(self, on: bool) -> None:
        """Beim Sprechen: Welle statt Eingabefeld. Danach ist das Feld sofort wieder da."""
        on = on or self._talking()
        if self.wave.isVisible() == on:
            return
        self.composer.setVisible(not on)
        self.wave.setVisible(on)
        if on:
            appear(self.wave, self._motion(240))
        else:
            self.composer.setFocus()

    def _talking(self) -> bool:
        turn = self.nova.turn
        return turn is not None and hasattr(turn, "heard_text") and self.nova.busy

    def _voice_level(self) -> float:
        if self.voice.recording:
            return voice_level(self.voice.level)
        turn = self.nova.turn
        return voice_level(getattr(turn, "level", 0.0)) if turn is not None else 0.0

    def _start_live(self) -> None:
        """Eine Blase, die zeigt, dass zugehört wird, und in die das Verstandene live hineinwächst."""
        self._hide_thinking()
        if self.live is None:
            self._stick = True
            if self.greeting is not None:
                self.greeting.hide()
                self.greeting.deleteLater()
                self.greeting = None
            self.heard_text = ""
            self.live = self._add_user("", animate=True, live=True)
        else:  # Nova hat zurückgefragt: dieselbe Blase hört weiter
            if self.heard_text.strip():
                self.heard_text += "\n"
            self.live.set_live(True)

    def _show_live(self, text: str) -> None:
        card = self.live
        if card is None:
            return
        card.text.setPlainText(text)
        card.dots.setVisible(not text)
        self._fit_user(card)

    def _settle_live(self, card: LiveCard, text: str) -> None:
        card.set_live(False)
        card.text.setPlainText(text)
        card.dots.hide()
        self._fit_user(card)

    def _end_live(self) -> None:
        """Ist nichts verstanden worden, verschwindet die Blase wieder."""
        card, self.live = self.live, None
        if card is None:
            return
        if card.text.toPlainText().strip():
            card.set_live(False)
            card.dots.hide()
        else:
            card.row.hide()
            card.row.deleteLater()

    # --- Sprechen --------------------------------------------------------------
    def _listen_options(self) -> dict:
        settings = self.ctx.config.get("nova")
        return {"auto_stop": settings["listen_auto_stop"], "silence": settings["listen_silence"], "live": settings["listen_live"],
                "every": PARTIAL_EVERY}

    def _mic_clicked(self) -> None:
        """Mit Stimme spricht man mit Nova über Gemini Live, sonst diktiert man ins Feld."""
        if self.voice.recording or not self.nova.live_wanted():
            self.voice.toggle()
            return
        if not self.nova.gemini_key():
            self.ask_for_key("")
            return
        self.nova.talk()

    def _set_mic(self, listening: bool) -> None:
        self.mic.setText(G.STOP if listening else G.MIC)
        self.mic.setToolTip("Fertig gesprochen" if listening else "Sprechen")
        set_prop(self.mic, "active", listening)

    def _on_listening(self, listening: bool) -> None:
        """Gespräch über Gemini Live: Mikro offen heißt, eine Live-Blase hört mit."""
        self._set_mic(listening)
        self._set_voice(True)
        if listening:
            self._end_reply()
            self._start_live()
        elif self.live is not None:
            self.live.set_live(False)
            self.live.dots.setVisible(not self.live.text.toPlainText())

    def _on_partial(self, text: str) -> None:
        """Beim Diktat: Was bisher verstanden wurde, wächst live in der Blase mit."""
        self._show_live(text)

    def _on_voice_failed(self, message: str) -> None:
        self._end_live_now()
        self._add_note(message)

    def _end_live_now(self) -> None:
        if self.live is not None:
            self.live.text.clear()
        self._end_live()
        self.status.setText("denkt nach" if self.nova.busy else "")

    def _dictated(self, text: str) -> None:
        self.composer.clear()
        card, self.live = self.live, None
        if card is not None:
            if text.strip():
                self._adopt = card  # nova.send meldet die Nachricht gleich, dann wird diese Blase zu ihr
            else:
                self.live = card
                self._end_live_now()
        self.status.setText("")
        self.nova.send(text)
        if self._adopt is card and card is not None:  # nicht verschickt, etwa ohne Key
            self._adopt = None
            card.row.hide()
            card.row.deleteLater()

    def _on_stage(self, stage: str) -> None:
        self.status.setText(STAGES.get(stage, stage))
        self._set_voice(True)  # nur das Gespräch über Gemini Live meldet Stufen
        if stage == "denkt nach" and (self.live is None or not self.live.live):
            self._show_thinking()
        elif stage != "denkt nach":
            self._hide_thinking()

    def _on_heard(self, chunk: str) -> None:
        """Im Gespräch erscheint das Gesagte live in der Blase und wächst mit."""
        if self.live is None:
            self._end_reply()
            self._start_live()
        self.heard_text += chunk
        self._show_live(self.heard_text.strip())

    # --- Eingaben --------------------------------------------------------------
    def _send(self) -> None:
        text = self.composer.toPlainText().strip()
        if text and self.nova.api_key():
            self.composer.clear()
            self.nova.send(text)
        elif text:
            self.ask_for_key(text)

    def _send_or_stop(self) -> None:
        if self.nova.busy:
            self.nova.cancel()
        else:
            self._send()

    def ask_for_key(self, text: str) -> None:
        """Die Nachricht bleibt im Feld und geht raus, sobald der Key da ist."""
        self.composer.setPlainText(text)
        self._name_key_card()
        self.key_card.show()
        self.key_field.setFocus()

    def _name_key_card(self) -> None:
        """Die Karte nennt den Anbieter, der Nova gerade antwortet (Einstellungen → KI & Modelle)."""
        provider = self.nova.provider()
        self.key_title.setText(f"Mir fehlt noch ein {provider.name} API-Key")
        self.key_hint.setText("Er ist kostenlos und bleibt auf diesem PC im Windows-Anmeldespeicher." if provider.api == "gemini"
                              else "Er bleibt auf diesem PC im Windows-Anmeldespeicher.")

    def _save_key(self) -> None:
        key = self.key_field.text().strip()
        if not key:
            return
        if not self.nova.save_key(key):
            self.key_hint.setText("Windows hat den Key nicht gespeichert. Trag ihn unter Einstellungen → KI & Modelle ein.")
            return
        self.key_field.clear()
        self.key_card.hide()
        self.composer.setFocus()
        self._send()
