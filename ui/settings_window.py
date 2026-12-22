"""Einstellungen: alle Anpassungen plus interaktive Setup-Seite. Änderungen gelten sofort."""
from __future__ import annotations

import os
from pathlib import Path

import shiboken6
from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QGridLayout,
    QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSlider, QSpinBox,
    QStackedWidget, QTextEdit, QVBoxLayout, QWidget,
)

from config import config_manager
from config.config_manager import MONITOR_DEFAULTS
from core import hardware, holidays, i18n, wallpapers, win_api, nova_brain  # [Antigravity]
from core.ai_actions import settings_catalog
from core import ai_providers
from core.gemini_client import PlanWorker
from core.monitor_manager import native_rect, screen_key
from core.nova import permissions as nova_permissions
from core.nova.providers import euro as nova_euro
from core.nova.session import NOVA_KEY
from core.nova.voice import voices as nova_voices
from core.paths import DATA_DIR, LOG_DIR, app_shortcut
from core import diagnostics
from core import native
from core.process_trim import CANDIDATES
from core.replacements import REPLACEMENTS
from core.theme_manager import NOVA_CLASSICS, THEME_DIR
from ui.theme_page import ThemePage
from ui.shortcut_page import ShortcutPage
from ui.profile_page import ProfilePage
from extensions import USER_FOLDER
from ui import desktop_groups
from ui.animation import animation_duration
from ui.audio_mixer import AudioMixer
from ui.stat_pages import CachePanel, NetworkStats, PerformanceStats
from ui.audio_outputs import AudioOutputs
from ui.base import G, glyph_icon, resettable
from core.dev import dev_label, dev_menu_wanted, is_dev, open_dev_menu
from core.updater import NO_RELEASE
from core.version import REPO, VERSION
from ui.clock_place import PLACES, PlacePicker
from core.window_rules import REMEMBERED
from core.window_tiles import MAXIMIZE, TILES
from ui.dock_tools import STACK_ORDERS, TOOL_ITEMS, TOOL_MODES
from ui.nova_artifacts_view import ConnectionForm
from ui.column_layout import ColumnLayout
from ui.file_dialog import pick_files
from ui.monitor_map import MonitorEntry, MonitorMap, MonitorNumbers
from ui.pin_editor import PinEditor, WindowsPinEditor
from ui.widgets import WIDGET_LABELS
from ui.window_frame import NativeWindow, fade_in_page

ROOT = Path(__file__).resolve().parent.parent
GAME_INPUT_NAMES = {  # Live-Bild im Spiel, Werte wie GAME_INPUT in ui/live_view.py
    "auto": "Durchklickbar, wenn das Spiel die Maus fängt",
    "auto_forward": "Durchklickbar, wenn das Spiel die Maus fängt, sonst Klicks an die App im Bild",
    "through": "Immer durchklickbar",
    "forward": "Klicks immer an die App im Bild weiterleiten",
    "normal": "Normal (wie außerhalb von Spielen)"}


class FreshCombo(QComboBox):
    """Holt die Einträge erst beim Aufklappen (offene Programme ändern sich, während die Einstellungen offen sind)."""

    def __init__(self, fill, parent=None):
        super().__init__(parent)
        self._fill = fill

    def showPopup(self) -> None:
        self._fill()
        super().showPopup()


DEV_HIT = -1  # Suchtreffer für eine optionale Zusatz-Ansicht (kein Tab)
EDGE_LABELS = {1: "Stufe 1: nur ganz am Rand, mit Verzögerung", 2: "Stufe 2: am Rand, etwas verzögert", 3: "Stufe 3: normal",
               4: "Stufe 4: schon vor dem Rand, schnell", 5: "Stufe 5: weit vor dem Rand, sofort"}

GLYPH_ROLE = Qt.ItemDataRole.UserRole
SECTION_ROLE = Qt.ItemDataRole.UserRole + 1
CATEGORY_ROLE = Qt.ItemDataRole.UserRole + 2
LABEL_ROLE = Qt.ItemDataRole.UserRole + 3

PAGE_ALIASES: dict[str, str] = {
    "setup": "Start & Updates",
    "einrichtung": "Start & Updates",
    "ersteinrichtung": "Start & Updates",
    "autostart": "Start & Updates",
    "design": "Design",
    "theme": "Design",
    "themes": "Themes",
    "theme-editor": "Themes",
    "eigenes theme": "Themes",
    "kacheln": "Themes",
    "übersicht": "Übersicht",
    "overview": "Übersicht",
    "start": "Übersicht",
    "allgemein": "Design",
    "teilen": "Teilen & Sicherungen",
    "teilen & presets": "Teilen & Sicherungen",
    "presets": "Profile",
    "preset": "Profile",
    "backup": "Teilen & Sicherungen",
    "backups": "Teilen & Sicherungen",
    "export": "Teilen & Sicherungen",
    "import": "Teilen & Sicherungen",
    "rechtsklick-menü": "Kontextmenü",
    "suche mit ki": "KI & Modelle",
    "spielmodus": "Performance",
    "windows entlasten": "Performance",
    "aussehen": "Design",
    "erscheinungsbild": "Design",
    "sprache": "Design",
    "animationen": "Design",
    "hintergrund": "Hintergrund",
    "wallpaper": "Hintergrund",
    "fondo": "Hintergrund",
    "fond d'écran": "Hintergrund",
    "monitore": "Taskbar",
    "monitors": "Taskbar",
    "bildschirme": "Taskbar",
    "displays": "Taskbar",
    "topbar": "Topbar",
    "top-leiste": "Topbar",
    "taskbar": "Taskbar",
    "dock": "Taskbar",
    "leiste": "Taskbar",
    "uhr": "Uhr & Kalender",
    "clock": "Uhr & Kalender",
    "reloj": "Uhr & Kalender",
    "horloge": "Uhr & Kalender",
    "startmenü": "Startmenü",
    "start menu": "Startmenü",
    "home": "Startmenü",
    "home-menü": "Startmenü",
    "widgets": "Widgets",
    "kontextmenü": "Kontextmenü",
    "context menu": "Kontextmenü",
    "rechtsklickmenü": "Kontextmenü",
    "launcher": "Launcher",
    "suche": "Launcher",
    "search": "Launcher",
    "nova": "Nova",
    "ki": "KI & Modelle",
    "ai": "KI & Modelle",
    "ia": "KI & Modelle",
    "gemini": "KI & Modelle",
    "openai": "KI & Modelle",
    "chatgpt": "KI & Modelle",
    "claude": "KI & Modelle",
    "anthropic": "KI & Modelle",
    "grok": "KI & Modelle",
    "perplexity": "KI & Modelle",
    "mistral": "KI & Modelle",
    "deepseek": "KI & Modelle",
    "openrouter": "KI & Modelle",
    "anbieter": "KI & Modelle",
    "audio": "Audio",
    "ton": "Audio",
    "lautstärke": "Audio",
    "benachrichtigungen": "Benachrichtigungen",
    "notifications": "Benachrichtigungen",
    "notificaciones": "Benachrichtigungen",
    "netzwerk": "Netzwerk",
    "network": "Netzwerk",
    "red": "Netzwerk",
    "réseau": "Netzwerk",
    "performance": "Performance",
    "leistung": "Performance",
    "cache": "Performance",
    "rendimiento": "Performance",
    "performances": "Performance",
    "datenschutz": "Datenschutz",
    "privacy": "Datenschutz",
    "privacidad": "Datenschutz",
    "confidentialité": "Datenschutz",
    "erweiterungen": "Erweiterungen",
    "extensions": "Erweiterungen",
    "plugins": "Erweiterungen",
    "beta": "Beta",
    "rust": "Beta",
    "rust-core": "Beta",
    "vergrößern": "Apps und Anheften",
    "skalierung": "Anzeige",
    "zoom": "Anzeige",
    "größe": "Anzeige",
    "scale": "Anzeige",
    "lupe": "Apps und Anheften",
    "live-bild": "Live-Bild",
    "livebild": "Live-Bild",
    "bild-im-bild": "Live-Bild",
    "pip": "Live-Bild",
    "magnify": "Apps und Anheften",
    "bêta": "Beta",
    "experimentell": "Beta",
    "desktop-system": "Beta",
    "kalender": "Uhr & Kalender",
    "calendar": "Uhr & Kalender",
    "ki & modelle": "KI & Modelle",
    "modelle": "KI & Modelle",
    "api-key": "KI & Modelle",
    "player": "Player (One UI)",
    "musik": "Player (One UI)",
    "one ui": "Player (One UI)",
    "personalisierung": "Personalisierung",
    "system": "System",
    "kürzel": "Tastenkürzel",
    "hotkey": "Tastenkürzel",
    "shortcuts": "Tastenkürzel",
    "helligkeit": "Schnelleinstellungen",
    "windows-taskleiste": "Windows-Taskleiste",
    "anheften": "Apps und Anheften",
    "stimme": "Stimme und Sprechen",
    "persönlichkeit": "Persönlichkeit",
    "updates": "Start & Updates",
    "update": "Start & Updates",
    "start & updates": "Start & Updates",
    "paket": "Start & Updates",
    "pakete": "Start & Updates",
    "package": "Start & Updates",
    "import from package": "Start & Updates",
    "paket importieren": "Start & Updates",
    "beenden": "Start & Updates",
    "deaktivieren": "Start & Updates",
    "neu starten": "Start & Updates",
    "gemini-key": "KI & Modelle",
    "teilen & sicherungen": "Teilen & Sicherungen",
    "sicherungen": "Teilen & Sicherungen",
}

THEME_PALETTES: dict[str, dict[str, tuple[str, str, str, str, str]]] = {
    "aurora": {
        "dark": ("#131722", "#1A2030", "#F1F5FD", "#4EE2C0", "#6CA8FF"),
        "light": ("#F2F5FA", "#FFFFFF", "#121826", "#0D9488", "#2563EB"),
    },
    "liquid_glass": {
        "dark": ("#1B1F28", "#262B36", "#FFFFFF", "#8FE3FF", "#3C4454"),
        "light": ("#EEF1F6", "#FFFFFF", "#14171D", "#0078B8", "#D5DCE8"),
    },
    "pop_basic": {
        "dark": ("#222222", "#2B2B2B", "#F2F2F2", "#48B9C7", "#F18A00"),
        "light": ("#F2EFE9", "#FAF8F4", "#2B2B2B", "#16808E", "#C96F00"),
    },
    "clean": {
        "dark": ("#121212", "#181818", "#EDEDED", "#FFFFFF", "#2B2B2B"),
        "light": ("#FAFAFA", "#FFFFFF", "#1A1A1A", "#1A1A1A", "#EAEAEA"),
    },
    "minimalist": {
        "dark": ("#0D0D0D", "#161616", "#D8D8D8", "#D8D8D8", "#222222"),
        "light": ("#F4F4F4", "#FFFFFF", "#202020", "#202020", "#E4E4E4"),
    },
}

THEME_DESCRIPTIONS: dict[str, str] = {
    "aurora": "Modernes Polarlicht-Design mit satiniertem Glas und hohem Kontrast.",
    "liquid_glass": "Das klassische PopWin-Glasdesign mit hellem, transparentem Acrylic-Look.",
    "pop_basic": "Klare, direkte Flächen im Stil von Pop!_OS.",
    "clean": "Aufgeräumter, schlichter Stil mit ruhigen Farben.",
    "minimalist": "Reduziertes, flaches Design ohne visuelle Ablenkung.",
}

_SETTINGS_FALLBACK_QSS = """
#SettingsHeader {
    background: rgba(128, 128, 128, 0.06);
    border-bottom: 1px solid rgba(128, 128, 128, 0.18);
}
[popMode="light"] #SettingsHeader {
    background: rgba(0, 0, 0, 0.03);
    border-bottom: 1px solid rgba(0, 0, 0, 0.10);
}
#SettingsPageTitle {
    font-family: "Segoe UI Variable Display", "Segoe UI Variable Text", "Segoe UI";
    font-size: 18px;
    font-weight: 600;
}
#SettingsNav {
    background: rgba(128, 128, 128, 0.05);
    border: none;
    border-right: 1px solid rgba(128, 128, 128, 0.20);
    padding: 8px 6px;
    outline: none;
}
[popMode="light"] #SettingsNav {
    background: rgba(0, 0, 0, 0.025);
    border-right: 1px solid rgba(0, 0, 0, 0.10);
}
#SettingsNav::item {
    padding: 8px 12px;
    border-radius: 8px;
    margin: 1px 0;
}
#SettingsNav::item:disabled,
#SettingsNav::item:disabled:hover {
    background: transparent;
    color: rgba(160, 160, 160, 0.72);
    font-size: 11px;
    font-weight: 700;
    padding: 12px 12px 4px 12px;
}
[popMode="light"] #SettingsNav::item:disabled {
    color: rgba(70, 70, 70, 0.68);
}
#SettingsTile {
    background: rgba(128, 128, 128, 0.08);
    border: 1px solid rgba(128, 128, 128, 0.16);
    border-radius: 8px;
}
#SettingsTile:hover {
    background: rgba(128, 128, 128, 0.16);
}
[popMode="light"] #SettingsTile {
    background: rgba(255, 255, 255, 0.70);
    border: 1px solid rgba(0, 0, 0, 0.08);
}
[popMode="light"] #SettingsTile:hover {
    background: rgba(0, 0, 0, 0.05);
}
#SettingsTileTitle {
    font-size: 14px;
    font-weight: 600;
}
#SettingsTileArrow, #SettingsCrumbArrow {
    font-size: 18px;
    color: rgba(150, 150, 150, 0.9);
}
#SettingsCrumb {
    font-family: "Segoe UI Variable Display", "Segoe UI Variable Text", "Segoe UI";
    font-size: 18px;
    font-weight: 400;
    color: rgba(150, 150, 150, 0.95);
    background: transparent;
    border: none;
    padding: 0 2px;
}
#SettingsCrumb:hover {
    text-decoration: underline;
}
#ThemePreview {
    background: rgba(128, 128, 128, 0.10);
    border: 1px solid rgba(128, 128, 128, 0.22);
    border-radius: 10px;
    padding: 8px 10px;
}
[popMode="light"] #ThemePreview {
    background: rgba(0, 0, 0, 0.04);
    border: 1px solid rgba(0, 0, 0, 0.12);
}
#ThemeSwatch {
    border-radius: 4px;
    border: 1px solid rgba(128, 128, 128, 0.35);
}
"""


class Page(QScrollArea):
    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        inner = QWidget(objectName="SettingsPage")
        self.box = ColumnLayout(inner, spacing=14)
        self.box.setContentsMargins(20, 16, 20, 20)
        self._last_form: QFormLayout | None = None
        self.setWidget(inner)
        inner.installEventFilter(self)

    def _fit_height(self) -> None:
        """Die Blöcke brauchen je nach Breite verschieden viel Höhe; das Scrollfeld fragt das von selbst nicht ab.
        Ohne diese Vorgabe würde beim Ändern der Fenstergröße Inhalt abgeschnitten."""
        self.widget().setMinimumHeight(self.box.totalHeightForWidth(self.viewport().width()))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_height()

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.LayoutRequest:
            self._fit_height()
        return super().eventFilter(watched, event)

    def group(self, title: str, full: bool = False) -> QFormLayout:
        """Ein Block; mit full geht er über die ganze Breite statt in eine Spalte."""
        box = QGroupBox(title.replace("&", "&&"))  # sonst liest Qt „&“ als Tastenkürzel und lässt es weg
        form = QFormLayout(box)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(10)
        if full:
            self.box.add_full(box)
        else:
            self.box.addWidget(box)
        self._last_form = form
        return form

    def note(self, value: str) -> None:
        """Hinweis zum letzten Block; er bleibt bei ihm, auch wenn die Blöcke in Spalten stehen."""
        if self._last_form is None:
            self.box.add_full(self.text(value))
        else:
            self._last_form.addRow(self.text(value))

    def text(self, value: str) -> QLabel:
        label = QLabel(value, objectName="Muted")
        label.setWordWrap(True)
        return label


class SettingsTile(QFrame):
    """Kachel auf einer Kategorie-Seite wie in den Windows-Einstellungen: Symbol, Name, kurze Beschreibung, Pfeil."""

    def __init__(self, title: str, note: str, glyph: str, opened):
        super().__init__(objectName="SettingsTile")
        self.glyph = glyph
        self._opened = opened
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 12, 16, 12)
        row.setSpacing(14)
        self.icon = QLabel()
        self.icon.setFixedSize(22, 22)
        row.addWidget(self.icon)
        text = QVBoxLayout()
        text.setSpacing(2)
        self.title = QLabel(title, objectName="SettingsTileTitle")
        text.addWidget(self.title)
        if note:
            hint = QLabel(note, objectName="Muted")
            hint.setWordWrap(True)
            text.addWidget(hint)
        row.addLayout(text, 1)
        row.addWidget(QLabel("›", objectName="SettingsTileArrow"))

    def set_color(self, color: str) -> None:
        self.icon.setPixmap(glyph_icon(self.glyph, 22, color).pixmap(22, 22) if self.glyph else QPixmap())

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self._opened()
        super().mouseReleaseEvent(event)


class HubPage(Page):
    """Seite einer Kategorie: oben optional eigene Inhalte (etwa die Bildschirm-Karte), darunter Kacheln zu den Unterseiten."""

    def __init__(self):
        super().__init__()
        self.tiles: list[SettingsTile] = []
        self._top: QWidget | None = None
        self._tiles_layout: QVBoxLayout | None = None

    def top_layout(self) -> ColumnLayout:
        """Bereich über den Kacheln, etwa für die Bildschirm-Karte."""
        if self._top is None:
            self._top = QWidget()
            ColumnLayout(self._top)
            self.box.add_full(self._top)
        return self._top.layout()

    def add_tile(self, title: str, note: str, glyph: str, opened) -> SettingsTile:
        if self._tiles_layout is None:
            host = QWidget()
            self._tiles_layout = QVBoxLayout(host)
            self._tiles_layout.setContentsMargins(0, 0, 0, 0)
            self._tiles_layout.setSpacing(4)
            self.box.add_full(host)
        tile = SettingsTile(title, note, glyph, opened)
        self._tiles_layout.addWidget(tile)
        self.tiles.append(tile)
        return tile


class MonitorHosts:
    """Alle Bereiche einer Leiste, die der Bildschirm-Wechsel neu füllt: die Karte oben auf der Kategorie und die Blöcke
    auf ihren Unterseiten. Durchsuchen lassen sie sich wie ein einziges Widget."""

    def __init__(self, layouts: dict[str, ColumnLayout]):
        self.layouts = layouts

    def __getitem__(self, name: str) -> ColumnLayout:
        return self.layouts[name]

    def findChildren(self, kind) -> list:
        return [child for layout in self.layouts.values() for child in layout.parentWidget().findChildren(kind)]


class PageStack(QStackedWidget):
    """Seiten als Baum wie in den Windows-Einstellungen: links nur die Kategorien, eine Kategorie zeigt Kacheln zu ihren
    Unterseiten, oben steht der Pfad. Kennt die Namen für Suche und direkte Sprünge."""

    def __init__(self, nav: QListWidget, window: "SettingsWindow"):
        super().__init__()
        self.nav = nav
        self.window_ref = window
        self._labels: list[str] = []
        self._glyphs: list[str] = []
        self._parents: list[int | None] = []
        self._category_rows: dict[int, int] = {}  # Seite einer Kategorie -> Zeile links
        self._row_to_page: dict[int, int] = {}
        self._category: int | None = None  # die zuletzt angelegte Kategorie; neue Seiten kommen dort hinein
        # Alle Seiten in Reihenfolge. Im Fenster hängen nur die schon einmal geöffneten (siehe _attach): Ein Stylesheet
        # stylt jedes Widget im Fenster, und mit allen Seiten (über 3000 Widgets) dauerte das Öffnen bis zu 1,7 s.
        self._pages: list[QWidget] = []
        nav.currentRowChanged.connect(self._show_row)

    def _register(self, page: QWidget, label: str, glyph: str, parent: int | None) -> int:
        index = len(self._pages)
        self._pages.append(page)
        if index == 0:
            self._attach(page)
        self._labels.append(label)
        self._glyphs.append(glyph)
        self._parents.append(parent)
        return index

    def addSection(self, title: str, glyph: str = "", page: QWidget | None = None) -> int:
        """Neue Kategorie links. Ohne eigene Seite bekommt sie eine Kachel-Seite (HubPage) für ihre Unterseiten."""
        index = self._register(page if page is not None else HubPage(), title, glyph, None)
        row = self.nav.count()
        item = QListWidgetItem(title)
        item.setData(GLYPH_ROLE, glyph)
        item.setData(SECTION_ROLE, False)
        item.setData(LABEL_ROLE, title)
        self.nav.addItem(item)
        self._category_rows[index] = row
        self._row_to_page[row] = index
        self._category = index
        return index

    def addTab(self, page: QWidget, label: str, glyph: str = "", note: str = "", parent: int | None = None) -> int:
        """Unterseite der aktuellen Kategorie (oder von `parent`, auch eine Unterseite mit eigener Kachel-Seite)."""
        parent = self._category if parent is None else parent
        index = self._register(page, label, glyph, parent)
        hub = self.widget(parent) if parent is not None else None
        if isinstance(hub, HubPage):
            hub.add_tile(label, note, glyph, lambda: self.setCurrentIndex(index))
        return index

    # --- Seiten erst bei Bedarf ins Fenster ------------------------------------
    def _attach(self, page: QWidget) -> None:
        if super().indexOf(page) < 0:
            super().addWidget(page)

    def detached(self) -> list[QWidget]:
        """Seiten, die noch niemand geöffnet hat; sie hängen noch nicht im Fenster."""
        return [page for page in self._pages if super(PageStack, self).indexOf(page) < 0]

    def count(self) -> int:
        return len(self._pages)

    def widget(self, index: int) -> QWidget | None:
        return self._pages[index] if 0 <= index < len(self._pages) else None

    def indexOf(self, page: QWidget) -> int:
        return next((index for index, known in enumerate(self._pages) if known is page), -1)

    def currentIndex(self) -> int:
        return self.indexOf(self.currentWidget())

    # --- Namen und Pfad --------------------------------------------------------
    def tabText(self, index: int) -> str:
        """Deutscher Name wie im Code; angezeigt wird er übersetzt (siehe full_name und die Kopfzeile)."""
        return self._labels[index]

    def tabLabel(self, index: int) -> str:
        return self._labels[index]

    def tabGlyph(self, index: int) -> str:
        own = self._glyphs[index]
        return own or next((self._glyphs[i] for i in self.path(index) if self._glyphs[i]), "")

    def tabParent(self, index: int) -> int | None:
        return self._parents[index] if 0 <= index < len(self._parents) else None

    def path(self, index: int) -> list[int]:
        """Von der Kategorie bis zur Seite selbst."""
        chain = []
        while index is not None and 0 <= index < len(self._parents):
            chain.insert(0, index)
            index = self._parents[index]
        return chain

    def tabCategory(self, index: int) -> str:
        return self._labels[self.path(index)[0]] if self.path(index) else ""

    def full_name(self, index: int) -> str:
        return " › ".join(i18n.translate(self.tabText(i)) for i in self.path(index))

    # --- Wechseln -----------------------------------------------------------------
    def setCurrentIndex(self, index: int) -> None:
        if not 0 <= index < self.count():
            return
        changed = index != self.currentIndex()
        self._attach(self._pages[index])
        super().setCurrentWidget(self._pages[index])
        row = self._category_rows.get(self.path(index)[0], -1)
        self.nav.blockSignals(True)
        self.nav.setCurrentRow(row)
        self.nav.blockSignals(False)
        self.window_ref._update_header(index)
        self.window_ref._refresh_nav_icons()
        if changed:
            fade_in_page(self.widget(index).viewport(), self.window_ref.page_fade())

    def setCurrentWidget(self, page: QWidget) -> None:
        self.setCurrentIndex(self.indexOf(page))

    def back(self) -> bool:
        """Eine Ebene höher, wie der Zurück-Pfeil in Windows."""
        parent = self.tabParent(self.currentIndex())
        if parent is None:
            return False
        self.setCurrentIndex(parent)
        return True

    def categories(self) -> list[int]:
        return sorted(self._category_rows, key=self._category_rows.get)

    def hubs(self) -> list[HubPage]:
        return [self.widget(i) for i in range(self.count()) if isinstance(self.widget(i), HubPage)]

    def _show_row(self, row: int) -> None:
        page_index = self._row_to_page.get(row)
        if page_index is not None:
            self.setCurrentIndex(page_index)


class SettingsWindow(NativeWindow):
    def __init__(self, ctx):
        super().__init__(ctx, "PopWin Einstellungen", "apps/settings", system_frame=True)
        self.resize(1020, 700)
        self.setMinimumSize(720, 480)

        root = QVBoxLayout(self.content)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.header = QWidget(objectName="SettingsHeader")
        self.header.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.header.setFixedHeight(52)
        header_row = QHBoxLayout(self.header)
        header_row.setContentsMargins(20, 8, 20, 8)
        header_row.setSpacing(12)
        self.page_icon = QLabel()
        self.page_icon.setFixedSize(20, 20)
        self.page_title = QLabel(objectName="SettingsPageTitle")
        self.crumbs = QHBoxLayout()  # Pfad wie in Windows: „Taskbar › Player“, jedes Stück davor ist anklickbar
        self.crumbs.setContentsMargins(0, 0, 0, 0)
        self.crumbs.setSpacing(4)
        header_row.addWidget(self.page_icon)
        header_row.addLayout(self.crumbs)
        header_row.addWidget(self.page_title)
        header_row.addStretch(1)
        self.search = QLineEdit(objectName="TitleSearch")
        self.search.setPlaceholderText("Einstellung suchen oder ? für KI")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(260)
        self.search.setMaximumWidth(380)
        self.search.setFixedHeight(34)
        self.search.textChanged.connect(self._search_changed)
        self.search.returnPressed.connect(self._search_accept)
        self.undo_button = QPushButton("Rückgängig", objectName="Secondary")
        self.undo_button.setFixedHeight(34)
        self.undo_button.setToolTip("Letzte Änderung zurücknehmen (Strg + Z)")
        self.undo_button.clicked.connect(self.undo_change)
        header_row.addWidget(self.undo_button)
        header_row.addWidget(self.search)
        root.addWidget(self.header)
        # Felder, die sich nach Rückgängig selbst auf den richtigen Wert stellen: Pfad -> [Funktion]
        self._bindings: dict[str, list] = {}
        ctx.config.changed.connect(self._follow_config)
        ctx.config.undo_changed.connect(self._update_undo)
        undo_key = QShortcut(QKeySequence.StandardKey.Undo, self)
        undo_key.setContext(Qt.ShortcutContext.WindowShortcut)
        undo_key.activated.connect(self._undo_key)
        self._update_undo()

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        root.addLayout(row, 1)
        nav = QListWidget(objectName="SettingsNav")
        nav.setFixedWidth(224)
        nav.setIconSize(QSize(18, 18))
        nav.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tabs = PageStack(nav, self)
        row.addWidget(nav)
        row.addWidget(self.tabs, 1)

        self._taskbar_monitor = ""
        self._topbar_monitor = ""
        self._clock_monitor = ""
        self._monitor_key = ""
        self._monitor_numbers = MonitorNumbers()

        tabs = self.tabs
        start = self.overview_tab = tabs.addSection("Start", G.WINDOWS)
        self._overview_page(tabs.widget(start))

        tabs.addSection("Personalisierung", G.PERSONALIZE)
        self.design_tab = tabs.addTab(self._design_page(), "Design", G.PERSONALIZE,
                                      "Hell und Dunkel, Sprache und Animationen")
        tabs.addTab(self._themes_page(), "Themes", G.DARK, "Themes wählen, Kacheln um die Icons, eigenes Theme")
        tabs.addTab(self._wallpaper_page(), "Hintergrund", G.WALLPAPER, "Wallpaper Engine und animierte Hintergründe")

        # Topbar, Taskbar und Uhr: Bildschirm-Karte oben auf der Kategorie, sie gilt für alle Unterseiten darunter.
        self.topbar_page = tabs.widget(tabs.addSection("Topbar", G.DISPLAY))
        self._topbar_pages()
        self.taskbar_page = tabs.widget(tabs.addSection("Taskbar", G.APP))
        self._taskbar_pages()
        tabs.addSection("Uhr & Kalender", G.CLOCK, self._clock_page())

        tabs.addSection("Menüs & Widgets", G.WIDGETS)
        tabs.addTab(self._start_page(), "Startmenü", G.START, "Was die Windows-Taste öffnet, Spalten und Größe")
        self.widget_page = Page()
        tabs.addTab(self.widget_page, "Widgets", G.WIDGETS, "Widgets hinzufügen und einstellen")
        tabs.addTab(self._menu_page(), "Kontextmenü", G.LIST, "Eigenes Rechtsklick-Menü auf dem Desktop")

        tabs.addSection("Suche, Nova & KI", G.SEARCH)
        tabs.addTab(self._launcher_page(), "Launcher", G.SEARCH, "Suchleiste, Vorschläge und Aussehen")
        self._nova_pages()
        tabs.addTab(self._ai_page(), "KI & Modelle", G.QUICK, "KI in der Suche, Modelle, Verbrauch und eigener API-Key")

        tabs.addSection("System", G.CPU)
        tabs.addTab(self._display_page(), "Anzeige", G.DISPLAY, "Größe der Oberfläche von PopWin")
        tabs.addTab(self._audio_page(), "Audio", G.VOLUME, "Ausgabegerät und Lautstärke pro App")
        tabs.addTab(self._notifications_page(), "Benachrichtigungen", G.BELL, "Seite, Breite und Gruppierung")
        tabs.addTab(self._network_page(), "Netzwerk", G.ETHERNET, "Geschwindigkeit messen")
        tabs.addTab(self._performance_page(), "Performance", G.CPU, "Leistungsstufe, Spielmodus, Windows entlasten")
        tabs.addTab(self._fps_overlay_page(), "Spiel-Overlay", G.GPU, "FPS, 1 % Low, CPU, GPU und RAM über dem Spiel")
        tabs.addTab(self._shortcuts_page(), "Tastenkürzel", G.QUICK, "Alle Kürzel an einem Ort, auch für Suche und Nova")
        tabs.addTab(self._profiles_page(), "Profile", G.LIST, "Einstellungen speichern und je nach App, Uhrzeit oder Bildschirmen wechseln")
        tabs.addTab(self._window_rules_page(), "Fenster-Regeln", G.WINDOWS, "Wo neue Fenster aufgehen")
        self.setup_tab = tabs.addTab(self._start_updates_page(), "Start & Updates", G.SETTINGS,
                                     "Mit Windows starten, Updates, Pakete importieren, neu starten")

        tabs.addSection("Datenschutz & Erweitert", G.LOCK)
        tabs.addTab(self._privacy_page(), "Datenschutz", G.LOCK, "Zwischenablage, was Nova darf, deine Daten")
        self.extensions_page = Page()
        tabs.addTab(self.extensions_page, "Erweiterungen", G.ADD, "Erweiterungen ein- und ausschalten")
        self._fill_extensions()
        tabs.addTab(self._share_page(), "Teilen & Sicherungen", G.SEND, "Einstellungen weitergeben und automatische Sicherungen")
        tabs.addTab(self._diagnostics_page(), "Diagnose", G.LIST, "Fehler, Last und bereinigtes Log")
        tabs.addTab(self._beta_page(), "Beta", G.DEV, "Neue Funktionen zum Ausprobieren")
        self._refresh_setup()

        self.tabs.setCurrentIndex(self.overview_tab)

        self._search_cache: list | None = None
        self.hits = QListWidget(self, objectName="SearchHits")
        self.hits.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.hits.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.hits.setTextElideMode(Qt.TextElideMode.ElideMiddle)  # lange Pfade in der Mitte kürzen
        self.hits.hide()
        self.hits.itemClicked.connect(self._open_hit)
        self.search.installEventFilter(self)
        self._worker = None
        self._fill_monitors()
        self._fill_widgets()
        self._refresh_nav_icons()
        self._update_header(self.tabs.currentIndex())
        ctx.monitors.screens_changed.connect(self._fill_monitors)

    def mouse_step(self, step: int) -> None:
        """Maus-Zurück geht wie in Windows eine Ebene höher; Vorwärts blättert durch die Kategorien."""
        if step < 0:
            if not self.tabs.back():
                categories = self.tabs.categories()
                position = categories.index(self.tabs.currentIndex()) if self.tabs.currentIndex() in categories else 0
                self.tabs.setCurrentIndex(categories[(position - 1) % len(categories)])
            return
        categories = self.tabs.categories()
        root = self.tabs.path(self.tabs.currentIndex())[0]
        self.tabs.setCurrentIndex(categories[(categories.index(root) + 1) % len(categories)])

    def page_fade(self) -> int:
        return animation_duration(self.ctx.config.get("animations"), scale=0.55, max_reduced=0)

    def open_page(self, setup: bool = False) -> None:
        if setup:
            self.tabs.setCurrentIndex(self.setup_tab)
        self._fill_monitors()
        self._fill_widgets()
        self._refresh_setup()
        for box, path in ((self.anim_enabled_check, "animations.enabled"),
                          (self.anim_reduced_check, "animations.reduced")):
            box.blockSignals(True)
            box.setChecked(bool(self.ctx.config.get(path)))
            box.blockSignals(False)
        self.apply_theme()
        self.showNormal() if self.isMinimized() else self.show()
        win_api.bring_to_front(int(self.winId()))
        self.raise_()
        self.activateWindow()

    def open_named(self, label: str) -> None:
        needle = label.strip().casefold()
        target = PAGE_ALIASES.get(needle, label.strip())
        candidates = {needle, target.casefold(), i18n.translate(target).casefold()}
        for index in range(self.tabs.count()):
            tab_label = self.tabs.tabLabel(index)
            names = {
                self.tabs.tabText(index).casefold(),
                tab_label.casefold(),
                i18n.translate(tab_label).casefold(),
            }
            if candidates & names:
                self.tabs.setCurrentIndex(index)
                break
        self.open_page()

    def _icon_colors(self) -> tuple[str, str]:
        dark = self.ctx.theme.mode == "dark"
        if self.ctx.theme.current == "aurora":
            return ("#4EE2C0", "#B8C3D9") if dark else ("#0D9488", "#3A465E")
        color = "#FFFFFF" if dark else "#202020"
        return color, color

    def _update_header(self, page_index: int) -> None:
        if not 0 <= page_index < self.tabs.count():
            return
        active_color, _ = self._icon_colors()
        glyph = self.tabs.tabGlyph(page_index)
        self.page_icon.setPixmap(glyph_icon(glyph, 20, active_color).pixmap(20, 20) if glyph else QPixmap())
        self.page_title.setText(i18n.translate(self.tabs.tabText(page_index)))
        self._fill_crumbs(page_index)
        if self.tabs.widget(page_index) is getattr(self, "diagnostics_page", None):
            QTimer.singleShot(0, self._fill_diagnostics)  # erst sichtbar, dann messen
        if self.tabs.widget(page_index) is getattr(self, "window_rules_page", None):
            QTimer.singleShot(0, self._fill_rule_apps)

    def _fill_crumbs(self, page_index: int) -> None:
        while self.crumbs.count():
            widget = self.crumbs.takeAt(0).widget()
            if widget is not None:
                widget.hide()  # sofort weg, gelöscht wird erst später
                widget.deleteLater()
        for ancestor in self.tabs.path(page_index)[:-1]:
            # „&“ wäre in einem Knopf ein Tastenkürzel-Zeichen („Suche, Nova & KI“)
            crumb = QPushButton(i18n.translate(self.tabs.tabText(ancestor)).replace("&", "&&"), objectName="SettingsCrumb")
            crumb.setFlat(True)
            crumb.setCursor(Qt.CursorShape.PointingHandCursor)
            crumb.clicked.connect(lambda _=False, index=ancestor: self.tabs.setCurrentIndex(index))
            self.crumbs.addWidget(crumb)
            self.crumbs.addWidget(QLabel("›", objectName="SettingsCrumbArrow"))

    def _refresh_nav_icons(self) -> None:
        active_color, inactive_color = self._icon_colors()
        current_row = self.tabs.nav.currentRow()
        for row in range(self.tabs.nav.count()):
            item = self.tabs.nav.item(row)
            if item.data(SECTION_ROLE):
                continue
            glyph = item.data(GLYPH_ROLE)
            if not glyph:
                continue
            color = active_color if row == current_row else inactive_color
            item.setIcon(glyph_icon(glyph, 18, color))
        for hub in self.tabs.hubs():
            for tile in hub.tiles:
                tile.set_color(active_color)

    def theme_sheet(self) -> str:
        qss = super().theme_sheet()
        return qss if "#SettingsHeader" in qss else qss + "\n" + _SETTINGS_FALLBACK_QSS

    def findChildren(self, *arguments) -> list:
        """Auch die Widgets der Seiten, die noch niemand geöffnet hat."""
        found = list(super().findChildren(*arguments))
        tabs = getattr(self, "tabs", None)
        for page in tabs.detached() if tabs is not None else ():
            found += page.findChildren(*arguments)
        return found

    def apply_theme(self) -> None:
        super().apply_theme()
        self._style_hits()
        for combo, value in ((self.theme_combo, self.ctx.theme.current),
                             (self.mode_combo, self.ctx.theme.mode),
                             (getattr(self, "theme_mode_combo", None), self.ctx.theme.mode)):
            if combo is None:
                continue
            combo.blockSignals(True)
            index = combo.findData(value)
            if index >= 0:
                combo.setCurrentIndex(index)
            combo.blockSignals(False)
        self._update_theme_preview()
        self._refresh_nav_icons()
        self._update_header(self.tabs.currentIndex())

    # --- Suche in den Einstellungen ------------------------------------------------
    def _style_hits(self) -> None:
        """Die Trefferliste liegt über dem Inhalt: deckend, sonst scheint das Fenster durch (Blur)."""
        light = self.ctx.theme.mode == "light"
        tint = (self.ctx.theme.tint() or "").lstrip("#")  # #RRGGBBAA wie bei set_blur
        colour = QColor("#F3F3F3" if light else "#202020")
        if len(tint) == 8 and int(tint[6:], 16) > 0:  # ein Theme mit eigenem Ton: dessen Farbe, nur deckend
            colour = QColor("#" + tint[:6])
        self.hits.setStyleSheet(f"#SearchHits {{ background: {colour.name()}; border: 1px solid "
                                f"rgba(128, 128, 128, 0.45); border-radius: 8px; padding: 4px; }}")

    def _place_hits(self) -> None:
        self.hits.setFixedWidth(max(380, self.search.width()))  # Pfade wie „System › Start & Updates › …“
        self.hits.setFixedHeight(min(self.hits.count(), 9) * 32 + 8)
        corner = self.search.mapTo(self, QPoint(self.search.width(), self.search.height() + 4))
        self.hits.move(max(4, corner.x() - self.hits.width()), corner.y())  # rechtsbündig unter dem Suchfeld

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "hits") and self.hits.isVisible():
            self._place_hits()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.search and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.search.clear()
            return True
        return super().eventFilter(watched, event)

    def _matches(self, text: str) -> list[tuple[str, int, QWidget | None]]:
        needle = text.lower()
        found: list[tuple[str, int, QWidget | None]] = []
        dev = dev_menu_wanted(text)
        if dev:
            menu_open = dev_label("menu_open")
            if menu_open:
                found.append((menu_open, DEV_HIT, None))
        for lowered, label, index, widget in self._search_index():
            if not shiboken6.isValid(widget):
                continue
            tools = dev and isinstance(widget, QGroupBox) and "Symbolleiste über der Taskbar" in label
            if tools or needle in lowered:
                found.append((f"{self.tabs.full_name(index)} › {label.rstrip(':')}", index, widget))
                if len(found) >= 9:
                    break
        return found[:9]

    def _search_index(self) -> list[tuple[str, str, int, QWidget]]:
        """Alle durchsuchbaren Texte, einmal je Suchvorgang gesammelt: findChildren über alle Seiten bei jedem
        Buchstaben kostete spürbar Zeit, und solange tippt man ins Leere."""
        if self._search_cache is None:
            entries = []
            for index in range(self.tabs.count()):
                page = self.tabs.widget(index)
                for widget in page.findChildren(QLabel) + page.findChildren(QCheckBox) + page.findChildren(QGroupBox):
                    label = widget.title().replace("&&", "&") if isinstance(widget, QGroupBox) else widget.text()
                    if label and len(label) < 60 and "<" not in label:
                        entries.append((label.lower(), label, index, widget))
            self._search_cache = entries
        return self._search_cache

    def _search_changed(self, text: str) -> None:
        query = text.strip()
        self.hits.clear()
        if len(query) < 2 or query.startswith("?"):
            self._search_cache = None  # nächste Suche sammelt frisch (Seiten oder Sprache können sich geändert haben)
            self.hits.hide()
            return
        for label, index, widget in self._matches(query):
            item = QListWidgetItem(label)
            item.setToolTip(label)
            item.setData(Qt.ItemDataRole.UserRole, (index, widget))
            self.hits.addItem(item)
        if not self.hits.count():
            self.hits.hide()
            return
        self.hits.setCurrentRow(0)
        self._place_hits()
        self.hits.show()
        self.hits.raise_()

    def _open_hit(self, item: QListWidgetItem) -> None:
        index, widget = item.data(Qt.ItemDataRole.UserRole)
        if index == DEV_HIT:
            self.search.clear()
            self._open_dev_menu()
            return
        self.tabs.setCurrentIndex(index)
        self.tabs.widget(index).ensureWidgetVisible(widget)
        self.search.clear()

    def _search_accept(self) -> None:
        query = self.search.text().strip()
        if self.hits.isVisible() and self.hits.currentItem():
            self._open_hit(self.hits.currentItem())
        elif query:
            self._ask_ai(query.lstrip("?").strip())

    def _ask_ai(self, prompt: str) -> None:
        provider, key, models = ai_providers.search_setup(self.ctx.config)
        if not key or not prompt:
            self.search.clear()
            self.search.setPlaceholderText("Für die KI braucht es einen API-Key (KI & Modelle)")
            return
        self.search.clear()
        self.search.setPlaceholderText("Denke nach …")
        request = f"Ändere PopWin-Einstellungen, nur mit kind=setting: {prompt}"
        self._worker = PlanWorker(0, key, models, request, settings_catalog(self.ctx), self, provider)
        self._worker.planned.connect(self._on_plan)
        self._worker.failed.connect(lambda _rid, message: self.search.setPlaceholderText(message))
        self._worker.start()

    def _on_plan(self, _request: int, plan: dict, _model: str) -> None:
        self.search.setPlaceholderText(plan["answer"][:80] or "Einstellung suchen oder ? für KI")
        if plan["tasks"]:
            self.ctx.tasks.propose(plan["tasks"])

    # --- Bausteine, die direkt an die Konfiguration gebunden sind --------------
    # --- Rückgängig ------------------------------------------------------------
    def _bind(self, path: str, show) -> None:
        """`show()` stellt das Feld auf den aktuellen Wert, ohne selbst eine Änderung auszulösen."""
        self._bindings.setdefault(path, []).append(show)

    def _follow_config(self, path: str) -> None:
        for show in self._bindings.get(path, []):
            try:
                show()
            except RuntimeError:  # das Feld wurde mit seiner Seite neu gebaut und ist weg
                pass

    def _update_undo(self) -> None:
        steps = len(self.ctx.config.undo_stack.steps)
        self.undo_button.setEnabled(steps > 0)
        self.undo_button.setText(f"Rückgängig ({steps})" if steps else "Rückgängig")

    def _undo_key(self) -> None:
        """Strg+Z in einem Textfeld gehört dem Textfeld."""
        focus = QApplication.focusWidget()
        if isinstance(focus, (QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox)):
            if isinstance(focus, QLineEdit):
                focus.undo()
            elif isinstance(focus, (QPlainTextEdit, QTextEdit)):
                focus.undo()
            return
        self.undo_change()

    def undo_change(self) -> None:
        path = self.ctx.config.undo()
        if path.startswith(config_manager.MONITOR_UNDO):
            self._refresh_monitor_pages()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.ctx.config.record_changes = True

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.ctx.config.record_changes = False

    @staticmethod
    def _quiet(widget: QWidget, change) -> None:
        widget.blockSignals(True)
        try:
            change()
        finally:
            widget.blockSignals(False)

    def _clear_music_history(self) -> None:
        if QMessageBox.question(self, "PopWin", "Den ganzen Musik-Verlauf löschen? Das lässt sich nicht rückgängig machen.") \
                == QMessageBox.StandardButton.Yes:
            self.ctx.music_history.clear()

    def _check(self, path: str, label: str) -> QCheckBox:
        box = QCheckBox(label)
        box.setChecked(bool(self.ctx.config.get(path)))
        box.toggled.connect(lambda value: self.ctx.config.set(path, value))
        self._bind(path, lambda: self._quiet(box, lambda: box.setChecked(bool(self.ctx.config.get(path)))))
        return box

    _resettable = staticmethod(resettable)

    def _spin(self, path: str, low: int, high: int, suffix: str = "") -> QWidget:
        spin = QSpinBox()
        spin.setRange(low, high)
        spin.setSuffix(suffix)
        spin.setValue(self.ctx.config.get(path))
        spin.valueChanged.connect(lambda value: self.ctx.config.set(path, value))
        self._bind(path, lambda: self._quiet(spin, lambda: spin.setValue(self.ctx.config.get(path))))
        return self._resettable(spin, lambda: spin.setValue(self.ctx.config.default_of(path)))

    def _combo(self, path: str, options: dict[str, str]) -> QWidget:
        combo = QComboBox()
        for value, label in options.items():
            combo.addItem(label, value)
        combo.setCurrentIndex(max(0, combo.findData(self.ctx.config.get(path))))
        combo.currentIndexChanged.connect(lambda _i: self.ctx.config.set(path, combo.currentData()))
        self._bind(path, lambda: self._quiet(combo, lambda: combo.setCurrentIndex(
            max(0, combo.findData(self.ctx.config.get(path))))))
        return self._resettable(combo, lambda: combo.setCurrentIndex(
            max(0, combo.findData(self.ctx.config.default_of(path)))))

    def _language_combo(self) -> QWidget:
        """„Systemsprache (automatisch)“ und jede Sprache aus assets/lang mit ihrem eigenen Namen."""
        combo = QComboBox()
        combo.addItem("Systemsprache (automatisch)", i18n.AUTO)
        for code, name in i18n.languages().items():
            combo.addItem(name, code)
        current = self.ctx.config.get("language")
        combo.setCurrentIndex(max(0, combo.findData(current if combo.findData(current) >= 0 else i18n.AUTO)))
        state = {"value": combo.currentData()}

        def changed(_index: int) -> None:
            if combo.currentData() == state["value"]:
                return
            state["value"] = combo.currentData()
            self.ctx.config.set("language", state["value"])
            restart = getattr(self.ctx, "restart_ui", None)
            if restart:
                QTimer.singleShot(150, restart)  # sofort anwenden: Die Oberfläche baut sich in der neuen Sprache neu auf
        combo.currentIndexChanged.connect(changed)
        return self._resettable(combo, lambda: combo.setCurrentIndex(combo.findData(i18n.AUTO)))

    def _line(self, path: str) -> QWidget:
        line = QLineEdit(self.ctx.config.get(path))
        line.editingFinished.connect(lambda: self.ctx.config.set(path, line.text().strip()))
        self._bind(path, lambda: self._quiet(line, lambda: line.setText(self.ctx.config.get(path))))

        def reset() -> None:
            line.setText(self.ctx.config.default_of(path))
            self.ctx.config.set(path, line.text())

        return self._resettable(line, reset)

    def _opacity(self, path: str) -> QWidget:
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(40, 100)
        slider.setValue(round(self.ctx.config.get(path) * 100))
        slider.valueChanged.connect(lambda value: self.ctx.config.set(path, value / 100))
        self._bind(path, lambda: self._quiet(slider, lambda: slider.setValue(round(self.ctx.config.get(path) * 100))))
        return self._resettable(slider, lambda: slider.setValue(round(self.ctx.config.default_of(path) * 100)))

    # --- Seiten -------------------------------------------------------------
    def _update_theme_preview(self) -> None:
        if not getattr(self, "_theme_swatches", None):
            return  # die Farbvorschau zeigt jetzt nur die Seite „Themes“
        theme = self.ctx.theme.current
        mode = self.ctx.theme.mode
        palette = THEME_PALETTES.get(theme, THEME_PALETTES["aurora"]).get(
            mode, THEME_PALETTES["aurora"]["dark"]
        )
        for swatch, color in zip(self._theme_swatches, palette):
            swatch.setStyleSheet(f"#ThemeSwatch {{ background-color: {color}; }}")
        self.theme_desc.setText(THEME_DESCRIPTIONS.get(theme, ""))

    def _design_page(self) -> Page:
        page = Page()
        form = page.group("Erscheinungsbild")
        # Das Theme wählt man nur noch auf der Seite „Themes“ (Galerie), hier stand dieselbe Auswahl noch einmal.
        self.theme_combo = None
        themes = QPushButton("Theme wählen …", objectName="Secondary")
        themes.clicked.connect(lambda: self.open_named("Themes"))
        form.addRow("Theme", themes)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Dunkel", "dark")
        self.mode_combo.addItem("Hell", "light")
        self.mode_combo.setCurrentIndex(max(0, self.mode_combo.findData(self.ctx.theme.mode)))
        self.mode_combo.currentIndexChanged.connect(
            lambda _i: self.ctx.set_dark_mode(self.mode_combo.currentData()))
        form.addRow("Modus (auch für Windows)", self.mode_combo)
        files = QPushButton("Theme-Dateien öffnen", objectName="Secondary")
        files.clicked.connect(lambda: win_api.shell_open(str(THEME_DIR)))
        form.addRow("Eigene Anpassung", files)
        page.note("Die .qss-Dateien sind reines CSS. Änderungen werden beim Speichern "
                  "sofort übernommen, ohne Neustart.")
        form = page.group("Sprache und Region")
        form.addRow("Sprache", self._language_combo())
        page.note("Die Oberfläche startet nach der Auswahl kurz neu, damit alles in der neuen Sprache erscheint. "
                  "Fehlt ein Text in einer Sprache, erscheint er auf Englisch.")
        form = page.group("Animationen")
        self.anim_enabled_check = self._check("animations.enabled", "Weiche Animationen beim Starten, Öffnen und Schließen")
        form.addRow(self.anim_enabled_check)
        self.anim_reduced_check = self._check(
            "animations.reduced", "Reduzierte Bewegung (dezente Überblendungen ohne Verschiebung)"
        )
        form.addRow(self.anim_reduced_check)
        form.addRow("Dauer", self._spin("animations.duration", 80, 600, " ms"))
        form = page.group("Hell und Dunkel nach Uhrzeit")
        form.addRow(self._check("auto_mode.enabled", "Tagsüber hell, abends dunkel"))
        form.addRow("Hell ab", self._line("auto_mode.light_from"))
        form.addRow("Dunkel ab", self._line("auto_mode.dark_from"))
        page.note("Uhrzeiten wie 07:00 und 19:00. Stellst du zwischendurch von Hand um, bleibt das bis zum nächsten Wechsel.")
        return page

    def _themes_page(self) -> Page:
        """Eigene Kategorie: Galerie, Hell/Dunkel, Kacheln und der Editor für eigene Themes."""
        page = Page()
        self.theme_page = ThemePage(self, page)
        return page

    def _fill_monitors(self) -> None:
        """Eine eigene Monitor-Seite gibt es nicht mehr: Topbar und Taskbar haben je ihre Bildschirm-Karte."""
        self._fill_topbar_monitors()
        self._fill_taskbar_monitors()
        self._fill_clock_monitors()

    def _screen_group(self, layout: ColumnLayout, selected: MonitorEntry, bar: str) -> None:
        """UI-Stil, Position und auf welchen Bildschirmen die Leiste steht - früher auf der Seite „Monitore“."""
        form = self._option_group(layout, selected, "Bildschirm")
        _check, combo, _spin = self._monitor_controls(form, selected.key)
        combo("theme", "Theme", {"": "Wie das Haupt-Theme", **self.ctx.theme.all_themes()})
        if bar == "topbar":
            combo("topbar_position", "Topbar-Position", {"top": "Oben", "bottom": "Unten"})
        if not self.ctx.config.synced:
            copy = QPushButton("Auf alle Bildschirme übertragen", objectName="Secondary")
            copy.clicked.connect(lambda: self._copy_to_all(selected.key))
            form.addRow(copy)
        box = QGroupBox(("Topbar" if bar == "topbar" else "Taskbar") + " anzeigen auf")
        where = QFormLayout(box)
        layout.addWidget(box)
        self._bar_choice(where, bar)

    def _monitor_entries(self) -> list[MonitorEntry]:
        numbers = win_api.monitor_numbers()
        entries = []
        for index, screen in enumerate(self.ctx.monitors.screens()):
            rect = native_rect(screen)
            entries.append(MonitorEntry(screen_key(screen), numbers.get(rect, index + 1), screen.name(), rect,
                                        self.ctx.monitors.is_primary(screen)))
        return sorted(entries, key=lambda entry: entry.number)

    def _fill_taskbar_monitors(self) -> None:
        """Bildschirm-Karte oben auf der Kategorie, die Blöcke des gewählten Bildschirms auf ihren Unterseiten."""
        hosts = self._taskbar_hosts
        for name in ("buttons", "apps", "position", "tools"):
            self._clear(hosts[name])
        selected = self._monitor_picker(hosts["top"], self._taskbar_monitor, self._pick_taskbar_monitor)
        if selected is None:
            return
        self._taskbar_monitor = selected.key
        self._screen_group(hosts["top"], selected, "taskbar")
        self._designer_group(hosts["buttons"], selected, "Knöpfe der Taskbar", self._dock_designer(selected.key))
        synced = self.ctx.config.get("taskbar.sync_icons")
        form = self._option_group(hosts["apps"], selected, "Angeheftet" + (" auf allen Taskbars" if synced else ""))
        form.addRow(PinEditor(self.ctx, "taskbar.pinned") if selected.primary or synced
                    else PinEditor(self.ctx, "taskbar.screen_pins", selected.key))
        self._taskbar_options(hosts, selected)

    def _monitor_picker(self, layout: ColumnLayout, current: str, picked) -> MonitorEntry | None:
        """Leert das Layout und legt Karte und Identifizieren hinein; gibt den gewählten Bildschirm zurück."""
        while layout.count():
            widget = layout.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        entries = self._monitor_entries()
        if not entries:
            return None
        selected = next((entry for entry in entries if entry.key == current), None)
        selected = selected or next((entry for entry in entries if entry.primary), entries[0])
        monitor_map = MonitorMap(entries, "" if self.ctx.config.synced else selected.key)
        monitor_map.picked.connect(picked)
        identify = QPushButton("Bildschirme identifizieren", objectName="Secondary")
        identify.clicked.connect(lambda: self._identify_monitors(self._monitor_entries()))
        layout.add_full(monitor_map)
        layout.add_full(identify)
        layout.add_full(self._sync_switch())
        return selected

    def _sync_switch(self) -> QCheckBox:
        box = QCheckBox("Alle Bildschirme gleichzeitig einstellen")
        box.setChecked(self.ctx.config.synced)
        box.toggled.connect(lambda on: QTimer.singleShot(0, lambda: self._switch_mode("sync" if on else "separate")))
        return box

    def _refresh_monitor_pages(self) -> None:
        """Baut die drei Seiten neu auf; die Scroll-Position bleibt, nur die Einstellungen darunter wechseln."""
        for page, fill in ((self.taskbar_page, self._fill_taskbar_monitors),
                           (self.topbar_page, self._fill_topbar_monitors), (self.clock_page, self._fill_clock_monitors)):
            bar = page.verticalScrollBar()
            position = bar.value()
            fill()
            QTimer.singleShot(0, lambda b=bar, p=position: b.setValue(p))

    def _use_monitor(self, field: str, key: str) -> None:
        setattr(self, field, key)
        if self.ctx.config.synced:  # ein einzelner Bildschirm lässt sich nur einzeln einstellen
            self.ctx.config.set_monitor_mode("separate")
        # Verzögert: Die angeklickte Karte wird beim Neuaufbau ersetzt.
        QTimer.singleShot(0, self._refresh_monitor_pages)

    def _designer_group(self, layout: ColumnLayout, selected: MonitorEntry, title: str, designer: QWidget) -> None:
        """Leisten-Designer über die ganze Breite, wie der Uhr-Platz-Wähler."""
        scope = "alle Bildschirme" if self.ctx.config.synced else f"Bildschirm {selected.number}"
        box = QGroupBox(f"{title} · {scope}")
        inner = QVBoxLayout(box)
        inner.addWidget(designer)
        layout.add_full(box)

    def _top_designer(self, key: str) -> QWidget:
        """Module der Topbar in drei Reihen (links, Mitte, rechts): Klick an/aus, Ziehen auch zwischen den Reihen."""
        from ui.bar_designer import Item, ZoneDesigner
        from ui.topbar import MIDDLE, MIDDLE_LABEL, TOP_ITEMS, TOP_NEEDS, store_zones, top_zones
        state = self.ctx.config.monitor(key)

        def available(name: str) -> bool:
            return name == MIDDLE or name not in TOP_NEEDS or self.ctx.has_feature(TOP_NEEDS[name])

        def item(name: str) -> Item:
            if name == MIDDLE:
                return Item(MIDDLE, MIDDLE_LABEL[0], MIDDLE_LABEL[1], True, fixed=True)
            return Item(name, TOP_ITEMS[name][1], TOP_ITEMS[name][2], bool(state[TOP_ITEMS[name][0]]))
        zones = {zone: [item(name) for name in names if available(name)] for zone, names in top_zones(state).items()}
        designer = ZoneDesigner(zones, self.ctx.theme.mode == "dark")
        designer.toggled.connect(lambda name, on: self.ctx.config.set_monitor(key, TOP_ITEMS[name][0], on))

        def store(keys: dict) -> None:
            # was dieser PC nicht hat, steht nicht zur Wahl, behält aber seinen Bereich
            old = top_zones(self.ctx.config.monitor(key))
            shown = {name for names in keys.values() for name in names}
            store_zones(self.ctx.config, key, {zone: keys[zone] + [name for name in old[zone] if name not in shown]
                                               for zone in old})
        designer.rearranged.connect(store)
        self.top_designer = designer
        return designer

    def _top_modules(self, layout: ColumnLayout, selected: MonitorEntry) -> None:
        """An- und Ausschalter der neuen Module mit ihren Eingaben: eigener Text (je Bildschirm) und Ort fürs Wetter."""
        form = self._option_group(layout, selected, "Module")
        check, _combo, _spin = self._monitor_controls(form, selected.key)
        check("show_cpu", "CPU-Auslastung anzeigen")
        check("show_ram", "RAM-Auslastung anzeigen")
        check("show_top_text", "Eigenen Text anzeigen")
        text = QLineEdit(self.ctx.config.monitor(selected.key)["top_text"], placeholderText="z. B. ein Name oder eine Notiz")
        text.setMaxLength(80)
        text.editingFinished.connect(lambda: self.ctx.config.set_monitor(selected.key, "top_text", text.text().strip()))
        form.addRow("Eigener Text", text)
        check("show_weather", "Wetter anzeigen")
        form.addRow("Ort fürs Wetter", self._line("weather.city"))
        form.addRow(WeatherPlaceNote(self.ctx))

    def _dock_designer(self, key: str) -> QWidget:
        from ui.bar_designer import BarDesigner, Item
        from ui.taskbar import dock_order_of
        state = self.ctx.config.monitor(key)
        fields = {"start": ("show_start", "Home-Knopf", G.START), "search": ("show_search", "Suche", G.SEARCH),
                  "media": ("show_media", "Player", G.MUSIC), "nova": ("show_nova_button", "Nova", G.NOVA),
                  "shelf": ("show_shelf", "Ablage", "\uE7B8"),
                  "trash": ("show_recycle", "Papierkorb", "\uE74D"), "desktop": ("show_desktop", "Desktop anzeigen", G.DISPLAY)}
        items = []
        for name in dock_order_of(state.get("dock_order")):
            if name == "apps":
                items.append(Item("apps", "Deine Apps", "", True, fixed=True, wide=3))
            elif (name != "nova" or self.ctx.nova_enabled()) and (name != "shelf" or self.ctx.config.get("shelf.enabled")):
                field, label, glyph = fields[name]
                items.append(Item(name, label, glyph, bool(state.get(field, True))))
        designer = BarDesigner(items, self.ctx.theme.mode == "dark")
        designer.toggled.connect(lambda name, on: self.ctx.config.set_monitor(key, fields[name][0], on))

        def store(keys: list[str]) -> None:
            old = dock_order_of(self.ctx.config.monitor(key).get("dock_order"))
            self.ctx.config.set_monitor(key, "dock_order", dock_order_of(keys + [name for name in old if name not in keys]))
        designer.reordered.connect(store)
        self.dock_designer = designer
        return designer

    def _option_group(self, layout: ColumnLayout, selected: MonitorEntry, title: str):
        scope = "alle Bildschirme" if self.ctx.config.synced else f"Bildschirm {selected.number}"
        box = QGroupBox(f"{title} · {scope}")
        form = QFormLayout(box)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(8)
        layout.addWidget(box)
        return form

    @staticmethod
    def _host(page: Page) -> ColumnLayout:
        """Bereich auf einer Unterseite, den der Bildschirm-Wechsel neu füllt."""
        host = QWidget()
        ColumnLayout(host)
        page.box.add_full(host)
        return host.layout()

    @staticmethod
    def _clear(layout: ColumnLayout) -> None:
        while layout.count():
            widget = layout.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()

    def _topbar_pages(self) -> None:
        """Kategorie Topbar: oben Bildschirm-Karte, Theme und wo sie steht; darunter Kacheln zu den Unterseiten."""
        tabs = self.tabs
        icons, middle, quick = Page(), Page(), Page()
        self._topbar_hosts = self.topbar_monitors = MonitorHosts(
            {"top": self.topbar_page.top_layout(), "icons": self._host(icons), "middle": self._host(middle)})
        tabs.addTab(icons, "Module", G.DISPLAY, "Was links, in der Mitte und rechts steht, CPU, RAM, Wetter, eigener Text")
        tabs.addTab(middle, "Links und Mitte", G.WINDOWS, "Benutzername, Arbeitsflächen, Mitte, Höhe, Ausblenden")
        self._hardware_group(quick)
        form = quick.group("Schnelleinstellungen", full=True)
        form.addRow(self._check("brightness.enabled", "Helligkeit pro Bildschirm regeln"))
        quick.note("Der eingebaute Laptop-Bildschirm geht immer, externe Monitore über DDC/CI. Fehlt ein Monitor, "
                   "ist DDC/CI in seinem eigenen Menü oft ausgeschaltet.")
        tabs.addTab(quick, "Schnelleinstellungen", G.QUICK, "Helligkeit pro Bildschirm, nur Vorhandenes zeigen")
        self._fill_topbar_monitors()

    def _fill_topbar_monitors(self) -> None:
        hosts = self._topbar_hosts
        for name in ("icons", "middle"):
            self._clear(hosts[name])
        selected = self._monitor_picker(hosts["top"], self._topbar_monitor, self._pick_topbar_monitor)
        if selected is None:
            return
        self._topbar_monitor = selected.key
        self._screen_group(hosts["top"], selected, "topbar")
        self._designer_group(hosts["icons"], selected, "Module der Topbar", self._top_designer(selected.key))
        self._top_modules(hosts["icons"], selected)
        middle = self._option_group(hosts["middle"], selected, "Links und Mitte")
        check, combo, spin = self._monitor_controls(middle, selected.key)
        check("show_user", "Benutzername anzeigen")
        check("show_windows", "Menü am Benutzernamen")
        combo("user_click", "Klick auf den Benutzernamen", {
            "account": "Benutzer-Bereich (Konten, Sperren, Abmelden)", "windows": "Offene Fenster"})
        check("show_workspaces", "Arbeitsflächen anzeigen (ab zwei Desktops)")
        check("topbar_auto_hide", "Nur zeigen, wenn die Maus an den Rand kommt")
        combo("edge_level", "Empfindlichkeit am Rand", EDGE_LABELS)
        combo("center", "Mitte", {"title": "Aktiver Fenstertitel", "none": "Leer"})
        middle.addRow(QLabel("Steht die Uhr oben in der Mitte, hat sie dort Vorrang. Den Platz der Uhr wählst du im Tab „Uhr“.",
                           objectName="Muted", wordWrap=True))
        spin("topbar_height", "Höhe", 0, 72, "Wie im Theme")

    def _pick_topbar_monitor(self, key: str) -> None:
        self._use_monitor("_topbar_monitor", key)

    def _dock_tools_group(self, layout: ColumnLayout, selected: MonitorEntry) -> None:
        """Beta: Apps unten, Knöpfe in einer eigenen Leiste darüber."""
        form = self._option_group(layout, selected, "Beta · Symbolleiste über der Taskbar")
        _check, combo, _spin = self._monitor_controls(form, selected.key)
        combo("dock_tools", "Leiste über der Taskbar", TOOL_MODES)
        combo("dock_stack_order", "Mit der Uhr über der Mitte", STACK_ORDERS)
        config = self.ctx.config
        chosen = list(config.monitor(selected.key)["dock_tools_items"])
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        for item, label in TOOL_ITEMS.items():
            tick = QCheckBox(label)
            tick.setChecked(item in chosen)

            def toggled(on: bool, item=item) -> None:
                items = [i for i in config.monitor(selected.key)["dock_tools_items"] if i != item] + ([item] if on else [])
                config.set_monitor(selected.key, "dock_tools_items", items)

            tick.toggled.connect(toggled)
            row.addWidget(tick)
        row.addStretch(1)
        form.addRow("Darin", box)
        form.addRow(QLabel("Unten bleiben die Apps. Was hier abgehakt ist, steht in der Leiste darüber.", objectName="Muted",
                           wordWrap=True))

    def _search_updates(self) -> None:
        self.update_state.setText("Suche …")
        updates = self.ctx.updates
        try:
            updates.finished.disconnect(self._show_update_state)
        except (RuntimeError, TypeError):
            pass
        updates.finished.connect(self._show_update_state)
        updates.check(manual=True)

    def _show_update_state(self, result: str) -> None:
        self.update_state.setText({"neu": "Eine neue Version ist da.", "aktuell": "PopWin ist aktuell.",
                                   NO_RELEASE: "Kein Update gefunden."}.get(result, result))

    def _open_dev_menu(self) -> None:
        open_dev_menu(self.ctx)

    def _profiles_page(self) -> Page:
        page = Page()
        self.profile_page = ProfilePage(self.ctx, page, self._check)
        return page

    def _shortcuts_page(self) -> Page:
        page = Page()
        self.shortcut_page = ShortcutPage(self.ctx, page)
        self.hotkey_status = self.shortcut_page.launcher_status  # zeigt, welches Such-Kürzel Windows wirklich vergeben hat
        return page

    def show_shortcut_problems(self) -> None:
        if getattr(self, "shortcut_page", None) is not None:
            self.shortcut_page.show_problems()

    # --- Fenster-Regeln -------------------------------------------------------------
    def _window_rules_page(self) -> Page:
        page = self.window_rules_page = Page()
        form = page.group("Fenster-Regeln", full=True)
        form.addRow(self._check("window_rules.enabled", "Neue Fenster nach Regeln platzieren"))
        form.addRow(self._check("window_rules.remember", "Apps dort öffnen, wo sie zuletzt waren"))
        form.addRow(self._check("window_rules.keep_out_of_bars", "Neue Fenster nie halb unter Topbar oder Taskbar legen"))
        page.note("Gilt für jedes neue Hauptfenster einer App. Spiele und Videos im Vollbild fasst PopWin nie an. "
                  "Eine feste Regel geht immer vor dem zuletzt gemerkten Platz.")
        form = page.group("Feste Regeln", full=True)
        self.rule_list = QListWidget()
        self.rule_list.setFixedHeight(150)
        form.addRow(self.rule_list)
        self.rule_app = QComboBox()
        self.rule_app.setEditable(True)
        self.rule_app.lineEdit().setPlaceholderText("Programm, z. B. discord.exe")
        self.rule_title = QLineEdit(placeholderText="Nur wenn der Titel enthält (optional)")
        self.rule_monitor = QComboBox()
        self.rule_place = QComboBox()
        for place, entry in TILES.items():
            self.rule_place.addItem(entry[0], place)
        self.rule_place.addItem("Maximieren", MAXIMIZE)
        self.rule_place.addItem("Wo das Fenster gerade ist", "current")
        form.addRow("Programm", self.rule_app)
        form.addRow("Titel", self.rule_title)
        form.addRow("Bildschirm", self.rule_monitor)
        form.addRow("Platz", self.rule_place)
        row = QHBoxLayout()
        add = QPushButton("Regel hinzufügen", objectName="Primary")
        add.clicked.connect(self._add_window_rule)
        remove = QPushButton("Entfernen", objectName="Secondary")
        remove.clicked.connect(self._remove_window_rule)
        forget = QPushButton("Gemerkte Plätze vergessen", objectName="Secondary")
        forget.clicked.connect(lambda: self.ctx.config.set("window_rules.last", {}, record=False))
        for button in (add, remove, forget):
            row.addWidget(button)
        form.addRow(row)
        page.note("Schneller geht es per Rechtsklick auf eine App in der Taskbar: Fenster anordnen → Immer hier öffnen.")
        self._fill_window_rules()
        self.ctx.config.changed.connect(lambda key: key.startswith("window_rules.rules") and self._fill_window_rules())
        return page

    def _screens_numbered(self) -> list[tuple[str, str]]:
        numbers = win_api.monitor_numbers()
        result = []
        for screen in QGuiApplication.screens():
            number = numbers.get(native_rect(screen), 0)
            result.append((screen_key(screen), f"Bildschirm {number}" if number else screen.name()))
        return result

    def _fill_window_rules(self) -> None:
        names = dict(self._screens_numbered())
        places = {**{place: entry[0] for place, entry in TILES.items()}, MAXIMIZE: "Maximieren",
                  REMEMBERED: "Fester Platz"}
        self.rule_list.clear()
        for rule in self.ctx.config.get("window_rules.rules") or []:
            title = f" („{rule['title']}“)" if rule.get("title") else ""
            screen = names.get(rule.get("monitor", ""), i18n.translate("Bildschirm fehlt"))
            text = f"{rule.get('exe', '')}{title} → {screen} · {i18n.translate(places.get(rule.get('place'), rule.get('place', '')))}"
            self.rule_list.addItem(text)
        self.rule_monitor.clear()
        for key, name in self._screens_numbered():
            self.rule_monitor.addItem(name, key)

    def _fill_rule_apps(self) -> None:
        """Offene Programme zur Auswahl. Erst beim Öffnen der Seite: Beim Bau der Einstellungen gibt es sie noch nicht."""
        current = self.rule_app.currentText()
        self.rule_app.clear()
        seen = set()
        for window in self.ctx.windows():
            exe = os.path.basename(window.exe or "").lower()
            if exe and exe not in seen and not window.popwin_app:
                seen.add(exe)
                self.rule_app.addItem(exe, window.hwnd)
        self.rule_app.setEditText(current)

    def _add_window_rule(self) -> None:
        exe = self.rule_app.currentText().strip().lower()
        if not exe:
            return
        place = self.rule_place.currentData()
        if place == "current":
            hwnd = self.rule_app.currentData()
            rule = self.ctx.placer.rule_from_window(hwnd) if hwnd else None
            if rule is None:
                QMessageBox.information(self, "PopWin", "Dieses Programm hat gerade kein offenes Fenster.")
                return
        else:
            rule = {"exe": exe, "monitor": self.rule_monitor.currentData() or "", "place": place, "enabled": True}
        rule["exe"] = exe
        rule["title"] = self.rule_title.text().strip()
        rules = [existing for existing in (self.ctx.config.get("window_rules.rules") or [])
                 if not (existing.get("exe") == exe and existing.get("title", "") == rule["title"])]
        self.ctx.config.set("window_rules.rules", rules + [rule])
        self.rule_title.clear()

    def _fill_live_games(self) -> None:
        self.game_list.clear()
        for exe, mode in sorted((self.ctx.config.get("live_view.games") or {}).items()):
            self.game_list.addItem(f"{exe} → {i18n.translate(GAME_INPUT_NAMES.get(mode, mode))}")

    def _fill_live_game_apps(self) -> None:
        current = self.game_app.currentText()
        self.game_app.clear()
        seen = set()
        for window in self.ctx.windows():
            exe = os.path.basename(window.exe or "").lower()
            if exe and exe not in seen and not window.popwin_app:
                seen.add(exe)
                self.game_app.addItem(exe)
        self.game_app.setEditText(current)

    def _add_live_game(self) -> None:
        exe = os.path.basename(self.game_app.currentText().strip()).lower()
        if not exe:
            return
        games = dict(self.ctx.config.get("live_view.games") or {})
        games[exe] = self.game_mode.currentData()
        self.ctx.config.set("live_view.games", games)
        self.game_app.setEditText("")

    def _remove_live_game(self) -> None:
        row = self.game_list.currentRow()
        games = dict(self.ctx.config.get("live_view.games") or {})
        names = sorted(games)
        if 0 <= row < len(names):
            del games[names[row]]
            self.ctx.config.set("live_view.games", games)

    def _remove_window_rule(self) -> None:
        row = self.rule_list.currentRow()
        rules = list(self.ctx.config.get("window_rules.rules") or [])
        if 0 <= row < len(rules):
            del rules[row]
            self.ctx.config.set("window_rules.rules", rules)

    def _clock_page(self) -> Page:
        page = self.clock_page = Page()
        form = page.group("Kalender", full=True)
        form.addRow(self._check("calendar.enabled", "Klick auf die Uhr öffnet den Kalender"))
        form.addRow(self._check("calendar.appointments", "Termine aus dem Windows-Kalender anzeigen"))
        form.addRow("Feiertage", self._combo("calendar.state", {"": "Nur bundesweite Feiertage",
                                                                **{key: name for key, name in holidays.STATES.items()}}))
        page.note("Die Termine liest PopWin nur auf diesem PC aus dem Windows-Kalender, dazu gehören in Windows eingebundene "
                  "Outlook-, Google- und Microsoft-Konten. Beim ersten Mal fragt Windows nach der Erlaubnis.")
        self.clock_monitors = QWidget()
        ColumnLayout(self.clock_monitors)
        page.box.add_full(self.clock_monitors)
        self._fill_clock_monitors()
        return page

    def _fill_clock_monitors(self) -> None:
        """Ein Platz pro Bildschirm: Die Uhrzeit soll man nie zweimal lesen."""
        layout = self.clock_monitors.layout()
        selected = self._monitor_picker(layout, self._clock_monitor, lambda key: self._use_monitor("_clock_monitor", key))
        if selected is None:
            return
        self._clock_monitor = selected.key
        config = self.ctx.config
        form = self._option_group(layout, selected, "Wo steht die Uhr?")
        profile = config.monitor(selected.key)
        picker = PlacePicker(profile["clock_place"], stack_order=profile["dock_stack_order"],
                             show_stack=profile["dock_tools"] != "off")
        form.addRow(picker)
        place = QComboBox()
        for value, text in PLACES.items():
            place.addItem(text, value)
        place.setCurrentIndex(max(0, place.findData(picker.current)))
        order = QComboBox()
        for value, text in STACK_ORDERS.items():
            order.addItem(text, value)
        order.setCurrentIndex(max(0, order.findData(picker.stack_order)))

        def choose(value: str) -> None:
            picker.current = value
            picker.update()
            place.blockSignals(True)
            place.setCurrentIndex(max(0, place.findData(value)))
            place.blockSignals(False)
            order.setEnabled(value == "dock_center")
            config.set_monitor(selected.key, "clock_place", value)

        def stack(value: str) -> None:
            picker.stack_order = value
            picker.update()
            order.blockSignals(True)
            order.setCurrentIndex(max(0, order.findData(value)))
            order.blockSignals(False)
            config.set_monitor(selected.key, "dock_stack_order", value)

        picker.picked.connect(choose)
        picker.stack_changed.connect(stack)
        place.currentIndexChanged.connect(lambda _i: choose(place.currentData()))
        order.currentIndexChanged.connect(lambda _i: stack(order.currentData()))
        order.setEnabled(picker.current == "dock_center")
        form.addRow("Platz", place)
        form.addRow("Mit der Symbolleiste", order)
        form.addRow(QLabel("Klick auf einen Platz im Bild. Uhrzeit und Datum stehen dann nur noch dort.", objectName="Muted",
                           wordWrap=True))
        check, combo, _spin = self._monitor_controls(self._option_group(layout, selected, "Aussehen"), selected.key)
        combo("clock_style", "Inhalt", {"both": "Uhrzeit und Datum", "time": "Nur Uhrzeit", "date": "Nur Datum"})
        combo("clock_lines", "Anordnung", {"two": "Zwei Zeilen", "one": "Eine Zeile"})
        check("clock_seconds", "Sekunden anzeigen")

    def _taskbar_options(self, hosts: dict, selected: MonitorEntry) -> None:
        layout = hosts["buttons"]

        def group(title: str, place: str = "buttons"):
            return self._monitor_controls(self._option_group(hosts[place], selected, title), selected.key)

        self._dock_tools_group(hosts["tools"], selected)
        if is_dev():
            group_label = dev_label("dock_group")
            beside_label = dev_label("dock_beside_home")
            if group_label and beside_label:
                dev_form = self._option_group(layout, selected, group_label)
                dev_check, _combo, _spin = self._monitor_controls(dev_form, selected.key)
                dev_check("dev_claude_button", beside_label)

        check, combo, spin = group("Elemente")
        if is_dev():
            show_label = dev_label("dock_show")
            if show_label:
                check("dev_claude_button", show_label)
        check("show_start", "Home-Knopf anzeigen")
        combo("start_style", "Symbol des Home-Knopfs", {
            "home": "Haus", "windows": "Windows-Logo", "logo": "PopWin-Logo"})
        check("show_search", "Suche anzeigen")
        combo("search_style", "Aussehen der Suche", {
            "icon": "Nur Lupe", "pill": "Kleine Pille", "field": "Suchfeld", "wide": "Breites Suchfeld"})
        check("show_media", "Player anzeigen")
        combo("media_style", "Aussehen des Players", {
            "oneui_pill": "One UI: Pille mit Titel", "oneui_slim": "One UI: nur Cover",
            "full": "Klassisch: Cover, Titel und Knöpfe", "compact": "Klassisch: Titel und Knöpfe",
            "controls": "Klassisch: nur Knöpfe", "cover": "Klassisch: Cover und Play"})
        spin("media_width", "Breite des Players", 140, 480)
        check("show_recycle", "Papierkorb anzeigen")
        check("show_nova_button", "Nova-Knopf anzeigen")
        check("show_desktop", "Knopf „Desktop anzeigen“")

        check, combo, spin = group("Apps", "apps")
        spin("icon_size", "Icon-Größe", 16, 64)
        spin("icon_spacing", "Abstand zwischen den Icons", 0, 40)
        combo("task_indicator", "Anzeige für offene Apps", {
            "bar": "Strich", "dot": "Punkt", "none": "Keine"})
        check("task_labels", "App-Namen neben den Icons")
        check("task_counts", "Anzahl offener Fenster am Icon")
        check("task_badges", "Rote Zahl für neue Mitteilungen am Icon")
        check("task_title_badges", "Rote Zahl auch aus dem Fenstertitel, z. B. „(3) Discord“")
        check("task_progress", "Fortschritt am Icon (aus der Windows-Taskleiste, nur Windows 11)")

        position_form = self._option_group(hosts["position"], selected, "Position, Größe und Verhalten")
        check, combo, spin = self._monitor_controls(position_form, selected.key)
        # --- [Antigravity Start: Sidebar Support (links/rechts)] ---
        from ui import sidebar
        combo("taskbar_position", "Taskbar-Position", sidebar.taskbar_positions())
        # --- [Antigravity Ende: Sidebar Support] ---
        self._dock_kind_rows(position_form, selected.key)
        combo("dock_align", "Ausrichtung", {"left": "Links", "center": "Mitte", "right": "Rechts"})
        spin("dock_height", "Höhe", 0, 96, "Wie im Theme")
        check("auto_hide", "Nur zeigen, wenn die Maus an den Rand kommt")
        combo("edge_level", "Empfindlichkeit am Rand", EDGE_LABELS)
        check("reserve_space", "Platz freihalten (sonst gehen Fenster bis zum Rand)")

    def _dock_kind_rows(self, form: QFormLayout, key: str) -> None:
        """Breite der Taskbar als eine Auswahl (ganze Breite, nur Icons, schwebend); der Abstand zum Rand nur, wenn
        sie schwebt."""
        from ui.taskbar import DOCK_KINDS, dock_kind, dock_kind_fields
        config = self.ctx.config
        kinds = QComboBox()
        for value, text in DOCK_KINDS.items():
            kinds.addItem(text, value)
        kinds.setCurrentIndex(max(0, kinds.findData(dock_kind(config.monitor(key)))))
        gap = QSpinBox()
        gap.setRange(0, 40)
        gap.setSuffix(" px")
        gap.setValue(config.monitor(key)["dock_gap"])
        gap.valueChanged.connect(lambda value: config.set_monitor(key, "dock_gap", value))
        gap_row = self._resettable(gap, lambda: gap.setValue(MONITOR_DEFAULTS["dock_gap"]))

        def picked(_index: int) -> None:
            for field, value in dock_kind_fields(kinds.currentData()).items():
                config.set_monitor(key, field, value)
            form.setRowVisible(gap_row, kinds.currentData() == "float")

        kinds.currentIndexChanged.connect(picked)
        form.addRow("Breite", self._resettable(kinds, lambda: kinds.setCurrentIndex(max(0, kinds.findData(dock_kind(
            {"dock_style": MONITOR_DEFAULTS["dock_style"], "dock_floating": MONITOR_DEFAULTS["dock_floating"]}))))))
        form.addRow("Abstand des schwebenden Docks zum Rand", gap_row)
        form.setRowVisible(gap_row, kinds.currentData() == "float")

    def _pick_taskbar_monitor(self, key: str) -> None:
        self._use_monitor("_taskbar_monitor", key)

    def _pick_monitor(self, key: str) -> None:
        self._use_monitor("_monitor_key", key)

    def _identify_monitors(self, entries: list[MonitorEntry]) -> None:
        by_key = {screen_key(screen): screen for screen in self.ctx.monitors.screens()}
        self._monitor_numbers.show([(entry.number, by_key[entry.key].geometry())
                                    for entry in entries if entry.key in by_key])

    def _bar_group(self, page: Page, kind: str, label: str) -> None:
        self._bar_choice(page.group(f"{label} anzeigen auf"), kind)

    def _bar_choice(self, form: QFormLayout, kind: str) -> None:
        """Wählt, auf welchen Monitoren eine Leiste erscheint."""
        config = self.ctx.config
        choice = config.data["bar_screens"][kind]
        where = QComboBox()
        for value, text in (("all", "Allen Monitoren"), ("primary", "Nur dem Hauptmonitor"),
                            ("custom", "Ausgewählten Monitoren")):
            where.addItem(text, value)
        where.setCurrentIndex(where.findData(choice["mode"]))

        def on_mode(_index: int) -> None:
            mode = where.currentData()
            # Beim ersten Wechsel auf "Ausgewählt" startet die Auswahl mit dem Hauptmonitor.
            primary = [screen_key(s) for s in self.ctx.monitors.screens() if self.ctx.monitors.is_primary(s)]
            config.set_bar_screens(kind, mode, config.data["bar_screens"][kind]["screens"] or primary)
            QTimer.singleShot(0, self._fill_monitors)

        where.currentIndexChanged.connect(on_mode)
        form.addRow(where)
        if choice["mode"] != "custom":
            return
        for screen in self.ctx.monitors.screens():
            key = screen_key(screen)
            box = QCheckBox(screen.name() + (" (Hauptmonitor)" if self.ctx.monitors.is_primary(screen) else ""))
            box.setChecked(key in choice["screens"])

            def on_toggle(checked: bool, key: str = key) -> None:
                current = [k for k in config.data["bar_screens"][kind]["screens"] if k != key]
                config.set_bar_screens(kind, "custom", current + [key] if checked else current)

            box.toggled.connect(on_toggle)
            form.addRow(box)

    def _switch_mode(self, mode: str) -> None:
        self.ctx.config.set_monitor_mode(mode)
        self._refresh_monitor_pages()

    def _copy_to_all(self, key: str) -> None:
        keys = [screen_key(s) for s in self.ctx.monitors.screens()]
        self.ctx.config.copy_profile_to_all(key, keys)
        self._fill_monitors()

    def _monitor_controls(self, form: QFormLayout, key: str | None):
        """Eingaben für ein Monitor-Profil: (Haken, Auswahl, Zahl)."""
        config = self.ctx.config
        state = config.monitor(key)

        def check(field: str, label: str) -> None:
            box = QCheckBox(label)
            box.setChecked(state[field])
            box.toggled.connect(lambda value: config.set_monitor(key, field, value))
            form.addRow(box)

        def combo(field: str, label: str, options: dict[str, str]) -> None:
            box = QComboBox()
            for value, text in options.items():
                box.addItem(text, value)
            box.setCurrentIndex(max(0, box.findData(state[field])))
            box.currentIndexChanged.connect(lambda _i: config.set_monitor(key, field, box.currentData()))
            form.addRow(label, self._resettable(box, lambda: box.setCurrentIndex(
                max(0, box.findData(MONITOR_DEFAULTS[field])))))

        def spin(field: str, label: str, low: int, high: int, zero_text: str = "") -> None:
            box = QSpinBox()
            box.setRange(low, high)
            box.setSuffix(" px")
            box.setSpecialValueText(zero_text)
            box.setValue(state[field])
            box.valueChanged.connect(lambda value: config.set_monitor(key, field, value))
            form.addRow(label, self._resettable(box, lambda: box.setValue(MONITOR_DEFAULTS[field])))

        return check, combo, spin

    def _profile_group(self, page: Page, title: str, key: str | None) -> None:
        """Einstellungen eines Monitors; key=None bearbeitet das gemeinsame Profil. Die Taskbar hat ihre eigene Seite."""
        form = page.group(title)
        _check, combo, _spin = self._monitor_controls(form, key)
        positions = {"top": "Oben", "bottom": "Unten"}
        combo("theme", "Theme", {"": "Wie das Haupt-Theme", **self.ctx.theme.all_themes()})
        combo("topbar_position", "Topbar-Position", positions)
        # --- [Antigravity Start: Sidebar Support (links/rechts)] ---
        from ui import sidebar
        combo("taskbar_position", "Taskbar-Position", sidebar.taskbar_positions())
        # --- [Antigravity Ende: Sidebar Support] ---
        if key is not None:
            copy = QPushButton("Auf alle Monitore übertragen", objectName="Secondary")
            copy.clicked.connect(lambda: self._copy_to_all(key))
            form.addRow(copy)

    def _display_page(self) -> Page:
        page = Page()
        form = page.group("Skalierung", full=True)
        low, high = config_manager.UI_SCALE_RANGE
        row = self._spin("ui_scale", low, high, " %")
        for spin in row.findChildren(QSpinBox) or ([row] if isinstance(row, QSpinBox) else []):
            spin.setSingleStep(5)
        form.addRow("Größe der Oberfläche", row)
        restart = QPushButton("PopWin jetzt neu starten", objectName="Secondary")
        restart.clicked.connect(lambda: getattr(self.ctx, "restart_ui", lambda: None)())
        form.addRow(restart)
        page.note("Macht alle Fenster und Leisten von PopWin gleichmäßig größer oder kleiner, zusätzlich zur Skalierung "
                  "von Windows. 100 % = normal. Wirkt nach einem Neustart von PopWin.")
        return page

    def _audio_page(self) -> Page:
        page = Page()
        form = page.group("Ausgabegerät", full=True)
        self.audio_outputs = AudioOutputs(6)
        form.addRow(self.audio_outputs)
        self.audio_outputs.refresh()
        form = page.group("Lautstärke der Apps", full=True)
        form.addRow(AudioMixer(self.ctx))
        page.note("Windows merkt sich die Lautstärke jeder App. Der Balken zeigt, was die App gerade abspielt.")
        return page

    def _wallpaper_page(self) -> Page:
        page = Page()
        form = page.group("Wallpaper Engine", full=True)
        self.engine_status = page.text("Wird erkannt …")
        form.addRow(self.engine_status)
        self.ctx.status.updated.connect(self._show_engine)
        form.addRow("Verwenden", self._combo("wallpaper.source", {
            wallpapers.AUTO: "Automatisch erkennen", wallpapers.ENGINE: "Wallpaper Engine nutzen",
            wallpapers.OWN: "Hintergrund von PopWin zeigen"}))
        page.note("Für beste Ergebnisse: In Wallpaper Engine unter Einstellungen → Leistung bei "
                  "<b>Andere Anwendung im Vordergrund</b> auf <b>Weiter ausführen</b> stellen, damit das "
                  "Hintergrundbild neben den Leisten nicht anhält. Unter Einstellungen → Allgemein "
                  "<b>Mit Windows starten</b> aktivieren.")
        form = page.group("Animierter Hintergrund von PopWin", full=True)
        form.addRow(self._check("wallpaper.enabled", "Animierten Hintergrund abspielen"))
        form.addRow("Bildschirme", self._combo("wallpaper.screens", {"all": "Alle Bildschirme", "primary": "Nur dem Hauptmonitor"}))
        form.addRow(self._check("wallpaper.pause_covered", "Pausieren, wenn Fenster den Desktop verdecken"))
        form.addRow(self._check("wallpaper.pause_on_battery", "Im Akkubetrieb pausieren"))
        form.addRow("Hintergrund wechseln", self._combo("wallpaper.rotate_minutes", {
            0: "Nie", 5: "Alle 5 Minuten", 15: "Alle 15 Minuten", 30: "Alle 30 Minuten", 60: "Jede Stunde", 180: "Alle 3 Stunden"}))
        form.addRow(self._check("wallpaper.rotate_shuffle", "In zufälliger Reihenfolge wechseln"))
        self.wall_list = QListWidget()
        self.wall_list.setFixedHeight(170)
        self.wall_list.itemClicked.connect(self._pick_wallpaper)
        form.addRow(self.wall_list)
        row = QHBoxLayout()
        add = QPushButton("Datei hinzufügen", objectName="Secondary")
        add.clicked.connect(self._add_wallpaper)
        remove = QPushButton("Löschen", objectName="Secondary")
        remove.clicked.connect(self._remove_wallpaper)
        row.addWidget(add)
        row.addWidget(remove)
        form.addRow(row)
        form = page.group("Hintergründe laden", full=True)
        self.wall_url = QLineEdit(placeholderText="Direkter Link zu einer MP4-, WebM- oder GIF-Datei")
        fetch = QPushButton("Laden", objectName="Primary")
        fetch.clicked.connect(self._download_wallpaper)
        row = QHBoxLayout()
        row.addWidget(self.wall_url, 1)
        row.addWidget(fetch)
        form.addRow(row)
        self.wall_note = page.text("")
        form.addRow(self.wall_note)
        row = QHBoxLayout()
        for name, url in wallpapers.FREE_SOURCES.items():
            source = QPushButton(f"Freie Videos auf {name}", objectName="Secondary")
            source.clicked.connect(lambda _=False, u=url: win_api.shell_open(u))
            row.addWidget(source)
        form.addRow(row)
        page.note("Geladene Videos fügst du über „Datei hinzufügen“ ein. Achte bei fremden Videos auf die Nutzungsrechte. "
                  "Läuft Wallpaper Engine, pausiert PopWin seinen Hintergrund, bei Vollbild-Spielen ebenso.")
        form = page.group("Winter und Silvester", full=True)
        form.addRow(self._check("season.enabled", "Winter und Silvester zeigen"))
        form.addRow(self._check("season.snow", "Schnee auf dem Desktop (Dezember bis Februar)"))
        form.addRow("Wie viel Schnee", self._combo("season.amount", {"wenig": "Wenig", "normal": "Normal", "viel": "Viel"}))
        form.addRow(self._check("season.fireworks", "Feuerwerk an Silvester um Mitternacht"))
        preview = QPushButton("Kurz ansehen", objectName="Secondary")
        preview.clicked.connect(lambda: self.ctx.season.preview())
        form.addRow(preview)
        form.addRow(page.text("Der Schnee liegt hinter deinen Fenstern, das Feuerwerk drei Minuten lang davor. Klicks gehen immer "
                              "durch. Im Vollbild ist beides aus, im Akkubetrieb und hinter maximierten Fenstern ruht der Schnee."))
        self._fill_wallpapers()
        return page

    def _show_engine(self, state: dict) -> None:
        self.engine_status.setText({wallpapers.RUNNING: "Wallpaper Engine läuft gerade. Der Hintergrund von PopWin bleibt solange aus.",
                                    wallpapers.INSTALLED: "Wallpaper Engine ist installiert, läuft aber nicht.",
                                    wallpapers.MISSING: "Wallpaper Engine wurde nicht gefunden. PopWin prüft das laufend, du musst nichts neu starten."}
                                   .get(state["wallpaper_engine"], "Wird erkannt …"))

    def _fill_wallpapers(self) -> None:
        self.wall_list.clear()
        current = self.ctx.config.get("wallpaper.file")
        entries = [(wallpapers.PRESET_PREFIX + key, name) for key, name in wallpapers.PRESETS.items()]
        for choice, name in entries + [(str(path), path.name) for path in wallpapers.library()]:
            item = QListWidgetItem(("✓  " if choice == current else "     ") + i18n.translate(name))
            item.setData(Qt.ItemDataRole.UserRole, choice)
            self.wall_list.addItem(item)

    def _pick_wallpaper(self, item: QListWidgetItem) -> None:
        """Eine Wahl soll etwas bewirken: Sie schaltet den Hintergrund ein. Wallpaper Engine beendet nur, wer zustimmt."""
        config = self.ctx.config
        config.set("wallpaper.file", item.data(Qt.ItemDataRole.UserRole))
        config.set("wallpaper.enabled", True)
        self._fill_wallpapers()
        if (self.ctx.status.state.get("wallpaper_engine") == wallpapers.RUNNING and config.get("wallpaper.source") == wallpapers.AUTO
                and QMessageBox.question(self, "PopWin", "Wallpaper Engine läuft gerade und liegt über diesem Hintergrund. Wallpaper Engine beenden und den Hintergrund von PopWin zeigen?") == QMessageBox.StandardButton.Yes):
            config.set("wallpaper.source", wallpapers.OWN)
            self.ctx.wallpaper.close_engine()

    def _add_wallpaper(self) -> None:
        for file in pick_files(self, "Hintergrund wählen", "Videos und GIFs (*.mp4 *.webm *.mkv *.mov *.m4v *.gif)")[:1]:
            try:
                self.ctx.config.set("wallpaper.file", str(wallpapers.add_file(file)))
            except (OSError, ValueError) as exc:
                self.wall_note.setText(str(exc))
            self._fill_wallpapers()

    def _remove_wallpaper(self) -> None:
        item = self.wall_list.currentItem()
        choice = item.data(Qt.ItemDataRole.UserRole) if item else ""
        if choice and not choice.startswith(wallpapers.PRESET_PREFIX):  # Presets gehören zum Programm
            Path(choice).unlink(missing_ok=True)
            if self.ctx.config.get("wallpaper.file") == choice:
                self.ctx.config.set("wallpaper.file", "")
            self._fill_wallpapers()

    def _download_wallpaper(self) -> None:
        url = self.wall_url.text().strip()
        if not url or getattr(self, "wall_job", None) is not None:
            return
        self.wall_job = wallpapers.WallpaperDownload(url, self)
        self.wall_job.progress.connect(lambda value: self.wall_note.setText(f"Lädt: {value} %"))
        self.wall_job.finished_with.connect(self._wallpaper_loaded)
        self.wall_note.setText("Lädt …")
        self.wall_job.start()

    def _wallpaper_loaded(self, file: str, error: str) -> None:
        self.wall_job = None
        self.wall_note.setText(f"Das hat nicht geklappt: {error}" if error else "Fertig. Der Hintergrund steht in der Liste.")
        if file:
            self.ctx.config.set("wallpaper.file", file)
            self.wall_url.clear()
            self._fill_wallpapers()

    def _network_page(self) -> Page:
        page = Page()
        form = page.group("Speedtest", full=True)
        form.addRow(NetworkStats(self.ctx))
        page.note("Der Test lädt bis zu 50 MB von Cloudflare und sendet 8 MB dorthin. Die Ergebnisse bleiben auf diesem PC.")
        return page

    # --- Diagnose ---------------------------------------------------------------------
    def _diagnostics_page(self) -> Page:
        page = self.diagnostics_page = Page()
        form = page.group("Fehler und Warnungen", full=True)
        form.addRow(self._check("diagnostics.hints", "Bei Fehlern einen kurzen Hinweis zeigen"))
        self.problem_list = QListWidget()
        self.problem_list.setFixedHeight(190)
        self.problem_list.setWordWrap(True)
        form.addRow(self.problem_list)
        page.note("Oben stehen die Meldungen dieser Sitzung, darunter die der letzten. Ein Doppelklick kopiert eine Meldung.")
        self.problem_list.itemDoubleClicked.connect(lambda item: QGuiApplication.clipboard().setText(item.toolTip()))
        guard = page.group("Selbstschutz", full=True)
        guard.addRow(self._check("diagnostics.guard", "Funktionen pausieren, die immer wieder Ärger machen"))
        self.guard_rows = QVBoxLayout()
        guard.addRow(self.guard_rows)
        guard.addRow(page.text("Pausiert wird nach fünf Fehlern oder drei langen Hängern in fünf Minuten oder nach zwei Abstürzen in "
                               "derselben Funktion. Nach einem Update versucht PopWin es von selbst wieder."))
        form = page.group("Hänger der Oberfläche", full=True)
        form.addRow(self._check("diagnostics.freeze_watch", "Hänger erkennen (wirkt nach einem Neustart)"))
        self.freeze_list = QListWidget()
        self.freeze_list.setFixedHeight(130)
        self.freeze_list.setWordWrap(True)
        form.addRow(self.freeze_list)
        copy_freezes = QPushButton("Kopieren", objectName="Secondary")
        copy_freezes.clicked.connect(lambda: QGuiApplication.clipboard().setText(
            "\n".join(self.freeze_list.item(i).text() for i in range(self.freeze_list.count()))))
        form.addRow(copy_freezes)
        page.note("Wo PopWin kurz hängt, kommen Tasten und Klicks verzögert an. Die Liste zeigt die Stellen im Code, "
                  "die am meisten Zeit kosten. Mit „Kopieren“ kannst du sie weitergeben.")
        form = page.group("Last von PopWin", full=True)
        self.load_list = QListWidget()
        self.load_list.setFixedHeight(130)
        form.addRow(self.load_list)
        form = page.group("System", full=True)
        self.system_label = QLabel(objectName="Muted", wordWrap=True)
        self.system_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow(self.system_label)
        row = QHBoxLayout()
        export = QPushButton("Log exportieren (bereinigt) …", objectName="Primary")
        export.clicked.connect(self._export_diagnostics)
        folder = QPushButton("Log-Ordner öffnen", objectName="Secondary")
        folder.clicked.connect(lambda: win_api.shell_open(str(LOG_DIR)))
        refresh = QPushButton("Aktualisieren", objectName="Secondary")
        refresh.clicked.connect(self._fill_diagnostics)
        report = QPushButton("Problem melden", objectName="Primary")
        report.clicked.connect(lambda: self.ctx.open_report())
        export.setObjectName("Secondary")
        for button in (report, export, folder, refresh):
            row.addWidget(button)
        form.addRow(row)
        page.note("Beim Export ersetzt PopWin deinen Benutzernamen, Pfade in deinem Benutzerordner und E-Mail-Adressen durch "
                  "Platzhalter. Schlüssel, Notizen und Nova-Verbindungen sind nie dabei.")
        self._load_reader = diagnostics.LoadReader(self)
        self._load_reader.ready.connect(self._show_load)
        self._load_timer = QTimer(self, interval=2000)
        self._load_timer.timeout.connect(self._fill_load)
        return page

    def _diagnostic_info(self) -> dict:
        screens = [(screen.name(), screen.size().width(), screen.size().height(), screen.devicePixelRatio())
                   for screen in QGuiApplication.screens()]
        return diagnostics.system_info(VERSION, screens, is_dev())

    def _fill_guard(self) -> None:
        while self.guard_rows.count():
            old = self.guard_rows.takeAt(0).widget()
            if old is not None:
                old.hide()
                old.deleteLater()
        guard = getattr(self.ctx, "guard", None)
        paused = guard.paused_features() if guard is not None else []
        if not paused:
            self.guard_rows.addWidget(QLabel("Gerade ist nichts pausiert.", objectName="Muted"))
        for feature in paused:
            host = QWidget()
            row = QHBoxLayout(host)
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(QLabel(feature.label), 1)
            again = QPushButton("Wieder an", objectName="Secondary")
            again.clicked.connect(lambda _=False, path=feature.path: (guard.resume(path), QTimer.singleShot(0, self._fill_guard)))
            row.addWidget(again)
            self.guard_rows.addWidget(host)

    def _fill_diagnostics(self) -> None:
        self._fill_guard()
        self.problem_list.clear()
        hub = getattr(self.ctx, "diagnostics", None)
        now = list(hub.records) if hub is not None else []
        before = diagnostics.last_session_problems(LOG_DIR)
        for title, entries in (("Diese Sitzung", now), ("Letzte Sitzung", before)):
            header = QListWidgetItem(i18n.translate(title) + f" · {len(entries)}")
            header.setFlags(Qt.ItemFlag.NoItemFlags)
            self.problem_list.addItem(header)
            for entry in reversed(entries[-60:]):
                text = diagnostics.format_entry(entry)
                item = QListWidgetItem(text.splitlines()[0][:180])
                item.setToolTip(diagnostics.sanitize(text))
                self.problem_list.addItem(item)
        self.freeze_list.clear()
        watch = getattr(self.ctx, "freeze_watch", None)
        lines = watch.report() if watch is not None else []
        self.freeze_list.addItems(lines or [i18n.translate("Keine Hänger bemerkt.")])
        info = self._diagnostic_info()
        self.system_label.setText("\n".join(f"{key}: {', '.join(value) if isinstance(value, list) else value}"
                                             for key, value in info.items()))
        self._fill_load()

    def _fill_load(self) -> None:
        """RAM und CPU der PopWin-Prozesse; gelesen wird im Hintergrund (diagnostics.LoadReader)."""
        if not self.diagnostics_page.isVisible():
            self._load_timer.stop()
            return
        self._load_timer.start()
        if not self.isMinimized() and not getattr(self.ctx, "_game_focused", False):
            self._load_reader.request()

    def _show_load(self, rows: list) -> None:
        self.load_list.clear()
        for part, memory, cpu in rows:
            self.load_list.addItem(f"{part}: {memory:.0f} MB · CPU {cpu:.0f} %")
        if not rows:
            self.load_list.addItem(i18n.translate("Keine PopWin-Prozesse gefunden"))

    def _export_diagnostics(self) -> None:
        target, _filter = QFileDialog.getSaveFileName(self, i18n.translate("Log exportieren"),
                                                      str(Path.home() / "Desktop" / diagnostics.default_export_name()),
                                                      "ZIP (*.zip)")
        if not target:
            return
        try:
            diagnostics.export_zip(Path(target), LOG_DIR, self._diagnostic_info(), config_manager.shareable(self.ctx.config.data))
        except OSError as exc:
            QMessageBox.warning(self, "PopWin", f"{i18n.translate('Export nicht möglich')}: {exc}")
            return
        win_api.shell_open("explorer.exe", f'/select,"{target}"')

    def _fps_overlay_page(self) -> Page:
        from ui.fps_overlay import CORNERS, VALUES, WHEN, PresentMonPanel
        page = Page()
        form = page.group("FPS- und Leistungs-Overlay", full=True)
        form.addRow(self._check("fps_overlay.enabled", "Overlay einschalten"))
        form.addRow("Zeigen", self._combo("fps_overlay.when", WHEN))
        form.addRow("Ecke", self._combo("fps_overlay.corner", CORNERS))
        form.addRow("Größe", self._spin("fps_overlay.size", 60, 250, " %"))
        form.addRow("Deckkraft des Hintergrunds", self._spin("fps_overlay.opacity", 0, 100, " %"))
        page.note("Das Overlay nimmt nie den Fokus und lässt Klicks durch, das Spiel bleibt im Vollbild. Ein- und "
                  "ausschalten geht auch per Tastenkürzel: unter Tastenkürzel „FPS-Overlay an/aus“ belegen.")
        form = page.group("Werte")
        for key, label in VALUES.items():
            form.addRow(self._check(f"fps_overlay.values.{key}", label))
        page.note("Temperaturen zeigt das Overlay nicht, dafür hat PopWin keine Quelle.")
        form = page.group("FPS-Messung (PresentMon)")
        form.addRow(PresentMonPanel(self.ctx))
        page.note("Die FPS misst Intels kostenloses PresentMon (MIT-Lizenz), PopWin liefert es mit. Windows erlaubt "
                  "das Messen nur Administratoren und der Gruppe „Leistungsprotokollbenutzer“. „Einmal freigeben“ nimmt "
                  "dein Konto dort auf. Ohne Freigabe zeigt das Overlay alle Werte außer den FPS.")
        return page

    def _performance_page(self) -> Page:
        page = Page()
        form = page.group("Leistung", full=True)
        form.addRow("Stufe", self._combo("performance.level", {
            "saver": "Sparsam: keine Animationen, seltener nachsehen",
            "balanced": "Ausgewogen (empfohlen)",
            "beautiful": "Schön: alle Effekte"}))
        form.addRow(self._check("performance.game_mode", "Spielmodus: Leisten ruhen, solange ein Vollbild-Spiel läuft"))
        form.addRow(self._check("performance.overload_hint",
                                "Hinweis, wenn CPU oder Arbeitsspeicher länger als 30 Sekunden über 90 % liegen"))
        check = QPushButton("Leistung jetzt prüfen …", objectName="Secondary")
        check.clicked.connect(lambda: getattr(self.ctx, "open_perf_check", lambda: None)())
        form.addRow(check)
        page.note("Den Unschärfe-Effekt (Blur) rechnet schon jetzt die Grafikkarte. Den Rest zeichnet Windows immer mit dem "
                  "Prozessor, darum spart „Sparsam“ am meisten.")
        form = page.group("Windows entlasten", full=True)
        for candidate in CANDIDATES:
            box = self._check(f"windows_trim.{candidate.key}", candidate.label)
            box.setToolTip(candidate.hint)
            form.addRow(box)
            form.addRow(QLabel(candidate.hint, objectName="Muted", wordWrap=True))
        page.note("Solange PopWin läuft, beendet es die angehakten Windows-Programme, sobald sie auftauchen. "
                  "Ab Werk ist nichts angehakt. Wichtige Teile von Windows fasst PopWin nie an.")
        form = page.group("Arbeitsspeicher von PopWin", full=True)
        form.addRow(PerformanceStats(self.ctx))
        page.note("Das Diagramm zeigt die letzte Stunde, seit PopWin läuft. Dazu zählen alle offenen PopWin-Apps.")
        form = page.group("Cache leeren", full=True)
        form.addRow(CachePanel())
        page.note("Datei-Cache: temporäre Dateien, die älter als ein Tag sind. RAM-Cache: der Standby-Speicher von Windows, "
                  "dafür fragt Windows nach Administratorrechten. Windows gibt ihn ohnehin frei, sobald ein Programm mehr braucht, "
                  "und füllt ihn danach wieder. Schneller wird der PC dadurch meist nicht.")
        return page

    def _privacy_page(self) -> Page:
        page = Page()
        form = page.group("Was PopWin mit deinen Daten macht", full=True)
        form.addRow(page.text("PopWin hat kein Konto, keine Werbung und keine Nutzungsstatistik. Einstellungen, Notizen, Chat und "
                              "Novas Gedächtnis liegen nur auf diesem PC."))
        form.addRow(page.text("Ins Internet geht nur das hier: Nutzt du die KI, also Nova, KI-Fragen in der Suche, Spracheingabe oder "
                              "Vorlesen, gehen dein Text, die Aufnahme und Bildschirmfotos, die Nova ansehen darf, an Google Gemini. "
                              "Ohne API-Key und ohne KI-Nutzung passiert das nie. Dazu prüft PopWin mit einer kurzen Verbindung zu "
                              "1.1.1.1, ob Internet da ist; dabei werden keine Daten von dir übertragen. Hintergründe lädt PopWin nur von Links, "
                              "die du selbst einträgst. Der Speedtest spricht nur mit Cloudflare und nur, wenn du ihn startest "
                              "oder das stündliche Messen einschaltest. Fragst du im Explorer die KI, gehen Dateinamen aus dem offenen Ordner an Google."))
        form.addRow(page.text("Wählst du unter KI & Modelle für die Suche oder Nova einen anderen Anbieter, etwa OpenAI oder "
                              "Claude, gehen dein Text und die Bildschirmfotos stattdessen dorthin. Aufnahmen und Vorlesen bleiben bei Google Gemini."))
        form.addRow(page.text("Erweiterungen sind fremder Code und dürfen alles, was PopWin darf. Füge nur welche hinzu, denen du vertraust."))
        form = page.group("Zwischenablage")
        form.addRow(self._check("privacy.clipboard_history", "Verlauf der Zwischenablage merken (in der Suche mit „v “)"))
        form.addRow(page.text("Die letzten 25 Texte und 10 Bilder bleiben nur im Arbeitsspeicher und sind nach dem Beenden von PopWin "
                              "weg. Was ein Passwort-Manager als geheim markiert, lässt PopWin aus. Passwörter, die du von Hand "
                              "kopierst, erkennt es nicht."))
        show = QPushButton("Zwischenablage-Verlauf öffnen", objectName="Secondary")
        show.clicked.connect(lambda: self.ctx.open_clips())
        form.addRow(show)
        form = page.group("Beim Streamen unsichtbar")
        form.addRow(self._check("privacy.hide_in_capture", "Nova, Benachrichtigungen und Live-Bilder in Streams verstecken"))
        form.addRow(page.text("Du siehst sie weiter, in Discord, OBS und Aufnahmen fehlen sie. Auch auf deinen eigenen "
                              "Screenshots. Braucht Windows 10 Version 2004 oder neuer. Die Benachrichtigungen von Windows selbst "
                              "versteckt PopWin nicht."))
        form = page.group("Nova")
        form.addRow(self._check("nova.allow_memory", "Nova darf sich Dinge über dich merken"))
        form.addRow(self._check("nova.allow_screen", "Den Bildschirm ansehen"))
        form.addRow(self._check("nova.allow_input", "Maus und Tastatur benutzen, nach deiner Erlaubnis"))
        forget = QPushButton("Novas Gedächtnis löschen", objectName="Danger")
        forget.clicked.connect(self._forget_memory)
        chat = QPushButton("Alle Nova-Chats löschen", objectName="Secondary")
        chat.clicked.connect(self._forget_chat)
        form.addRow(forget)
        form.addRow(chat)
        form = page.group("Verbindung")
        form.addRow(self._check("privacy.online_check", "Prüfen, ob Internet da ist"))
        form = page.group("Deine Daten")
        folder = QPushButton("Datenordner öffnen", objectName="Secondary")
        folder.clicked.connect(lambda: win_api.shell_open(str(DATA_DIR)))
        form.addRow(folder)
        return page

    def _forget_memory(self) -> None:
        if QMessageBox.question(self, "PopWin", "Alles löschen, was Nova sich gemerkt hat?") == QMessageBox.StandardButton.Yes:
            self.ctx.nova.memory.clear()

    def _forget_chat(self) -> None:
        if QMessageBox.question(self, "PopWin", "Alle Chats mit Nova löschen? Das lässt sich nicht rückgängig machen.") == QMessageBox.StandardButton.Yes:
            self.ctx.nova.forget_all_chats()

    def _beta_page(self) -> Page:
        page = Page()
        self._rust_core_group(page)
        form = page.group("Desktop-System")
        form.addRow("Desktop-Gruppen", self._combo("desktop_groups.style", desktop_groups.STYLES))
        page.note("Der Desktop wie am Handy: Zieh ein Icon auf ein anderes, dann entsteht eine Gruppe. Zu zeigt sie kleine Icons, "
                  "nach einem Klick die ganzen Namen. Die Dateien bleiben, wo sie sind. Solange es läuft, blendet PopWin die Windows-Symbole aus.")
        form = page.group("Experimentell")
        form.addRow(self._check("popwin_file_dialog", "Öffnen und Speichern im PopWin-Stil statt im Windows-Fenster"))
        form.addRow(self._check("keep_icons_off_widgets", "Desktop-Symbole von Widgets fernhalten"))
        form.addRow(self._check("launcher.override_win_s", "Win + S übernehmen (ersetzt die Windows-Suche)"))
        form.addRow(self._check("network.hourly_test", "Jede Stunde automatisch einen Speedtest machen"))
        tools = QPushButton("Symbolleiste über der Taskbar einstellen", objectName="Secondary")
        tools.setToolTip("Home, Suche, Nova und mehr schweben in einer eigenen Leiste über der Taskbar. Pro Monitor im Tab Taskbar.")
        tools.clicked.connect(lambda: self.open_named("Taskbar"))
        form.addRow(tools)
        form = page.group("PopWin-Apps statt Windows-Apps")
        for replacement in REPLACEMENTS:
            form.addRow(self._check(f"replacements.{replacement.key}", replacement.label))
        page.note("Gilt für alles, was du in PopWin startest: Startmenü, Taskbar und Suche. "
                  "Ausgeschaltet startet wieder die Windows-App.")
        form = page.group("Mit Windows verbinden")
        with_editor = QCheckBox("PopWin Editor bei „Öffnen mit“ in Windows anbieten")
        with_editor.setChecked(win_api.open_with_enabled())
        with_editor.toggled.connect(lambda on: win_api.set_open_with(
            on, *app_shortcut("editor"), str(ROOT / "assets" / "apps" / "editor.ico")))
        form.addRow(with_editor)
        defaults = QPushButton("Standard-Apps in Windows wählen", objectName="Secondary")
        defaults.clicked.connect(lambda: win_api.shell_open("ms-settings:defaultapps"))
        form.addRow(defaults)
        form = page.group("Windows-Explorer")
        classic = QCheckBox("Klassisches Menü: alle Einträge sofort auf einer Ebene")
        classic.setChecked(win_api.classic_menu_enabled())
        classic.toggled.connect(win_api.set_classic_menu)
        form.addRow(classic)
        verbs = QCheckBox("Eintrag „Im PopWin Explorer öffnen“ bei Ordnern")
        verbs.setChecked(win_api.explorer_verbs_enabled())
        verbs.toggled.connect(lambda on: win_api.set_explorer_verbs(
            on, *app_shortcut("explorer"), str(ROOT / "assets" / "popwin.ico")))
        form.addRow(verbs)
        restart = QPushButton("Windows-Explorer neu starten", objectName="Secondary")
        restart.clicked.connect(self._restart_explorer)
        form.addRow(restart)
        page.note("Das klassische Menü wirkt erst nach einem Neustart des Explorers. "
                                     "Beide Einstellungen lassen sich hier jederzeit rückgängig machen.")
        return page

    def _rust_core_group(self, page: Page) -> None:
        form = page.group("Rust-Core")
        box = self._check(native.CONFIG_KEY, "Rust-Core aktivieren")
        box.setEnabled(native.available() or bool(self.ctx.config.get(native.CONFIG_KEY)))
        box.toggled.connect(self._rust_core_toggled)
        form.addRow(box)
        if not native.available():
            status = i18n.translate("In diesem PopWin ist Rust-Core noch nicht enthalten. Er kommt mit dem nächsten Build.")
        elif native.active():
            status = i18n.translate("Läuft gerade: Rust ({})").replace("{}", native.version())
        else:
            status = i18n.translate("Läuft gerade: Python")
        form.addRow(page.text(status))
        page.note("Maus- und Tastatur-Hooks, die Fensterliste der Taskbar und die Vollbild-Erkennung laufen in Rust "
                  "statt in Python, damit nichts auf Python warten muss. Wirkt nach einem Neustart von PopWin. "
                  "Wie lange die Abfragen dauern, steht unter „Leistung“ in popwin.log.")

    def _rust_core_toggled(self, _on: bool) -> None:
        if QMessageBox.question(self, "PopWin", i18n.translate("Rust-Core wirkt nach einem Neustart. PopWin jetzt neu starten?")) \
                == QMessageBox.StandardButton.Yes:
            self.ctx.config.save()
            getattr(self.ctx, "restart_ui", lambda: None)()

    def _hardware_group(self, page: Page) -> None:
        form = page.group("Dieser PC")
        form.addRow(self._check("hide_missing_hardware", "Nur anzeigen, was dieser PC kann"))
        self.hardware_list = page.text("")
        form.addRow(self.hardware_list)
        self.ctx.status.updated.connect(self._show_hardware)

    def _show_hardware(self, state: dict) -> None:
        lines = [f"{label}: vorhanden" if state["hardware"].get(key) else f"{label}: nicht vorhanden"
                 for key, label in hardware.FEATURES.items() if key in state["hardware"]]
        self.hardware_list.setText("\n".join(lines) or "Wird erkannt …")

    def _taskbar_pages(self) -> None:
        """Kategorie Taskbar: oben Bildschirm-Karte, Theme und wo sie steht; darunter Kacheln zu den Unterseiten."""
        tabs = self.tabs
        buttons, apps, position, tools, player, windows, live = Page(), Page(), Page(), Page(), Page(), Page(), Page()
        self._taskbar_hosts = self.taskbar_monitors = MonitorHosts(
            {"top": self.taskbar_page.top_layout(), "buttons": self._host(buttons), "apps": self._host(apps),
             "position": self._host(position), "tools": self._host(tools)})
        tabs.addTab(buttons, "Knöpfe und Elemente", G.APP, "Home, Suche, Player, Papierkorb, Nova und ihre Reihenfolge")
        tabs.addTab(apps, "Apps und Anheften", G.LIST, "Angeheftete Apps, Icons, Anzeige offener Apps, mehrere Bildschirme")
        tabs.addTab(position, "Position und Verhalten", G.DISPLAY, "Wo die Taskbar steht, Breite, Höhe, schwebendes Dock")
        tabs.addTab(tools, "Symbolleiste (Beta)", G.DEV, "Knöpfe in einer eigenen Leiste über den Apps")
        tabs.addTab(player, "Player (One UI)", G.VOLUME, "Aufgeklappte Karte, Öffnen, Knöpfe")
        tabs.addTab(live, "Live-Bild", G.APP, "Bild-im-Bild einer App: Ecken, Einrasten, wenn die App vorne ist")
        tabs.addTab(windows, "Windows-Taskleiste", G.WINDOWS, "Die echte Taskleiste von Windows anpassen")
        form = buttons.group("Ablage")
        shelf = self._check("shelf.enabled", "Ablage in der Taskbar")
        shelf.toggled.connect(lambda _on: QTimer.singleShot(0, self._refresh_monitor_pages))
        form.addRow(shelf)
        form.addRow(buttons.text("Zieh Dateien, Bilder oder Text auf den Knopf und später alles zusammen woanders hin. Hinaus geht "
                                 "immer eine Kopie, deine Originale bleiben liegen."))
        self._fill_taskbar_monitors()
        form = apps.group("Für alle Bildschirme")
        sync = self._check("taskbar.sync_icons", "Icons auf allen Taskbars synchronisieren")
        sync.toggled.connect(lambda _on: QTimer.singleShot(0, self._refresh_monitor_pages))
        form.addRow(sync)
        form.addRow("Angezeigte Fenster", self._combo("taskbar.window_filter", {
            "smart": "Hauptmonitor alle, andere Monitore nur ihre eigenen",
            "own": "Jeder Monitor nur seine eigenen",
            "all": "Jeder Monitor alle"}))
        form.addRow("Angeheftete Apps", self._combo("taskbar.pin_scope", {
            "all": "Hauptmonitor-Apps überall, dazu die eigenen jedes Monitors",
            "primary": "Jeder Monitor zeigt nur seine eigenen Apps"}))
        form.addRow(self._check("taskbar.preview", "Vorschau beim Draufbleiben auf einem Task"))
        form.addRow(self._check("taskbar.drag_switch", "Beim Ziehen über einem Task hinhalten wechselt zur App"))
        form.addRow(self._check("taskbar.magnify", "Taskbar-Icons wachsen unter der Maus (wie am Mac)"))
        take_over = QPushButton("Apps der Windows-Taskleiste übernehmen", objectName="Secondary")
        take_over.clicked.connect(self.ctx.import_windows_pins)
        form.addRow(take_over)
        apps.note(
            "Rechtsklick und Drag and Drop heften an die Taskbar des jeweiligen Monitors an. "
            "Tasks verschiebst du einfach mit der Maus. "
            "Theme und Bildschirme stellst du oben auf der Seite „Taskbar“ ein.")
        form = apps.group("Ordner")
        form.addRow(self._check("taskbar.folders_per_monitor", "Ordner je Bildschirm (sonst auf allen Taskbars gleich)"))
        apps.note("Ordner fassen Apps zusammen, die Apps laufen weiter. Anlegen: Rechtsklick auf eine App › „In Ordner …“, "
                  "mehrere mit Strg+Klick markieren und „Als Ordner gruppieren“, oder ein Icon auf die Mitte eines anderen "
                  "ziehen und kurz halten. Rechtsklick auf den Ordner: Name, Symbol, Farbe und Aussehen.")
        form = player.group("Player in der Taskbar (One UI)")
        form.addRow("Aufgeklappte Karte", self._combo("player.card", {
            "waves": "One UI Wellen", "color": "Farbkarte", "compact": "Kompakt"}))
        form.addRow(self._check("player.stacked", "Mehrere Apps gestapelt zeigen"))
        form.addRow(self._check("player.open_click", "Öffnen per Klick"))
        form.addRow(self._check("player.open_hover", "Öffnen beim Verweilen"))
        form.addRow(self._check("player.open_drag", "Öffnen durch Hochziehen"))
        form.addRow(self._check("player.seek", "Spul-Leiste mit Zeiten"))
        form.addRow(self._check("player.shuffle", "Knopf Zufallswiedergabe"))
        form.addRow(self._check("player.repeat", "Knopf Wiederholen"))
        form.addRow(self._check("player.plus", "Knopf „+“ (zur Playlist)"))
        form.addRow(self._check("player.device", "Audiogerät oben in der Karte"))
        form.addRow("Knöpfe, die die App nicht kann", self._combo("player.missing", {
            "grey": "Ausgegraut zeigen", "hide": "Ausblenden"}))
        player.note("Welche Knöpfe eine App unterstützt, meldet sie selbst an Windows. „+“ bietet Windows nie an, "
                  "der Knopf ist deshalb immer ausgegraut oder ausgeblendet.")
        form = player.group("Songtexte")
        form.addRow(self._check("lyrics.enabled", "Songtext zum laufenden Song zeigen"))
        form.addRow(self._check("lyrics.online", "Songtexte online bei LRCLIB suchen"))
        form.addRow(self._check("lyrics.card", "Songtext in der Player-Karte"))
        form.addRow(self._check("lyrics.blur", "Andere Zeilen unscharf"))
        form.addRow("Songtext verschieben", self._spin("lyrics.offset_ms", -3000, 3000, " ms"))
        forget = QPushButton("Gemerkte Songtexte löschen", objectName="Secondary")
        forget.clicked.connect(self.ctx.lyrics.forget)
        form.addRow(forget)
        player.note("Songtexte erscheinen im Medien-Widget, im Widget „Songtext“ und in der Player-Karte, nur bei Musik. "
                    "An LRCLIB (lrclib.net) gehen dafür Titel und Künstler; gefundene Texte bleiben auf diesem PC. "
                    "Plus verschiebt den Text nach vorn, wenn er hinterherhinkt. Ein Klick auf eine Zeile springt dorthin.")
        form = player.group("Musik-Verlauf")
        form.addRow(self._check("music_history.enabled", "Musik-Verlauf aufzeichnen"))
        wipe = QPushButton("Verlauf löschen", objectName="Secondary")
        wipe.clicked.connect(self._clear_music_history)
        form.addRow(wipe)
        player.note("PopWin merkt sich Songs, die mindestens 30 Sekunden liefen (Titel, Künstler, Uhrzeit), und zeigt sie "
                    "in der Player-Karte (Uhr-Knopf) und im Widget „Musik-Verlauf“. Alles bleibt auf diesem PC; "
                    "Einträge älter als 400 Tage räumt PopWin selbst weg.")
        form = live.group("Live-Bild")
        form.addRow("Ecken", self._combo("live_view.corners", {
            "round": "Rund", "small": "Leicht rund", "square": "Eckig"}))
        form.addRow("Ist die App selbst vorne", self._combo("live_view.when_front", {
            "badge": "Abdunkeln mit Symbol", "hide": "Live-Bild ausblenden", "none": "Nichts ändern"}))
        form.addRow(self._check("live_view.on_top", "Live-Bild immer oben"))
        form.addRow(self._check("live_view.snap", "An Bildschirmrändern einrasten"))
        form.addRow(self._check("live_view.zones", "Zielfelder beim Ziehen zeigen"))
        form.addRow("Abstand zum Rand", self._spin("live_view.gap", 0, 32, " px"))
        form.addRow(self._check("live_view.tuck", "Am Rand einklappen"))
        live.note("Rechtsklick auf eine App in der Taskbar › „Als Live-Bild anzeigen“. Fährt die Maus über das Bild, "
                  "gleitet oben die Leiste herein. Ränder und Ecken ziehen ändert die Größe, Doppelklick holt die App "
                  "nach vorn.")
        live.note("Beim Ziehen zeigen Felder, wo das Bild sauber sitzt; dort bleibt es verankert, auch nach neuer "
                  "Auflösung. Zum Lösen etwas weiter ziehen, Umschalt beim Ziehen legt es frei ab. Über den linken oder "
                  "rechten Bildschirmrand geschoben klappt es ein, Maus drauf holt es heraus.")
        live.note("Mit dem Rahmen-Knopf in der Leiste wählst du einen Ausschnitt, zum Beispiel nur den Chat. Ein zweiter Klick "
                  "zeigt wieder das ganze Fenster.")
        form = live.group("Im Spiel")
        form.addRow("Alle Spiele", self._combo("live_view.game_input", GAME_INPUT_NAMES))
        self.game_list = QListWidget()
        self.game_list.setFixedHeight(110)
        form.addRow(self.game_list)
        self.game_app = FreshCombo(self._fill_live_game_apps)
        self.game_app.setEditable(True)
        self.game_app.lineEdit().setPlaceholderText("Spiel, z. B. VALORANT-Win64-Shipping.exe")
        self.game_mode = QComboBox()
        for value, label in GAME_INPUT_NAMES.items():
            self.game_mode.addItem(label, value)
        form.addRow("Spiel", self.game_app)
        form.addRow("Verhalten", self.game_mode)
        row = QHBoxLayout()
        add = QPushButton("Für dieses Spiel festlegen", objectName="Primary")
        add.clicked.connect(self._add_live_game)
        remove = QPushButton("Entfernen", objectName="Secondary")
        remove.clicked.connect(self._remove_live_game)
        for button in (add, remove):
            row.addWidget(button)
        form.addRow(row)
        live.note("Spiele wie Valorant fangen die Maus und machen sie unsichtbar. Durchklickbar heißt: Klicks gehen "
                  "durch das Live-Bild ins Spiel, nichts verschiebt sich oder geht auf. Weiterleiten heißt: Ein Klick "
                  "aufs Bild drückt an dieser Stelle in der App im Bild, das Spiel behält den Fokus. Als Spiel zählt "
                  "jedes Vollbild-Programm und jedes Programm mit eigener Einstellung hier.")
        self._fill_live_games()
        self.ctx.config.changed.connect(lambda key: key.startswith("live_view.games") and self._fill_live_games())
        self._hide_taskbar_group(windows)
        form = windows.group("Echte Windows-Taskleiste")
        form.addRow(WindowsPinEditor())
        windows.note(
            "Das ändert die Windows-Taskleiste selbst, nicht die PopWin-Taskbar. Anheften erlaubt Windows nur "
            "dem Explorer, deshalb öffnet „In Windows anheften“ den App-Ordner, dort geht es per Rechtsklick.")

    def _notifications_page(self) -> Page:
        page = Page()
        form = page.group("Benachrichtigungen")
        form.addRow("Seite", self._combo("notifications.side", {"right": "Rechts", "left": "Links"}))
        form.addRow("Breite", self._spin("notifications.width", 280, 700, " px"))
        form.addRow(self._check("notifications.group", "Nach App gruppieren"))
        form.addRow(self._check("notifications.show_count", "Anzahl neben der Glocke anzeigen"))
        form.addRow(self._check("notifications.clear_on_open", "Beim Öffnen einer App ihre Benachrichtigungen entfernen"))
        restore = QPushButton("Gelöschte wieder anzeigen", objectName="Secondary")
        restore.clicked.connect(lambda: self.ctx.config.set("notifications.hidden", []))
        form.addRow(restore)
        windows = QPushButton("Benachrichtigungen in Windows einstellen", objectName="Secondary")
        windows.clicked.connect(lambda: win_api.shell_open("ms-settings:notifications"))
        form.addRow(windows)
        page.note(
            "Die Glocke oben rechts öffnet die Liste. Löschen entfernt Einträge nur in PopWin, "
            "in der Mitteilungszentrale von Windows bleiben sie stehen. Die Glocke schaltest du pro Bildschirm unter "
            "Topbar ein oder aus.")
        return page

    def _fill_extensions(self) -> None:
        page = self.extensions_page
        while page.box.count():
            item = page.box.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        page._last_form = None
        manager = self.ctx.extensions
        for key, extension in manager.items.items():
            form = page.group(extension.title)
            form.addRow(page.text(extension.description))
            active = QCheckBox("Erweiterung aktiv")
            active.setChecked(manager.enabled(key))
            active.toggled.connect(lambda on, k=key: manager.set_enabled(k, on))
            form.addRow(active)
            extension.settings(form, self)
        form = page.group("Eigene Erweiterungen")
        add = QPushButton("Erweiterung hinzufügen", objectName="Secondary")
        add.clicked.connect(self._add_extension)
        folder = QPushButton("Ordner öffnen", objectName="Secondary")
        folder.clicked.connect(self._open_extension_folder)
        form.addRow(add)
        form.addRow(folder)
        for name, error in manager.errors.items():
            form.addRow(page.text(f"{name} ließ sich nicht laden: {error}"))
        page.note("Eine Erweiterung ist eine Python-Datei und darf alles, was PopWin darf. "
                  "Füge nur Dateien hinzu, denen du vertraust.")

    def _add_extension(self) -> None:
        path = QFileDialog.getOpenFileName(self, "Erweiterung wählen", "", "Python-Datei (*.py)")[0]
        if path:
            self.ctx.extensions.add_file(path)
            self._fill_extensions()

    def _open_extension_folder(self) -> None:
        USER_FOLDER.mkdir(parents=True, exist_ok=True)
        win_api.shell_open(str(USER_FOLDER))

    def _menu_page(self) -> Page:
        page = Page()
        form = page.group("Rechtsklickmenü")
        form.addRow(self._check("context_menu.enabled", "Eigenes Menü auf dem Desktop verwenden"))
        form.addRow("Menügröße", self._combo("context_menu.size", {
            "kompakt": "Kompakt", "normal": "Normal", "gross": "Groß"}))
        form.addRow("Schriftgröße", self._spin("context_menu.font_size", 10, 20, " px"))
        form.addRow("Icon-Größe", self._spin("context_menu.icon_size", 12, 28, " px"))
        form.addRow("Deckkraft", self._opacity("context_menu.opacity"))
        form.addRow("Theme", self._combo("context_menu.theme", {"": "Wie das Haupt-Theme", **self.ctx.theme.all_themes()}))
        form.addRow(page.text("Größe, Schrift, Deckkraft und Stil gelten für alle Rechtsklickmenüs von PopWin: "
                              "Desktop, Taskbar, Topbar, Explorer und die anderen Apps."))
        page.note("Auf einer Datei oder einem Ordner bleibt das Windows-Menü aktiv, "
                                     "weil nur Windows die Einträge der jeweiligen Programme kennt.")
        return page

    def _restart_explorer(self) -> None:
        answer = QMessageBox.question(self, "PopWin", "Windows-Explorer jetzt neu starten? Offene Ordnerfenster schließen sich.")
        if answer == QMessageBox.StandardButton.Yes:
            win_api.restart_explorer()

    def _launcher_page(self) -> Page:
        page = Page()
        form = page.group("Suchleiste")
        keys = QPushButton("Tastenkürzel ändern", objectName="Secondary")
        keys.clicked.connect(lambda: self.open_named("Tastenkürzel"))
        form.addRow("Tastenkürzel", keys)
        form.addRow(self._check("launcher.live_actions", "Aktionen schon beim Tippen vorschlagen"))
        form.addRow(self._check("launcher.situation_actions", "Vorschläge zur Situation beim Öffnen"))
        form.addRow(self._check("launcher.quick_answers", "Rechnen, Umrechnen und „timer 10“ direkt in der Suche"))
        form.addRow(self._check("launcher.file_search", "Dateien nach Namen finden (Desktop, Dokumente, Downloads, Bilder)"))
        form.addRow("Im Web suchen mit „w …“", self._combo("launcher.web_search", {
            "duckduckgo": "DuckDuckGo", "google": "Google", "bing": "Bing", "startpage": "Startpage"}))
        page.note(
            "Beispiele: <b>darkmode aktivieren</b>, <b>regedit</b>, <b>shell:startup</b>, "
            "<b>? Wie hoch ist der Eiffelturm</b>. Der KI-Teil läuft nur mit Enter, nie beim Tippen.")

        form = page.group("Aussehen der Suchanzeige")
        form.addRow("Breite", self._spin("launcher.width", 360, 1400, " px"))
        form.addRow("Position", self._combo("launcher.position", {
            "top": "Oben", "upper": "Oberes Drittel", "center": "Mitte"}))
        form.addRow("Erscheint auf", self._combo("launcher.screen", {
            "cursor": "Monitor mit der Maus", "primary": "Hauptmonitor"}))
        form.addRow("Sichtbare Ergebnisse", self._spin("launcher.max_results", 3, 15))
        form.addRow("Schrift Eingabe", self._spin("launcher.input_font", 12, 32, " px"))
        form.addRow("Schrift Ergebnisse", self._spin("launcher.result_font", 10, 22, " px"))
        form.addRow("Deckkraft", self._opacity("launcher.opacity"))
        form.addRow("Theme", self._combo("launcher.theme", {"": "Wie das Haupt-Theme", **self.ctx.theme.all_themes()}))
        form.addRow("Platzhaltertext", self._line("launcher.placeholder"))
        form.addRow(self._check("launcher.show_icons", "Icons anzeigen"))
        form.addRow(self._check("launcher.show_commands", "Systembefehle wie bei Win + R anzeigen"))
        form.addRow(self._check("game_library.enabled", "Spiele-Bibliothek (Home-Menü und Suche, Neustart von PopWin nötig)"))
        preview = QPushButton("Vorschau öffnen", objectName="Secondary")
        preview.clicked.connect(self.ctx.show_launcher)
        form.addRow(preview)
        return page

    def _ai_page(self) -> Page:
        page = Page()
        self._api_keys_group(page)
        form = page.group("KI in der Suche")
        form.addRow(self._check("launcher.ai_fallback", "Die KI fragen, wenn nichts Lokales gefunden wird"))
        form.addRow(self._check("launcher.ai_actions", "KI darf Aktionen vorschlagen, immer mit Bestätigung"))
        form.addRow("Aufgabenleiste", self._combo("launcher.task_side", {"right": "Rechts", "left": "Links"}))
        form.addRow("Sprachaufnahme höchstens", self._spin("launcher.voice_seconds", 3, 60, " s"))
        form = page.group("Modelle")
        rows: list[tuple[str, str, QWidget]] = []  # (Anbieter, Art, Feld): sichtbar ist nur die Kette des gewählten
        for provider in ai_providers.PROVIDERS.values():
            for kind, label in (("search", "PopWin"), ("nova", "Nova")):
                path = ({"search": "launcher.search_models", "nova": "nova.models"}[kind] if provider.api == "gemini"
                        else f"ai.models.{provider.id}.{kind}")
                field = self._line(path)
                form.addRow(f"{label} ({provider.name})", field)
                rows.append((provider.id, kind, field))
        repair = self._line("launcher.repair_models")
        form.addRow("Reparatur (Gemini)", repair)
        rows.append((ai_providers.GEMINI, "search", repair))  # eigene Kette nur, solange PopWin Gemini nutzt
        form.addRow("Verbrauch von Nova", self._combo("nova.economy", {"sparsam": "Sparsam", "qualitaet": "Beste Qualität"}))

        def show_chains() -> None:
            wanted = {kind: self.ctx.config.get(f"ai.{kind}_provider") or ai_providers.GEMINI for kind in ("search", "nova")}
            for provider_id, kind, field in rows:
                form.setRowVisible(field, provider_id == ai_providers.provider(wanted[kind]).id)
        for path in ("ai.search_provider", "ai.nova_provider"):
            self._bind(path, show_chains)
        show_chains()
        page.note(
            "Komma-getrennte Reihenfolge. Ist ein Modell ausgeschöpft oder nicht erreichbar, übernimmt das nächste. "
            "Die Spracheingabe schickt die Aufnahme an Google, das Mikrofon läuft nur während der Aufnahme. "
            "Befehle und Dateiänderungen fragt Nova immer vorher. Was du schreibst und was sie ansieht, geht an den "
            "gewählten Anbieter. Ihr Gedächtnis und der Chat bleiben auf diesem PC.")
        self._refresh_nova()
        return page

    def _api_keys_group(self, page: Page) -> None:
        """Alle API-Keys kompakt nebeneinander in zwei Spalten; stand früher als einzelner Gemini-Block auf „Einrichtung“."""
        form = page.group("API-Keys", full=True)
        names = ai_providers.names()
        choose = QHBoxLayout()
        choose.setSpacing(10)
        for path, label in (("ai.search_provider", "KI für PopWin"), ("ai.nova_provider", "KI für Nova")):
            choose.addWidget(QLabel(label))
            choose.addWidget(self._combo(path, names), 1)
        form.addRow(choose)
        form.addRow(page.text(
            "„KI für PopWin“ gilt für Suche, Explorer, Terminal, Leistung prüfen und die Fehleranalyse, „KI für Nova“ für "
            "Nova. Du brauchst nur die Keys der Anbieter, die du hier wählst. Stimme, Gemini Live, Diktat und das Lesen des "
            "Schachbretts laufen immer über Gemini; mit Perplexity antwortet Nova nur mit Text, ohne Werkzeuge. Jeder Key "
            "liegt im Windows-Anmeldeinformationsspeicher und nicht in settings.json."))
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.key_fields: dict[str, QLineEdit] = {}
        self.key_states: dict[str, QLabel] = {}
        gemini_page = ai_providers.provider(ai_providers.GEMINI).key_page
        entries = [(p.key_user, p.name, p.key_page) for p in ai_providers.PROVIDERS.values()]
        entries.append((NOVA_KEY, "Gemini nur für Nova", gemini_page))
        for index, (user, name, url) in enumerate(entries):
            cell = QWidget()
            column = QVBoxLayout(cell)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(4)
            head = QHBoxLayout()
            head.setSpacing(8)
            title = QLabel(name)
            font = title.font()
            font.setBold(True)
            title.setFont(font)
            head.addWidget(title)
            state = QLabel(objectName="Muted")
            head.addWidget(state)
            head.addStretch(1)
            fetch = QPushButton("Key holen", objectName="Secondary")
            fetch.clicked.connect(lambda _checked=False, url=url: win_api.shell_open(url))
            head.addWidget(fetch)
            column.addLayout(head)
            row = QHBoxLayout()
            row.setSpacing(6)
            field = QLineEdit()
            field.setEchoMode(QLineEdit.EchoMode.Password)
            field.setPlaceholderText("API-Key einfügen")
            save = QPushButton("Speichern", objectName="Primary")
            save.clicked.connect(lambda _checked=False, user=user: self._save_api_key(user))
            field.returnPressed.connect(lambda user=user: self._save_api_key(user))
            row.addWidget(field, 1)
            row.addWidget(save)
            column.addLayout(row)
            grid.addWidget(cell, index // 2, index % 2)
            self.key_fields[user], self.key_states[user] = field, state
        holder = QWidget()
        holder.setLayout(grid)
        grid.setContentsMargins(0, 0, 0, 0)
        form.addRow(holder)
        self.key_input = self.key_fields[ai_providers.provider(ai_providers.GEMINI).key_user]
        self.key_status = self.key_states[ai_providers.provider(ai_providers.GEMINI).key_user]
        self.nova_key, self.nova_key_status = self.key_fields[NOVA_KEY], self.key_states[NOVA_KEY]
        self._refresh_keys()

    def _refresh_keys(self) -> None:
        for user, state in getattr(self, "key_states", {}).items():
            state.setText("✓ gespeichert" if self.ctx.config.api_key(user) else "kein Key")

    def _save_api_key(self, user: str) -> None:
        field = self.key_fields[user]
        key = field.text().strip()
        ok = self.ctx.config.set_api_key(key, user)
        field.clear()
        self._refresh_keys()
        if not ok:
            self.key_states[user].setText("nicht gespeichert")
        elif not key:
            self.key_states[user].setText("gelöscht")

    def _nova_pages(self) -> None:
        """Nova als Unterseite mit eigenen Kacheln: Chat, Stimme, Persönlichkeit, Artefakte und Verbindungen.
        Was Nova darf, steht nur noch unter Datenschutz; Modelle und API-Key unter „KI & Modelle“."""
        hub = HubPage()
        page = Page()  # wie bisher aufgebaut, danach auf die Unterseiten verteilt
        form = hub.group("Nova", full=True)
        enabled = self._check("nova.enabled", "Nova einschalten (Knöpfe, Tastenkürzel und Fragen aus der Suche)")
        form.addRow(enabled)
        self.nova_off_note = QLabel("Nova ist ausgeschaltet. Mit dem Haken oben kommt sie zurück.", objectName="Muted", wordWrap=True)
        form.addRow(self.nova_off_note)
        rights = QPushButton("Was Nova darf (Datenschutz)", objectName="Secondary")
        rights.clicked.connect(lambda: self.open_named("Datenschutz"))
        form.addRow(rights)
        form = page.group("Chat")
        opener = QPushButton("Nova öffnen", objectName="Primary")
        opener.clicked.connect(self.ctx.nova_panel.reveal)
        form.addRow(opener)
        nova_keys = QPushButton("Tastenkürzel ändern", objectName="Secondary")
        nova_keys.clicked.connect(lambda: self.open_named("Tastenkürzel"))
        form.addRow("Tastenkürzel", nova_keys)
        form.addRow("Aussehen", self._combo("nova.look", {
            "popwin": "PopWin-Theme", **{name: f"Classic {name.capitalize()}" for name in NOVA_CLASSICS}}))
        form.addRow("Seite", self._combo("nova.side", {"right": "Rechts", "left": "Links"}))
        screens = {screen_key(screen): f"Bildschirm {win_api.monitor_numbers().get(native_rect(screen), 0)}"
                   for screen in QGuiApplication.screens()}
        form.addRow("Erscheint auf", self._combo("nova.screen", {
            "cursor": "Dem Bildschirm mit der Maus", "primary": "Dem Hauptbildschirm", **screens}))
        form.addRow(self._check("nova.reserve_space", "Platz am Rand freihalten, damit Nova keine Fenster verdeckt"))
        form.addRow("Breite", self._spin("nova.width", 320, 800, " px"))
        form.addRow(self._check("nova.keep_open", "Bleibt offen, wenn man woanders klickt"))
        form.addRow(self._check("nova.from_search", "Fragen aus der Suche gehen an Nova"))
        # Was früher unten im Panel stand (Modell, Mikrofon, Freigabe-Modus, Kosten): das Panel bleibt schlank
        form = page.group("Arbeiten")
        models = QPushButton("Modell und Anbieter wählen", objectName="Secondary")
        models.clicked.connect(lambda: self.open_named("KI & Modelle"))
        form.addRow("Modell", models)
        form.addRow("Freigabe-Modus", self._combo("nova.approval_mode", dict(nova_permissions.MODE_NAMES)))
        form.addRow(self._check("nova.mic", "Mikrofon an"))
        form.addRow("Schritte pro Aufgabe", self._spin("nova.max_steps", 5, 200, ""))
        nova_session = getattr(self.ctx, "nova", None)
        spent = nova_session.cost_today() if nova_session and hasattr(nova_session, "cost_today") else 0.0  # Lite: Platzhalter
        form.addRow("Kosten heute", QLabel(nova_euro(spent), objectName="Muted"))
        page.note("Fragen: Nova fragt vor jeder Aktion mit Nebenwirkung. Bearbeiten erlaubt: Dateien lesen und schreiben "
                  "ohne Frage. Auto: alles ohne Frage, außer PowerShell, Löschen und Überschreiben außerhalb des "
                  "Arbeitsordners. Einzelne Werkzeuge stellst du in Nova unter 🔧 ein.")
        self._persona_group(page)
        # --- [Antigravity Start: Novas Persönlichkeit anpassen und zurücksetzen (Rest: Claude Code)] ---
        form = page.group("Persönlichkeit & Charakter")
        self.nova_persona_edit = QPlainTextEdit()
        self.nova_persona_edit.setPlainText(nova_brain.load_persona())
        self.nova_persona_edit.setFixedHeight(130)
        self.nova_persona_edit.setPlaceholderText("Beschreibe Novas Persönlichkeit, Charakter und Verhalten …")
        form.addRow(self.nova_persona_edit)

        btn_row = QHBoxLayout()
        save_persona_btn = QPushButton("Persönlichkeit speichern", objectName="Primary")
        save_persona_btn.clicked.connect(self._save_nova_persona)
        reset_persona_btn = QPushButton("Auf Standard zurücksetzen", objectName="Secondary")
        reset_persona_btn.clicked.connect(self._reset_nova_persona)
        btn_row.addWidget(save_persona_btn)
        btn_row.addWidget(reset_persona_btn)
        btn_row.addStretch(1)
        form.addRow(btn_row)

        self.nova_persona_status = QLabel(objectName="Muted")
        form.addRow(self.nova_persona_status)
        page.note("Hier kannst du festlegen, wie Nova sich verhält, spricht und reagiert. Ein Klick auf "
                  "„Auf Standard zurücksetzen“ stellt den Originalzustand wieder her.")
        self.nova_page = hub
        enabled.toggled.connect(lambda _on: QTimer.singleShot(0, self, self._show_nova_groups))
        QTimer.singleShot(0, self, self._show_nova_groups)
        # --- [Antigravity Ende] ---
        form = page.group("Stimme")
        form.addRow(self._check("nova.speak", "Nova antwortet mit Stimme"))
        form.addRow("Wie", self._combo("nova.speak_engine", {
            "live": "Gemini Live: hört und spricht live, wie früher", "tts": "Normales Modell, Antwort wird vorgelesen"}))
        form.addRow("Stimme", self._combo("nova.voice", nova_voices.choices()))
        form.addRow("Sprechweise", self._line("nova.voice_style"))
        form.addRow("Live-Modell", self._line("nova.live_model"))
        page.note("Die Sprechweise in eigenen Worten, etwa „ruhig und etwas langsamer“. Du kannst Nova auch einfach sagen, "
                  "wie sie klingen soll. Mit Stimme läuft Nova über Gemini Live, getippt wie gesprochen; ohne Stimme über die "
                  "Modelle unten.")
        form = page.group("Sprechen")
        form.addRow(self._check("nova.ptt", "Taste halten zum Sprechen, auch wenn PopWin nicht vorn ist"))
        form.addRow("Taste", self._line("nova.ptt_key"))
        form.addRow(self._check("nova.wake_word", "Auf das Weckwort hören (erkennt es offline, erst danach hört die KI zu)"))
        form.addRow("Weckwort", self._line("nova.wake_phrase"))
        form.addRow(self._check("nova.listen_after_answer", "Nach der Antwort weiter zuhören"))
        form.addRow(self._check("nova.live_sounds", "Ton, wenn ein Live-Gespräch beginnt und endet"))
        form.addRow(self._check("nova.listen_auto_stop", "Hört auf, sobald du eine Pause machst"))
        silence = QDoubleSpinBox()
        silence.setRange(0.4, 5.0)
        silence.setSingleStep(0.1)
        silence.setSuffix(" s")
        silence.setValue(float(self.ctx.config.get("nova.listen_silence")))
        silence.valueChanged.connect(lambda value: self.ctx.config.set("nova.listen_silence", round(value, 1)))
        form.addRow("Pause bis zum Stopp", self._resettable(silence, lambda: silence.setValue(self.ctx.config.default_of("nova.listen_silence"))))
        form.addRow(self._check("nova.listen_live", "Live zeigen, was Nova verstanden hat"))
        form.addRow(self._check("nova.listen_followup", "Fragt Nova zurück, hört sie gleich wieder zu"))
        page.note("Das Mikrofon ist nur offen, solange du sprichst. Ein Klick auf das Mikrofon heißt: fertig gesprochen.")
        form = page.group("Chats")
        form.addRow(self._check("nova.summarize", "Lange Chats zusammenfassen"))
        page.note("Das Plus beginnt einen neuen Chat, der alte bleibt im Tab „Verlauf“. Wird ein Chat lang, fasst Nova den "
                  "älteren Teil kurz zusammen und weiß so noch, worum es ging. Alle Nachrichten bleiben lesbar und auf diesem PC.")
        form = page.group("Artefakte")
        form.addRow(self._check("nova.artifacts_tab", "Tab „Artefakte“ im Nova-Panel"))
        form.addRow(self._check("nova.artifacts_notify", "Hinweis zeigen, wenn eine Überwachung etwas Neues findet"))
        artifacts = QPushButton("Artefakte öffnen", objectName="Secondary")
        artifacts.clicked.connect(lambda: self.ctx.nova_panel.show_artifact(""))
        form.addRow(artifacts)
        page.note("Artefakte sind Aufgaben, Notizen, Überwachungen und kleine Werkzeuge, die Nova über längere Zeit verfolgt. "
                  "Du kannst sie auch selbst anlegen. Sie liegen nur auf diesem PC.")
        self.connections_group = page.group("Verbindungen")
        self._fill_connections()
        page.note("Verbindungen zu Diensten wie OVH legt Nova mit dir an. Die Keys trägst du hier ein; sie bleiben im "
                  "Windows-Anmeldespeicher, Nova sieht sie nie.")
        nova = self.tabs.addTab(hub, "Nova", G.NOVA, "Chat, Stimme, Persönlichkeit, Artefakte und Verbindungen")
        for title, glyph, note, groups in (
                ("Chat", G.NOVA, "Öffnen, Aussehen, Modell, Freigabe-Modus, Kosten, Verlauf", ("Chat", "Arbeiten", "Chats")),
                ("Stimme und Sprechen", G.VOLUME, "Ob und wie Nova spricht und zuhört", ("Stimme", "Sprechen")),
                ("Persönlichkeit", G.PERSONALIZE, "Wie Nova sich verhält und spricht", ("Persönlichkeiten", "Persönlichkeit & Charakter")),
                ("Artefakte und Verbindungen", G.LIST, "Aufgaben, Notizen, Überwachungen und Dienste",
                 ("Artefakte", "Verbindungen"))):
            target = Page()
            self._move_groups(page, target, groups)
            self.tabs.addTab(target, title, glyph, note, parent=nova)
        page.deleteLater()

    @staticmethod
    def _move_groups(source: Page, target: Page, titles: tuple[str, ...]) -> None:
        """Blöcke mit diesen Titeln samt ihren Hinweisen auf eine andere Seite umziehen, Reihenfolge wie bisher."""
        layout = source.box
        index = 0
        while index < layout.count():
            widget = layout.itemAt(index).widget()
            if isinstance(widget, QGroupBox) and widget.title().replace("&&", "&") in titles:
                full = widget in layout._full
                layout.takeAt(index)
                (target.box.add_full if full else target.box.addWidget)(widget)
            else:
                index += 1

    def _fill_connections(self) -> None:
        form = self.connections_group
        while form.rowCount():
            form.removeRow(0)
        names = self.ctx.nova.connections.names()
        for name in names:
            form.addRow(ConnectionForm(self.ctx.nova.connections, name))
        if not names:
            form.addRow(QLabel("Noch keine. Sag Nova zum Beispiel: „Verbinde dich mit meinem OVH-Konto.“", objectName="Muted"))

    def _refresh_nova(self) -> None:
        self._refresh_keys()
        # --- [Antigravity Start: Status der Persönlichkeit aktualisieren] ---
        if hasattr(self, "nova_persona_status"):
            is_custom = nova_brain.is_custom_persona()
            self.nova_persona_status.setText("Individuelle Persönlichkeit aktiv." if is_custom else "Standard-Persönlichkeit aktiv.")
        # --- [Antigravity Ende] ---

    # --- KI-Persönlichkeiten: Nova und eigene, je mit Name, Text, Stimme, Farbe und Symbol ----------------------
    def _persona_group(self, page: Page) -> None:
        from core import nova_brain, taskbar_folders
        form = page.group("Persönlichkeiten")
        self.persona_active = QComboBox()
        self.persona_active.currentIndexChanged.connect(self._persona_activated)
        form.addRow("Aktiv", self.persona_active)
        self.persona_pick = QComboBox()
        self.persona_pick.currentIndexChanged.connect(self._persona_load)
        form.addRow("Bearbeiten", self.persona_pick)
        self.persona_name = QLineEdit()
        form.addRow("Name", self.persona_name)
        self.persona_symbol = QComboBox()
        self.persona_symbol.addItem("Keins", "")
        for symbol in taskbar_folders.SYMBOLS:
            self.persona_symbol.addItem(symbol, symbol)
        form.addRow("Symbol", self.persona_symbol)
        self.persona_color = QComboBox()
        self.persona_color.addItem("Wie das Theme", "")
        for color in taskbar_folders.COLORS:
            self.persona_color.addItem(color, color)
            self.persona_color.setItemData(self.persona_color.count() - 1, QColor(color), Qt.ItemDataRole.DecorationRole)
        form.addRow("Farbe", self.persona_color)
        self.persona_voice = QComboBox()
        self.persona_voice.addItem("Wie bisher", "")
        for voice, shown in nova_voices.choices().items():
            self.persona_voice.addItem(shown, voice)
        form.addRow("Stimme", self.persona_voice)
        self.persona_style = QLineEdit()
        self.persona_style.setPlaceholderText("etwa „ruhig und etwas langsamer“")
        form.addRow("Sprechweise", self.persona_style)
        self.persona_text = QPlainTextEdit()
        self.persona_text.setFixedHeight(130)
        self.persona_text.setPlaceholderText("Wer ist sie oder er, wie spricht sie, was ist ihr wichtig …")
        form.addRow(self.persona_text)
        buttons = QWidget()
        row = QHBoxLayout(buttons)
        row.setContentsMargins(0, 0, 0, 0)
        for label, slot, style in (("Speichern", self._persona_save, "Primary"), ("Neu", self._persona_new, "Secondary"),
                                   ("Duplizieren", self._persona_duplicate, "Secondary"),
                                   ("Löschen", self._persona_delete, "Secondary")):
            button = QPushButton(label, objectName=style)
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addStretch(1)
        form.addRow(buttons)
        page.note("Statt Nova kann auch eine andere KI-Persönlichkeit antworten, mit eigenem Namen, eigener Art und Stimme. "
                  "Wechseln geht auch mit einem Klick auf den Namen oben im Panel oder im Chat („wechsle zu Max“). "
                  "Gedächtnis und Verlauf teilen sich alle. Novas eigenen Text bearbeitest du darunter.")
        self._nova_brain = nova_brain
        self._persona_fill()

    def _persona_settings(self) -> dict:
        return self.ctx.config.get("nova")

    def _persona_fill(self, select: str | None = None) -> None:
        brain = self._nova_brain
        personas = brain.all_personas(self._persona_settings())
        active = brain.active_persona(self._persona_settings())["id"]
        current = self.persona_pick.currentData() if select is None else select
        for combo, chosen in ((self.persona_active, active), (self.persona_pick, current if current is not None else active)):
            combo.blockSignals(True)
            combo.clear()
            for persona in personas:
                symbol = persona.get("symbol") or ""
                combo.addItem(f"{symbol} {persona['name']}" if symbol else persona["name"], persona["id"])
            combo.setCurrentIndex(max(0, combo.findData(chosen)))
            combo.blockSignals(False)
        self._persona_load()

    def _persona_load(self, _index: int = 0) -> None:
        brain = self._nova_brain
        persona_id = self.persona_pick.currentData() or ""
        persona = next((p for p in brain.all_personas(self._persona_settings()) if p["id"] == persona_id), None)
        if persona is None:
            return
        own = bool(persona_id)
        self.persona_name.setText(persona["name"])
        self.persona_name.setEnabled(own)  # Nova heißt Nova; wer anders heißen soll, legt eine eigene an
        # Feld bleibt immer sichtbar (Ein-/Ausblenden ließ die Gruppe falsch hoch); Novas Text steht weiter unten
        self.persona_text.setPlainText(persona.get("text", "") if own else "")
        self.persona_text.setEnabled(own)
        self.persona_text.setPlaceholderText("Wer ist sie oder er, wie spricht sie, was ist ihr wichtig …" if own else
                                             "Novas Text bearbeitest du unten unter „Persönlichkeit & Charakter“.")
        active = persona_id == brain.active_persona(self._persona_settings())["id"]
        voice = self._persona_settings()["voice"] if active else persona.get("voice", "")
        style = self._persona_settings()["voice_style"] if active else persona.get("voice_style", "")
        for combo, value in ((self.persona_symbol, persona.get("symbol", "")), (self.persona_color, persona.get("color", "")),
                             (self.persona_voice, voice)):
            combo.setCurrentIndex(max(0, combo.findData(value)))
        self.persona_style.setText(style)

    def _persona_save(self) -> None:
        config = self.ctx.config
        persona_id = self.persona_pick.currentData() or ""
        settings = self._persona_settings()
        fields = {"symbol": self.persona_symbol.currentData(), "color": self.persona_color.currentData(),
                  "voice": self.persona_voice.currentData(), "voice_style": self.persona_style.text().strip()[:200]}
        if persona_id:
            personas = [dict(p) for p in settings.get("personas") or []]
            for persona in personas:
                if persona["id"] == persona_id:
                    persona.update(fields, name=self.persona_name.text().strip() or persona["name"],
                                   text=self.persona_text.toPlainText().strip())
            config.set("nova.personas", personas)
        else:
            config.set("nova.nova_symbol", fields["symbol"])
            config.set("nova.nova_color", fields["color"])
            config.set("nova.nova_voice", fields["voice"])
            config.set("nova.nova_voice_style", fields["voice_style"])
        if persona_id == self._nova_brain.active_persona(self._persona_settings())["id"]:
            if fields["voice"]:  # die aktive spricht gleich mit der neuen Stimme
                config.set("nova.voice", fields["voice"])
            config.set("nova.voice_style", fields["voice_style"])
        self._persona_announce()
        self._persona_fill(persona_id)

    def _persona_new(self, base: dict | None = None) -> None:
        settings = self._persona_settings()
        personas = list(settings.get("personas") or [])
        persona = self._nova_brain.new_persona(i18n.translate("Neue Persönlichkeit"), personas)
        if base:
            persona.update({k: v for k, v in base.items() if k != "id"}, name=f"{base['name']} 2")
        self.ctx.config.set("nova.personas", personas + [persona])
        self._persona_fill(persona["id"])
        self.persona_name.setFocus()
        self.persona_name.selectAll()

    def _persona_duplicate(self) -> None:
        persona_id = self.persona_pick.currentData() or ""
        persona = next((p for p in self._nova_brain.all_personas(self._persona_settings()) if p["id"] == persona_id), None)
        if persona is not None:
            self._persona_new(persona)

    def _persona_delete(self) -> None:
        persona_id = self.persona_pick.currentData() or ""
        if not persona_id:
            return  # Nova bleibt immer
        if self._nova_brain.active_persona(self._persona_settings())["id"] == persona_id:
            self._persona_switch("")
        personas = [p for p in self._persona_settings().get("personas") or [] if p["id"] != persona_id]
        self.ctx.config.set("nova.personas", personas)
        self._persona_fill("")

    def _persona_activated(self, _index: int) -> None:
        self._persona_switch(self.persona_active.currentData() or "")
        self._persona_fill()

    def _persona_switch(self, persona_id: str) -> None:
        nova = getattr(self.ctx, "nova", None)
        if nova is not None and hasattr(nova, "switch_persona"):
            nova.switch_persona(persona_id)
        else:
            for field, value in self._nova_brain.persona_switch(self._persona_settings(), persona_id).items():
                self.ctx.config.set(f"nova.{field}", value)

    def _persona_announce(self) -> None:
        nova = getattr(self.ctx, "nova", None)
        if nova is not None and hasattr(nova, "persona_changed"):
            nova.persona_changed.emit()  # Name, Farbe und Symbol oben im Panel gleich anpassen

    # --- [Antigravity Start: Persönlichkeit speichern / zurücksetzen] ---
    def _save_nova_persona(self) -> None:
        nova_brain.save_custom_persona(self.nova_persona_edit.toPlainText())
        self._refresh_nova()

    def _reset_nova_persona(self) -> None:
        nova_brain.reset_persona()
        self.nova_persona_edit.setPlainText(nova_brain.default_persona())
        self._refresh_nova()
    # --- [Antigravity Ende] ---

    def show_active_hotkey(self, active: str) -> None:
        wanted = self.ctx.config.get("launcher.hotkey")
        if active == wanted:
            self.hotkey_status.setText(f"Aktiv: {active}")
        elif active:
            self.hotkey_status.setText(f"{wanted} ist von einem anderen Programm belegt. Aktiv ist: {active}")
        else:
            self.hotkey_status.setText(f"{wanted} ist belegt. Der Launcher ist über die Lupe in der Taskbar erreichbar.")

    def _start_page(self) -> Page:
        page = Page()
        form = page.group("Home-Menü")
        form.addRow("Windows-Taste öffnet", self._combo("start_menu.win_key", {
            "home": "PopWin Home-Menü", "launcher": "PopWin Suche", "windows": "Windows-Startmenü"}))
        form.addRow("Home-Menü öffnet auf", self._combo("start_menu.win_key_screen", {
            "cursor": "Dem Bildschirm mit der Maus", "primary": "Dem Hauptbildschirm"}))
        form.addRow(self._start_variants())
        form.addRow("Spalten (Raster)", self._spin("start_menu.columns", 1, 8))
        form.addRow("Icon-Größe", self._spin("start_menu.icon_size", 20, 64, " px"))
        form.addRow("Breite", self._spin("start_menu.width", 280, 900, " px"))
        form.addRow("Angepinnt", PinEditor(self.ctx, "start_menu.pinned"))
        return page

    def _start_variants(self) -> QWidget:
        """Aussehen des Home-Menüs als anklickbare Vorschaukarten; „Ausprobieren“ öffnet es gleich so."""
        from ui.start_menu import VARIANTS, VariantCard
        holder = QWidget()
        box = QVBoxLayout(holder)
        box.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.start_cards = []
        for key in VARIANTS:
            card = VariantCard(key)
            card.clicked.connect(lambda _c=False, k=key: self._pick_start_variant(k))
            row.addWidget(card)
            self.start_cards.append(card)
        row.addStretch(1)
        box.addLayout(row)
        line = QHBoxLayout()
        self.start_hint = QLabel("", objectName="Muted")
        line.addWidget(self.start_hint, 1)
        test = QPushButton("Ausprobieren", objectName="Secondary")
        test.clicked.connect(lambda: self.ctx.toggle_start_menu(None))
        line.addWidget(test)
        box.addLayout(line)
        self._mark_start_variant()
        return holder

    def _pick_start_variant(self, key: str) -> None:
        self.ctx.config.set("start_menu.layout", key)
        self._mark_start_variant()

    def _mark_start_variant(self) -> None:
        from ui.start_menu import VARIANTS, variant_of
        current = variant_of(self.ctx.config.get("start_menu"))
        for card in self.start_cards:
            card.setChecked(card.key == current)
        self.start_hint.setText(VARIANTS[current][1])

    def _fill_widgets(self) -> None:
        page = self.widget_page
        while page.box.count():
            item = page.box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        form = page.group("Widget hinzufügen")
        gallery = QPushButton("Widget-Galerie öffnen", objectName="Primary")
        gallery.clicked.connect(self.ctx.widgets.open_gallery)
        form.addRow(gallery)
        form = page.group("Aktive Widgets")
        specs = self.ctx.config.get("widgets")
        for spec in specs:
            button = QPushButton("Entfernen", objectName="Secondary")
            button.clicked.connect(lambda _=False, i=spec["id"]: (self.ctx.widgets.remove(i), self._fill_widgets()))
            form.addRow(WIDGET_LABELS.get(spec["type"], spec["type"]), button)
        page.note("Rechtsklick auf ein Widget öffnet die Galerie zum Hinzufügen und Anpassen. "
                                     "Mit der linken Maustaste lässt es sich verschieben.")

    def _show_nova_groups(self) -> None:
        """Ohne Nova bleibt auf ihrer Seite nur der Schalter zum Wiedereinschalten."""
        on = self.ctx.nova_enabled()
        self.nova_off_note.setVisible(not on)
        for tile in self.nova_page.tiles:
            tile.setVisible(on)

    # --- Übersicht -------------------------------------------------------------------
    def _overview_page(self, page: Page) -> Page:
        """Startseite: das Wichtigste zum Antippen, Sprünge zu den großen Seiten und die Einrichtung zum erneut Durchlaufen."""
        from ui.base import themed_menu
        from ui.theme_page import ThemeQuickPick
        form = page.group("Dein Design", full=True)
        self.theme_pick = ThemeQuickPick(self.ctx, lambda parent: themed_menu(self.ctx, parent))
        form.addRow(self.theme_pick)
        form = page.group("Schnell umschalten", full=True)
        grid = QGridLayout()
        grid.setSpacing(8)
        config = self.ctx.config
        switches = [
            ("Dunkler Modus", lambda: config.get("mode") == "dark", lambda on: self.ctx.theme.set_mode("dark" if on else "light")),
            ("Animationen", lambda: config.get("animations.enabled"), lambda on: config.set("animations.enabled", on)),
            ("Rote Zahlen an Icons", lambda: config.monitor()["task_badges"],
             lambda on: config.set_monitor(None, "task_badges", on)),
            ("Schwebendes Dock", lambda: config.monitor()["dock_floating"],
             lambda on: config.set_monitor(None, "dock_floating", on)),
            ("Taskbar ausblenden", lambda: config.monitor()["auto_hide"], lambda on: config.set_monitor(None, "auto_hide", on)),
            ("Topbar ausblenden", lambda: config.monitor()["topbar_auto_hide"],
             lambda on: config.set_monitor(None, "topbar_auto_hide", on)),
        ]
        self.overview_tiles = []
        for number, (label, read, write) in enumerate(switches):
            tile = QPushButton(label, objectName="QuickTile")
            tile.setCheckable(True)
            tile.setChecked(bool(read()))
            tile.setMinimumHeight(54)
            tile.toggled.connect(write)
            grid.addWidget(tile, number // 3, number % 3)
            self.overview_tiles.append(tile)
        form.addRow(grid)
        form = page.group("Häufig gebraucht", full=True)
        jumps = QGridLayout()
        jumps.setSpacing(8)
        for number, label in enumerate(("Themes", "Topbar", "Taskbar", "Hintergrund", "Profile", "Nova")):
            button = QPushButton(i18n.translate(label).replace("&", "&&"), objectName="Secondary")  # „&“ sonst Kürzel
            button.setMinimumHeight(40)
            button.clicked.connect(lambda _=False, name=label: self.open_named(name))
            jumps.addWidget(button, number // 3, number % 3)
        form.addRow(jumps)
        form = page.group("Einrichtung", full=True)
        row = QHBoxLayout()
        again = QPushButton("Einrichtung erneut starten", objectName="Primary")
        again.clicked.connect(lambda: self.ctx.show_setup())
        news = QPushButton("Was ist neu?", objectName="Secondary")
        news.clicked.connect(lambda: self.ctx.show_whats_new(force=True))
        row.addWidget(again)
        row.addWidget(news)
        row.addStretch(1)
        form.addRow(row)
        page.note("Theme, Leisten, Nova und Leistung in einem schönen Durchgang. Nichts geht dabei verloren.")
        return page

    def _share_page(self) -> Page:
        """Einstellungen als Datei weitergeben und automatische Sicherungen. Gespeicherte Stände sind jetzt Profile."""
        page = Page()
        form = page.group("Gespeicherte Einstellungen")
        form.addRow(page.text("Was früher ein Preset war, ist jetzt ein Profil mit „Alle Einstellungen“. Dort lässt es sich "
                              "auch fest übernehmen, exportieren und importieren."))
        profiles_button = QPushButton("Zu den Profilen", objectName="Secondary")
        profiles_button.clicked.connect(lambda: self.open_named("Profile"))
        form.addRow(profiles_button)

        form = page.group("Look an Freunde schicken")
        share_look = QPushButton("Meinen Look teilen …", objectName="Primary")
        share_look.clicked.connect(lambda: self.ctx.share_look())
        open_look = QPushButton("Look von einem Freund öffnen …", objectName="Secondary")
        open_look.clicked.connect(self._open_look)
        form.addRow(share_look)
        form.addRow(open_look)
        form.addRow(page.text("Design, Leisten und Widgets als eine Datei mit Vorschaubild. Beim Öffnen siehst du erst das Bild "
                              "und wählst, was du übernimmst."))
        form = page.group("Mit anderen teilen")
        export = QPushButton("Einstellungen exportieren …", objectName="Secondary")
        export.clicked.connect(self._export_settings)
        load = QPushButton("Einstellungen importieren …", objectName="Secondary")
        load.clicked.connect(self._import_settings)
        form.addRow(export)
        form.addRow(load)
        form = page.group("Automatische Backups")
        self.backup_list = QComboBox()
        self._fill_backups()
        restore = QPushButton("Backup zurückholen", objectName="Secondary")
        restore.clicked.connect(self._restore_backup)
        form.addRow("Stand vom", self.backup_list)
        form.addRow(restore)
        form.addRow(page.text("Bei jedem Start sichert PopWin die Einstellungen und behält die letzten fünf Stände. "
                              "Ist die Einstellungsdatei einmal kaputt, nimmt PopWin von selbst den neuesten Stand."))
        page.note("Die Datei enthält nur das Aussehen und die Einstellungen von PopWin. Nicht dabei sind Schlüssel, "
                  "Nova-Verbindungen, Notizen und Widgets, dein Hintergrundbild und was nur zu deinen Bildschirmen passt.")
        return page

    def _fill_backups(self) -> None:
        self.backup_list.clear()
        for file in config_manager.list_backups(self.ctx.config.path.parent / "backups"):
            stamp = file.stem.removeprefix("settings-")  # JJJJMMTT-HHMMSS
            label = f"{stamp[6:8]}.{stamp[4:6]}.{stamp[:4]}  {stamp[9:11]}:{stamp[11:13]}" if len(stamp) == 15 else stamp
            self.backup_list.addItem(label, str(file))

    def _restore_backup(self) -> None:
        file = self.backup_list.currentData()
        if not file:
            QMessageBox.information(self, "PopWin", "Es gibt noch kein Backup. Das erste entsteht beim nächsten Start.")
            return
        if QMessageBox.question(self, "PopWin", "Diesen Stand zurückholen? Deine jetzigen Einstellungen werden dabei ersetzt.")                 != QMessageBox.StandardButton.Yes:
            return
        try:
            config_manager.restore_backup(self.ctx.config, Path(file))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "PopWin", f"Konnte nicht übernommen werden: {exc}")
            return
        self.ctx.restart_ui()

    def _apply_file(self, path: Path, what: str) -> None:
        if QMessageBox.question(self, "PopWin", f"{what} übernehmen? Deine jetzigen Einstellungen werden dabei ersetzt. "
                                "Tipp: Leg vorher ein Profil mit „Alle Einstellungen“ an.") != QMessageBox.StandardButton.Yes:
            return
        try:
            config_manager.import_settings(self.ctx.config, path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "PopWin", f"Konnte nicht übernommen werden: {exc}")
            return
        self.ctx.theme.changed.emit()  # Stil, Hell/Dunkel und Kacheln liest der Theme-Manager direkt aus den Einstellungen
        self._refresh_monitor_pages()
        if QMessageBox.question(self, "PopWin", "Übernommen. PopWin jetzt neu starten, damit wirklich alles passt?")                 == QMessageBox.StandardButton.Yes:
            self.ctx.restart_ui()

    def _export_settings(self) -> None:
        target, _ = QFileDialog.getSaveFileName(self, "Einstellungen exportieren", str(Path.home() / "PopWin Einstellungen.json"),
                                                "PopWin-Einstellungen (*.json)")
        if target:
            config_manager.export_settings(self.ctx.config, Path(target), "Einstellungen")

    def _open_look(self) -> None:
        source, _ = QFileDialog.getOpenFileName(self, "Look öffnen", str(Path.home() / "Downloads"), "PopWin-Look (*.popwin-look)")
        if source:
            self.ctx.share_look(Path(source))

    def _import_settings(self) -> None:
        source, _ = QFileDialog.getOpenFileName(self, "Einstellungen importieren", str(Path.home()),
                                                "PopWin-Einstellungen (*.json)")
        if source:
            self._apply_file(Path(source), "Diese Einstellungen")

    def _start_updates_page(self) -> Page:
        """Was früher auf „Einrichtung“ stand und sonst nirgends hinpasst: Autostart, Updates, Neustart und Deaktivieren.
        Den Einrichtungs-Durchgang selbst startet ein Knopf auf der Startseite."""
        page = Page()
        form = page.group("Autostart")
        form.addRow(page.text("PopWin startet dann automatisch mit Windows. Dafür wird eine Verknüpfung "
                              "im Ordner shell:startup angelegt."))
        self.autostart = QCheckBox("Mit Windows starten")
        self.autostart.toggled.connect(lambda v: win_api.set_autostart(v, *app_shortcut("main")))
        form.addRow(self.autostart)

        form = page.group("Updates")
        form.addRow(page.text(f"Installiert: PopWin {VERSION}" + ("" if REPO else " · Für diese Ausgabe gibt es noch keine Update-Quelle.")))
        form.addRow(self._check("updates.auto_check", "Beim Start nach Updates suchen"))
        search = QPushButton("Jetzt nach Updates suchen", objectName="Secondary")
        self.update_state = page.text("")
        search.clicked.connect(self._search_updates)
        form.addRow(search)
        form.addRow(self.update_state)
        if is_dev():
            menu_open = dev_label("menu_open")
            if menu_open:
                dev = QPushButton(menu_open, objectName="Primary")
                dev.clicked.connect(self._open_dev_menu)
                form.addRow(dev)

        form = page.group("Pakete")
        form.addRow(page.text("Ein Paket bringt neue oder geänderte Teile von PopWin, etwa eine Vorabversion eines "
                              "Features. Von PopWin signierte Pakete sind geprüft; andere nur aus vertrauenswürdiger Quelle."))
        importing = QPushButton("Paket importieren …", objectName="Primary")
        importing.clicked.connect(lambda: self.ctx.import_package())
        form.addRow(importing)
        undoing = QPushButton("Letzten Import rückgängig", objectName="Secondary")
        undoing.clicked.connect(lambda: self.ctx.undo_package())
        form.addRow(undoing)
        form.addRow(self._check("packages.delete_source", "Original-Paket nach dem Import löschen"))
        from core import package_import
        from core.paths import PACKAGE_BACKUPS
        waiting = package_import.restart_pending(PACKAGE_BACKUPS)
        if waiting:  # importiert, aber PopWin läuft noch mit dem alten Stand
            form.addRow(page.text(i18n.translate("Importiert, wirkt nach dem Neustart von PopWin: {}").replace(
                "{}", ", ".join(waiting))))
            now = QPushButton("Jetzt neu starten", objectName="Primary")
            now.clicked.connect(self.ctx.restart_ui)
            form.addRow(now)
        page.note("Mehrere Pakete auf einmal: im Dateidialog mehrere wählen, weitere doppelklicken oder auf den "
                  "Import-Dialog ziehen. PopWin sortiert sie so, wie sie aufeinander aufbauen.")

        form = page.group("Beenden")
        restart = QPushButton("PopWin neu starten", objectName="Secondary")
        restart.clicked.connect(self.ctx.restart_ui)
        form.addRow(restart)
        stop = QPushButton("PopWin deaktivieren", objectName="Danger")
        stop.clicked.connect(self.ctx.disable_ui)
        form.addRow(stop)
        return page

    def _hide_taskbar_group(self, page: Page) -> None:
        form = page.group("Windows-Taskleiste ausblenden")
        form.addRow(page.text(
            "Die normale Taskleiste ist ausgeblendet, solange PopWin läuft und eine eigene Taskbar aktiv ist. "
            "Beim Beenden kommt sie automatisch zurück, auch nach einem Absturz. Notfall: "
            "Strg + Alt + Umschalt + K beendet PopWin sofort, und der Startmenü-Eintrag "
            "<b>Windows-Taskleiste wiederherstellen</b> holt sie von Hand zurück."))
        self.hide_taskbar = QCheckBox("Windows-Taskleiste ausblenden")
        self.hide_taskbar.toggled.connect(self.ctx.set_native_taskbar_hidden)
        form.addRow(self.hide_taskbar)

    def _refresh_setup(self) -> None:
        for box, value in ((self.autostart, win_api.autostart_enabled()),
                           (self.hide_taskbar, self.ctx.config.get("shell.hide_native_taskbar"))):
            box.blockSignals(True)
            box.setChecked(value)
            box.blockSignals(False)
        self._refresh_keys()



class WeatherPlaceNote(QLabel):
    """Zeigt unter dem Eingabefeld, welchen Ort Open-Meteo zum eingegebenen Namen gefunden hat."""

    def __init__(self, ctx):
        super().__init__(objectName="Muted", wordWrap=True)
        from core import weather
        self.ctx = ctx
        service = weather.service(ctx)
        service.changed.connect(self.refresh)  # Methode eines QObjects: Qt trennt das beim Löschen der Seite selbst
        self.refresh(service.state)

    def refresh(self, state: dict | None = None) -> None:
        config = self.ctx.config
        place, city = config.get("weather.place") or "", config.get("weather.city") or ""
        if not city:
            self.setText("Stadtname eingeben, zum Beispiel Berlin. Das Wetter kommt von Open-Meteo, ohne Konto.")
        elif (state or {}).get("status") == "missing":
            self.setText("Diesen Ort gibt es bei Open-Meteo nicht.")
        elif place and (config.get("weather.found_for") or "").casefold() == city.casefold():
            self.setText(f"Gefunden: {place}")
        else:
            self.setText("Ort wird gesucht …")
