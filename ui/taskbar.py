"""Dock: Start, angeheftete und laufende Apps, Now Playing, Papierkorb."""
from __future__ import annotations

import math
import os
import re
import time
from pathlib import Path

import shiboken6
from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRegion
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QBoxLayout, QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy, QVBoxLayout, QWidget,  # [Antigravity]
    QLayout,
)

from core import i18n, taskbar_folders, win_api
from core.monitor_manager import native_rect
from core.media_controller import position_now
from ui.animation import duration_of
from core.notifications import badge_count, badge_text, hide_ids, notice_labels, notices_of, visible_notices
from core.task_progress import BUSY, ERROR, PAUSED, progress_for, titles_badge
from core.replacements import launch, taskbar_slot
from core.window_tiles import MAXIMIZE, TILES, next_window
from core.dev import dev_label, is_claude_window, is_dev, make_claude_button
from ui.animation import animation_duration
from ui.clock_place import ClockFace, ClockPill
from ui.dock_tools import TOOL_ITEMS, ToolRow
from ui.drag_switch import DragHover
from ui.one_player import ONE_STYLES, OnePill
from ui import sidebar  # [Antigravity]
from ui.base import BarWindow, G, IconButton, NovaButton, PopupPanel, blank_icon, glyph_icon, icon_for_target, icon_later, in_hot_zone, set_prop, themed_menu  # noqa: F401
from ui.calendar_panel import OpensCalendar
from ui.shelf import ShelfButton


NOVA_ICON = 24


def format_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}".replace(".", ",")
        value /= 1024
    return f"{value:.1f} TB".replace(".", ",")


def aligned_x(align: str, left: int, right: int, width: int) -> int:
    return {"left": left, "right": right - width}.get(align, (left + right - width) // 2)


def pin_for_path(path: str) -> dict:
    """Pin für eine abgelegte Datei. Bei Verknüpfungen merkt "exe", welches Programm dahintersteckt,
    damit das laufende Programm mit dem Pin zusammenfällt statt ein zweites Icon zu bekommen."""
    name = os.path.splitext(os.path.basename(path))[0] or path
    pin = {"name": name, "target": path}
    if path.lower().endswith(".lnk"):
        exe = os.path.basename(win_api.shortcut_target(path)).lower()
        if exe == "update.exe":  # Discord & Co. starten über einen Updater, laufen aber als <Name>.exe
            exe = f"{name.lower()}.exe"
        elif not exe and "explorer" in name.lower():  # Die Explorer-Verknüpfung hat kein Dateiziel
            exe = "explorer.exe"
        if exe:
            pin["exe"] = exe
    return pin


def pin_key(pin: dict) -> str:
    """Store-Apps haben kein .exe-Ziel; "exe" verknüpft den Pin mit dem laufenden Prozess."""
    return pin.get("exe") or os.path.basename(pin["target"].replace("\\", "/")).lower()


MIN_NAME_MATCH = 4  # kürzere Namen träfen zufällig fremde Programme


def plain_name(text: str) -> str:
    return "".join(character for character in text.lower() if character.isalnum())


def pin_key_of_window(exe: str, pins: list[dict]) -> str:
    """Der Pin, zu dem ein laufendes Programm gehört, auch wenn die .exe anders heißt als die Verknüpfung:
    Die WhatsApp-Verknüpfung startet zum Beispiel WhatsApp.Root.exe aus dem Store-Paket. Leer, wenn keiner passt."""
    package = win_api.packaged_app_target(exe).lower()
    stem = plain_name(os.path.basename(exe).split(".")[0])
    for pin in pins:
        if package and pin["target"].lower() == package:
            return pin_key(pin)
    for pin in pins:
        if len(stem) >= MIN_NAME_MATCH and plain_name(pin["name"]) == stem:
            return pin_key(pin)
    return ""


def web_app_name(app_id: str, title: str) -> str:
    """15EF7777.Crunchyroll_mgdgtskya6f22!App heißt Crunchyroll; installierte Seiten nennt nur der Fenstertitel."""
    match = re.match(r"[^.]+\.([^_!]+)_", app_id)
    return match[1] if match else title.split(" - ")[0].strip()


def web_app_key(app_id: str, name: str, pins: list[dict]) -> str:
    """Web-Apps bekommen ein eigenes Icon und fallen mit ihrem Pin zusammen, nie mit dem Browser."""
    target = f"shell:AppsFolder\\{app_id}".lower()
    for pin in pins:
        if pin["target"].lower() == target or (len(plain_name(name)) >= MIN_NAME_MATCH and plain_name(pin["name"]) == plain_name(name)):
            return pin_key(pin)
    return f"webapp:{app_id.lower()}"


def merge_pins(pinned: list[dict], new: list[dict]) -> list[dict]:
    known = {pin_key(p) for p in pinned}
    merged = list(pinned)
    for pin in new:
        if pin_key(pin) not in known:
            known.add(pin_key(pin))
            merged.append(pin)
    return merged


def ordered_keys(keys: list[str], order: list[str]) -> list[str]:
    """Feste Reihenfolge: Bekannte stehen wie gespeichert, Neue kommen hinten dazu."""
    position = {key: index for index, key in enumerate(order)}
    return sorted(keys, key=lambda key: position.get(key, len(order)))


def moved_key(keys: list[str], key: str, index: int) -> list[str]:
    rest = [k for k in keys if k != key]
    rest.insert(max(0, min(index, len(rest))), key)
    return rest


def folder_order(order: list[str], shown: list[str]) -> list[str]:
    """Gemerkte Reihenfolge mit Ordner-Chips: jeder steht direkt vor dem ersten seiner Apps, wie in `shown`."""
    result = [key for key in order if not key.startswith(taskbar_folders.FOLDER_PREFIX)]
    for index, key in enumerate(shown):
        if not key.startswith(taskbar_folders.FOLDER_PREFIX):
            continue
        first = next((k for k in shown[index + 1:] if not k.startswith(taskbar_folders.FOLDER_PREFIX)), None)
        result.insert(result.index(first) if first in result else len(result), key)
    return result


def synced_order(shared: list[str], pins: list[str], groups: list[str]) -> list[str]:
    """Für jede Taskbar dieselbe Folge: angeheftete Apps vorn, offene dahinter, verschoben wird nur innerhalb."""
    pinned = [key for key in shared if key in pins] + [key for key in pins if key not in shared]
    running = [key for key in shared if key not in pins] + [key for key in groups if key not in pins and key not in shared]
    return pinned + running


def shows_all_windows(window_filter: str, primary: bool) -> bool:
    """smart: Hauptmonitor zeigt alles, Nebenmonitore ihre eigenen. own/all: überall gleich."""
    if window_filter == "smart":
        return primary
    return window_filter == "all"


def task_state(groups: dict, foreground: int, is_minimized, notices: list, options: tuple) -> tuple:
    """Alles, wovon das Aussehen der Task-Icons abhängt, als vergleichbarer Wert: Fenster samt Titel und Zustand,
    das aktive Fenster, Benachrichtigungen und die Anzeige-Optionen."""
    tasks = tuple((key, group["target"], group["name"],
                   tuple((w.hwnd, w.title, bool(is_minimized(w.hwnd))) for w in group["windows"]))
                  for key, group in groups.items())
    return tasks, foreground, tuple(notices), options


MEDIA_WIDTHS = {"controls": 118, "cover": 88}  # die anderen Stile nehmen die eingestellte Breite
SEARCH_WIDTHS = {"pill": 96, "field": 170, "wide": 260}
GLIDE_MS = 170  # wie schnell die Icons Platz machen
# Form der Taskbar, eine Auswahl statt Breite plus Haken „schwebend“: Schwebend ist so breit wie die Icons, nur runder
# und mit Abstand zum Rand.
DOCK_KINDS = {"full": "Ganze Bildschirmbreite", "fit": "Nur so breit wie die Icons",
              "float": "Schwebendes Dock (runde Pille mit Abstand zum Rand)"}


def dock_kind(profile: dict) -> str:
    return "float" if profile.get("dock_floating") else ("fit" if profile.get("dock_style") == "fit" else "full")


def dock_kind_fields(kind: str) -> dict:
    """Die beiden gespeicherten Felder zu einer Form."""
    return {"dock_style": "full" if kind == "full" else "fit", "dock_floating": kind == "float"}


FOLD_HOLD_MS = 300  # so lange ein gezogenes Icon über der Mitte eines anderen halten, bis daraus ein Ordner wird
FOLDER_LINE = 2.5  # Stärke der Ordnerlinie unter aufgeklappten Apps
FOLD_ZONE = 0.3  # Anteil der Icon-Breite um die Mitte, in dem Halten einen Ordner bildet statt umzuordnen
SHARED_ORDER = "alle"  # Eintrag in taskbar.order, wenn die Icons synchron sind
UNLIMITED_WIDTH = 16777215  # Qts QWIDGETSIZE_MAX, in PySide nicht verfügbar
LOGO = Path(__file__).resolve().parent.parent / "assets" / "popwin.png"
MAX_WINDOW_ICON_CACHE = 128
WINDOW_ICON_TTL_S = 15.0  # Programme ändern ihr Fenstersymbol (Badges in Teams/Discord) - ab und zu neu lesen
# Schlüssel (hwnd, pid): Windows vergibt alte HWNDs neu, dann darf nicht das Symbol des alten Fensters erscheinen.
_window_icon_cache: dict[tuple[int, int], tuple[QIcon, float]] = {}


def media_progress(position: float, duration: float, playing: bool, elapsed: float) -> float:
    """Anteil 0..1 des Songs. Windows meldet die Stelle nur ab und zu, dazwischen läuft sie hier weiter."""
    if duration <= 0:
        return 0.0
    now = position + (elapsed if playing else 0.0)
    return max(0.0, min(1.0, now / duration))


def cover_crop(width: int, height: int, box_width: int, box_height: int) -> tuple[int, int, int, int]:
    """Ausschnitt eines Bildes, der die Box ganz füllt (mittig, nichts verzerrt): x, y, Breite, Höhe."""
    if width <= 0 or height <= 0 or box_width <= 0 or box_height <= 0:
        return 0, 0, max(0, width), max(0, height)
    scale = max(box_width / width, box_height / height)
    w, h = min(width, round(box_width / scale)), min(height, round(box_height / scale))
    return (width - w) // 2, (height - h) // 2, w, h


CARD_STYLE = """
#MediaBox[oneui="true"] { background: transparent; border: none; }
#MediaBox[card="true"] #IconButton { font-size: 10px; padding: 0px 4px; background: transparent; border: none; }
#MediaBox[card="true"][tall="true"] #IconButton { font-size: 15px; padding: 2px 8px; }
#MediaBox[card="true"] #MediaTitle { font-size: 11px; }
#MediaBox[card="true"][tall="true"] #MediaTitle { font-size: 14px; font-weight: 600; }
#MediaBox[card="true"] #MediaArtist { font-size: 10px; }
#MediaBox[card="true"][tall="true"] #MediaArtist { font-size: 11px; }
"""
CARD_RADIUS = 10
TASKBAR_LINE_INSET = 22  # so weit ist die Fortschrittslinie in der Taskbar links und rechts eingerückt
PROGRESS_MS = 1000
CARD_COVER = 92  # Cover links im Medien-Widget, so hoch wie die ganze Karte
COVER_FADE_FROM = 0.45  # ab hier läuft das Cover nach rechts in den dunklen Grund aus
CARD_FILL = {"dark": QColor(10, 10, 12, 240), "light": QColor(248, 248, 250, 235)}  # Grund der Widget-Karte


def rounded_pixmap(pixmap: QPixmap, radius: float) -> QPixmap:
    result = QPixmap(pixmap.size())
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(result.rect()), radius, radius)
    painter.setClipPath(path)
    painter.drawPixmap(0, 0, pixmap)
    painter.end()
    return result


def faded_cover(square: QPixmap, radius: float) -> QPixmap:
    """Cover mit runden Ecken, das nach rechts weich ausläuft - wie beim Player, den der Nutzer als Vorbild schickte."""
    result = rounded_pixmap(square, radius)
    painter = QPainter(result)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    fade = QLinearGradient(0, 0, result.width(), 0)
    fade.setColorAt(0, QColor(0, 0, 0, 255))
    fade.setColorAt(COVER_FADE_FROM, QColor(0, 0, 0, 255))
    fade.setColorAt(1, QColor(0, 0, 0, 0))
    painter.fillRect(result.rect(), fade)
    painter.end()
    return result


class MediaProgress(QWidget):
    """Dünne Linie: wie weit der Song schon ist."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.value = 0.0
        self.light = False
        self.setFixedHeight(3)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_value(self, value: float) -> None:
        if abs(value - self.value) > 0.001:
            self.value = value
            self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        base = 0 if self.light else 255
        rect = QRectF(self.rect())
        painter.setBrush(QColor(base, base, base, 60))
        painter.drawRoundedRect(rect, 1.5, 1.5)
        painter.setBrush(QColor(base, base, base, 220))
        painter.drawRoundedRect(QRectF(0, 0, rect.width() * self.value, rect.height()), 1.5, 1.5)


class MediaBox(QWidget):
    """Now Playing - wird auch vom Desktop-Widget genutzt. Im Stil "full" eine Karte wie in Windows:
    das Cover füllt den Hintergrund, Titel, Fortschritt und Knöpfe stehen mittig darauf."""

    def __init__(self, ctx, compact: bool = False, width: int = 250, tall: bool = False):
        super().__init__(objectName="MediaBox")
        self.ctx = ctx
        self.tall = tall  # im Desktop-Widget ist Platz für Künstler und größere Knöpfe
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(CARD_STYLE)
        set_prop(self, "tall", tall)
        self.setFixedWidth(width)
        self.thumb = QLabel(self)  # alle mit Eltern, sonst blitzen sie beim Umbau als eigenes Fenster auf
        self.title = QLabel(self, objectName="MediaTitle")
        self.artist = QLabel(self, objectName="MediaArtist")
        self.progress = MediaProgress(self)
        self.prev = IconButton(G.PREV, "Zurück", self)
        self.play = IconButton(G.PLAY, "Wiedergabe/Pause", self)
        self.next = IconButton(G.NEXT, "Weiter", self)
        self.prev.clicked.connect(ctx.media.previous)
        self.play.clicked.connect(ctx.media.play_pause)
        self.next.clicked.connect(ctx.media.next)
        self._thumb_data = None
        self._cover = QPixmap()  # ganzes Cover, für den Kartenhintergrund
        self._background = QPixmap()  # in der Leiste: das auslaufende Cover links
        self._last = None
        self._position = (0.0, 0.0, False, 0.0)  # Stelle, Länge, läuft, seit wann (monotonic)
        self._ticker = QTimer(self)
        self._ticker.setInterval(PROGRESS_MS)
        self._ticker.timeout.connect(self._tick)
        self.card = None
        self.allowed = True
        self.style_name = "full"
        self.full_width = width
        self.one = OnePill(ctx, self)  # One-UI-Player, nur in der Taskbar (Stile oneui_pill und oneui_slim)
        self.one.hide()
        self.set_compact(compact)
        ctx.media.updated.connect(self.update_media)
        self.update_media(ctx.last_media)

    def set_compact(self, compact: bool) -> None:
        """Vom UI-Stil vorgegeben: Kompakte Themes haben keinen Platz für Cover und Künstler."""
        self.theme_compact = compact
        self._apply_style()

    def set_style(self, style: str, width: int) -> None:
        self.style_name = style
        self.full_width = width
        self._apply_style()

    def _arrange(self, card: bool) -> None:
        """Karte (alles mittig untereinander) oder Zeile (Cover, Text, Knöpfe nebeneinander)."""
        if card == self.card:
            return
        self.card = card
        set_prop(self, "card", card)
        if self.layout() is not None:
            shiboken6.delete(self.layout())  # alte Anordnung wegwerfen; die Knöpfe und Texte bleiben Kinder der Box
        center = Qt.AlignmentFlag.AlignHCenter
        for label in (self.title, self.artist):
            label.setAlignment(center if card else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if card:
            if self.tall:  # im Widget füllt links das Cover die ganze Höhe, rechts daneben steht alles Übrige
                outer = QHBoxLayout(self)
                outer.setContentsMargins(0, 0, 12, 0)
                outer.setSpacing(4)
                outer.addWidget(self.thumb, 0, Qt.AlignmentFlag.AlignVCenter)
                column = QVBoxLayout()
                outer.addLayout(column, 1)
                column.setContentsMargins(0, 8, 0, 6)
            else:  # Leiste: das Cover malt paintEvent links über die ganze Höhe, daneben steht der Rest
                column = QVBoxLayout(self)
                column.setContentsMargins(self._cover_side() + 2, 3, 8, 2)
            column.setSpacing(3 if self.tall else 0)  # in der Leiste feste Abstände, sonst wird sie höher
            column.addStretch(1)
            column.addWidget(self.title)
            column.addWidget(self.artist)
            column.addSpacing(4)
            line = QHBoxLayout()  # in der Leiste etwas eingerückt, damit sie nicht an den Rand stößt
            inset = 0 if self.tall else TASKBAR_LINE_INSET // 3
            line.setContentsMargins(inset, 0, inset, 0)
            line.addWidget(self.progress)
            column.addLayout(line)
            self.progress.setFixedHeight(3 if self.tall else 2)
            column.addSpacing(2 if self.tall else 4)
            buttons = QHBoxLayout()
            buttons.setSpacing(6 if self.tall else 8)
            buttons.addStretch(1)
            for button in (self.prev, self.play, self.next):
                buttons.addWidget(button)
            buttons.addStretch(1)
            column.addLayout(buttons)
            column.addStretch(1)
            return
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 2, 4, 2)
        row.setSpacing(6)
        text = QVBoxLayout()
        text.setSpacing(0)
        text.setContentsMargins(0, 0, 0, 0)
        text.addStretch(1)
        text.addWidget(self.title)
        text.addWidget(self.artist)
        text.addStretch(1)
        row.addWidget(self.thumb)
        row.addLayout(text, 1)
        for button in (self.prev, self.play, self.next):
            row.addWidget(button)

    def _apply_style(self) -> None:
        style = self.style_name
        one = style in ONE_STYLES and not self.tall
        self.one.setVisible(one)
        set_prop(self, "oneui", one)  # die Pille malt ihren Hintergrund selbst, ohne Kasten des Themes dahinter
        self.ctx.media.want_sessions = self.ctx.media.want_sessions or one
        if one:  # die Pille ersetzt alles andere in der Box
            self._arrange(False)
            for widget in (self.thumb, self.title, self.artist, self.progress, self.prev, self.play, self.next):
                widget.setVisible(False)
            self.one.set_style(style)
            self.setFixedWidth(self.one.width_for(self.full_width))
            self.one.setGeometry(self.rect())
            set_prop(self, "card", False)
            return
        self.compact = self.theme_compact or style == "compact"
        card = style == "full" and (self.tall or not self.theme_compact)
        self._arrange(card)
        side = CARD_COVER if card else 26 if self.compact else 38
        self.thumb.setVisible((card and self.tall) or (not card and (style == "cover" or (style == "full" and not self.compact))))
        self.thumb.setFixedSize(side, side)
        if card and self.tall:
            self.setFixedHeight(CARD_COVER)
        else:
            self.setMinimumHeight(0)
            self.setMaximumHeight(UNLIMITED_WIDTH)
        self.title.setVisible(style in ("full", "compact"))
        self.artist.setVisible((card and self.tall) or (style == "full" and not self.compact and not card))
        self.progress.setVisible(card)
        self.prev.setVisible(style != "cover")
        self.next.setVisible(style != "cover")
        self.play.setVisible(True)  # die One-UI-Pille hatte ihn versteckt
        self.setFixedWidth(MEDIA_WIDTHS.get(style, self.full_width))
        self._thumb_data = None  # das Cover wird in der neuen Größe neu zugeschnitten
        self._background = QPixmap()
        for widget in (self, self.title, self.artist, self.prev, self.play, self.next):
            widget.style().unpolish(widget)  # die Karten-Regeln hängen an Eigenschaften der Box
            widget.style().polish(widget)

    def update_media(self, media: dict | None) -> None:
        self._last = media
        self.setVisible(self.allowed and bool(media and media["title"]))
        if not media:
            self._ticker.stop()
            return
        if self.one.isVisibleTo(self):
            self.one.update_media(media)
            return
        self._fit_text(media)
        self.title.setToolTip(f"{media['title']}\n{media['artist']}".strip())
        self.play.setText(G.PAUSE if media["playing"] else G.PLAY)
        duration = float(media.get("duration") or 0)
        self._position = (position_now(media), duration, bool(media["playing"]), time.monotonic())
        self.progress.setVisible(self.card and duration > 0)
        self._tick()
        if self.card and media["playing"] and duration > 0:
            self._ticker.start()
        else:
            self._ticker.stop()
        if media["thumbnail"] != self._thumb_data:
            self._thumb_data = media["thumbnail"]
            pixmap = QPixmap()
            self._cover = QPixmap()
            self._background = QPixmap()
            if self._thumb_data and pixmap.loadFromData(self._thumb_data):
                self._cover = pixmap
                side = self.thumb.height()
                # Viele Streams liefern 16:9 - mittig quadratisch zuschneiden.
                scaled = pixmap.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                       Qt.TransformationMode.SmoothTransformation)
                x, y = (scaled.width() - side) // 2, (scaled.height() - side) // 2
                square = scaled.copy(x, y, side, side)
                if self.card and self.tall:
                    square = faded_cover(square, CARD_RADIUS)
                elif self.card:
                    square = rounded_pixmap(square, 8)
                self.thumb.setPixmap(square)
            else:
                self.thumb.clear()
            self.update()

    def _fit_text(self, media: dict) -> None:
        width = self.width() - 16 - (CARD_COVER + 4 if self.tall else self._cover_side()) if self.card else max(60, self.width() - (100 if self.compact else 150))
        metrics = self.title.fontMetrics()
        self.title.setText(metrics.elidedText(media["title"], Qt.TextElideMode.ElideRight, width))
        self.artist.setText(self.artist.fontMetrics().elidedText(media["artist"], Qt.TextElideMode.ElideRight, width))

    def _tick(self) -> None:
        position, duration, playing, since = self._position
        self.progress.light = self._light()
        self.progress.set_value(media_progress(position, duration, playing, time.monotonic() - since))

    def _light(self) -> bool:
        return getattr(self.ctx.theme, "mode", "dark") == "light"

    def _cover_side(self) -> int:
        """In der Leiste ist das Cover so breit, wie die Karte hoch ist."""
        return max(1, self.height())

    def resizeEvent(self, event) -> None:
        self._background = QPixmap()
        self.one.setGeometry(self.rect())
        super().resizeEvent(event)
        if self.card and not self.tall and self.layout() is not None:
            margins = self.layout().contentsMargins()
            if margins.left() != self._cover_side() + 2:  # nur waagerecht, die Höhe bleibt
                self.layout().setContentsMargins(self._cover_side() + 2, margins.top(), margins.right(), margins.bottom())
            if self._last:
                self._fit_text(self._last)  # Titel passend zur neuen Breite kürzen

    def _card_background(self) -> QPixmap:
        """Leiste: Cover quadratisch zugeschnitten, mit runden Ecken und nach rechts auslaufend."""
        side = self._cover_side()
        if self._background.isNull() or self._background.height() != side:
            x, y, w, h = cover_crop(self._cover.width(), self._cover.height(), side, side)
            square = self._cover.copy(x, y, w, h).scaled(side, side, Qt.AspectRatioMode.IgnoreAspectRatio,
                                                         Qt.TransformationMode.SmoothTransformation)
            self._background = faded_cover(square, CARD_RADIUS)
        return self._background

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self.card or self.width() < 2 or self.height() < 2:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), CARD_RADIUS, CARD_RADIUS)
        # Ruhiger dunkler Grund, das Cover links läuft hinein. Im Widget ist das Cover ein eigenes Label.
        painter.fillPath(path, CARD_FILL["light" if self._light() else "dark"])
        if self.tall or self._cover.isNull():
            return
        painter.setClipPath(path)
        painter.drawPixmap(0, 0, self._card_background())


class Trash(IconButton):
    def __init__(self, ctx, theme_name: str):
        super().__init__(G.TRASH, "Papierkorb", name="Trash")
        self.ctx = ctx
        self.theme_name = theme_name
        self.setAcceptDrops(True)
        self.clicked.connect(lambda: os.startfile("shell:RecycleBinFolder"))

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls() and all(u.isLocalFile() for u in event.mimeData().urls()):
            set_prop(self, "dropping", True)
            event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:
        set_prop(self, "dropping", False)

    def dropEvent(self, event) -> None:
        set_prop(self, "dropping", False)
        paths = [u.toLocalFile() for u in event.mimeData().urls()]
        event.acceptProposedAction()
        # Der Explorer wartet, bis dieser Handler zurückkehrt - erst danach löschen.
        QTimer.singleShot(0, lambda: win_api.move_to_recycle_bin(paths))

    def contextMenuEvent(self, event) -> None:
        # --- [Antigravity Start] Selbstreparatur bei Rechtsklick auf den Papierkorb (Rest: Claude Code) ---
        if isinstance(self.window(), Dock):
            self.window().repair(rebuild=False)
        # --- [Antigravity Ende] ---
        count, size = win_api.recycle_bin_info()
        menu = themed_menu(self.ctx, self, self.theme_name)
        info = menu.addAction(f"{count} Elemente · {format_size(size)}")
        info.setEnabled(False)
        menu.addSeparator()
        empty = menu.addAction("Papierkorb leeren")
        empty.setEnabled(count > 0)
        empty.triggered.connect(lambda: win_api.empty_recycle_bin(int(self.window().winId())))
        menu.popup(event.globalPos())
        win_api.force_foreground(int(menu.winId()))


MAGNIFY_TOP = 1.4  # so viel größer wird das Icon direkt unter der Maus
MAGNIFY_REACH = 2.5  # so viele Icon-Breiten weit wirkt die Vergrößerung zur Seite
MAGNIFY_MS = 16
MAGNIFY_SMOOTH = 0.055  # Zeitkonstante fürs weiche Nachziehen der Größe in Sekunden
APPROACH_MS = 90  # so oft schaut die Taskbar, ob die Maus näher kommt, solange die Vergrößerung an ist
APPROACH_ZONE = 1.6  # ab so vielen Leistenhöhen Abstand beginnen die Icons zu wachsen
FIXED_KEYS = ("start", "search", "apps", "media", "nova", "shelf", "trash", "desktop")
FIXED_GLIDE_MS = 170


def dock_order_of(value) -> list[str]:
    """Bereinigte Reihenfolge der festen Knöpfe: Unbekanntes fällt weg, Fehlendes kommt an seinen Standardplatz."""
    order = [key for key in dict.fromkeys(value or []) if key in FIXED_KEYS]
    for index, key in enumerate(FIXED_KEYS):
        if key not in order:
            before = [k for k in FIXED_KEYS[:index] if k in order]
            order.insert(order.index(before[-1]) + 1 if before else 0, key)
    return order


def nearness(cursor_x: int, cursor_y: int, left: int, top: int, right: int, bottom: int, edge: str, zone: float,
             side_reach: float) -> float:
    """0 = weit weg, 1 = auf der Leiste. Zählt nur der Abstand zur Bildschirmseite hin (von oben bei unten
    liegender Taskbar); seitlich gilt ein Streifen in Breite der Leiste plus `side_reach`."""
    if edge in ("left", "right"):
        if not top - side_reach <= cursor_y <= bottom + side_reach:
            return 0.0
        distance = (cursor_x - right) if edge == "left" else (left - cursor_x)
    else:
        if not left - side_reach <= cursor_x <= right + side_reach:
            return 0.0
        distance = (top - cursor_y) if edge == "bottom" else (cursor_y - bottom)
    if distance <= 0:  # auf der Leiste oder zwischen ihr und dem Bildschirmrand
        return 1.0
    value = max(0.0, 1.0 - distance / max(zone, 1.0))
    return value * value * (3 - 2 * value)  # weich hinein, kein Ruck an der Grenze


def magnify_follow(elapsed: float, smooth: float) -> float:
    """Anteil des Wegs zum Ziel, den ein Icon in `elapsed` Sekunden schafft. Exponentiell und damit unabhängig
    davon, wie gleichmäßig der Timer kommt; smooth = 0 heißt sofort am Ziel."""
    if smooth <= 0:
        return 1.0
    return 1.0 - math.exp(-max(0.0, min(elapsed, 0.1)) / smooth)


def magnify_scale(distance: float, reach: float, top: float = MAGNIFY_TOP) -> float:
    """Wie am Mac: direkt unter der Maus am größten, zur Seite weich abfallend, ab `reach` normal groß."""
    if reach <= 0 or distance >= reach:
        return 1.0
    return 1.0 + (top - 1.0) * 0.5 * (1.0 + math.cos(math.pi * max(0.0, distance) / reach))


def mark_y(button_top: int, button_height: int, icon: int, bar_height: int, mark: int) -> float:
    """Genau mittig zwischen Unterkante des Icons und Rand der Leiste."""
    icon_bottom = button_top + (button_height + icon) / 2
    return round((icon_bottom + bar_height - 1) / 2 - mark / 2)


class TaskMarks(QWidget):
    """Malt die Indikatoren über die ganze Leiste: Der Knopf endet vor dem Rand, in ihm kämen sie nicht bis zur Mitte."""

    def __init__(self, dock: "Dock", parent: QWidget):
        super().__init__(parent)
        self.dock = dock
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(parent.rect())
        parent.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.Resize:
            self.setGeometry(watched.rect())
        return False

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        self._paint_folder_lines(painter)  # zuerst: die Fenster-Indikatoren liegen darüber
        self._paint_fold_hint(painter)
        painter.setPen(Qt.PenStyle.NoPen)
        for button in self.dock._buttons.values():
            if button.isVisible():
                button.paint_mark(painter, self.mapFromGlobal(button.mapToGlobal(QPoint(0, 0))), self.height())
        painter.end()

    def _paint_fold_hint(self, painter: QPainter) -> None:
        """Halb durchsichtiges Rechteck um das Icon, auf das gerade ein anderes gezogen und gehalten wird."""
        target = getattr(self.dock, "_fold_hint", None)
        if target is None or not shiboken6.isValid(target) or not target.isVisible():
            return
        color = QColor(self.dock.meta()["ind"])
        origin = self.mapFromGlobal(target.mapToGlobal(QPoint(0, 0)))
        box = QRectF(QRect(origin, target.size())).adjusted(-2, -2, 2, 2)
        fill = QColor(color)
        fill.setAlpha(60)
        edge = QColor(color)
        edge.setAlpha(170)
        painter.save()
        painter.setBrush(fill)
        painter.setPen(QPen(edge, 1.5))
        painter.drawRoundedRect(box, 10, 10)
        painter.restore()

    def _paint_folder_lines(self, painter: QPainter) -> None:
        """Wie Browser-Tabgruppen: eine Linie in der Ordnerfarbe unter dem Chip und all seinen Apps, ganz am Rand der
        Leiste, mit weichem Schein. Sie läuft zum Ende hin leicht aus und wächst beim Aufklappen mit den Apps."""
        for chip in self.dock._buttons.values():
            if not isinstance(chip, FolderButton) or not chip.isVisible() or not chip.chip \
                    or chip.folder.get("collapsed", True):
                continue
            members = [self.dock._buttons[m] for m in chip.folder.get("members", [])
                       if m in self.dock._buttons and self.dock._buttons[m].isVisible()]
            parts = [chip, *members]
            origins = [self.mapFromGlobal(part.mapToGlobal(QPoint(0, 0))) for part in parts]
            color = chip.color()
            vertical = self.dock.edge in ("left", "right")
            if vertical:
                start = min(o.y() for o in origins) + 6
                end = max(o.y() + p.height() for o, p in zip(origins, parts)) - 6
                x = self.width() - FOLDER_LINE - 1 if self.dock.edge == "left" else 1
                line = QRectF(x, start, FOLDER_LINE, max(0, end - start))
                fade = QLinearGradient(0, start, 0, end)
            else:
                start = min(o.x() for o in origins) + 6
                end = max(o.x() + p.width() for o, p in zip(origins, parts)) - 6
                y = 1 if self.dock.edge == "top" else self.height() - FOLDER_LINE - 1
                line = QRectF(start, y, max(0, end - start), FOLDER_LINE)
                fade = QLinearGradient(start, 0, end, 0)
            glow = QColor(color)
            glow.setAlpha(55)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)  # weicher Schein, etwas breiter als die Linie
            painter.drawRoundedRect(line.adjusted(-2, -2, 2, 2), FOLDER_LINE + 1, FOLDER_LINE + 1)
            tail = QColor(color)
            tail.setAlpha(150)
            fade.setColorAt(0.0, color)
            fade.setColorAt(0.75, color)
            fade.setColorAt(1.0, tail)
            painter.setBrush(fade)
            painter.drawRoundedRect(line, FOLDER_LINE / 2, FOLDER_LINE / 2)


def draw_surface(painter: QPainter, area: QRectF, surface: QPixmap, radius: float) -> None:
    """Zeichnet eine Glasfläche wie border-image im Stil: Die runden Enden behalten ihre Form, nur die Mitte dehnt sich."""
    cut = surface.height() / 2
    columns = ((area.left(), radius, 0, cut), (area.left() + radius, area.width() - 2 * radius, cut, surface.width() - 2 * cut),
               (area.right() - radius, radius, surface.width() - cut, cut))
    rows = ((area.top(), radius, 0, cut), (area.top() + radius, area.height() - 2 * radius, cut - 0.5, 1),
            (area.bottom() - radius, radius, cut, cut))
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    for x, width, source_x, source_width in columns:
        for y, height, source_y, source_height in rows:
            if width > 0 and height > 0:
                painter.drawPixmap(QRectF(x, y, width, height), surface, QRectF(source_x, source_y, source_width, source_height))


class TaskButton(QPushButton):
    # Breite des Indikators; die Form verrät den Zustand auch ohne Farben.
    WIDTH_MINIMIZED, WIDTH_SHOWN, WIDTH_FOCUSED = 4, 12, 20
    MARK_HEIGHT = 3
    DOT, DOT_FOCUSED = 4, 6
    COUNT_SIZE = 14
    LABEL_WIDTH = 110

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        held = getattr(self.dock, "_held_at", None) if self.dock._dragged is self else None
        if held is not None and self.pos() != held:
            self.move(held)  # ein Layout-Durchlauf während des Haltens: das Icon bleibt trotzdem in der Hand
            return
        self.dock.marks.update()  # beim Ziehen wandert der Indikator mit

    def mark_color(self) -> tuple[int, QColor]:
        meta = self.dock.meta()
        light = self.dock.ctx.theme.mode == "light"
        if self.property("focused"):
            width, color = self.WIDTH_FOCUSED, QColor(meta["ind_active_light" if light else "ind_active"])
        elif self.property("shown"):
            width, color = self.WIDTH_SHOWN, QColor(meta["ind_light" if light else "ind"])
        else:
            width, color = self.WIDTH_MINIMIZED, QColor(128, 128, 128, 170)
        return width, color

    def paint_mark(self, painter: QPainter, origin: QPoint, bar_height: int) -> None:
        if not self.property("running") or self.dock.task_indicator == "none":
            return
        width, color = self.mark_color()
        height = self.MARK_HEIGHT
        if self.dock.task_indicator == "dot":
            width = height = self.DOT_FOCUSED if self.property("focused") else self.DOT
        painter.setBrush(color)
        # --- [Antigravity Start: Sidebar Support (links/rechts)] ---
        if self.dock.edge in ("left", "right"):
            mark_w, mark_h = (width, width) if self.dock.task_indicator == "dot" else (height, width)
            x = 2.0 if self.dock.edge == "left" else (self.dock.root.width() - mark_w - 2.0)
            y = origin.y() + (self.height() - mark_h) / 2
            painter.drawRoundedRect(QRectF(x, y, mark_w, mark_h), mark_w / 2, mark_w / 2)
            return
        # --- [Antigravity Ende: Sidebar Support] ---
        x = origin.x() + (self.width() - width) / 2
        y = mark_y(origin.y(), self.height(), self.iconSize().height(), bar_height, height)
        painter.drawRoundedRect(QRectF(x, y, width, height), height / 2, height / 2)

    BADGE_COLOR = "#E5484D"

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.blink_lit():
            self._paint_blink()
        if self.key in self.dock.selected:
            self._paint_folder_marks()
        counts = self.property("running") and self.dock.task_counts and len(self.windows) > 1
        if self.progress is not None:
            self._paint_progress()
        if counts or self.badge:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            if counts:  # mit rotem Punkt wandert die Fensterzahl nach links oben
                self._paint_count(painter, self.mark_color()[1], left=bool(self.badge))
            if self.badge:
                self._paint_badge(painter)
            painter.end()

    def _paint_folder_marks(self) -> None:
        """Markiert (Strg+Klick): Rahmen in der Akzentfarbe. Die Ordnerlinie malt TaskMarks durchgehend."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.key in self.dock.selected:
            color = QColor(self.dock.meta()["ind"])
            painter.setPen(color)
            fill = QColor(color)
            fill.setAlpha(45)
            painter.setBrush(fill)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5), 8, 8)
        painter.end()

    def _paint_badge(self, painter: QPainter) -> None:
        """Roter Punkt mit der Zahl ungelesener Benachrichtigungen, wie bei Handy-Apps."""
        font = painter.font()
        font.setPixelSize(10)
        font.setBold(True)
        painter.setFont(font)
        width = max(self.COUNT_SIZE, painter.fontMetrics().horizontalAdvance(self.badge) + 6)
        box = QRectF(self.width() - width - 1, 1, width, self.COUNT_SIZE)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.BADGE_COLOR))
        painter.drawRoundedRect(box, self.COUNT_SIZE / 2, self.COUNT_SIZE / 2)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, self.badge)
        painter.setPen(Qt.PenStyle.NoPen)

    # --- Fortschritt aus der Windows-Taskleiste: dünner Balken unter dem Icon ----------
    PROGRESS_HEIGHT = 3
    PROGRESS_COLORS = {PAUSED: "#E5B53A", ERROR: BADGE_COLOR}
    PROGRESS_GREEN = "#3FB950"
    BUSY_MS, BUSY_PERIOD_S, BUSY_SHARE = 50, 1.4, 0.35

    def set_progress(self, progress: tuple[str, float] | None) -> None:
        """(Zustand, Wert 0..1) oder None; bei „unbestimmt“ läuft ein Band, sonst steht der Balken."""
        if progress == self.progress:
            return
        self.progress = progress
        if progress is not None and progress[0] == BUSY:
            if self._busy_timer is None:
                self._busy_timer = QTimer(self, interval=self.BUSY_MS)
                self._busy_timer.timeout.connect(self._busy_step)
            self._busy_timer.start()
        elif self._busy_timer is not None:
            self._busy_timer.stop()
        self.update()

    def _busy_step(self) -> None:
        if self.isVisible():
            self.update()

    def _paint_progress(self) -> None:
        state, value = self.progress
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        height = self.PROGRESS_HEIGHT
        inset = max(4.0, (self.width() - max(self.iconSize().width() + 6, 18)) / 2) if not self.text() else 6.0
        top = min(self.height() - height - 2.0, (self.height() + self.iconSize().height()) / 2 + 1.0)
        track = QRectF(inset, top, max(0.0, self.width() - 2 * inset), height)
        back = QColor(128, 128, 128, 90)
        painter.setBrush(back)
        painter.drawRoundedRect(track, height / 2, height / 2)
        painter.setBrush(QColor(self.PROGRESS_COLORS.get(state, self.PROGRESS_GREEN)))
        if state == BUSY:  # ein Band läuft von links nach rechts durch, wie bei Windows
            band = track.width() * self.BUSY_SHARE
            phase = (time.monotonic() % self.BUSY_PERIOD_S) / self.BUSY_PERIOD_S
            start = track.left() - band + (track.width() + band) * phase
            painter.setClipRect(track)
            painter.drawRoundedRect(QRectF(start, top, band, height), height / 2, height / 2)
        else:
            fill = QRectF(track.left(), top, max(height, track.width() * max(0.0, min(1.0, value))), height)
            painter.drawRoundedRect(fill, height / 2, height / 2)
        painter.end()

    def _paint_count(self, painter: QPainter, color: QColor, left: bool = False) -> None:
        box = QRectF(1 if left else self.width() - self.COUNT_SIZE - 1, 1, self.COUNT_SIZE, self.COUNT_SIZE)
        painter.setBrush(color)
        painter.drawEllipse(box)
        font = painter.font()
        font.setPixelSize(10)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#FFFFFF" if color.lightness() < 150 else "#111111"))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, str(min(len(self.windows), 9)))

    def __init__(self, dock: "Dock", key: str):
        super().__init__(objectName="TaskButton")
        self.dock = dock
        self.key = key
        self.windows: list[win_api.WindowInfo] = []
        self.target = ""
        self.name = ""
        self.badge = ""  # Text im roten Punkt, leer = kein Punkt
        self.badge_number = 0  # dieselbe Zahl als Wert, für die Summe am Ordner
        self.progress: tuple[str, float] | None = None  # Fortschritt aus der Windows-Taskleiste
        self._busy_timer: QTimer | None = None  # nur bei unbestimmtem Fortschritt
        self.folder_color: QColor | None = None  # gehört zu einem aufgeklappten Ordner
        self.prompt = False  # hier wartet eine Administrator-Abfrage
        self._blink_step = 0
        self._blink = QTimer(self, interval=self.BLINK_MS)
        self._blink.timeout.connect(self._blink_next)
        self._press: QPoint | None = None
        self._dragging = False
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self._activate)

    # --- Administrator-Abfrage: blinkt wie bei Windows und bleibt dann orange ---------
    BLINK_MS, BLINKS = 500, 7
    BLINK_COLOR = QColor(255, 140, 0)

    def set_prompt(self, prompt: bool) -> None:
        if prompt == self.prompt:
            return
        self.prompt = prompt
        self._blink_step = 0
        if prompt:
            self._blink.start()
        else:
            self._blink.stop()
        self.update()

    def blink_lit(self) -> bool:
        return self.prompt and self._blink_step % 2 == 0

    def _blink_next(self) -> None:
        self._blink_step += 1
        if self._blink_step >= self.BLINKS * 2:
            self._blink.stop()  # gerade Zahl: es bleibt leuchtend stehen
        self.update()

    def _paint_blink(self) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(self.BLINK_COLOR)
        fill.setAlpha(95)
        painter.setBrush(fill)
        painter.setPen(self.BLINK_COLOR)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5), 8, 8)
        painter.end()

    def display_name(self) -> str:
        if self.name:
            return self.name
        return os.path.splitext(self.key)[0].title()

    # --- Vorschau und freies Verschieben -----------------------------------------
    # --- [Antigravity Start] Reset & Schutz gegen hängende Klick-/Drag-Zustände (Rest: Claude Code) ---
    def reset_state(self) -> None:
        """Räumt hängengebliebene Maus- oder Zieh-Zustände auf, damit der nächste Linksklick sofort wieder zählt."""
        self._dragging = False
        self._press = None
        self.setDown(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
    # --- [Antigravity Ende] ---

    def enterEvent(self, event) -> None:
        self.dock.start_magnify()
        if not self._dragging:
            self.dock.ctx.task_preview.hover(self)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.dock.ctx.task_preview.unhover()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        self.dock.ctx.task_preview.dismiss()
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False  # [Antigravity]
            self._press = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._press is not None and event.buttons() & Qt.MouseButton.LeftButton:
            # --- [Antigravity Start] Verwaistes Ziehen abfangen ---
            if not self.dock._left_held():
                self.reset_state()
                self.dock.finish_drag()
                return
            # --- [Antigravity Ende] ---
            distance = (event.position().toPoint() - self._press).manhattanLength()
            if not self._dragging and distance >= QApplication.startDragDistance():
                self._dragging = True
                self.setDown(False)
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if self._dragging:
                # --- [Antigravity Start: Sidebar Support (links/rechts)] ---
                if self.dock.edge in ("left", "right"):
                    self.dock.drag_task(self, event.globalPosition().toPoint().y(), self.mapToGlobal(self._press).y())
                else:
                    self.dock.drag_task(self, event.globalPosition().toPoint().x(), self.mapToGlobal(self._press).x())
                # --- [Antigravity Ende: Sidebar Support] ---
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging:
            self.reset_state()  # [Antigravity]
            self.dock.finish_drag()
            event.accept()
            return
        self._press = None
        if event.button() == Qt.MouseButton.LeftButton and event.modifiers() & Qt.KeyboardModifier.ControlModifier \
                and self.rect().contains(event.position().toPoint()) and not self.key.startswith(taskbar_folders.FOLDER_PREFIX):
            self.setDown(False)  # Strg+Klick markiert für „Als Ordner gruppieren“ statt die App zu öffnen
            self.dock.toggle_selected(self.key)
            event.accept()
            return
        if event.button() == Qt.MouseButton.MiddleButton and self.rect().contains(event.position().toPoint()):
            target = self._launch_target()  # Mittelklick öffnet ein neues Fenster, wie bei Windows
            if target:
                launch(self.dock.ctx, target)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _launch_target(self) -> str:
        return self.target or (self.key if self.key.startswith("popwin:") else "")

    def wheelEvent(self, event) -> None:
        """Das Mausrad blättert durch die Fenster dieser App."""
        live = [w.hwnd for w in self.windows if win_api.is_window(w.hwnd)]
        delta = event.angleDelta().y() or event.angleDelta().x()
        if len(live) < 2 or not delta:
            return super().wheelEvent(event)
        self.dock.ctx.task_preview.dismiss()
        win_api.activate_window(next_window(live, win_api.foreground_window(), -1 if delta > 0 else 1))
        event.accept()

    def _add_window_actions(self, menu: QMenu) -> None:
        """Fenster anordnen und Ton der App: nur, wenn es etwas zu ordnen oder zu hören gibt."""
        live = [w for w in self.windows if win_api.is_window(w.hwnd)]
        if not live:
            return
        hwnd = next((w.hwnd for w in live if w.hwnd == win_api.foreground_window()), live[0].hwnd)
        tiles = menu.addMenu("Fenster anordnen")
        for place, entry in TILES.items():
            tiles.addAction(entry[0], lambda p=place: win_api.tile_window(hwnd, p))
        tiles.addSeparator()
        tiles.addAction("Maximieren", lambda: win_api.tile_window(hwnd, MAXIMIZE))
        placer = getattr(self.dock.ctx, "placer", None)
        if placer is not None:
            tiles.addSeparator()
            tiles.addAction("Immer hier öffnen", lambda: self._always_here(placer, hwnd))
        on_top = menu.addAction(i18n.translate("Immer im Vordergrund"))
        on_top.setCheckable(True)
        on_top.setChecked(win_api.is_topmost(hwnd))
        on_top.triggered.connect(lambda checked: win_api.set_topmost(hwnd, checked))
        audio = self._audio()
        if audio is not None:
            muted = audio.muted()
            menu.addAction("Ton wieder an" if muted else "Stummschalten", lambda: audio.set_muted(not muted))

    def _add_folder_actions(self, menu: QMenu) -> None:
        """In Ordner legen, herausnehmen, mehrere Markierte gruppieren."""
        dock = self.dock
        selected = [key for key in dock.selected if key != self.key]
        if selected:
            menu.addAction(i18n.translate("Als Ordner gruppieren ({})").replace("{}", str(len(selected) + 1)),
                           lambda: dock.group_keys([self.key, *selected]))
        sub = menu.addMenu(i18n.translate("In Ordner …"))
        own = taskbar_folders.folder_of(self.key, dock.folders())
        for folder in dock.folders():
            if own is None or folder["id"] != own["id"]:
                sub.addAction(folder.get("name") or i18n.translate("Ordner"),
                              lambda f=folder["id"]: dock.add_to_folder(f, [self.key]))
        sub.addAction(i18n.translate("Neuer Ordner"), lambda: dock.group_keys([self.key], new=True))
        if own is not None:
            menu.addAction(i18n.translate("Aus Ordner nehmen"), lambda: dock.remove_from_folder([self.key]))

    def _add_live_actions(self, menu: QMenu) -> None:
        live = [w for w in self.windows if win_api.is_window(w.hwnd)]
        if len(live) == 1:
            menu.addAction(i18n.translate("Als Live-Bild anzeigen"), lambda h=live[0].hwnd: self.dock.ctx.show_live_view(h))
        elif live:
            sub = menu.addMenu(i18n.translate("Als Live-Bild anzeigen"))
            for window in live:
                sub.addAction(window.title[:60] or window.exe, lambda h=window.hwnd: self.dock.ctx.show_live_view(h))

    def _add_finish_actions(self, menu: QMenu) -> None:
        """Nur solange die App Fortschritt zeigt: Bescheid sagen, wenn er durch ist (core/finish_watch.py)."""
        ctx = self.dock.ctx
        finish = getattr(ctx, "finish", None)
        watch = finish.watches.get(self.key) if finish is not None else None
        if finish is None or watch is None and self.progress is None:
            return
        name = self.name or self.display_name()

        def toggled(on: bool, shutdown: bool) -> None:
            if not on:
                ctx.finish.remove(self.key)
            elif self.progress is not None:
                ctx.watch_finish(self.key, self.target, name, self.progress, shutdown)
        for label, shutdown in (("Bescheid sagen, wenn fertig", False), ("Wenn fertig, PC herunterfahren", True)):
            action = menu.addAction(i18n.translate(label))
            action.setCheckable(True)
            action.setChecked(watch is not None and watch.shutdown == shutdown)
            action.triggered.connect(lambda on, s=shutdown: toggled(on, s))

    def _always_here(self, placer, hwnd: int) -> None:
        """Merkt Monitor und Platz dieses Fensters als feste Regel für das Programm."""
        rule = placer.rule_from_window(hwnd)
        if rule is not None:
            placer.add_rule(rule)

    def _audio(self):
        """Die Ton-Sitzung dieser App im Windows-Mixer, falls sie gerade eine hat."""
        from core.audio_mixer import read_apps
        names = {os.path.basename(w.exe).lower() for w in self.windows if w.exe}
        try:
            return next((app for app in read_apps() if app.key in names), None)
        except Exception:  # ohne Tonausgabe gibt es nichts stummzuschalten
            return None

    def _activate(self) -> None:
        # --- [Antigravity Start] Nur noch existierende Fenster beachten & minimierte Vordergrundfenster aktivieren ---
        live = [w for w in self.windows if win_api.is_window(w.hwnd)] or list(self.windows)
        if not live:
            target = self.target or (self.key if self.key.startswith("popwin:") else "")
            if target:
                launch(self.dock.ctx, target)
        elif len(live) == 1:
            hwnd = live[0].hwnd
            views = getattr(self.dock.ctx, "live", None)
            if win_api.is_admin_prompt(hwnd):  # nie minimieren, auch wenn Windows sie schon als vorn meldet
                win_api.activate_window(hwnd)
            elif views is not None and views.is_parked(hwnd):  # für ihr Live-Bild geparkt: zurück an ihren Platz
                views.unpark(hwnd)
            elif win_api.foreground_window() == hwnd and not win_api.is_minimized(hwnd):
                if views is not None and hwnd in views.views:
                    views.park(hwnd)  # mit Live-Bild: statt minimieren parken, damit das Bild weiterläuft
                else:
                    win_api.minimize_window(hwnd)
            else:
                win_api.activate_window(hwnd)
        else:
            menu = self._menu()
            for window in live:
                menu.addAction(window.title[:60], lambda h=window.hwnd: win_api.activate_window(h))
            self._popup(menu)
        # --- [Antigravity Ende] ---

    def _menu(self) -> QMenu:
        return themed_menu(self.dock.ctx, self, self.dock.theme_name)

    def _popup(self, menu: QMenu) -> None:
        # --- [Antigravity Start: Sidebar Support (links/rechts)] ---
        if self.dock.edge == "left":
            position = self.mapToGlobal(self.rect().topRight())
            menu.popup(position)
            win_api.force_foreground(int(menu.winId()))
            return
        if self.dock.edge == "right":
            position = self.mapToGlobal(self.rect().topLeft()) - QPoint(menu.sizeHint().width(), 0)
            menu.popup(position)
            win_api.force_foreground(int(menu.winId()))
            return
        # --- [Antigravity Ende: Sidebar Support] ---
        if self.dock.edge == "bottom":
            position = self.mapToGlobal(self.rect().topLeft()) - QPoint(0, menu.sizeHint().height())
        else:
            position = self.mapToGlobal(self.rect().bottomLeft())
        menu.popup(position)
        win_api.force_foreground(int(menu.winId()))

    def contextMenuEvent(self, event) -> None:
        self.dock.repair(rebuild=False)  # [Antigravity: Rechtsklick repariert hängende Taskbar sofort]
        menu = self._menu()
        pinned = self.dock.is_pinned(self.key)
        target = self.target or (self.key if self.key.startswith("popwin:") else "")
        if self.windows and target:
            menu.addAction("Neues Fenster", lambda: launch(self.dock.ctx, target))
        if pinned or target:
            label = "Von Taskbar lösen" if pinned else "An Taskbar anheften"
            menu.addAction(label, lambda: self.dock.toggle_pin(self))
        self._add_folder_actions(menu)
        if self.windows:
            menu.addSeparator()
            self._add_window_actions(menu)
            self._add_live_actions(menu)
            self._add_finish_actions(menu)
            label = "Fenster schließen" if len(self.windows) == 1 else "Alle Fenster schließen"
            menu.addAction(label, lambda: [win_api.close_window(w.hwnd) for w in self.windows])
            if not any(w.popwin_app in win_api.INTERNAL_APPS for w in self.windows):
                menu.addAction("Task beenden",
                               lambda: [win_api.terminate_process(p) for p in {w.main_pid for w in self.windows}])
        menu.addSeparator()
        menu.addAction("Taskbar neu laden", self.dock.reload_bar)  # [Antigravity]
        menu.addAction("Taskbar-Einstellungen", lambda: self.dock.ctx.open_settings_at("Taskbar"))
        self.dock.ctx.task_preview.dismiss()
        menu.popup(event.globalPos())
        win_api.force_foreground(int(menu.winId()))


class FolderButton(TaskButton):
    """Ein Ordner in der Taskbar. Als Chip (wie Browser-Tabgruppen) klappt ein Klick die Apps daneben auf und zu,
    als Ordner-Icon öffnet er sie in einem kleinen Fenster über der Leiste. Die Apps laufen dabei weiter."""
    CHIP_PADDING = 12

    def __init__(self, dock: "Dock", key: str, folder: dict):
        super().__init__(dock, key)
        self.folder = folder
        self.present = 0  # Zahl der Apps im Ordner, die diese Taskbar gerade zeigt
        self.clicked.disconnect()
        self.clicked.connect(self._toggle)
        self.setToolTip(folder.get("name") or "")

    @property
    def chip(self) -> bool:
        return self.folder.get("look", "chip") == "chip"

    def display_name(self) -> str:
        return taskbar_folders.caption(self.folder, self.present)

    def color(self) -> QColor:
        return QColor(self.folder.get("color") or taskbar_folders.COLORS[0])

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        if not self.chip:
            return hint
        text = self.display_name()
        font = QFont(self.font())
        font.setBold(True)  # gezeichnet wird fett, also fett messen
        side = self.dock._icon_size()
        width = QFontMetrics(font).horizontalAdvance(text) + 2 * self.CHIP_PADDING + 8 if text else 0  # 8: Platz fürs Badge
        return QSize(max(side, width) + 6, hint.height())  # mindestens so breit wie ein Icon, längerer Text nach rechts

    def chip_box(self) -> QRectF:
        """Der farbige Chip: so hoch wie ein App-Icon, senkrecht mittig, die Breite folgt dem Text."""
        side = min(float(self.dock._icon_size()), self.height() - 4.0)
        return QRectF(3, (self.height() - side) / 2, self.width() - 6, side)

    def enterEvent(self, event) -> None:
        self.dock.start_magnify()  # keine Fenster-Vorschau: ein Ordner hat selbst kein Fenster
        QPushButton.enterEvent(self, event)
        self.update()

    def leaveEvent(self, event) -> None:
        QPushButton.leaveEvent(self, event)
        self.update()

    def paintEvent(self, event) -> None:
        if not self.chip:
            super().paintEvent(event)
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = self.color()
        light = self.dock.ctx.theme.mode == "light"
        box = self.chip_box()
        fill = QColor(color)
        fill.setAlpha(110 if self.underMouse() else 70)  # wie eine Browser-Tabgruppe: dunkel getönt
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        radius = min(8.0, box.height() * 0.3)
        painter.drawRoundedRect(box, radius, radius)
        text = self.display_name()
        if text:
            font = painter.font()
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(color.darker(150) if light else color.lighter(155))  # Schrift in der Ordnerfarbe
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        if self.badge:
            painter.setPen(Qt.PenStyle.NoPen)
            self._paint_badge(painter)
        painter.end()

    def _toggle(self) -> None:
        if self._dragging:
            return
        if self.chip:
            if self.folder.get("collapsed", True):
                self.dock.expand_folder(self.folder["id"])
            else:
                self.dock.collapse_folder(self.folder["id"])
        else:
            self.dock.open_folder_popup(self)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            event.ignore()  # Strg+Klick markiert nur Apps
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event) -> None:
        QPushButton.wheelEvent(self, event)

    def contextMenuEvent(self, event) -> None:
        dock, folder = self.dock, self.folder
        fid = folder["id"]
        menu = self._menu()
        collapsed = folder.get("collapsed", True)
        if self.chip:
            menu.addAction(i18n.translate("Aufklappen") if collapsed else i18n.translate("Zuklappen"),
                           lambda: dock.expand_folder(fid) if collapsed else dock.collapse_folder(fid))
        menu.addAction(i18n.translate("Umbenennen …"), lambda: dock.rename_folder(fid))
        shown = menu.addMenu(i18n.translate("Auf dem Ordner zeigen"))
        for value, label in (("name", "Name"), ("symbol", "Symbol"), ("count", "Zahl der Apps"), ("none", "Nichts")):
            action = shown.addAction(i18n.translate(label), lambda v=value: dock.set_folder(fid, label=v))
            action.setCheckable(True)
            action.setChecked(folder.get("label", "name") == value)
        symbols = menu.addMenu(i18n.translate("Symbol"))
        for symbol in taskbar_folders.SYMBOLS:
            symbols.addAction(symbol, lambda v=symbol: dock.set_folder(fid, symbol=v, label="symbol"))
        colors = menu.addMenu(i18n.translate("Farbe"))
        for color in taskbar_folders.COLORS:
            action = colors.addAction(glyph_icon("●", 16, color), color, lambda v=color: dock.set_folder(fid, color=v))
            action.setCheckable(True)
            action.setChecked(folder.get("color") == color)
        look = menu.addMenu(i18n.translate("Aussehen"))
        for value, label in (("chip", "Chip (klappt in der Taskbar auf)"), ("icon", "Ordner-Icon (öffnet ein Fenster)")):
            action = look.addAction(i18n.translate(label), lambda v=value: dock.set_folder(fid, look=v))
            action.setCheckable(True)
            action.setChecked(folder.get("look", "chip") == value)
        menu.addSeparator()
        menu.addAction(i18n.translate("Ordner auflösen"), lambda: dock.dissolve_folder(fid))
        menu.addAction("Taskbar-Einstellungen", lambda: dock.ctx.open_settings_at("Taskbar"))
        dock.ctx.task_preview.dismiss()
        menu.popup(event.globalPos())
        win_api.force_foreground(int(menu.winId()))


def folder_icon(icons: list[QIcon], size: int, color: QColor) -> QIcon:
    """Ordner-Icon wie am Handy: abgerundetes Feld in der Ordnerfarbe mit bis zu vier kleinen App-Icons."""
    ratio = 2
    pixmap = QPixmap(size * ratio, size * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    fill = QColor(color)
    fill.setAlpha(110)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(fill)
    painter.drawRoundedRect(QRectF(0, 0, size, size), size * 0.26, size * 0.26)
    cell = size * 0.38
    gap = (size - 2 * cell) / 3
    for index, icon in enumerate(icons[:4]):
        x = gap + (index % 2) * (cell + gap)
        y = gap + (index // 2) * (cell + gap)
        icon.paint(painter, QRect(round(x), round(y), round(cell), round(cell)))
    painter.end()
    return QIcon(pixmap)


class FolderPopup(PopupPanel):
    """Ordner im Icon-Look: seine Apps in einem kleinen Fenster über der Leiste, ein Klick öffnet die App."""

    def __init__(self, ctx, dock: "Dock", button: FolderButton):
        super().__init__(ctx, dock.theme_name)
        self.dock = dock
        title = QLabel(button.folder.get("name") or "", objectName="PanelTitle")
        self.body.addWidget(title)
        row = QHBoxLayout()
        row.setSpacing(6)
        size = dock._icon_size()
        for key in button.folder.get("members", []):
            member = dock._buttons.get(key)
            if member is None:
                continue
            tile = QPushButton(objectName="TaskButton")
            tile.setIcon(member.icon())
            tile.setIconSize(QSize(size, size))
            tile.setFixedSize(size + 18, size + 18)
            tile.setToolTip(member.display_name())
            tile.setCursor(Qt.CursorShape.PointingHandCursor)
            tile.clicked.connect(lambda _=False, m=member: (self.dismiss(), m._activate()))
            row.addWidget(tile)
        self.body.addLayout(row)


class Dock(BarWindow):
    SIZE_KEY = "dock"

    def __init__(self, ctx, screen, edge: str, theme_name: str = ""):
        super().__init__(ctx, screen, edge, theme_name)
        self._buttons: dict[str, TaskButton] = {}
        self.selected: set[str] = set()  # Strg+Klick: für „Als Ordner gruppieren“ markiert
        self._fold_candidate: str | None = None  # beim Ziehen: Icon, über dessen Mitte gerade gehalten wird
        self._fold_target: str | None = None  # gehalten genug: Loslassen bildet hier einen Ordner
        self._fold_timer = QTimer(self, singleShot=True, interval=FOLD_HOLD_MS)
        self._fold_timer.timeout.connect(self._fold_ready)
        self._fold_hint: QWidget | None = None  # Icon, um das gerade das Rechteck gemalt wird (in TaskMarks)
        self._folder_popup = None
        self._signature = None
        self._state = None  # was die Icons zuletzt gezeigt haben; unverändert heißt: nichts anfassen
        self.setAcceptDrops(True)
        self._drag_hover = DragHover(self)  # Hinhalten beim Ziehen wechselt zur App
        self._drag_hover.held.connect(self._drag_held)

        row = QHBoxLayout(self.root)
        row.setContentsMargins(6, 3, 6, 3)
        row.setSpacing(3)

        self.start = IconButton(G.START, "Start", name="StartButton")
        self.start.clicked.connect(lambda: ctx.toggle_start_menu(self.start))
        self.search = IconButton(G.SEARCH, "Suche", name="StartButton")
        self.search.clicked.connect(ctx.show_launcher)
        # pad gleicht rechts Now Playing und Papierkorb aus, damit "Mitte" die echte Bildschirmmitte ist.
        self.pad = QWidget()
        self.lead = QWidget()
        self.trail = QWidget()
        for spacer in (self.pad, self.lead, self.trail):
            spacer.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.lead.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.trail.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.claude = make_claude_button(ctx)  # optionaler Zusatz-Knopf ganz links
        if self.claude is not None:
            row.addWidget(self.claude)
        row.addWidget(self.pad)
        row.addWidget(self.lead, 1)
        row.addWidget(self.start)
        row.addWidget(self.search)
        self.apps = QHBoxLayout()
        self.apps.setSpacing(3)
        row.addLayout(self.apps)
        row.addWidget(self.trail, 1)

        self.media = MediaBox(ctx)
        self.trash = Trash(ctx, theme_name)
        self.shelf = ShelfButton(ctx)
        self.desktop = IconButton(G.DISPLAY, "Desktop anzeigen", name="Trash")
        self.desktop.clicked.connect(win_api.toggle_desktop)
        self.nova = NovaButton(ctx, NOVA_ICON, name="Trash")
        self.nova.clicked.connect(ctx.nova.toggle)
        row.addWidget(self.media)
        row.addWidget(self.nova)
        row.addWidget(self.shelf)
        row.addWidget(self.trash)
        row.addWidget(self.desktop)
        self.pad_end = QWidget()  # das Gegenstück zu pad, wenn links mehr steht als rechts
        self.pad_end.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        row.addWidget(self.pad_end)
        self.clock = ClockFace(lambda: ctx.config.monitor(self.screen_id))
        self.clock.hide()
        OpensCalendar(ctx, self.clock)
        self.pill: ClockPill | None = None
        self._held = False  # Player klappt auf: Fenster steht auf Endbreite, nur der Inhalt wächst (hold_wide)
        self._pill_timer = QTimer(self, interval=200)
        self._pill_timer.timeout.connect(self._follow_pill)
        self._clock_at = ""
        self.tools: ToolRow | None = None
        self._tools_moved: list[str] = []
        self.task_indicator = "bar"
        self.task_counts = False
        self.task_badges = True
        self.task_title_badges = True
        self.task_progress = True
        self.task_labels = False

        self._order: list[str] = list(ctx.config.get("taskbar.order").get(self.screen_id, []))
        self._dragged: TaskButton | None = None
        self._held_at: QPoint | None = None  # wo das gezogene Icon gerade in der Hand liegt
        self._dropping: TaskButton | None = None
        self._grab_offset = 0
        self._slot_origin: int | None = None
        self._order_held = False  # eine andere Taskbar zieht gerade
        self._glides: dict[TaskButton, QPropertyAnimation] = {}
        self.marks = TaskMarks(self, self.root)
        self._layout: tuple | None = None
        self._magnify_timer = QTimer(self, interval=MAGNIFY_MS)  # läuft nur, solange die Maus auf den Icons ist
        # Genauer Takt: Der grobe Windows-Timer springt zwischen 15 und 31 ms, das sieht man als Ruckeln.
        self._magnify_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._magnify_last = 0.0  # Zeit des letzten Schritts, damit das Nachziehen unabhängig vom Takt gleich schnell ist
        self._magnify_timer.timeout.connect(self._magnify)
        self._approach_timer = QTimer(self, interval=APPROACH_MS)  # nur bei eingeschalteter Vergrößerung
        self._approach_timer.timeout.connect(self._check_approach)
        self._fixed_order: list[str] = []
        self._fixed_press: tuple[str, QPoint] | None = None
        self._fixed_drag = ""
        self._fixed_glides: dict[QWidget, QPropertyAnimation] = {}
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self.refresh)
        ctx.config.changed.connect(self._on_config)
        ctx.media.updated.connect(self._fit_width)  # Now Playing macht die Leiste breiter
        self._on_config("profile")
        self._layout = self._layout_key()

    def dock(self) -> None:
        super().dock()
        self._layout = self._layout_key()
        if not (hasattr(self.ctx, "_bar_sync_timer") and self.ctx._bar_sync_timer.isActive()):
            self.timer.start()

    def undock(self) -> None:
        self.timer.stop()
        self._pill_timer.stop()
        self.clock.timer.stop()
        self.drop_pill()
        if self.tools is not None:
            self.tools.stop()
        super().undock()

    def drop_pill(self) -> None:
        """Die Uhr-Pille ist ein eigenes Fenster: Sie geht mit dem Dock, ausdrücklich und solange beide noch ganz da sind."""
        self._pill_timer.stop()
        if self.pill is not None:
            pill, self.pill = self.pill, None
            pill.face.timer.stop()
            pill.hide()
            pill.deleteLater()

    def _layout_key(self) -> tuple:
        return (self.bar_size(), self.auto_hides(), self.reserves_space(), self._fits_content(), self.option("dock_align"))

    def contextMenuEvent(self, event) -> None:
        """Rechtsklick auf die freie Fläche: repariert hängende Zustände sofort und zeigt das Menü."""
        self.repair(rebuild=True)  # [Antigravity: Rechtsklick repariert die Taskbar automatisch]
        menu = themed_menu(self.ctx, self, self.theme_name)
        self.add_bar_options(menu)
        menu.popup(event.globalPos())
        win_api.force_foreground(int(menu.winId()))

    def add_bar_options(self, menu: QMenu) -> None:
        config = self.ctx.config

        def toggle(label: str, field: str) -> None:
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(self.option(field))
            action.triggered.connect(lambda checked: config.set_monitor(self.screen_id, field, checked))

        toggle("Automatisch ausblenden", "auto_hide")
        toggle("Home-Knopf", "show_start")
        toggle("Suche", "show_search")
        toggle("Player", "show_media")
        if config.get("shelf.enabled"):
            toggle("Ablage", "show_shelf")
        toggle("Papierkorb", "show_recycle")
        toggle("Nova", "show_nova_button")
        toggle("Knopf „Desktop anzeigen“", "show_desktop")
        if is_dev():
            toggle_label = dev_label("dock_toggle")
            if toggle_label:
                toggle(toggle_label, "dev_claude_button")
        toggle("App-Namen", "task_labels")
        menu.addSeparator()
        current = dock_kind({"dock_style": self.option("dock_style"), "dock_floating": self.option("dock_floating")})
        for value, label in DOCK_KINDS.items():
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(current == value)
            action.triggered.connect(lambda _=False, v=value: self._set_dock_kind(v))
        menu.addSeparator()
        menu.addAction("Taskbar neu laden", self.reload_bar)  # [Antigravity]
        # --- [Antigravity Start: Sidebar Support (links/rechts)] ---
        if sidebar.sidebar_active():
            pos_menu = menu.addMenu("Taskbar-Position")
            for edge_key, edge_label in sidebar.taskbar_positions().items():
                action = pos_menu.addAction(edge_label)
                action.setCheckable(True)
                action.setChecked(self.edge == edge_key)
                action.triggered.connect(lambda _=False, e=edge_key: config.set_monitor(self.screen_id, "taskbar_position", e))
        # --- [Antigravity Ende: Sidebar Support] ---
        menu.addAction("Task-Manager öffnen", lambda: win_api.shell_open("taskmgr.exe"))
        menu.addAction("Taskbar-Einstellungen", lambda: self.ctx.open_settings_at("Taskbar"))

    # --- [Antigravity Start] Taskbar-Selbstreparatur & manuelles Neu-Laden (Rest: Claude Code) ---
    def _left_held(self) -> bool:
        if not bool(QApplication.mouseButtons() & Qt.MouseButton.LeftButton):
            return False
        if self.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen):
            return True
        return win_api.left_button_down()

    def repair(self, rebuild: bool = True) -> None:
        """Setzt feststeckende Maus-, Drag-, Animations- und Fokus-Zustände der Taskbar zurück."""
        grabber = QWidget.mouseGrabber()
        if grabber is not None and QApplication.activePopupWidget() is None:
            grabber.releaseMouse()
        if getattr(self.ctx, "task_preview", None) is not None:
            self.ctx.task_preview.dismiss()
        for animation in list(self._glides.values()):
            animation.stop()
        self._glides.clear()
        self._dragged = None
        self._dropping = None
        self._order_held = False
        self._slot_origin = None
        self._drag_hover.leave()
        set_prop(self.root, "dropping", False)
        for button in list(self._buttons.values()):
            button.reset_state()
        for dock in self._other_docks():
            dock._order_held = False
            dock._slot_origin = None
        self.setEnabled(True)
        self.root.setEnabled(True)
        if getattr(self, "animator", None) is not None and (self.animator.closing or self.windowOpacity() < 1.0):
            self.animator._animation.stop()
            self.animator._closing = False
            self.setWindowOpacity(1.0)
        if hasattr(self.ctx, "_windows_time"):
            self.ctx._windows_time = 0.0
        self._enforce_placement()
        self._place_in_z()
        self._state = None
        if rebuild:
            self._signature = None
        elif self._buttons:
            self._rearrange({key: None for key in self._shown_keys()})
        self.refresh(force=rebuild)

    def reload_bar(self) -> None:
        """Lädt die Taskbar und ihre Icons komplett neu."""
        self.repair(rebuild=True)
        for dock in self._other_docks():
            dock.repair(rebuild=True)
    # --- [Antigravity Ende] ---

    # --- [Antigravity Start: Sidebar Support (links/rechts)] ---
    def _sync_orientation(self) -> None:
        """Schaltet das Layout für die Sidebar (links/rechts) auf vertikal um."""
        vertical = self.edge in ("left", "right")
        row = self.root.layout()
        direction = QBoxLayout.Direction.TopToBottom if vertical else QBoxLayout.Direction.LeftToRight
        if row.direction() != direction:
            row.setDirection(direction)
        if self.apps.direction() != direction:
            self.apps.setDirection(direction)
        if vertical:
            row.setContentsMargins(3, 6, 3, 6)
            self.lead.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
            self.trail.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        else:
            row.setContentsMargins(6, 3, 6, 3)
            self.lead.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            self.trail.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    # --- [Antigravity Ende: Sidebar Support] ---

    def _settle_width(self) -> None:
        """Nach einer Ordner-Animation: Fenster einmal passend zum Inhalt (oder wie sonst angepasst)."""
        if getattr(self, "_folder_hold", False):
            self._folder_hold = False
            self.layout().setSizeConstraint(QLayout.SizeConstraint.SetDefaultConstraint)
            self.release_wide()  # nur die eigene Sperre lösen, nicht die des Players
        elif not self._held:
            self._fit_width()

    def _fit_width(self) -> None:
        if self._area and self._fits_content() and not self._held:
            self.apply_geometry()

    # --- Player klappt auf: die Leiste wächst, ohne dass sich ihr Fenster bewegt ------------
    def hold_wide(self, extra: int) -> bool:
        """Fenster einmal auf die Endbreite (Inhalt plus `extra` px), der ganze Inhalt steht mittig darin. Während der
        Animation wächst dann nur der Inhalt samt gemaltem Hintergrund; Fenster und Maske ändern sich nicht. Pro Bild
        verschieben und neu zuschneiden ließ die Leiste und die Pille unter Windows zittern."""
        if self._held:
            return True
        if not self._area or not self._fits_content() or self.edge in ("left", "right"):
            return False
        left, right, y, size = self._area
        layout = self.root.layout()
        layout.invalidate()
        ratio = self.bar_screen.devicePixelRatio()
        width = min(round((layout.sizeHint().width() + max(0, extra)) * ratio), right - left)
        self._held = True
        self._base_margins = layout.contentsMargins()
        self._place(aligned_x(self.option("dock_align"), left, right, width), y, width, size)
        self._round_corners()
        self.recenter()
        return True

    def recenter(self) -> None:
        """Während hold_wide: gleich breite Ränder links und rechts halten den ganzen Inhalt mittig im Fenster."""
        if not self._held:
            return
        layout = self.root.layout()
        base = self._base_margins
        layout.setContentsMargins(base.left(), base.top(), base.right(), base.bottom())
        layout.invalidate()
        free = max(0, self.root.width() - layout.sizeHint().width())
        layout.setContentsMargins(base.left() + free // 2, base.top(), base.right() + free - free // 2, base.bottom())
        layout.activate()
        self.update()

    def _unpad(self) -> None:
        """Vor einem Animationsschritt bei gehaltener Breite: Ränder zurück auf normal, damit der wachsende Inhalt das
        Fenster nicht über seine Mindestbreite aufdrückt (Qt würde es sonst in jedem Bild verbreitern). recenter() setzt
        sie danach passend wieder."""
        if self._held:
            self.root.layout().setContentsMargins(self._base_margins)

    def release_wide(self) -> None:
        """Animation vorbei: Ränder zurück und das Fenster einmal wieder genau so breit wie der Inhalt."""
        if not self._held:
            return
        self._held = False
        layout = self.root.layout()
        layout.setContentsMargins(self._base_margins)
        layout.invalidate()
        layout.activate()  # sonst hält Qt die alte Mindestbreite fest und das Fenster bleibt breit
        if self.layout() is not None:
            self.layout().activate()
        self._align_icons()
        self.apply_geometry()
        self._round_corners()
        self.update()

    def backdrop_rect(self) -> QRectF:
        """Die gemalte Leiste: sonst das ganze Fenster, während hold_wide nur so breit wie der Inhalt. Gemessen über
        die Einträge der Zeile, nicht über alle Kinder: Überlagerungen wie die Task-Markierungen gehen über alles."""
        if not self._held:
            return QRectF(self.rect())
        layout = self.root.layout()
        spacers = {self.lead, self.trail, self.pad, self.pad_end}
        area = QRect()
        for index in range(layout.count()):
            item = layout.itemAt(index)
            widget = item.widget()
            if widget is not None and (widget in spacers or not widget.isVisible()):
                continue
            rect = item.geometry()
            if rect.width() > 0:
                area = rect if area.isNull() else area.united(rect)
        if area.isNull():
            return QRectF(self.rect())
        offset = self.root.mapTo(self, QPoint(0, 0)).x()
        margins = self._base_margins
        return QRectF(offset + area.left() - margins.left(), 0, area.width() + margins.left() + margins.right(), self.height())

    def set_theme_name(self, name: str) -> None:
        self.trash.theme_name = name
        super().set_theme_name(name)

    def on_meta_changed(self, meta: dict) -> None:
        self.media.set_compact(meta["compact"] == "1")
        self.media.update_media(self.media._last)
        self._apply_native_backdrop()
        self._round_corners()
        self.update()

    def _apply_native_backdrop(self) -> None:
        """Einzige Stelle, die Blur und Windows-Ecken der Taskbar setzt.
        Den Blur malt Windows immer als Rechteck (höchstens 8 px rund), die runde Maske ignoriert er.
        Bei den runderen Stilen kommt der Hintergrund deshalb von PopWin selbst, siehe paintEvent."""
        hwnd = int(self.winId())
        if self.paints_backdrop():
            win_api.set_blur(hwnd, "none")
            win_api.set_rounded(hwnd, False)
        else:
            meta = self.meta()
            win_api.set_blur(hwnd, meta["blur"], self.ctx.theme.tint(self.theme_name))
            win_api.set_rounded(hwnd, meta["rounded"] == "1" or self._fits_content())
        self._style_search()
        self.refresh(force=True)

    def corner_radius(self) -> int:
        """Windows rundet Fenster höchstens um 8 px. Die Kachel-Stile wollen rundere Ecken (Meta „corner“),
        „Komplett rund“ macht die Leiste zur Pille. Alle anderen Stile behalten die Ecken von Windows."""
        if self.floating():
            return min(self.height(), self.width()) // 2
        radius = int(self.meta().get("corner") or 0)
        if radius and self.ctx.theme.tile_shape == "round":
            radius = self.height()
        return min(radius, self.height() // 2, self.width() // 2)

    def paints_backdrop(self) -> bool:
        """Stile mit runderen Ecken als 8 px bekommen ihren Hintergrund von PopWin statt vom Windows-Blur."""
        return self.floating() or int(self.meta().get("corner") or 0) > 8

    def backdrop_color(self) -> QColor:
        """Die Tönung des Stils, deckender als beim Blur, damit die Leiste ohne Weichzeichner lesbar bleibt."""
        value = self.ctx.theme.tint(self.theme_name).lstrip("#").ljust(8, "F")
        color = QColor(f"#{value[:6]}")
        color.setAlpha(max(int(value[6:8], 16), 0xE0))
        return color

    def _round_corners(self) -> None:
        """Schneidet das Fenster rund zu; außerhalb gehen Klicks an Windows durch.
        Die Maske ist 1 px größer als die gemalte Form, damit deren weiche Kante nicht abgeschnitten wird."""
        radius = self.corner_radius()
        if radius <= 8:
            if not self.mask().isEmpty():
                self.clearMask()
            return
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(-1, -1, 1, 1), radius + 1, radius + 1)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def paintEvent(self, event) -> None:
        radius = self.corner_radius()
        if radius <= 8 or not self.paints_backdrop():
            return super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.backdrop_color())
        area = self.backdrop_rect()  # während der Player aufklappt nur so breit wie der Inhalt
        if self.floating():  # feiner heller Rand wie bei einer Glas-Pille
            light = self.ctx.theme.mode == "light"
            painter.setPen(QColor(0, 0, 0, 40) if light else QColor(255, 255, 255, 34))
            painter.drawRoundedRect(area.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
            surface = self.ctx.theme.dock_surface(self.theme_name)
            if not surface.isNull():  # Themes mit gezeichnetem Glas (Liquid): die Pille trägt dasselbe Bild wie die Leiste
                draw_surface(painter, area, surface, radius)
        else:
            painter.drawRoundedRect(area, radius, radius)
        painter.end()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._round_corners()

    def _style_start(self) -> None:
        style = self.option("start_style")
        if style == "logo":
            self.start.setText("")
            self.start.setIcon(QIcon(str(LOGO)))
            self.start.setIconSize(QSize(22, 22))
        else:
            self.start.setIcon(QIcon())
            self.start.setText(G.WINDOWS if style == "windows" else G.START)

    def _style_search(self) -> None:
        """Lupe oder Suchfeld; die Form kommt aus dem Theme, die Breite aus dem gewählten Stil."""
        style = self.option("search_style")
        field = style in SEARCH_WIDTHS
        color = "#FFFFFF" if self.ctx.theme.mode == "dark" else "#202020"
        self.search.setText("Suche" if field else G.SEARCH)
        self.search.setIcon(glyph_icon(G.SEARCH, 15, color) if field else QIcon())
        if field:
            self.search.setFixedWidth(SEARCH_WIDTHS[style])
        else:
            self.search.setMinimumWidth(0)
            self.search.setMaximumWidth(UNLIMITED_WIDTH)
        self.search.setObjectName("SearchField" if field else "StartButton")
        self.search.setProperty("searchStyle", style)
        self.search.style().unpolish(self.search)
        self.search.style().polish(self.search)

    def _on_config(self, key: str) -> None:
        if key == "taskbar.folders":
            return  # _store_folders aktualisiert selbst, ohne Neubau (sonst laufen die Klapp-Animationen ins Leere)
        if key == "profile" or key.startswith("taskbar") or key in ("nova.enabled", "shelf.enabled", "performance.level"):
            # --- [Antigravity Start: Sidebar Support (links/rechts)] ---
            self._sync_orientation()
            # --- [Antigravity Ende: Sidebar Support] ---
            self._arrange_fixed()
            self._arrange_tools()  # zuerst: Umhängen in ein anderes Fenster blendet ein Widget aus
            self.media.allowed = self.option("show_media") and self.edge not in ("left", "right")  # [Antigravity: Sidebar schmal halten]
            self.media.set_style(self.option("media_style"), self.option("media_width"))
            self.media.update_media(self.media._last)
            if self.claude is not None:  # optionalen Zusatz-Knopf sofort aktualisieren
                self.claude.setVisible(self.claude_on_button())
            self.shelf.setVisible(self.option("show_shelf") and bool(self.ctx.config.get("shelf.enabled")))
            self.trash.setVisible(self.option("show_recycle"))
            self.nova.setVisible(self.option("show_nova_button") and self.ctx.nova_enabled())
            self.desktop.setVisible(self.option("show_desktop"))
            self.start.setVisible(self.option("show_start"))
            self.search.setVisible(self.option("show_search") and self.edge not in ("left", "right"))  # [Antigravity: Sidebar]
            self._style_start()
            self._style_search()
            self._place_clock()
            self.task_indicator = self.option("task_indicator")
            self.task_counts = self.option("task_counts")
            self.task_badges = self.option("task_badges")
            self.task_title_badges = self.option("task_title_badges")
            self.task_progress = self.option("task_progress")
            # Sparsam: seltener nach neuen Fenstern sehen
            self.timer.setInterval(1500 if self.ctx.config.get("performance.level") == "saver" else 700)
            if self.magnifies():
                self._approach_timer.start()
            else:
                self._approach_timer.stop()
            self.task_labels = self.option("task_labels")
            self.apps.setSpacing(self.option("icon_spacing"))
            set_prop(self.root, "popFit", self._fits_content())
            self._style_floating()
            self._apply_native_backdrop()
            self._round_corners()
            self.refresh(force=True)
            if self._registered:
                layout = self._layout_key()
                if layout != self._layout:
                    prev_auto = self._layout[1] if self._layout else layout[1]
                    self._layout = layout
                    self.reposition()
                    if layout[1] != prev_auto:
                        self._sync_auto_hide()
                elif self._fits_content():
                    self._fit_width()

    def _set_dock_kind(self, kind: str) -> None:
        for field, value in dock_kind_fields(kind).items():
            self.ctx.config.set_monitor(self.screen_id, field, value)

    def _fits_content(self) -> bool:
        return self.option("dock_style") == "fit" or self.floating()

    def floating(self) -> bool:
        """Schwebendes Dock: runde Pille mit Abstand zum Bildschirmrand, nur so breit wie die Icons."""
        return bool(self.option("dock_floating"))

    def _style_floating(self) -> None:
        """Der Stil malt sonst ein eckiges Rechteck über die runde Pille, die PopWin selbst zeichnet."""
        sheet = "#Bar { background: transparent; border: none; border-image: none; }" if self.floating() else ""
        if self.root.styleSheet() != sheet:
            self.root.setStyleSheet(sheet)

    def _place_clock(self) -> None:
        """Ganz links, ganz rechts oder als kleine Pille über der Mitte; sonst steht die Uhr in der Topbar."""
        place = self.option("clock_place")
        row = self.root.layout()
        side = place if place in ("dock_left", "dock_right") else ""
        if side != self._clock_at:
            self._clock_at = side
            row.removeWidget(self.clock)
            if side == "dock_left":
                row.insertWidget(0, self.clock)
            elif side:
                row.addWidget(self.clock)
        self.clock.setVisible(bool(side))
        if side:
            if not self.clock.timer.isActive():
                self.clock.timer.start()
        else:
            self.clock.timer.stop()
        self.clock.arrange(one_line=self.bar_size() < 40 or None)
        if place == "dock_center":
            if self.pill is None:
                self.pill = ClockPill(self)
            if not self.pill.face.timer.isActive():
                self.pill.face.timer.start()
            self.pill.face.tick()
            self._pill_timer.start()
        else:
            self._pill_timer.stop()
            if self.pill is not None:
                self.pill.face.timer.stop()
                self.pill.hide()
        self._follow_pill()

    def _follow_pill(self) -> None:
        if self.pill is not None:
            self.pill.follow()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._follow_pill()
        if self.tools is not None:
            self.tools.follow()

    # --- Symbolleiste über der Taskbar (Beta) ---------------------------------------------
    def tools_mode(self) -> str:
        return self.option("dock_tools")

    def _tool_widgets(self) -> dict[str, QWidget]:
        return {"start": self.start, "search": self.search, "media": self.media, "nova": self.nova, "shelf": self.shelf,
                "trash": self.trash, "desktop": self.desktop}

    def _arrange_tools(self) -> None:
        """Hängt die gewählten Knöpfe in die Leiste darüber; ohne Leiste stehen alle wieder an ihrem Platz."""
        mode = self.tools_mode()
        moved = [item for item in TOOL_ITEMS if mode != "off" and item in self.option("dock_tools_items")]
        if moved == self._tools_moved:
            if self.tools is not None and mode != "off":
                self.tools.start()
            return
        self._tools_moved = moved
        widgets = self._tool_widgets()
        row = self.root.layout()
        for widget in widgets.values():
            row.removeWidget(widget)
            if self.tools is not None:
                self.tools.row.removeWidget(widget)
        left = [widgets[item] for item in ("start", "search") if item not in moved]
        for offset, widget in enumerate(left):
            row.insertWidget(row.indexOf(self.lead) + 1 + offset, widget)
        for item in ("media", "nova", "shelf", "trash", "desktop"):
            if item not in moved:
                # Immer vor dem rechten Ausgleich; nach der Uhr gerichtet landeten sie bei der Uhr links ganz links.
                row.insertWidget(row.indexOf(self.pad_end), widgets[item])
        if moved:
            if self.tools is None:
                self.tools = ToolRow(self)
                self.destroyed.connect(self.tools.deleteLater)
            self.tools.set_widgets([widgets[item] for item in moved])
            self.tools.start()
        elif self.tools is not None:
            self.tools.stop()

    # --- Auto-Hide ---------------------------------------------------------------
    def reserves_space(self) -> bool:
        return self.option("reserve_space") and not self.auto_hides()

    def _keeps_open(self) -> bool:
        """Offene Menüs gehören zur Taskbar: Verschwände sie, stünde das Menü ohne Boden da."""
        menu = self.ctx.start_menu
        mine = menu.anchor is self.start or (menu.anchor is None and self.ctx.monitors.is_primary(self.bar_screen))
        on_tools = self.tools is not None and self.tools.isVisible() and self.tools.frameGeometry().contains(QCursor.pos())
        return (on_tools or self._dragged is not None or self._dropping is not None or self._drag_hover.active()
                or QApplication.activePopupWidget() is not None
                or self.ctx.task_preview.isVisible() or (menu.isVisible() and not menu.animator.closing and mine))

    def bar_size(self) -> int:
        return self.option("dock_height") or super().bar_size()

    def bar_margin(self) -> int:
        if self.floating():
            return max(0, int(self.option("dock_gap")))
        # Die kompakte Leiste schwebt, sie braucht auch ohne Theme-Abstand etwas Luft zum Rand.
        return max(super().bar_margin(), 6) if self._fits_content() else super().bar_margin()

    def apply_geometry(self) -> None:
        if not self._fits_content():
            super().apply_geometry()
            return
        # --- [Antigravity Start: Sidebar Support (links/rechts)] ---
        if self.edge in ("left", "right"):
            top, bottom, x, size = self._area
            layout = self.root.layout()
            layout.invalidate()
            ratio = self.bar_screen.devicePixelRatio()
            height = min(round(layout.sizeHint().height() * ratio), bottom - top)
            self._place(x, aligned_x(self.option("dock_align"), top, bottom, height), size, height)
            return
        # --- [Antigravity Ende: Sidebar Support] ---
        left, right, y, size = self._area
        layout = self.root.layout()
        layout.invalidate()
        ratio = self.bar_screen.devicePixelRatio()
        width = min(round(layout.sizeHint().width() * ratio), right - left)
        self._place(aligned_x(self.option("dock_align"), left, right, width), y, width, size)

    def _align_icons(self) -> None:
        """Verteilt in der vollen Breite den freien Platz um die Icons."""
        if self._held:  # Fenster auf Endbreite: der Inhalt bleibt mittig zwischen den Dehn-Abständen
            return
        align = self.option("dock_align")
        full = not self._fits_content()
        self.lead.setVisible(full and align != "left")
        self.trail.setVisible(full and align != "right")
        # --- [Antigravity Start: Sidebar Support (links/rechts)] ---
        if self.edge in ("left", "right"):
            self.pad.setVisible(False)
            self.pad_end.setVisible(False)
            return
        # --- [Antigravity Ende: Sidebar Support] ---
        self.pad.setVisible(full and align == "center")
        self.pad_end.setVisible(full and align == "center")
        if align == "center":
            spacing = self.root.layout().spacing()
            right = sum(w.width() + spacing for w in (self.media, self.nova, self.shelf, self.trash, self.desktop) if w.isVisibleTo(self))
            left = self.claude.width() + spacing if self.claude is not None and self.claude.isVisibleTo(self) else 0
            clock = self.clock.width() + spacing if self.clock.isVisibleTo(self) else 0
            right, left = (right + clock, left) if self._clock_at == "dock_right" else (right, left + clock)
            # Was auf einer Seite mehr steht, gleicht ein leerer Platz auf der anderen aus; sonst rutschen die Icons
            # aus der echten Mitte, etwa wenn rechts alles in der Symbolleiste darüber steht und links der optionale Zusatz-Knopf.
            self.pad.setFixedWidth(max(0, right - left))
            self.pad_end.setFixedWidth(max(0, left - right))

    def _icon_size(self) -> int:
        return min(self.option("icon_size"), self.bar_size() - 12)

    # --- Anheften per Drag and Drop, Hinhalten wechselt die App -----------------
    @staticmethod
    def _pinnable(mime) -> bool:
        urls = mime.urls()
        return bool(urls) and all(u.isLocalFile() for u in urls)

    def _drag_target(self, position: QPoint) -> QWidget | None:
        """Der Task mit offenen Fenstern oder der Knopf „Desktop anzeigen“ unter dem Gezogenen, sonst nichts."""
        if not self.ctx.config.get("taskbar.drag_switch", True):
            return None
        widget = self.childAt(position)
        while widget is not None and widget is not self:
            if widget is self.desktop or (isinstance(widget, TaskButton) and widget.windows):
                return widget
            widget = widget.parentWidget()
        return None

    def dragEnterEvent(self, event) -> None:
        # Alles annehmen, auch Text und Bilder: Ohne das meldet Qt keine Bewegung, und das Hinhalten bliebe unbemerkt.
        if self._pinnable(event.mimeData()):
            set_prop(self.root, "dropping", True)
            event.acceptProposedAction()
        elif self.ctx.config.get("taskbar.drag_switch", True):
            event.setDropAction(Qt.DropAction.IgnoreAction)
            event.accept()

    def dragMoveEvent(self, event) -> None:
        target = self._drag_target(event.position().toPoint())
        self._drag_hover.over(target)
        pinnable = target is None and self._pinnable(event.mimeData())
        set_prop(self.root, "dropping", pinnable)
        if pinnable:
            event.acceptProposedAction()
        else:  # über einem Task lässt sich nichts ablegen, wie bei Windows
            event.setDropAction(Qt.DropAction.IgnoreAction)
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._drag_hover.leave()
        set_prop(self.root, "dropping", False)
        # Zeigt die Vorschau gerade die Fenster zum Ablegen, bleibt sie kurz stehen, bis der Zeiger auf ihr ist.
        if self.ctx.task_preview.isVisible():
            self.ctx.task_preview.unhover()

    def dropEvent(self, event) -> None:
        target = self._drag_target(event.position().toPoint())
        self._drag_hover.leave()
        set_prop(self.root, "dropping", False)
        if target is not None or not self._pinnable(event.mimeData()):
            event.setDropAction(Qt.DropAction.IgnoreAction)
            event.ignore()
            return
        paths = [os.path.normpath(u.toLocalFile()) for u in event.mimeData().urls()]
        event.acceptProposedAction()
        # Der Explorer wartet, bis dieser Handler zurückkehrt.
        QTimer.singleShot(0, lambda: self.pin_paths(paths))

    def _drag_held(self, target) -> None:
        """Das Gezogene stand lange genug über `target`: zur App wechseln, damit man dort ablegen kann."""
        if target is self.desktop:
            win_api.toggle_desktop()
            return
        if not isinstance(target, TaskButton) or self._buttons.get(target.key) is not target:
            return  # die Taskbar wurde inzwischen neu aufgebaut, den Knopf gibt es nicht mehr
        live = [w for w in target.windows if win_api.is_window(w.hwnd)]
        if len(live) == 1:
            win_api.activate_for_drop(live[0].hwnd)
        elif live:  # mehrere Fenster: Die Vorschau zeigt sie, Hinhalten über einer Karte wählt eines
            self.ctx.task_preview.show_for_drag(target)

    def pin_paths(self, paths: list[str]) -> None:
        self._store_pins(merge_pins(self._own_pins(), [pin_for_path(p) for p in paths]))

    @staticmethod
    def _key(path: str) -> str:
        return os.path.basename((path or "").replace("\\", "/")).lower()  # auch \-Pfade (Tests unter Linux)

    # --- Pins: Der Hauptmonitor nutzt die gemeinsame Liste, Nebenmonitore ihre eigene ------
    def _primary(self) -> bool:
        return self.ctx.monitors.is_primary(self.bar_screen)

    def _synced(self) -> bool:
        """Alle Taskbars zeigen dieselben Icons: dieselben Apps, alle Fenster, gleiche Reihenfolge."""
        return self.ctx.config.get("taskbar.sync_icons")

    def _own_pins(self) -> list[dict]:
        if self._primary() or self._synced():
            return list(self.ctx.config.get("taskbar.pinned"))
        return list(self.ctx.config.get("taskbar.screen_pins").get(self.screen_id, []))

    def _store_pins(self, pins: list[dict]) -> None:
        if self._primary() or self._synced():
            self.ctx.config.set("taskbar.pinned", pins)
        else:
            self.ctx.config.set_screen_pins(self.screen_id, pins)

    def visible_pins(self) -> list[dict]:
        shared = self.ctx.config.get("taskbar.pinned")
        if self._primary() or self._synced():
            return list(shared)
        extra = self.ctx.config.get("taskbar.screen_pins").get(self.screen_id, [])
        return extra if self.ctx.config.get("taskbar.pin_scope") == "primary" else merge_pins(shared, extra)

    def is_pinned(self, key: str) -> bool:
        return any(pin_key(p) == key for p in self.visible_pins())

    def toggle_pin(self, button: TaskButton) -> None:
        own = self._own_pins()
        if any(pin_key(p) == button.key for p in own):
            self._store_pins([p for p in own if pin_key(p) != button.key])
        elif self.is_pinned(button.key):
            shared = self.ctx.config.get("taskbar.pinned")  # gemeinsame Pins dürfen auch von hier gelöst werden
            self.ctx.config.set("taskbar.pinned", [p for p in shared if pin_key(p) != button.key])
        else:
            target = button.target or (button.key if button.key.startswith("popwin:") else "")
            self._store_pins(own + [{"name": button.display_name(), "target": target, "exe": button.key}])

    # --- Feste Reihenfolge und freies Verschieben ---------------------------------
    def _shown_keys(self) -> list[str]:
        """Sichtbare Icons in Taskbar-Reihenfolge, Ordner-Chips eingeschlossen, zugeklappte Mitglieder nicht."""
        return [key for key in self._order if key in self._buttons and not self._buttons[key].isHidden()]

    def _slots(self, keys: list[str]) -> dict[str, int]:
        """Wo jedes Icon bei dieser Reihenfolge steht. Das Layout selbst bleibt beim Ziehen unangetastet, es gibt nur das Maß."""
        if not keys or self.apps.count() == 0:
            return {}
        # --- [Antigravity Start: Sidebar Support (links/rechts)] ---
        vertical = self.edge in ("left", "right")
        if vertical:
            origin = self._slot_origin
            if origin is None:
                origin = min((self.apps.itemAt(i).geometry().y() for i in range(self.apps.count())), default=0)
            gap = max(0, self.apps.spacing())
            slots, pos = {}, origin
            for key in keys:
                if key in self._buttons:
                    slots[key] = pos
                    pos += self._buttons[key].height() + gap
            return slots
        # --- [Antigravity Ende: Sidebar Support] ---
        """Wo jedes Icon bei dieser Reihenfolge steht. Das Layout selbst bleibt beim Ziehen unangetastet, es gibt nur das Maß."""
        if not keys or self.apps.count() == 0:
            return {}
        origin = self._slot_origin
        if origin is None:
            origin = min((self.apps.itemAt(i).geometry().x() for i in range(self.apps.count())), default=0)
        gap = max(0, self.apps.spacing())
        slots, x = {}, origin
        for key in keys:
            if key in self._buttons:
                slots[key] = x
                x += self._buttons[key].width() + gap
        return slots

    def _glide(self, button: TaskButton, x: int) -> None:
        if (button.y() if self.edge in ("left", "right") else button.x()) == x and button not in self._glides:  # [Antigravity: Sidebar Support]
            return
        animation = self._glides.get(button)
        if animation is None:
            animation = self._glides[button] = QPropertyAnimation(button, b"pos", self)
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            animation.finished.connect(lambda b=button: self._glide_done(b))
        animation.stop()
        duration = animation_duration(
            self.ctx.config.get("animations"), scale=0.77, max_reduced=70, max_duration=GLIDE_MS)
        animation.setDuration(duration)
        animation.setStartValue(button.pos())
        animation.setEndValue(QPoint(button.x(), x) if self.edge in ("left", "right") else QPoint(x, button.y()))  # [Antigravity: Sidebar Support]
        animation.start()

    def _glide_done(self, button: TaskButton) -> None:
        self._glides.pop(button, None)
        if self._dropping is button:
            self._commit_drop()

    def _other_docks(self) -> list["Dock"]:
        return [bar for bar in self.ctx.bars if isinstance(bar, Dock) and bar is not self]

    def preview_order(self, keys: list[str]) -> None:
        """Eine andere Taskbar zieht gerade: Hier wandern die Icons live mit."""
        if self._slot_origin is None and self.apps.count() > 0:
            self._slot_origin = min((self.apps.itemAt(i).geometry().x() for i in range(self.apps.count())), default=0)
        self._order_held = True
        mine = [key for key in keys if key in self._buttons]
        mine += [key for key in self._shown_keys() if key not in mine]
        self._order = mine
        for key, x in self._slots(mine).items():
            self._glide(self._buttons[key], x)

    def drag_task(self, button: TaskButton, global_x: int, grabbed_x: int | None = None) -> None:
        if not self._left_held() and self._dragged is button:
            self.finish_drag()  # das Loslassen kam nicht an, etwa weil ein Fenster dazwischenging
            return
        # --- [Antigravity Start: Sidebar Support (links/rechts)] ---
        if self.edge in ("left", "right"):
            if self._dragged is not button:
                self._slot_origin = min((self.apps.itemAt(i).geometry().y() for i in range(self.apps.count())), default=0)
                self._dragged = button
                self._dropping = None
                self._grab_offset = (global_x if grabbed_x is None else grabbed_x) - button.mapToGlobal(QPoint(0, 0)).y()
                animation = self._glides.pop(button, None)
                if animation:
                    animation.stop()
                button.raise_()
            keys = self._shown_keys()
            slots = self._slots(keys)
            if not slots:
                return
            low, high = min(slots.values()), max(slots.values())
            y_pos = max(low, min(high, button.parentWidget().mapFromGlobal(QPoint(0, global_x)).y() - self._grab_offset))
            self._held_at = QPoint(button.x(), y_pos)
            button.move(self._held_at)
            if self._fold_check(button, y_pos, slots):
                return
            others = [key for key in keys if key != button.key]
            centers = [slots[key] + self._buttons[key].height() / 2 for key in keys if key != button.key]
            index = 0 if y_pos <= low else len(others) if y_pos >= high else sum(y_pos + button.height() / 2 > center for center in centers)
            order = moved_key(keys, button.key, min(index, len(others)))
            if order != keys:
                self._order = order + [k for k in self._order if k not in order]
                for key, target in self._slots(order).items():
                    if key != button.key:
                        self._glide(self._buttons[key], target)
                if self._synced():
                    for dock in self._other_docks():
                        dock.preview_order(order)
            return
        # --- [Antigravity Ende: Sidebar Support] ---
        if self._dragged is not button:
            self._slot_origin = min((self.apps.itemAt(i).geometry().x() for i in range(self.apps.count())), default=0)
            self._dragged = button
            self._dropping = None
            self._grab_offset = (global_x if grabbed_x is None else grabbed_x) - button.mapToGlobal(QPoint(0, 0)).x()
            animation = self._glides.pop(button, None)
            if animation:
                animation.stop()
            button.raise_()
        keys = self._shown_keys()
        slots = self._slots(keys)
        if not slots:
            return
        low, high = min(slots.values()), max(slots.values())
        x = max(low, min(high, button.parentWidget().mapFromGlobal(QPoint(global_x, 0)).x() - self._grab_offset))
        self._held_at = QPoint(x, button.y())
        button.move(self._held_at)  # das Icon bleibt in der Hand: Es folgt der Maus ohne Umweg über das Layout
        if self._fold_check(button, x, slots):
            return  # über der Mitte eines anderen Icons: nicht umordnen, vielleicht wird ein Ordner daraus
        others = [key for key in keys if key != button.key]
        centers = [slots[key] + self._buttons[key].width() / 2 for key in keys if key != button.key]
        index = 0 if x <= low else len(others) if x >= high else sum(x + button.width() / 2 > center for center in centers)
        order = moved_key(keys, button.key, min(index, len(others)))
        if order != keys:
            self._order = order + [k for k in self._order if k not in order]
            for key, target in self._slots(order).items():
                if key != button.key:
                    self._glide(self._buttons[key], target)
            if self._synced():
                for dock in self._other_docks():
                    dock.preview_order(order)

    def finish_drag(self) -> None:
        button = self._dragged
        if button is None:
            return
        button.reset_state()
        self._dragged = None
        self._dropping = button
        target = self._end_fold()
        if target is not None:  # lange genug über einem Icon gehalten: Ordner bilden oder hineinlegen
            if target.startswith(taskbar_folders.FOLDER_PREFIX):
                QTimer.singleShot(0, lambda: self.add_to_folder(target[len(taskbar_folders.FOLDER_PREFIX):], [button.key]))
            else:
                QTimer.singleShot(0, lambda: self.group_keys([target, button.key]))
        slots = self._slots(self._shown_keys())
        if button.key in slots:
            self._glide(button, slots[button.key])
        if button not in self._glides:  # es stand schon genau auf seinem Platz
            self._commit_drop()

    def _commit_drop(self) -> None:
        self._order = self._members_follow(self._order)
        self._dropping = None
        self._slot_origin = None
        self._state = None
        self.save_order()
        self.apps.activate()
        self.refresh()
        if self._synced():
            for dock in self._other_docks():
                dock._order_held = False
                dock._slot_origin = None
                dock.refresh()

    def _members_follow(self, order: list[str]) -> list[str]:
        """Wurde ein Ordner-Chip verschoben, rücken seine Apps direkt hinter ihn."""
        result = list(order)
        for folder in self.folders():
            key = taskbar_folders.folder_key(folder)
            if key not in result:
                continue
            members = [m for m in result if m in folder.get("members", [])]
            result = [k for k in result if k not in members]
            index = result.index(key) + 1
            result[index:index] = members
        return result

    def save_order(self) -> None:
        orders = self.ctx.config.get("taskbar.order")
        orders[SHARED_ORDER if self._synced() else self.screen_id] = self._order[-200:]
        self.ctx.config.set("taskbar.order", orders, notify=False)

    def claude_on_button(self) -> bool:
        """Mit dem Zusatz-Knopf steht die zugehörige App nicht noch einmal zwischen den Tasks."""
        return self.claude is not None and bool(self.option("dev_claude_button"))

    def _windows_here(self) -> list[win_api.WindowInfo]:
        windows = self.ctx.windows()
        if self.claude is not None:
            self.claude.setVisible(self.claude_on_button())
            if self.claude_on_button():
                windows = [window for window in windows if not is_claude_window(window)]
        if self._synced():
            return windows
        window_filter = self.ctx.config.get("taskbar.window_filter")
        if shows_all_windows(window_filter, self.ctx.monitors.is_primary(self.bar_screen)):
            return windows
        monitor = native_rect(self.bar_screen)
        # Eine Administrator-Abfrage liegt auf keinem bestimmten Monitor, sie muss man überall sehen.
        return [w for w in windows if win_api.window_monitor(w.hwnd) == monitor or win_api.is_admin_prompt(w.hwnd)]

    # --- Icons wachsen unter der Maus (Beta) ---------------------------------------
    def magnifies(self) -> bool:
        return bool(self.ctx.config.get("taskbar.magnify")) and self.ctx.config.get("performance.level") != "saver"

    def start_magnify(self) -> None:
        if self.magnifies() and not self._magnify_timer.isActive():
            self._magnify_last = time.monotonic()
            self._magnify_timer.start()

    def _nearness(self, cursor: QPoint) -> float:
        frame = self.frameGeometry()
        side = MAGNIFY_REACH * self._icon_size()
        return nearness(cursor.x(), cursor.y(), frame.left(), frame.top(), frame.right(), frame.bottom(), self.edge,
                        APPROACH_ZONE * self.bar_size(), side)

    def _check_approach(self) -> None:
        """Die Maus kommt von oben (oder von der Seite) näher: schon dann sanft wachsen, nicht erst auf dem Icon."""
        if not self.isVisible() or self.behind_game() or self._magnify_timer.isActive():
            return
        if self._nearness(QCursor.pos()) > 0:
            self.start_magnify()

    def _magnify(self) -> None:
        base = self._icon_size()
        top = max(base, min(round(base * MAGNIFY_TOP), self.bar_size() - 8))
        cursor = QCursor.pos()
        near = self._nearness(cursor) if self.magnifies() and self._dragged is None and not self._fixed_drag else 0.0
        inside = near > 0
        vertical = self.edge in ("left", "right")
        now = time.monotonic()
        follow = magnify_follow(now - self._magnify_last, self._magnify_smooth())
        self._magnify_last = now
        changed = settling = False
        for button in self._buttons.values():
            goal = float(base)
            if inside:
                center = button.mapToGlobal(button.rect().center())
                distance = abs((cursor.y() - center.y()) if vertical else (cursor.x() - center.x()))
                reach = MAGNIFY_REACH * (button.height() if vertical else button.width())
                grow = (magnify_scale(distance, reach) - 1.0) / (MAGNIFY_TOP - 1.0)
                goal = base + (top - base) * grow * near
            shown = button.iconSize().width()
            current = getattr(button, "_magnify_size", None)
            if current is None or abs(current - shown) > 1.0:
                current = float(shown)  # jemand anderes (Start- oder Schließ-Animation, neue Größe) hat sie gesetzt
            # Weich nachziehen statt springen: Beim Wechsel von App zu App gleiten die Icons wie am Mac.
            current += (goal - current) * follow
            if abs(goal - current) < 0.3:
                current = goal
            else:
                settling = True
            button._magnify_size = current
            size = round(current)
            if shown != size:
                button.setIconSize(QSize(size, size))
                changed = True
        if changed:
            self.marks.update()
            self._fit_width()
        elif not inside and not settling:
            self._magnify_timer.stop()  # alles wieder normal groß: keine Arbeit mehr

    def _magnify_smooth(self) -> float:
        """Wie lange das Nachziehen dauert (Zeitkonstante in Sekunden); ohne Animationen sofort."""
        settings = self.ctx.config.get("animations")
        if not animation_duration(settings, level=self.ctx.config.get("performance.level", "balanced")):
            return 0.0
        return MAGNIFY_SMOOTH * (0.5 if settings.get("reduced") else 1.0)

    # --- Feste Knöpfe umstellen (Start, Suche, Player, Nova, Papierkorb, Desktop) ---------------------------
    def _fixed_widgets(self) -> dict[str, QWidget]:
        return {"start": self.start, "search": self.search, "media": self.media, "nova": self.nova,
                "shelf": self.shelf, "trash": self.trash, "desktop": self.desktop}

    def _arrange_fixed(self, order: list[str] | None = None, animate: bool = False) -> None:
        """Stellt die festen Knöpfe in die gewünschte Reihenfolge; vor "apps" heißt links neben den App-Icons."""
        order = dock_order_of(order if order is not None else self.option("dock_order"))
        if order == self._fixed_order:
            return
        widgets = self._fixed_widgets()
        before = {widget: widget.mapTo(self.root, QPoint(0, 0)) for widget in widgets.values() if widget.isVisible()}
        row = self.root.layout()
        for widget in widgets.values():
            row.removeWidget(widget)
        row.removeItem(self.apps)
        split = order.index("apps")
        index = row.indexOf(self.lead) + 1
        for key in order[:split]:
            row.insertWidget(index, widgets[key])
            index += 1
        row.insertLayout(index, self.apps)
        index = row.indexOf(self.trail) + 1
        for key in order[split + 1:]:
            row.insertWidget(index, widgets[key])
            index += 1
        self._fixed_order = order
        for widget in widgets.values():
            if widget.property("fixedDrag") is None:
                widget.setProperty("fixedDrag", True)
                widget.installEventFilter(self)
        if animate and duration_of(self.ctx.config):
            row.activate()
            for widget, old in before.items():
                if self._fixed_drag and widgets.get(self._fixed_drag) is widget:
                    continue  # das gezogene Icon hängt an der Maus
                self._fixed_glide(widget, old)

    def _fixed_glide(self, widget: QWidget, start: QPoint) -> None:
        end = widget.pos()
        if start == end:
            return
        animation = self._fixed_glides.get(widget)
        if animation is None:
            animation = self._fixed_glides[widget] = QPropertyAnimation(widget, b"pos", self)
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            animation.setDuration(FIXED_GLIDE_MS)
        animation.stop()
        animation.setStartValue(start)
        animation.setEndValue(end)
        animation.start()

    def eventFilter(self, watched, event) -> bool:
        kind = event.type()
        widgets = self._fixed_widgets()
        key = next((name for name, widget in widgets.items() if widget is watched), "")
        if not key:
            return super().eventFilter(watched, event)
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self._fixed_press = (key, event.globalPosition().toPoint())
        elif kind == QEvent.Type.MouseMove and self._fixed_press and self._fixed_press[0] == key:
            point = event.globalPosition().toPoint()
            if not self._fixed_drag and (point - self._fixed_press[1]).manhattanLength() >= QApplication.startDragDistance():
                self._fixed_drag = key
                self._fixed_grab = point - watched.mapToGlobal(QPoint(0, 0))
                watched.raise_()
                if isinstance(watched, QAbstractButton):
                    watched.setDown(False)
            if self._fixed_drag:
                self._drag_fixed(watched, point)
                return True
        elif kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            dragged = self._fixed_drag
            self._fixed_press = None
            if dragged:
                self._finish_fixed(watched)
                return True  # kein Klick nach dem Ziehen
        return super().eventFilter(watched, event)

    def _drag_fixed(self, widget: QWidget, point: QPoint) -> None:
        vertical = self.edge in ("left", "right")
        local = widget.parentWidget().mapFromGlobal(point - self._fixed_grab)
        widget.move(widget.x() if vertical else local.x(), local.y() if vertical else widget.y())
        # Wohin gehört es? Nach den Mitten der anderen sichtbaren Teile, die App-Icons zählen als ein Block.
        centers = []
        widgets = self._fixed_widgets()
        for key in self._fixed_order:
            if key == self._fixed_drag:
                continue
            if key == "apps":
                box = self.apps.geometry()
                if box.isEmpty():
                    box = self.trail.geometry()
                center = box.center()
                centers.append((key, self.root.mapToGlobal(center)))
            elif widgets[key].isVisible():
                centers.append((key, widgets[key].mapToGlobal(widgets[key].rect().center())))
        mine = widget.mapToGlobal(widget.rect().center())
        place = sum((mine.y() > c.y()) if vertical else (mine.x() > c.x()) for _key, c in centers)
        visible = [key for key, _c in centers]
        anchor_after = visible[place - 1] if place > 0 else None
        order = [key for key in self._fixed_order if key != self._fixed_drag]
        order.insert(order.index(anchor_after) + 1 if anchor_after else 0, self._fixed_drag)
        if order != self._fixed_order:
            held = widget.pos()
            self._arrange_fixed(order, animate=True)
            widget.move(held)  # bleibt unter der Maus, die anderen machen Platz

    def _finish_fixed(self, widget: QWidget) -> None:
        start = widget.pos()
        self._fixed_drag = ""
        self.root.layout().activate()
        self._fixed_glide(widget, start)
        if self._fixed_order != dock_order_of(self.option("dock_order")):
            self.ctx.config.set_monitor(self.screen_id, "dock_order", list(self._fixed_order))

    def peek(self) -> None:
        super().peek()
        self.refresh()  # hinter dem Spiel lief kein Abgleich, die Icons sollen beim Hereinkommen stimmen

    def refresh(self, force: bool = False) -> None:
        if not force and (getattr(self, "_closing_folder", None) or getattr(self, "_growing_folder", False)):
            return  # ein Ordner klappt gerade animiert zu: nichts dazwischen neu aufbauen
        if not force and self.behind_game() and self._dragged is None:
            return  # im Spiel nicht alle 0,7 s Fenster abfragen, solange die Taskbar unsichtbar ist
        # Beim Ziehen darf nichts neu gebaut werden: Der Knopf in der Hand würde gelöscht und das Icon fiele heraus.
        held = self._left_held()
        if not held:
            for button in self._buttons.values():
                if button._dragging or button._press is not None or button.isDown():
                    button.reset_state()
        if self._dragged is not None or self._dropping is not None or self._order_held:
            if not held:
                if self._dragged is not None:
                    self.finish_drag()
                if self._dropping is not None and self._dropping not in self._glides:
                    self._commit_drop()
                if self._order_held and not any(d._dragged is not None or d._dropping is not None for d in self._other_docks()):
                    self._order_held = False
                    self._slot_origin = None
                    if self._buttons:
                        self._rearrange({key: None for key in self._shown_keys()})
            if self._dragged is not None or self._dropping is not None or self._order_held:
                return
        # Während ein Knopf gedrückt gehalten wird, nicht neu aufbauen, sonst geht das Loslassen (clicked) verloren.
        if not force and held and any(b._press is not None or b.isDown() for b in self._buttons.values()):
            return
        pins = self.visible_pins()
        groups: dict[str, dict] = {pin_key(p): {"target": p["target"], "name": p["name"], "windows": [], "pinned": True} for p in pins}
        # Nach Fensterkennung sortiert: Die Reihenfolge von Windows ändert sich bei jedem Fokuswechsel.
        for window in sorted(self._windows_here(), key=lambda w: w.hwnd):
            if window.popwin_app:
                key, new_group = taskbar_slot(self.ctx, window.popwin_app)
            elif window.app_id:
                name = web_app_name(window.app_id, window.title)
                key = web_app_key(window.app_id, name, pins)
                new_group = {"target": f"shell:AppsFolder\\{window.app_id}", "name": name, "windows": []}
            else:
                key = self._key(window.exe) or f"hwnd{window.hwnd}"
                if key not in groups:
                    key = pin_key_of_window(window.exe, pins) or key
                new_group = {"target": window.exe, "name": "", "windows": []}
            groups.setdefault(key, new_group)["windows"].append(window)
        if self._synced():
            shared = self.ctx.config.get("taskbar.order").get(SHARED_ORDER, [])
            self._order = synced_order(shared, [pin_key(p) for p in pins], list(groups))
        else:
            self._order += [key for key in groups if key not in self._order]
        groups = {key: groups[key] for key in ordered_keys(list(groups), self._order)}
        folders = self.folders()
        for folder in folders:
            groups[taskbar_folders.folder_key(folder)] = {"target": "", "name": folder.get("name", ""), "windows": [],
                                                           "folder": folder}
        groups = {key: groups[key] for key in taskbar_folders.fold([k for k in groups if not k.startswith(
            taskbar_folders.FOLDER_PREFIX)], folders)}
        self._order = folder_order(self._order, list(groups))

        foreground = win_api.foreground_window()
        pending = visible_notices(self.ctx.notifications.notices, self.ctx.config.get("notifications.hidden"))
        clear_on_open = bool(self.ctx.config.get("notifications.clear_on_open", True))
        notices = pending if self.task_badges else []
        labels = notice_labels(pending, self.ctx.apps.apps) if pending and (notices or clear_on_open) else {}
        seen: list[int] = []  # Benachrichtigungen der App im Vordergrund: gelesen
        progress = self._progress_entries(groups)
        signature = (tuple(groups), self._icon_size(), self._folder_signature(folders))
        structure_changed = force or signature != self._signature
        if structure_changed:
            only_order = not force and self._signature is not None and signature[1] == self._signature[1] \
                and set(signature[0]) == set(self._signature[0])
            self._signature = signature
            self._rearrange(groups) if only_order else self._rebuild(groups)
            self._place_folders(groups)
            self._state = None
        # Die meisten Durchläufe ändern nichts. Dann bleiben Stil, Indikatoren und Breite, wie sie sind,
        # statt alle 0,7 s jeden Knopf neu zu stylen und die Leiste neu zu zeichnen.
        state = task_state(groups, foreground, win_api.is_minimized, notices,
                           (self.task_labels, self.task_badges, self.edge, self.theme_name, self.width(), self._side_sizes(),
                            self._folder_signature(folders), self.task_title_badges, tuple(progress)))
        if not force and state == self._state:
            return
        self._state = state
        for key, group in groups.items():
            button = self._buttons[key]
            if isinstance(button, FolderButton):
                continue  # Ordner: Zustand aus seinen Apps, siehe _sum_folders
            button.windows = group["windows"]
            button.target = group["target"]
            button.name = group["name"]
            button.set_prompt(any(win_api.is_admin_prompt(w.hwnd) for w in group["windows"]))
            label = button.fontMetrics().elidedText(button.display_name(), Qt.TextElideMode.ElideRight, button.LABEL_WIDTH)
            button.setText(label if (self.task_labels and self.edge not in ("left", "right")) else "")  # [Antigravity: Sidebar]
            titles = [w.title for w in group["windows"]]
            set_prop(button, "running", bool(titles))
            # Bei mehreren Fenstern einer App reicht ein nicht minimiertes.
            set_prop(button, "shown", any(not win_api.is_minimized(w.hwnd) for w in group["windows"]))
            focused = any(w.hwnd == foreground for w in group["windows"])
            set_prop(button, "focused", focused)
            if focused and clear_on_open and pending:
                seen += [n.id for n in notices_of(pending, key, button.target, button.name or button.display_name(), labels)]
            button.badge_number = badge_count(notices, key, button.target, button.name or button.display_name(),
                                              labels) if notices and not (focused and clear_on_open) else 0
            if self.task_badges and self.task_title_badges and not (focused and clear_on_open):
                # Maximum statt Summe: Meist meldet dieselbe Nachricht Titel und Benachrichtigung zugleich.
                button.badge_number = max(button.badge_number, titles_badge(titles))
            button.badge = badge_text(button.badge_number)
            found = progress_for(progress, key, button.target, button.name or button.display_name()) if titles else None
            button.set_progress((found.state, found.value) if found else None)
            button.update()
        self._sum_folders()
        if seen:  # App geöffnet: ihre Benachrichtigungen gelten als gelesen (auch in Topbar und Panel)
            known = {notice.id for notice in self.ctx.notifications.notices}
            hidden = hide_ids(self.ctx.config.get("notifications.hidden") or [], known, seen)
            QTimer.singleShot(0, lambda: self.ctx.config.set("notifications.hidden", hidden))
        self.marks.raise_()
        self.marks.update()
        self._align_icons()
        self._fit_width()  # die Leiste wächst und schrumpft mit den Apps
        if _window_icon_cache:
            live = {(w.hwnd, w.pid) for w in self.ctx.windows()}
            for key in [k for k in _window_icon_cache if k not in live]:
                _window_icon_cache.pop(key, None)

    def _progress_entries(self, groups: dict) -> list:
        """Fortschritte aus der Windows-Taskleiste; fragt den Hintergrund-Leser nur an, solange Fenster offen sind."""
        watcher = getattr(self.ctx, "task_progress", None)
        if watcher is None or not getattr(self.ctx, "_started", False) or not self.task_progress \
                or not any(g["windows"] for g in groups.values()):
            return []
        try:
            watcher.request()
        except Exception:  # die Leiste darf daran nie scheitern
            return []
        return list(watcher.entries)

    # --- Ordner ------------------------------------------------------------------------
    def folders(self) -> list[dict]:
        """Ordner dieser Taskbar (alle gleich oder je Monitor, einstellbar)."""
        return taskbar_folders.visible_folders(self.ctx.config.get("taskbar.folders") or [], self.screen_id,
                                               bool(self.ctx.config.get("taskbar.folders_per_monitor", False)))

    @staticmethod
    def _folder_signature(folders: list[dict]) -> tuple:
        return tuple((f.get("id"), tuple(f.get("members", [])), f.get("collapsed", True), f.get("look"), f.get("label"),
                      f.get("name"), f.get("symbol"), f.get("color")) for f in folders)

    def _store_folders(self, folders: list[dict]) -> None:
        self.ctx.config.set("taskbar.folders", folders)
        self.selected.clear()
        for dock in [self, *self._other_docks()]:
            # ohne force: Dieselben Apps bleiben dieselben Knöpfe (nur umgestellt), sonst liefe eine Animation ins Leere
            dock._closing_folder = None
            dock.refresh()

    def _all_folders(self) -> list[dict]:
        return [dict(f) for f in self.ctx.config.get("taskbar.folders") or []]

    def toggle_selected(self, key: str) -> None:
        self.selected.symmetric_difference_update({key})
        button = self._buttons.get(key)
        if button is not None:
            button.update()

    def group_keys(self, keys: list[str], new: bool = False) -> None:
        """Markierte Apps, eine App per Menü oder eine auf eine andere gezogene zu einem Ordner."""
        folders = self._all_folders()
        if new:
            cleaned = taskbar_folders.remove_members(folders, keys)
            folders = cleaned + [taskbar_folders.new_folder(keys, i18n.translate("Ordner"), self.screen_id, cleaned)]
        else:
            folders, _fid = taskbar_folders.group(folders, keys, self.screen_id)
            for folder in folders:
                if folder.get("name") == "Ordner":
                    folder["name"] = i18n.translate("Ordner")
        self._store_folders(folders)

    def add_to_folder(self, folder_id: str, keys: list[str]) -> None:
        self._store_folders(taskbar_folders.add_members(self._all_folders(), folder_id, keys))

    def remove_from_folder(self, keys: list[str]) -> None:
        self._store_folders(taskbar_folders.remove_members(self._all_folders(), keys))

    def set_folder(self, folder_id: str, **changes) -> None:
        self._store_folders(taskbar_folders.update(self._all_folders(), folder_id, **changes))

    def expand_folder(self, folder_id: str) -> None:
        """Aufklappen: Die Apps wachsen weich aus dem Chip heraus (siehe _place_folders)."""
        for dock in [self, *self._other_docks()]:
            dock._opening_folder = folder_id
        self.set_folder(folder_id, collapsed=False)

    def _grow_members(self, members: list, size: int) -> None:
        """Aufklappen: Die Apps wachsen aus dem Chip heraus, eine kurz nach der anderen, mit leichtem Nachfedern."""
        length = duration_of(self.ctx.config)
        if not length:
            for button in members:
                button.setIconSize(QSize(size, size))
                button.setMaximumWidth(UNLIMITED_WIDTH)
            return
        full = {}
        for button in members:  # Zielbreite messen, ohne dass sich etwas zeigt
            button.setIconSize(QSize(size, size))
            full[button] = button.sizeHint().width()
            button.setIconSize(QSize(1, 1))
        # Fenster der Leiste einmal auf die Endbreite, dann wächst nur der Inhalt darin: Das Fenster bei jedem Bild
        # mitwachsen zu lassen, ruckelt unter Windows, und ohne Platz würden die Apps gequetscht und sprängen am Ende.
        # Großzügig: Gemalt wird nur um den Inhalt (backdrop_rect), ein zu breites Fenster sieht man also nicht, ein zu
        # schmales müsste dagegen bei jedem Bild wachsen.
        room = (max(full.values()) + self.apps.spacing()) * len(members) * 2 + size
        self._folder_hold = not self._held and self.hold_wide(room)
        if self._folder_hold:  # Qt soll das Fenster nicht selbst aufdrücken, wenn der Inhalt kurz mehr braucht
            self.layout().setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        stagger = 0.18  # Anteil der Zeit, um den jede weitere App später startet
        total = 1 + stagger * (len(members) - 1)
        animation = QVariantAnimation(self, duration=round(max(160, length + 60) * total), startValue=0.0, endValue=1.0)
        curve = QEasingCurve(QEasingCurve.Type.OutBack)
        curve.setOvershoot(1.2)

        def grow(value) -> None:
            self._unpad()
            for index, button in enumerate(members):
                if not shiboken6.isValid(button):
                    continue
                local = max(0.0, min(1.0, (float(value) * total - index * stagger)))
                eased = curve.valueForProgress(local)
                button.setIconSize(QSize(max(1, round(size * min(eased, 1.15))), max(1, round(size * min(eased, 1.15)))))
                button.setMaximumWidth(max(1, round(full[button] * min(eased, 1.0))))
            self.recenter()
            self.marks.update()

        def done() -> None:
            for button in members:
                if shiboken6.isValid(button):
                    button.setIconSize(QSize(size, size))
                    button.setMaximumWidth(UNLIMITED_WIDTH)
            self._growing_folder = False
            self._settle_width()

        self._growing_folder = True
        animation.valueChanged.connect(grow)
        animation.finished.connect(done)
        animation.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)

    def collapse_folder(self, folder_id: str) -> None:
        """Zuklappen: Die Apps schrumpfen weich in den Chip, erst dann verschwinden sie."""
        folder = next((f for f in self.folders() if f["id"] == folder_id), None)
        members = [self._buttons[m] for m in (folder or {}).get("members", []) if m in self._buttons
                   and not self._buttons[m].isHidden()]
        length = duration_of(self.ctx.config)
        if not members or not length:
            self.set_folder(folder_id, collapsed=True)
            return
        size = self._icon_size()
        animation = QVariantAnimation(self, duration=max(140, length), startValue=1.0, endValue=0.0)
        animation.setEasingCurve(QEasingCurve.Type.InCubic)
        widths = {button: button.width() for button in members}  # einmal messen, nicht bei jedem Bild
        self._folder_hold = not self._held and self.hold_wide(0)  # Fenster bleibt so breit, nur der Inhalt schrumpft; am Ende einmal schmaler
        if self._folder_hold:
            self.layout().setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)

        def shrink(value) -> None:
            self._unpad()
            edge = max(1, round(size * float(value)))
            for button in members:
                if shiboken6.isValid(button):
                    button.setIconSize(QSize(edge, edge))
                    button.setMaximumWidth(max(1, round(widths[button] * float(value))) if value < 1 else UNLIMITED_WIDTH)
            self.recenter()
            self.marks.update()

        def done() -> None:
            # Erst verstecken, dann die Größe zurücksetzen: andersherum stünden die Apps einen Moment lang wieder
            # in voller Größe da, bevor der Ordner sie wegnimmt.
            for button in members:
                if shiboken6.isValid(button):
                    button.hide()
                    button.setMaximumWidth(UNLIMITED_WIDTH)
                    button.setIconSize(QSize(size, size))
            self.set_folder(folder_id, collapsed=True)
            self._settle_width()

        self._closing_folder = folder_id
        animation.valueChanged.connect(shrink)
        animation.finished.connect(lambda: (setattr(self, "_closing_folder", None), done()))
        animation.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)

    def dissolve_folder(self, folder_id: str) -> None:
        self._store_folders(taskbar_folders.dissolve(self._all_folders(), folder_id))

    def rename_folder(self, folder_id: str) -> None:
        from PySide6.QtWidgets import QInputDialog
        folder = next((f for f in self._all_folders() if f["id"] == folder_id), None)
        if folder is None:
            return
        name, ok = QInputDialog.getText(self, "PopWin", i18n.translate("Name des Ordners:"), text=folder.get("name", ""))
        if ok:
            self.set_folder(folder_id, name=name.strip(), label="name" if name.strip() else folder.get("label", "name"))

    def open_folder_popup(self, button: "FolderButton") -> None:
        popup = self._folder_popup = FolderPopup(self.ctx, self, button)
        popup.show_at(button, bar_gap=8)

    def _place_folders(self, groups: dict) -> None:
        """Nach dem Aufbau: Mitglieder zugeklappter Ordner verstecken, aufgeklappte in der Ordnerfarbe unterstreichen."""
        size = self._icon_size()
        for key, button in self._buttons.items():
            button.folder_color = None
            if not isinstance(button, FolderButton):
                button.setVisible(True)
        for key, button in self._buttons.items():
            if not isinstance(button, FolderButton):
                continue
            folder = groups[key]["folder"]
            button.folder = folder
            members = [m for m in folder.get("members", []) if m in self._buttons]
            button.present = len(members)
            open_inline = button.chip and not folder.get("collapsed", True)
            opening = open_inline and getattr(self, "_opening_folder", None) == folder.get("id")
            if opening:  # vor dem Zeigen winzig machen: sonst stünden sie einen Moment in voller Größe da
                for member in members:
                    self._buttons[member].setIconSize(QSize(1, 1))
                    self._buttons[member].setMaximumWidth(1)
            for member in members:
                self._buttons[member].setVisible(open_inline)
                self._buttons[member].folder_color = button.color() if open_inline else None
            if opening:
                self._opening_folder = None
                self._grow_members([self._buttons[m] for m in members], size)
            if button.chip:
                button.setIcon(QIcon())
                button.setFixedWidth(button.sizeHint().width())  # so breit wie der Name, nicht wie ein Icon
            else:
                button.setMinimumWidth(0)
                button.setMaximumWidth(UNLIMITED_WIDTH)
                button.setIcon(folder_icon([self._buttons[m].icon() for m in members], size, button.color()))
            button.updateGeometry()

    def _sum_folders(self) -> None:
        """Ordner zeigt die Benachrichtigungen seiner Apps zusammen und läuft, wenn eine seiner Apps läuft."""
        for button in self._buttons.values():
            if not isinstance(button, FolderButton):
                continue
            members = [self._buttons[m] for m in button.folder.get("members", []) if m in self._buttons]
            total = taskbar_folders.badge_sum([m.badge_number for m in members])
            button.badge_number = total
            button.badge = badge_text(total)
            button.windows = [w for m in members for w in m.windows]
            set_prop(button, "running", any(m.property("running") for m in members))
            set_prop(button, "shown", any(m.property("shown") for m in members))
            set_prop(button, "focused", any(m.property("focused") for m in members))
            button.setText("")
            button.update()

    # --- Ziehen und halten: Ordner bilden --------------------------------------------------
    def _fold_check(self, button: TaskButton, position: int, slots: dict[str, int]) -> bool:
        """True, solange das gezogene Icon über der Mitte eines anderen steht: dann nicht umordnen, sondern warten,
        ob daraus ein Ordner wird."""
        vertical = self.edge in ("left", "right")
        own = button.height() if vertical else button.width()
        center = position + own / 2
        candidate = None
        for key, start in slots.items():
            other = self._buttons.get(key)
            if key == button.key or other is None:
                continue
            length = other.height() if vertical else other.width()
            if abs(center - (start + length / 2)) <= length * FOLD_ZONE:
                candidate = key
                break
        if button.key.startswith(taskbar_folders.FOLDER_PREFIX) or position <= min(slots.values()) \
                or position >= max(slots.values()):
            candidate = None  # einen ganzen Ordner zieht man nur um; ganz am Anfang oder Ende wird umgeordnet
        if candidate != self._fold_candidate:
            self._fold_candidate = candidate
            self._fold_target = None
            self._show_fold_hint(None)
            if candidate is None:
                self._fold_timer.stop()
            else:
                self._fold_timer.start()
        return candidate is not None

    def _fold_ready(self) -> None:
        if self._fold_candidate is not None and self._dragged is not None:
            self._fold_target = self._fold_candidate
            self._show_fold_hint(self._buttons.get(self._fold_target))

    def _show_fold_hint(self, target: QWidget | None) -> None:
        """Halb durchsichtiges Rechteck um das Ziel: Loslassen bildet hier einen Ordner."""
        # Gemalt in der vorhandenen Indikator-Ebene: Ein eigenes Widget einzublenden ließ das Layout neu rechnen, und
        # das gezogene Icon sprang aus der Hand zurück an seinen Platz.
        if target is self._fold_hint:
            return
        self._fold_hint = target
        self.marks.update()

    def _end_fold(self) -> str | None:
        target = self._fold_target
        self._fold_timer.stop()
        self._fold_candidate = self._fold_target = None
        self._show_fold_hint(None)
        return target

    def _side_sizes(self) -> tuple:
        """Sichtbarkeit und Breite der festen Teile neben den Icons: Erscheint etwa der Player, muss die Mitte neu sitzen."""
        parts = [self.start, self.search, self.media, self.nova, self.shelf, self.trash, self.desktop, self.clock]
        if self.claude is not None:
            parts.append(self.claude)
        return tuple((part.isVisibleTo(self), part.width()) for part in parts)

    def _rearrange(self, groups: dict) -> None:
        """Nur die Reihenfolge ist neu: Die Knöpfe bleiben dieselben, ein Neuaufbau ließe alle Icons kurz aufblitzen."""
        for key in groups:
            self.apps.removeWidget(self._buttons[key])
        for key in groups:
            self.apps.addWidget(self._buttons[key])
        self.apps.activate()

    def _rebuild(self, groups: dict) -> None:
        for animation in list(self._glides.values()):
            animation.stop()
        self._glides.clear()
        self._finish_vanish()  # ein noch schrumpfendes Icon ist jetzt weg, sonst landete es am falschen Platz
        before = set(self._buttons)
        old_order = [key for key in self._shown_keys_in_layout()]
        gone = {key: button for key, button in self._buttons.items() if key not in groups
                and isinstance(button, TaskButton) and not isinstance(button, FolderButton) and button.isVisible()
                and button.windows and not button._dragging}
        for key, button in self._buttons.items():
            self.apps.removeWidget(button)
            if key in gone:
                continue  # schrumpft gleich weich weg, siehe _vanish
            button.hide()
            button.deleteLater()
        self._buttons.clear()
        size = self._icon_size()
        for key, group in groups.items():
            folder = group.get("folder")
            button = FolderButton(self, key, folder) if folder is not None else TaskButton(self, key)
            button.setIconSize(QSize(size, size))
            if folder is None:
                button.setIcon(self._icon(group, key))
            self._buttons[key] = button
            self.apps.addWidget(button)
            button.show()  # sonst fehlt das Icon noch in der Breitenberechnung und die Leiste zuckt
            if before and key not in before:
                self._pop_in(button, size)
        if gone:
            self._vanish(gone, old_order)

    def _shown_keys_in_layout(self) -> list[str]:
        keys = {button: key for key, button in self._buttons.items()}
        found = []
        for index in range(self.apps.count()):
            widget = self.apps.itemAt(index).widget()
            if widget in keys:
                found.append(keys[widget])
        return found

    # --- Geschlossene App: das Icon schrumpft weich weg, die Nachbarn rücken nach -----------
    def _vanish(self, gone: dict, old_order: list[str]) -> None:
        length = duration_of(self.ctx.config)
        preview = getattr(self.ctx, "task_preview", None)
        if preview is not None and preview.button in gone.values():
            preview.dismiss()
        if not length or not self.isVisible():
            for button in gone.values():
                button.hide()
                button.deleteLater()
            return
        # Wieder an die alte Stelle zwischen die neuen Knöpfe, hinter den letzten Nachbarn, der geblieben ist.
        for key, button in sorted(gone.items(), key=lambda item: old_order.index(item[0]) if item[0] in old_order else 0):
            index = 0
            for earlier in old_order[:old_order.index(key)] if key in old_order else []:
                widget = self._buttons.get(earlier) or gone.get(earlier)
                if widget is not None:
                    position = self.apps.indexOf(widget)
                    if position >= 0:
                        index = position + 1
            self.apps.insertWidget(index, button)
            button.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            button.setProperty("running", False)  # kein Indikator mehr unter dem verschwindenden Icon
            button.setText("")
        self.apps.activate()
        size = max(1, next(iter(gone.values())).iconSize().width())
        vertical = self.edge in ("left", "right")
        widths = {button: max(1, button.height() if vertical else button.width()) for button in gone.values()}
        self._vanishing = dict(widths)
        self._vanish_hold = not self._held and self.hold_wide(0)  # Fenster bleibt, nur der Inhalt rückt zusammen
        if self._vanish_hold:
            self.layout().setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        animation = self._vanish_animation = QVariantAnimation(self, duration=max(150, length), startValue=1.0,
                                                               endValue=0.0)
        animation.setEasingCurve(QEasingCurve.Type.InOutCubic)

        def shrink(value) -> None:
            value = float(value)
            self._unpad()
            # Das Icon wird schneller klein als sein Platz, so sieht man es nicht gequetscht.
            edge = max(1, round(size * max(0.0, (value - 0.25) / 0.75)))
            for button, width in widths.items():
                if shiboken6.isValid(button):
                    button.setIconSize(QSize(edge, edge))
                    if vertical:
                        button.setMinimumHeight(0)
                        button.setMaximumHeight(max(0, round(width * value)))
                    else:
                        button.setMinimumWidth(0)
                        button.setMaximumWidth(max(0, round(width * value)))
            self.recenter()
            self.marks.update()

        animation.valueChanged.connect(shrink)
        animation.finished.connect(self._finish_vanish)
        animation.start()

    def _finish_vanish(self) -> None:
        animation = getattr(self, "_vanish_animation", None)
        if animation is not None:
            self._vanish_animation = None
            animation.stop()
            animation.deleteLater()
        vanishing = getattr(self, "_vanishing", None)
        if not vanishing:
            return
        self._vanishing = {}
        for button in vanishing:
            if shiboken6.isValid(button):
                self.apps.removeWidget(button)
                button.hide()
                button.deleteLater()
        if getattr(self, "_vanish_hold", False):
            self._vanish_hold = False
            self.layout().setSizeConstraint(QLayout.SizeConstraint.SetDefaultConstraint)
            self.release_wide()
        elif not self._held:
            self._fit_width()
        self.marks.update()

    def _pop_in(self, button: "TaskButton", size: int) -> None:
        """Eine neu geöffnete App ploppt in die Taskbar wie bei Windows: Das Icon wächst federnd auf seine Größe,
        die Nachbarn rücken dabei weich zur Seite."""
        length = duration_of(self.ctx.config)
        if not length:
            return
        animation = QVariantAnimation(button, duration=max(160, length + 60), startValue=0.25, endValue=1.0)
        animation.setEasingCurve(QEasingCurve.Type.OutBack)

        def grow(value) -> None:
            edge = max(4, round(size * float(value)))
            button.setIconSize(QSize(edge, edge))
            self.marks.update()

        animation.valueChanged.connect(grow)
        animation.finished.connect(lambda: (button.setIconSize(QSize(size, size)), self._fit_width()))
        grow(0.25)
        animation.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)

    def _icon(self, group: dict, key: str | None = None) -> QIcon:
        """Wie die Windows-Taskleiste: angeheftet das Icon der Verknüpfung, sonst das der App-Kennung des Fensters,
        bei Programmen wie javaw.exe das Fenster-Icon und erst danach das Icon der .exe.
        Mit `key` wartet die Taskbar nie auf Windows: Ein noch unbekanntes Icon holt der Icon-Thread, bis dahin steht
        ein durchsichtiger Platzhalter da (ein Icon brauchte im Hauptthread bis zu 0,5 s, die Leiste stand so lange)."""
        load = (lambda target: self._later_icon(target, group, key)) if key is not None else icon_for_target
        if group.get("icon"):
            icon = load(group["icon"])
            return blank_icon() if icon is None else icon
        target = group["target"]
        windows = group["windows"]
        if group.get("pinned") or not windows:
            return self._first_icon(lambda: load(target) if target else QIcon(), lambda: self._window_icon(windows))
        aumid = next((w.aumid for w in windows if w.aumid), "")
        exe = windows[0].exe
        steps = [lambda: load(f"shell:AppsFolder\\{aumid}") if aumid else QIcon()]
        if win_api.is_host_exe(exe) or (exe and win_api.has_generic_icon(exe)):
            steps.append(lambda: self._window_icon(windows))
        steps += [lambda: load(target) if target else QIcon(), lambda: self._window_icon(windows)]
        return self._first_icon(*steps)

    def _later_icon(self, target: str, group: dict, key: str) -> QIcon | None:
        """Bekanntes Icon sofort, sonst None; sobald Windows es geliefert hat, bekommt der Knopf sein Icon neu."""
        return icon_later(target, lambda _icon: self._icon_arrived(key, group))

    def _icon_arrived(self, key: str, group: dict) -> None:
        if not shiboken6.isValid(self):
            return
        button = self._buttons.get(key)
        if button is None or not shiboken6.isValid(button) or isinstance(button, FolderButton):
            return
        button.setIcon(self._icon(group, key))

    def _first_icon(self, *steps) -> QIcon:
        for step in steps:
            icon = step()
            if icon is None:  # lädt noch: nicht schon zum nächsten Schritt springen, das Icon würde gleich wechseln
                return blank_icon()
            if not icon.isNull():
                return icon
        color = "#FFFFFF" if self.ctx.theme.mode == "dark" else "#202020"
        return glyph_icon(G.APP, self._icon_size(), color)

    @staticmethod
    def _window_icon(windows: list) -> QIcon:
        now = time.monotonic()
        for window in windows:
            key = (window.hwnd, window.pid)
            cached = _window_icon_cache.get(key)
            if cached is not None and now - cached[1] < WINDOW_ICON_TTL_S:
                return cached[0]
            handle = win_api.window_hicon(window.hwnd)
            if handle:  # gehört dem Fenster, also nicht freigeben
                image = QImage.fromHICON(handle)
                if not image.isNull():
                    icon = QIcon(QPixmap.fromImage(image))
                    _window_icon_cache.pop(key, None)
                    if len(_window_icon_cache) >= MAX_WINDOW_ICON_CACHE:
                        _window_icon_cache.pop(next(iter(_window_icon_cache)))
                    _window_icon_cache[key] = (icon, now)
                    return icon
            if cached is not None:  # neu lesen klappte nicht, das alte Symbol ist besser als keins
                return cached[0]
        return QIcon()
