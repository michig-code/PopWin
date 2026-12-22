"""Nova am Bildschirmrand: das Seitenpanel mit Öffnen-Animation, im Look des CopilotPlus-Fensters.

Oben der große Orb mit Persona und Zustand, links die schmale Seitenleiste (Chat, Verlauf, Gedächtnis, Werkzeuge,
Personas, Artefakte), rechts der jeweilige Bereich, unten immer die Statusleiste mit Modell, Mikrofon, Modus, Kosten und STOPP.
Das Panel hört nur auf die Signale von ctx.nova (core/nova/session.py) und baut daraus Blasen und Karten.
"""
from __future__ import annotations


import shiboken6
from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from core import i18n, win_api
from core.monitor_manager import native_rect, screen_key
from core.nova.recipes import RecipeBook, steps_of
from core.nova.session import is_key_error
from ui.animation import is_reduced
from ui.base import PopupPanel
from ui.notification_panel import EDGE_GAP
from ui.nova import style
from ui.nova.cards import ApprovalCard, DiffCard, LimitCard, PauseBanner, StepCard, TaskListCard
from ui.nova.chat import CallPill, ChatView, Composer, Glass, InputWrap, LineButton, glass_edge, to_color
from ui.nova.orb import OrbHeader
from ui.nova.page_history import HistoryPage
from ui.nova.page_memory import MemoryPage
from ui.nova.page_personas import PersonasPage
from ui.nova.page_recipes import RecipesPage
from ui.nova.page_tools import ToolsPage
from ui.nova.pointer_orb import PointerOrb
from ui.nova.sidebar import ARTIFACTS, Sidebar, SidebarSlot
from ui.nova.statusbar import StatusBar
from ui.nova_artifacts_view import ArtifactsView, ConnectionForm, NovaNotice
from ui.nova_visuals import NovaSpawn, appear, classic_backdrop, fade, voice_level
from ui.search_actions import VoiceInput

KEY_PAGE = "https://aistudio.google.com/apikey"
SLIDE_MS = 420
SPACE_MESSAGE = 0x8000 + 0x51  # WM_APP; Nova reagiert auf nichts, Windows verlangt nur eine Nummer
PLACE_SETTINGS = ("nova.side", "nova.screen", "nova.width", "nova.reserve_space", "nova.keep_open")
PARTIAL_EVERY = 0.9  # beim alten Diktat so oft zeigen, was schon verstanden wurde
LONG_PRESS_MS = 550  # 🎤 so lange halten: Live-Gespräch statt Diktat
CORNER = 16
PAGE_KEYS = ("chat", "history", "memory", "recipes", "tools", "personas", ARTIFACTS)
OLD_PAGES = {0: "chat", 1: ARTIFACTS, 2: "history"}  # frühere Nummern der Reiter (README-Bilder, Einstellungen)
PAGES = {"history": HistoryPage, "memory": MemoryPage, "recipes": RecipesPage, "tools": ToolsPage, "personas": PersonasPage}
STAGES = {"verbindet": "verbindet", "hört zu": "hoert", "denkt nach": "denkt", "spricht": "spricht"}
RUNNING_STEPS = ("laeuft", "wartet")
BLUR_ALPHA = {"dark": 0.74, "light": 0.72}  # mit Blur von Windows darf das Panel durchscheinen
SOLID_ALPHA = 0.96


def popwin_backdrop(size: QSize, ratio: float, colors: dict, alpha: float) -> QPixmap:
    """Hintergrund im PopWin-Look: getöntes Glas mit einem Hauch Nordlicht und einer feinen Farbkante."""
    pixmap = QPixmap(size * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    width, height = size.width(), size.height()
    frame = QRectF(0.5, 0.5, width - 1, height - 1)
    shape = QPainterPath()
    shape.addRoundedRect(frame, CORNER, CORNER)
    painter.fillPath(shape, to_color(colors["bg"], alpha))
    painter.setClipPath(shape)
    strength = 0.22 if colors.get("light") else 0.14
    for key, x, y in (("b1", 0.1, 0.04), ("b2", 1.0, 0.45), ("b3", 0.25, 1.0)):
        light = QRadialGradient(QPointF(width * x, height * y), height * 0.42)
        light.setColorAt(0, fade(QColor(colors[key]).name(), strength))
        light.setColorAt(1, fade(QColor(colors[key]).name(), 0))
        painter.fillRect(QRectF(0, 0, width, height), light)
    painter.setClipping(False)
    painter.setPen(QPen(glass_edge(frame, colors, 0.9), 1))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(shape)
    painter.end()
    return pixmap


def nova_sheet(c: dict) -> str:
    """Was das Panel über dem Stil von PopWin (oder dem Classic-Stil) selbst festlegt."""
    accent = c["accent"]
    field = "rgba(255, 255, 255, 0.75)" if c.get("light") else c["field"]
    return f"""
#Panel {{ background: transparent; border: none; }}
#Panel QLabel {{ color: {c['fg']}; }}
#NovaComposer {{ background: transparent; border: none; padding: 0; margin: 0; color: {c['fg']}; font-size: 14px;
                selection-background-color: {accent}; selection-color: {c['on']}; }}
QToolTip {{ background: {c['solid']}; color: {c['fg']}; border: 1px solid {c['line']}; border-radius: 8px; padding: 4px 8px; }}
QMenu {{ background: {c['solid']}; color: {c['fg']}; border: 1px solid {c['line']}; border-radius: 12px; padding: 6px; }}
QMenu::item {{ background: transparent; padding: 6px 24px 6px 26px; border-radius: 8px; }}
QMenu::item:selected {{ background: {style.rgba(accent, 0.24)}; color: {c['fg']}; }}
QMenu::item:disabled {{ color: {c['muted']}; }}
QMenu::separator {{ height: 1px; background: {c['line']}; margin: 5px 8px; }}
QMenu::section {{ color: {c['muted']}; font-size: 11px; font-weight: 700; padding: 4px 10px; background: transparent; }}
#Panel QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
#Panel QScrollBar::handle:vertical {{ background: {c['line']}; border-radius: 3px; min-height: 36px; }}
#Panel QScrollBar::handle:vertical:hover {{ background: {accent}; }}
#Panel QScrollBar::add-line, #Panel QScrollBar::sub-line, #Panel QScrollBar::add-page, #Panel QScrollBar::sub-page
    {{ background: none; height: 0; }}
#NovaKeyTitle {{ font-weight: 700; font-size: 14px; color: {c['fg']}; background: transparent; }}
#NovaKeyHint {{ color: {c['muted']}; font-size: 12px; background: transparent; }}
QLineEdit#NovaKeyField {{ background: {field}; color: {c['fg']}; border: 1px solid {c['line']}; border-radius: 14px;
                         padding: 7px 12px; selection-background-color: {accent}; }}
QLineEdit#NovaKeyField:focus {{ border-color: {accent}; }}
QPushButton#NovaGo {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {style.rgba(accent, 0.5)},
                     stop:1 {style.rgba(c['b3'], 0.38)}); color: {c['fg']}; border: 1px solid {style.rgba(accent, 0.8)};
                     border-radius: 13px; padding: 6px 16px; font-weight: 600; }}
QPushButton#NovaGo:hover {{ background: {style.rgba(accent, 0.6)}; }}
QPushButton#NovaGhost {{ background: transparent; color: {c['fg']}; border: 1px solid {c['line']}; border-radius: 13px;
                        padding: 6px 16px; font-weight: 500; }}
QPushButton#NovaGhost:hover {{ background: {style.rgba(accent, 0.14)}; border-color: {style.rgba(accent, 0.55)}; }}
"""


class NovaPanel(PopupPanel):
    ANIM_SCALE = 1.6
    ANIM_MAX_REDUCED = 90
    ANIM_MAX_DURATION = SLIDE_MS

    def __init__(self, ctx):
        # Nur der Inhalt rutscht, das Fenster steht schon am Ziel: Es würde sonst über den Nachbarmonitor ziehen.
        super().__init__(ctx, shift=self._slide)
        self.nova = ctx.nova
        self._colors = style.palette(ctx)
        self._loaded = False
        self._built_look = ""
        self._backdrop = None
        self._reserved = False
        self.steps: dict[str, StepCard] = {}
        self.approvals: dict[int, ApprovalCard] = {}
        self.limits: dict[int, LimitCard] = {}
        self.task_card: TaskListCard | None = None
        self.live = None  # Blase für das, was man im Live-Gespräch gerade sagt
        self.pointer: PointerOrb | None = None
        self.pages: dict[str, QWidget] = {}
        self._stage = ""
        self._listening = False
        self._speaking = False
        self._ptt = False
        self._long_press = False
        voice = self.voice_hub = getattr(self.nova, "voice", None)
        # Rückfall, wenn die Stimme kein Diktat kann
        self.dictation = VoiceInput(ctx, self.nova.gemini_key, self._listen_options)
        self._dictation_timer = QTimer(self, interval=150)
        self._dictation_timer.timeout.connect(self.dictation.check_limit)
        self._press = QTimer(self, singleShot=True, interval=LONG_PRESS_MS)
        self._press.timeout.connect(self._mic_held)
        self.notice = NovaNotice(self.colors)
        self.notice.clicked.connect(self.show_artifact)

        animated = self._orb_animated()
        colors = self._colors
        self.body.setContentsMargins(8, 8, 8, 8)
        self.body.setSpacing(6)
        self.header = OrbHeader(ctx, colors, self._voice_level, animated)
        self.header.new_chat.connect(self.nova.new_chat)
        self.header.settings.connect(lambda: self.ctx.open_settings_at("Nova"))
        self.header.closed.connect(self.dismiss)
        self.header.menu_toggled.connect(self.toggle_sidebar)
        self.orb = self.header.orb
        self.body.addWidget(self.header)
        self.spawn = NovaSpawn(self.panel, self.orb)
        self.panel.installEventFilter(self)

        middle = QHBoxLayout()
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(0)
        self.sidebar = Sidebar(colors, animated)
        self.sidebar.chosen.connect(self.show_page)
        # Ein- und ausklappbar, damit der Chat so viel Platz hat wie bei der alten Nova. Der Zustand bleibt gespeichert.
        sidebar_open = bool(ctx.config.get("nova.sidebar_open", False))
        self.sidebar_slot = SidebarSlot(self.sidebar, sidebar_open, animated)
        self.header.set_menu_open(sidebar_open)
        middle.addWidget(self.sidebar_slot)
        self.stack = QStackedWidget()
        middle.addWidget(self.stack, 1)
        self.body.addLayout(middle, 1)
        self.status = StatusBar(ctx, colors)
        self.status.stopped.connect(self._stopped)
        self.body.addWidget(self.status)

        self.stack.addWidget(self._chat_page())
        self.pages["chat"] = self.chat_page
        self.artifacts = ArtifactsView(self.nova, self.colors)
        self.artifacts.count_changed.connect(self.sidebar.set_artifact_count)
        self._add_page(ARTIFACTS, self.artifacts)

        nova = self.nova
        nova.user_message.connect(self._on_user)
        nova.text.connect(self._on_text)
        nova.step.connect(self._on_step)
        nova.tasks_changed.connect(self._on_tasks)
        nova.approval.connect(self._on_approval)
        nova.change.connect(self._on_change)
        nova.limit.connect(self._on_limit)
        nova.paused.connect(self._on_paused)
        nova.resumed.connect(self._on_resumed)
        nova.finished.connect(self._on_finished)
        nova.failed.connect(self._on_failed)
        nova.busy_changed.connect(self._on_busy)
        nova.cleared.connect(self._rebuild)
        nova.summary_changed.connect(self._show_summary)
        nova.persona_changed.connect(self._on_persona)
        nova.point.connect(self._on_point)
        nova.heard.connect(self._on_heard)
        if hasattr(nova, "live_turn"):
            nova.live_turn.connect(self._on_live_turn)
        nova.stage.connect(self._on_stage)
        nova.listening.connect(self._on_listening)
        nova.notice.connect(self._on_notice)
        nova.connection_wanted.connect(self._ask_connection)
        self.dictation.state_changed.connect(self._on_dictation)
        self.dictation.text_ready.connect(self._dictated)
        self.dictation.partial.connect(self._show_partial)
        self.dictation.failed.connect(lambda message: self.chat.add_note(message, bad=True))
        if voice is not None:
            for name, slot in (("ptt_partial", self._show_partial), ("ptt_done", self._dictated),
                               ("ptt_state", self._on_ptt), ("speaking_changed", self._on_speaking)):
                signal = getattr(voice, name, None)
                if signal is not None:
                    signal.connect(slot)
        ctx.config.changed.connect(self._on_config)
        self.composer.textChanged.connect(self._show_ready)
        self._show_ready()

    # --- Aufbau -------------------------------------------------------------------------------
    def _chat_page(self) -> QWidget:
        colors = self._colors
        page = self.chat_page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        self.chat_glass = Glass(colors, radius=16)
        inner = QVBoxLayout(self.chat_glass)
        inner.setContentsMargins(1, 1, 1, 1)
        self.chat = ChatView(colors, self._orb_animated())
        inner.addWidget(self.chat)
        box.addWidget(self.chat_glass, 1)
        self.pause_banner = PauseBanner(colors, self.nova.resume)
        self.pause_banner.hide()
        box.addWidget(self.pause_banner)
        self.key_card = self._key_card()
        box.addWidget(self.key_card)
        self.input = InputWrap(colors)
        row = QHBoxLayout(self.input)
        row.setContentsMargins(16, 6, 6, 6)
        row.setSpacing(4)
        self.composer = Composer()
        self.composer.submitted.connect(self._send)
        row.addWidget(self.composer, 1, Qt.AlignmentFlag.AlignVCenter)
        self.mic = LineButton("mic", "Klicken: diktieren · Halten: Live-Gespräch", colors, 34, "mic")
        self.mic.pressed.connect(self._mic_pressed)
        self.mic.released.connect(self._mic_released)
        row.addWidget(self.mic, 0, Qt.AlignmentFlag.AlignBottom)
        self.live_button = LineButton("wave", "Live-Gespräch starten", colors, 34, "mic")
        self.live_button.set_ready(False)  # gefüllt und mit Ringen nur, solange das Gespräch läuft
        self.live_button.clicked.connect(self._live_clicked)
        row.addWidget(self.live_button, 0, Qt.AlignmentFlag.AlignBottom)
        self.live_button.setVisible(hasattr(self.voice_hub, "talk"))  # erst hier: ohne Eltern wäre er kurz ein Fenster
        self.call_pill = CallPill(colors)  # im Gespräch statt des Wellen-Knopfs
        self.call_pill.clicked.connect(self._live_clicked)
        self.call_pill.hide()
        row.addWidget(self.call_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        self.send_button = LineButton("send", "Senden", colors, 34, "primary")
        self.send_button.clicked.connect(self._send_or_stop)
        row.addWidget(self.send_button, 0, Qt.AlignmentFlag.AlignBottom)
        box.addWidget(self.input)
        return page

    def _key_card(self) -> QWidget:
        card = Glass(self._colors, radius=18)
        box = QVBoxLayout(card)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(6)
        self.key_title = QLabel("Mir fehlt noch ein Gemini API-Key", objectName="NovaKeyTitle")
        self.key_title.setWordWrap(True)
        box.addWidget(self.key_title)
        self.key_hint = QLabel("Er ist kostenlos und bleibt auf diesem PC im Windows-Anmeldespeicher.", objectName="NovaKeyHint")
        self.key_hint.setWordWrap(True)
        box.addWidget(self.key_hint)
        self.key_field = QLineEdit(objectName="NovaKeyField")
        self.key_field.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_field.setPlaceholderText("API-Key einfügen")
        self.key_field.returnPressed.connect(self._save_key)
        box.addWidget(self.key_field)
        row = QHBoxLayout()
        row.setSpacing(8)
        save = QPushButton("Speichern", objectName="NovaGo")
        save.clicked.connect(self._save_key)
        fetch = QPushButton("Key holen", objectName="NovaGhost")
        fetch.clicked.connect(lambda: win_api.shell_open(self.nova.provider().key_page or KEY_PAGE))
        for button in (save, fetch):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            row.addWidget(button)
        row.addStretch(1)
        box.addLayout(row)
        card.hide()
        return card

    def _add_page(self, key: str, page: QWidget) -> QWidget:
        """Jeder Bereich außer dem Chat sitzt auf einer eigenen Glasfläche."""
        frame = Glass(self._colors, radius=20)
        frame.page = page
        box = QVBoxLayout(frame)
        box.setContentsMargins(1, 1, 1, 1)
        box.addWidget(page)
        self.stack.addWidget(frame)
        self.pages[key] = frame
        return frame

    def _page(self, key: str) -> QWidget:
        """Die Bereiche entstehen erst, wenn man sie zum ersten Mal öffnet: PopWin startet dadurch nicht langsamer."""
        frame = self.pages.get(key)
        if frame is None:
            page = PAGES[key](self.ctx)
            if hasattr(page, "set_colors"):
                page.set_colors(self._colors)
            if key in ("history", "recipes") and hasattr(page, "opened"):
                page.opened.connect(lambda: self.show_page("chat"))
            frame = self._add_page(key, page)
        return frame

    def toggle_sidebar(self) -> None:
        self.set_sidebar_open(not self.sidebar_slot.opened)

    def set_sidebar_open(self, open_: bool) -> None:
        self.sidebar_slot.animated = self._orb_animated()
        self.sidebar_slot.set_open(open_)
        self.header.set_menu_open(open_)
        if bool(self.ctx.config.get("nova.sidebar_open", False)) != open_:
            self.ctx.config.set("nova.sidebar_open", open_, record=False)

    def show_page(self, key) -> None:
        """Bereich zeigen: "chat", "history", "memory", "tools", "personas" oder "artifacts" (alte Nummern gehen auch)."""
        key = OLD_PAGES.get(key, key) if isinstance(key, int) else key
        if key not in PAGE_KEYS:
            return
        frame = self._page(key)
        changed = self.stack.currentWidget() is not frame
        self.stack.setCurrentWidget(frame)
        self.sidebar.animated = self._orb_animated()
        self.sidebar.select(key)
        page = getattr(frame, "page", None)
        if key == ARTIFACTS:
            self.artifacts.rebuild()
        elif page is not None and hasattr(page, "refresh"):
            page.refresh()
        if changed:
            appear(frame, self._motion(220))
        if key == "chat":
            self.composer.setFocus()

    def current_page(self) -> str:
        current = self.stack.currentWidget()
        return next((key for key, frame in self.pages.items() if frame is current), "chat")

    def show_artifact(self, artifact_id: str) -> None:
        """Vom Hinweis aus: Nova öffnen und gleich das Artefakt zeigen, das etwas gefunden hat."""
        self.reveal()
        self.show_page(ARTIFACTS)
        if artifact_id:
            self.artifacts.open_artifact(artifact_id)

    # --- Aussehen -----------------------------------------------------------------------------
    def _orb_animated(self) -> bool:
        settings = self.ctx.config.get("animations")
        return (bool(settings and settings.get("enabled", True) and not is_reduced(settings))
                and self.ctx.config.get("performance.level", "balanced") != "saver")

    def _motion(self, duration: int) -> int:
        """Dauer einer Bewegung im Chat; 0 heißt: Animationen sind aus oder sollen sparsam sein."""
        return duration if self._orb_animated() else 0

    def look(self) -> str:
        """Der Name der Classic-Farben, leer heißt: Nova folgt dem PopWin-Theme."""
        return style.look(self.ctx)

    def colors(self) -> dict:
        return self._colors

    def theme_sheet(self) -> str:
        look = self.look()
        base = self.ctx.theme.nova_classic(look) if look else super().theme_sheet()
        return base + nova_sheet(self._colors)

    def apply_theme(self) -> None:
        self._colors = style.palette(self.ctx)
        super().apply_theme()
        look = self.look()
        if look:
            win_api.set_blur(int(self.winId()), "none")
            win_api.set_rounded(int(self.winId()), False)
        self.header.classic = bool(look)
        self._tint()
        self._backdrop = self._make_backdrop()
        artifacts = bool(self.ctx.config.get("nova.artifacts_tab"))
        self.sidebar.set_artifacts_visible(artifacts)
        if not artifacts and self.current_page() == ARTIFACTS:
            self.show_page("chat")
        self.panel.update()

    def _make_backdrop(self) -> QPixmap | None:
        colors = self._colors
        if self.look():
            return classic_backdrop(self.size(), self.devicePixelRatio(), colors)
        if self.ctx.theme.meta().get("glass") == "1":
            return None  # darunter liegt schon das Glas aus ui/glass.py
        blurred = self.ctx.theme.meta().get("blur", "none") in ("acrylic", "blur")
        alpha = BLUR_ALPHA["light" if colors.get("light") else "dark"] if blurred else SOLID_ALPHA
        return popwin_backdrop(self.size(), self.devicePixelRatio(), colors, alpha)

    def _tint(self) -> None:
        """Alles nimmt Novas Farben: Kopf, Leiste, Chat, Karten, Bereiche und der Auftritt."""
        colors = self._colors
        self.header.set_colors(colors)
        self.sidebar.set_colors(colors)
        self.status.set_colors(colors)
        self.chat.set_colors(colors)
        for widget in (self.chat_glass, self.input, self.mic, self.send_button, self.live_button, self.call_pill,
                       self.key_card, self.pause_banner):
            widget.set_colors(colors)
        for key, frame in self.pages.items():
            if key == "chat":
                continue
            frame.set_colors(colors)
            page = getattr(frame, "page", None)
            if page is not None and hasattr(page, "set_colors") and key != ARTIFACTS:
                page.set_colors(colors)
        self.spawn.colors = colors

    def _on_persona(self) -> None:
        self._colors = style.palette(self.ctx)
        self.chat.persona_name = self.nova.persona().get("name") or "Nova"
        self._tint()
        self._backdrop = self._make_backdrop()
        self.panel.update()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.panel and event.type() == QEvent.Type.Paint and self._backdrop is not None:
            QPainter(self.panel).drawPixmap(0, 0, self._backdrop)  # liegt auf dem Panel, damit er mitrutscht
        return super().eventFilter(watched, event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._backdrop is not None:
            self._backdrop = self._make_backdrop()

    def _on_config(self, section: str) -> None:
        if section.startswith(("animations", "performance")):
            animated = self._orb_animated()
            self.header.set_animated(animated)
            self.chat.set_animated(animated)
            self.status.set_animated(animated)
            self.sidebar.animated = animated
            self.sidebar_slot.animated = animated
            if not animated:
                self.spawn.stop()
        elif section.startswith("nova") and self.isVisible():
            if section in PLACE_SETTINGS:
                self._place()
            if section in ("nova.look", "nova.artifacts_tab", "nova.persona", "nova.personas") or section == "nova":
                self.apply_theme()

    def _slide(self, offset: int) -> None:
        self.panel.move(offset, 0)

    # --- Öffnen -------------------------------------------------------------------------------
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
        if self.current_page() == "chat":
            self.composer.setFocus()

    def _open(self) -> None:
        settings = self.ctx.config.get("nova")
        if not settings["keep_open"]:
            self._take_over()
        left = self._place()
        self.apply_theme()
        if not self._loaded:
            self._rebuild()
        missing = not self.nova.api_key()
        if missing:
            self._name_key_card()
        self.key_card.setVisible(missing)
        self.header.set_animated(self._orb_animated())
        self.status.refresh()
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

    # --- Chat aufbauen ------------------------------------------------------------------------------
    def _rebuild(self) -> None:
        """Der gespeicherte Chat entsteht erst beim Öffnen; PopWin startet dadurch nicht langsamer."""
        self.chat.clear()
        self.steps, self.approvals, self.limits = {}, {}, {}
        self.task_card = self.live = None
        self.pause_banner.hide()
        self._loaded = True
        self._built_look = self.look()
        self.chat.persona_name = self.nova.persona().get("name") or "Nova"
        self._show_summary()
        for message in self.nova.log.messages:
            if message["role"] == "user":
                self.chat.add_user(message["text"], animate=False)
            else:
                self.chat.add_nova(message["text"])
        if not self.nova.log.messages:
            self.chat.show_greeting()
        if self.nova.busy:
            self.chat.show_thinking()
        self._refresh_state()

    def _show_summary(self) -> None:
        if self._loaded:
            self.chat.show_summary(self.nova.log.chat.get("summary", ""))

    # --- Signale von Nova --------------------------------------------------------------------------
    def _on_user(self, text: str) -> None:
        self._asked, self._stepped = text, False
        self.chat.add_user(text)

    def _on_text(self, chunk: str) -> None:
        if self.live is not None and self.live.plain():
            self.live.set_live(False)  # Nova antwortet: Was man gesagt hat, steht fest
        self.chat.feed(chunk)

    def _card_done(self) -> None:
        """Nach einer Karte denkt Nova weiter: Die Punkte bleiben das Letzte im Chat."""
        if self.nova.busy:
            self.chat.show_thinking()

    def _on_step(self, data: dict) -> None:
        self._stepped = True
        step_id = str(data.get("id", ""))
        card = self.steps.get(step_id)
        if card is not None and shiboken6.isValid(card):
            card.update_step(data)
        else:
            self.chat.end_reply()
            card = StepCard(self._colors, data)
            self.steps[step_id] = card
            self.chat.add_widget(card)
            self._card_done()
        self._refresh_state()

    def _on_tasks(self, data: dict) -> None:
        """Eine Aufgabenliste pro Aufgabe: Sie wächst und hakt sich ab, eine neue Aufgabe bekommt eine neue Karte."""
        items = (data or {}).get("items") or []
        if not items:
            self.task_card = None
            return
        if self.task_card is None or not shiboken6.isValid(self.task_card):
            self.chat.end_reply()
            self.task_card = TaskListCard(self._colors)
            self.chat.add_widget(self.task_card)
            self._card_done()
        self.task_card.set_tasks(data)

    def _on_approval(self, data: dict) -> None:
        self.chat.end_reply()
        self.chat.hide_thinking()
        number = int(data.get("number", 0))
        card = ApprovalCard(self._colors, data, self.nova.journal, self._answer_approval)
        self.approvals[number] = card
        self.chat.add_widget(card)
        self.chat.stick()
        self.reveal()
        self._refresh_state()

    def _answer_approval(self, number: int, allowed: bool, for_chat: bool) -> None:
        self.nova.resolve(number, allowed, for_chat)
        card = self.approvals.pop(number, None)
        if card is not None and shiboken6.isValid(card):
            card.settle("Für diesen Chat erlaubt" if allowed and for_chat else "")
        self._card_done()

    def _on_change(self, data: dict) -> None:
        """Eine Änderung ohne Rückfrage (Modus Bearbeiten oder Auto): als Diff mit Rückgängig."""
        if data.get("asked"):
            return  # die Freigabe-Karte zeigt sie schon
        change = self.nova.journal.get(data.get("change", ""))
        if change is None:
            return
        self.chat.end_reply()
        self.chat.add_widget(DiffCard(self._colors, change, self.nova.journal, self._undo))
        self._card_done()

    def _undo(self, change_id: str) -> None:
        if not self.nova.undo_change(change_id):
            self.chat.add_note("Das ließ sich nicht zurücknehmen.", bad=True)

    def _on_limit(self, data: dict) -> None:
        self.chat.end_reply()
        self.chat.hide_thinking()
        number = int(data.get("number", 0))
        card = LimitCard(self._colors, data, self._answer_limit)
        self.limits[number] = card
        self.chat.add_widget(card)
        self.chat.stick()
        self.reveal()

    def _answer_limit(self, number: int, go_on: bool) -> None:
        self.nova.resolve(number, go_on)
        card = self.limits.pop(number, None)
        if card is not None and shiboken6.isValid(card):
            card.settle()
        self._card_done()

    def _on_paused(self, reason: str) -> None:
        self.pause_banner.set_reason(reason and f"Pausiert: {reason}")
        if not self.pause_banner.isVisible():
            self.pause_banner.show()
            appear(self.pause_banner, self._motion(260))
        self._refresh_state()

    def _on_resumed(self) -> None:
        self.pause_banner.hide()
        self._refresh_state()

    def _on_finished(self, result: dict) -> None:
        """Die Aufgabe ist vorbei: Antwort fertig tippen, offene Karten in ihren Endzustand."""
        stopped = bool(result.get("stopped"))
        self.chat.end_reply()
        self.chat.hide_thinking()
        self.pause_banner.hide()
        for step_id, card in list(self.steps.items()):
            if shiboken6.isValid(card) and card.data.get("state") in RUNNING_STEPS:
                card.update_step({"state": "abgelehnt" if stopped else "fehler",
                                  "result": card.data.get("result") or ("Gestoppt" if stopped else "")})
        for card in self.approvals.values():
            if shiboken6.isValid(card):
                card.settle("Abgebrochen", None)
        for card in self.limits.values():
            if shiboken6.isValid(card):
                card.settle("Abgebrochen")
        self.approvals, self.limits = {}, {}
        if stopped:
            self._cancel_pointer()
            self.chat.add_note("Gestoppt.")
        elif not result.get("error"):
            self._offer_recipe()
        self._end_live()
        self._refresh_state()

    def _offer_recipe(self) -> None:
        """Nach einer gelösten Aufgabe mit Werkzeugen: ein Knopf, der sie als Rezept merkt. Bei bloßen Fragen nicht."""
        book = getattr(self.ctx, "recipes", None)
        task = getattr(self, "_asked", "")
        if not isinstance(book, RecipeBook) or not task or not self._stepped or any(recipe.prompt() == task for recipe in book.recipes):
            return
        steps = steps_of(self.nova.tasks.snapshot())
        offer = QPushButton(i18n.translate("📖 Als Rezept merken"), objectName="NovaGhost")
        offer.setCursor(Qt.CursorShape.PointingHandCursor)

        def keep() -> None:
            saved = book.add(task, steps) is not None
            offer.setText(i18n.translate("Gemerkt, du findest es unter 📖 Rezepte." if saved else "Es ist kein Platz mehr für Rezepte."))
            offer.setEnabled(False)
        offer.clicked.connect(keep)
        self.chat.add_widget(offer)

    def _on_failed(self, message: str) -> None:
        self.chat.end_reply()
        self.chat.hide_thinking()
        self.chat.add_note(message, bad=True)
        if is_key_error(message):
            self._name_key_card()
            self.key_hint.setText("Dieser Key funktioniert nicht. Trag bitte einen gültigen ein.")
            self.key_card.show()

    def _on_busy(self, busy: bool) -> None:
        self.send_button.set_kind("stop" if busy else "send", "Stoppen" if busy else "Senden")
        self._show_live(getattr(self.nova, "live", None) is not None)
        if not busy:
            self._mic_reset()  # Gespräch vorbei: ein stumm geschaltetes Mikro gilt nicht weiter
        self._show_ready()
        if busy:
            self.chat.show_thinking()
        else:
            self.chat.hide_thinking()
            self.chat.end_reply()
            self._stage = ""
        self._refresh_state()

    def _on_point(self, x: int, y: int, label: str) -> None:
        """Hinzeigen: Eine kleine Kugel fliegt aus dem großen Orb zum Ziel und wieder zurück."""
        if self.pointer is None:
            self.pointer = PointerOrb(self.ctx)
        self.pointer.fly_to(x, y, label, self.orb.center_global())

    def _cancel_pointer(self) -> None:
        if self.pointer is not None:
            self.pointer.cancel()

    def _stopped(self) -> None:
        self._cancel_pointer()

    def _ask_connection(self, name: str) -> None:
        """Nova braucht Keys: Die Felder erscheinen im Chat, eingetippt wird hier und nicht bei ihr."""
        self.chat.end_reply()
        form = ConnectionForm(self.nova.connections, name, compact=True)
        form.saved.connect(lambda saved: self.nova.connections.ready(saved)
                           and self.chat.add_note(f"Verbindung {saved} ist eingerichtet."))
        self.chat.add_widget(form)

    def _on_notice(self, title: str, text: str, artifact_id: str) -> None:
        if self.ctx.config.get("nova.artifacts_notify"):
            self.notice.show_notice(title, text, artifact_id)

    # --- Zustand oben -------------------------------------------------------------------------------
    def _refresh_state(self) -> None:
        nova = self.nova
        if self._listening or self._ptt or self.dictation.recording:
            state = "hoert"
        elif self._speaking:
            state = "spricht"
        elif self._stage:
            state = self._stage
        elif nova.is_paused or (self.pause_banner.isVisibleTo(self) and nova.busy):
            state = "pausiert"
        elif nova.busy:
            running = any(shiboken6.isValid(card) and card.data.get("state") == "laeuft" for card in self.steps.values())
            state = "arbeitet" if running else "denkt"
        else:
            state = "bereit"
        self.header.set_state(state)

    # --- Sprechen ---------------------------------------------------------------------------------
    def _voice_level(self) -> float:
        """Lautstärke für den Orb: Novas Stimme, das Mikrofon beim Diktat oder das Live-Gespräch."""
        levels = [0.0]
        hub = self.voice_hub
        if hub is not None and hasattr(hub, "level"):
            levels.append(float(hub.level() or 0.0))
        if self.dictation.recording:
            levels.append(voice_level(self.dictation.level))
        live = getattr(self.nova, "live", None)
        if live is not None:
            levels.append(voice_level(getattr(live, "level", 0.0)))
        return max(levels)

    def _listen_options(self) -> dict:
        settings = self.ctx.config.get("nova")
        return {"auto_stop": settings.get("listen_auto_stop", True), "silence": settings.get("listen_silence", 1.2),
                "live": settings.get("listen_live", True), "every": PARTIAL_EVERY}

    def _mic_pressed(self) -> None:
        self._long_press = False
        if hasattr(self.voice_hub, "talk"):
            self._press.start()

    def _mic_held(self) -> None:
        """🎤 gehalten: Live-Gespräch, wenn die Stimme das kann."""
        self._long_press = True
        if not self.nova.gemini_key():
            self.ask_for_key(self.composer.toPlainText())
            return
        self.voice_hub.talk()

    def _mic_released(self) -> None:
        if self._press.isActive():
            self._press.stop()
        if self._long_press:
            self._long_press = False
            return
        self._mic_clicked()

    def _live_clicked(self) -> None:
        """Wellen-Knopf: Live-Gespräch beginnen, läuft eins, beenden."""
        live = getattr(self.nova, "live", None)
        if live is not None:
            live.cancel()
            self._show_live(False)
            return
        if not self.nova.gemini_key():
            self.ask_for_key(self.composer.toPlainText())
            return
        self.voice_hub.talk()
        self._show_live(getattr(self.nova, "live", None) is not None)

    def _show_live(self, on: bool) -> None:
        """Im Gespräch: „Anruf beenden“ statt Wellen-Knopf, keine Leiste unten, der Pfeil schickt Getipptes."""
        self.live_button.setVisible(not on and hasattr(self.voice_hub, "talk"))
        self.call_pill.animated = self._orb_animated()
        self.call_pill.setVisible(on)
        self.status.setVisible(bool(self.nova.busy) and not on)
        if on:
            self.send_button.set_kind("send", "Senden")
            self._show_ready()

    def _mic_clicked(self) -> None:
        """Klick: diktieren. Das Verstandene wächst im Eingabefeld und geht beim Ende ab. Läuft ein Gespräch,
        schaltet der Klick das Mikro aus und beim nächsten Mal wieder an."""
        live = getattr(self.nova, "live", None)
        if live is not None and hasattr(live, "set_muted"):
            self._set_live_muted(live, not live.muted)
            return
        if self.dictation.recording or not hasattr(self.voice_hub, "toggle_dictation"):
            self.dictation.toggle()
        else:
            self.voice_hub.toggle_dictation()

    def _set_live_muted(self, live, muted: bool) -> None:
        live.set_muted(muted)
        self.mic.set_kind("mic_off" if muted else "mic",
                          "Mikro ist aus · Klicken: wieder an" if muted else "Klicken: Mikro aus · Halten: Live-Gespräch")
        if muted:
            self.mic.set_active(False)
            self._listening = False
        self._refresh_state()

    def _mic_reset(self) -> None:
        if self.mic.kind != "mic":
            self.mic.set_kind("mic", "Klicken: diktieren · Halten: Live-Gespräch")

    def _on_dictation(self, recording: bool) -> None:
        self.mic.set_active(recording)
        (self._dictation_timer.start if recording else self._dictation_timer.stop)()
        if recording:
            self.composer.clear()
        self._refresh_state()

    def _on_ptt(self, on: bool) -> None:
        self._ptt = bool(on)
        self.mic.set_active(self._ptt)
        if on:
            self.composer.clear()
            self.reveal()
        self._refresh_state()

    def _on_speaking(self, speaking: bool) -> None:
        self._speaking = bool(speaking)
        self._refresh_state()

    def _show_partial(self, text: str) -> None:
        """Live-Transkript: Was bisher verstanden wurde, steht schon im Eingabefeld."""
        self.composer.setPlainText(text)
        cursor = self.composer.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.composer.setTextCursor(cursor)

    def _dictated(self, text: str) -> None:
        self.composer.clear()
        text = (text or "").strip()
        if text:
            self._submit(text)
        self._refresh_state()

    def _on_listening(self, listening: bool) -> None:
        """Gespräch über Gemini Live: Mikro offen heißt, eine Live-Blase hört mit."""
        self._listening = bool(listening)
        self.mic.set_active(self._listening)
        if listening:
            self.chat.end_reply()
            self._start_live()
        elif self.live is not None and shiboken6.isValid(self.live):
            self.live.set_live(False)
        self._refresh_state()

    def _on_stage(self, stage: str) -> None:
        self._stage = STAGES.get(stage, "")
        if stage == "denkt nach" and (self.live is None or not self.live.live):
            self.chat.show_thinking()
        elif stage != "denkt nach":
            self.chat.hide_thinking()
        self._refresh_state()

    def _on_heard(self, chunk: str) -> None:
        """Im Gespräch erscheint das Gesagte live in einer Blase und wächst mit."""
        if self.live is None or not shiboken6.isValid(self.live):
            self.chat.end_reply()
            self._start_live()
        self.live.heard += chunk
        self.live.set_plain(self.live.heard.strip())

    def _on_live_turn(self) -> None:
        """Ein Wechsel im Gespräch ist vorbei: Was du als Nächstes sagst und was Nova antwortet, bekommt neue Blasen."""
        self.chat.end_reply()
        self._end_live()

    def _start_live(self) -> None:
        if self.live is not None and shiboken6.isValid(self.live):
            if self.live.heard.strip():
                self.live.heard += "\n"  # Nova hat zurückgefragt: dieselbe Blase hört weiter
            self.live.set_live(True)
            return
        self.chat.hide_thinking()
        self.live = self.chat.add_user("", live=True)
        self.live.heard = ""
        self.live.set_live(True)

    def _end_live(self) -> None:
        """Ist nichts verstanden worden, verschwindet die Blase wieder."""
        bubble, self.live = self.live, None
        if bubble is None or not shiboken6.isValid(bubble):
            return
        if bubble.plain().strip():
            bubble.set_live(False)
        else:
            bubble.row.hide()
            bubble.row.deleteLater()

    # --- Eingaben ---------------------------------------------------------------------------------
    def _show_ready(self) -> None:
        live = getattr(self.nova, "live", None) is not None
        self.send_button.set_ready((self.nova.busy and not live) or bool(self.composer.toPlainText().strip()))

    def _send(self) -> None:
        text = self.composer.toPlainText().strip()
        if not text:
            return
        if not self.nova.api_key():
            self.ask_for_key(text)
            return
        self.composer.clear()
        self._submit(text)

    def _submit(self, text: str) -> None:
        if not self.nova.api_key():
            self.ask_for_key(text)
            return
        if self.nova.busy:
            self.chat.add_note("Kommt dran, sobald Nova fertig ist.")
        self.chat.stick()
        self.nova.send(text)

    def _send_or_stop(self) -> None:
        if getattr(self.nova, "live", None) is not None:
            self._send()  # im Gespräch: Getipptes kommt nach dem Gespräch dran (Anruf beenden sitzt daneben)
        elif self.nova.busy:
            self.nova.abort()
            self._cancel_pointer()
        else:
            self._send()

    def ask_for_key(self, text: str) -> None:
        """Die Nachricht bleibt im Feld und geht raus, sobald der Key da ist."""
        self.show_page("chat")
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
