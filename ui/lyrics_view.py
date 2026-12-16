"""Songtext-Ansicht im Stil von Apple Music: Die gesungene Zeile steht hell und etwas größer, die anderen sind gedimmt
und je nach Abstand unscharf. Die Liste gleitet weich mit, jede Zeile mit etwas Verzögerung, wie eine Welle. In
Gesangspausen atmen drei Punkte. Ein Klick auf eine Zeile springt im Song dorthin.

Drei Größen: "full" (ganze Liste), "lines" (ein paar Zeilen um die aktuelle) und "line" (nur die aktuelle, darunter
klein die nächste)."""
from __future__ import annotations

import math
import time

import shiboken6
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath, QPixmap,
                           QRadialGradient)
from PySide6.QtWidgets import QSizePolicy, QWidget

from core import i18n
from core.lyrics import Lyrics, line_at, pause_at, song_key
from core.media_controller import position_now

FRAME_MS = 33  # 30 Bilder/s reichen für weiches Gleiten und lassen dem Tippen Luft
IDLE_MS = 250  # alles steht, Musik läuft: nur noch auf den nächsten Zeilenwechsel achten
SCROLL_RATE = 9.0  # je größer, desto schneller holt die Liste auf
STAGGER = 0.16  # so viel langsamer folgt jede weitere Zeile unter der aktuellen
EMPHASIS_RATE = 10.0
ACTIVE_SCALE = 1.0
IDLE_SCALE = 0.93
IDLE_ALPHA = 0.32
MANUAL_MS = 4000  # nach eigenem Scrollen so lange nicht automatisch mitlaufen
FADE = 0.16  # Anteil der Höhe, der oben und unten ausblendet
BLUR_STEPS = 3  # ab diesem Abstand ist eine Zeile ganz unscharf
SIZES = {"full": 21, "lines": 16, "line": 15}  # Schriftgröße in Pixeln
ANCHOR = {"full": 0.32, "lines": 0.5, "line": 0.0}  # wo die aktuelle Zeile steht (Anteil der Höhe)


# --- Reine Hilfen -------------------------------------------------------------------------
def approach(current: float, target: float, rate: float, elapsed: float) -> float:
    """Weiches Folgen, unabhängig von der Bildrate: nach 1/rate Sekunden ist gut ein Drittel des Wegs übrig."""
    if rate <= 0:
        return target
    step = 1 - math.exp(-rate * max(0.0, elapsed))
    value = current + (target - current) * step
    return target if abs(target - value) < 0.05 else value


def line_rate(index: int, current: int) -> float:
    """Zeilen unter der aktuellen folgen etwas später: So läuft beim Zeilenwechsel eine Welle durch die Liste."""
    return SCROLL_RATE / (1 + STAGGER * max(0, index - current))


def blur_amount(distance: int, enabled: bool = True) -> float:
    return min(1.0, abs(distance) / BLUR_STEPS) if enabled else 0.0


def idle_alpha(distance: int) -> float:
    """Gedimmt, und je weiter weg, desto blasser."""
    return max(0.12, IDLE_ALPHA - 0.04 * max(0, abs(distance) - 1))


def blurred(pixmap: QPixmap, factor: int = 5) -> QPixmap:
    """Billige Unschärfe: klein rechnen und wieder groß, beides geglättet."""
    if pixmap.isNull():
        return pixmap
    small = pixmap.scaled(max(1, pixmap.width() // factor), max(1, pixmap.height() // factor),
                          Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return small.scaled(pixmap.size(), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


class LyricsView(QWidget):
    """Zeigt den Songtext zum laufenden Song. `available_changed(bool)`: Es gibt (k)einen Text zu zeigen."""
    available_changed = Signal(bool)

    def __init__(self, ctx, mode: str = "full", backdrop: bool = False, parent=None, own_media: bool = False):
        super().__init__(parent)
        self.ctx = ctx
        self.mode = mode if mode in SIZES else "full"
        self.backdrop = backdrop  # eigener Hintergrund aus den Cover-Farben
        self.media: dict | None = None
        self.state: dict = {"key": "", "status": "off", "lyrics": None}
        self.lyrics: Lyrics | None = None
        self.colours: list[QColor] = []
        self._cover_data = b""
        self._rows: list[dict] = []  # je Zeile: text, height, sharp, soft, y (Zielhöhe in der Liste)
        self._layout_width = 0
        self._scroll = 0.0
        self._offsets: list[float] = []
        self._emphasis: list[float] = []
        self._current = -1
        self._manual_until = 0.0
        self._last_frame = time.monotonic()
        self._hover = -1
        self._phase = 0.0
        self._available = False
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, not backdrop)
        self._timer = QTimer(self, interval=FRAME_MS)
        self._timer.timeout.connect(self._frame)
        # own_media: der Song kommt nur über set_media (Player-Karte mit ihrer eigenen App), sonst der aktuelle Song
        self.service = getattr(ctx, "lyrics", None)
        if self.service is not None:
            self.service.changed.connect(self._service_changed)
        if not own_media and getattr(ctx, "media", None) is not None:
            ctx.media.updated.connect(self.set_media)
        if not own_media:
            self.set_media(getattr(ctx, "last_media", None))
        else:
            self.set_state(self.state)

    # --- Eingang --------------------------------------------------------------------
    def set_mode(self, mode: str) -> None:
        if mode in SIZES and mode != self.mode:
            self.mode = mode
            self._layout_width = 0
            self.update()

    def set_media(self, media: dict | None) -> None:
        if not shiboken6.isValid(self):
            return
        data = media.get("thumbnail", b"") if isinstance(media, dict) else b""
        data = data if isinstance(data, (bytes, bytearray)) else b""
        media = media if isinstance(media, dict) else None
        self.media = media
        if data != self._cover_data:
            self._cover_data = data
            from ui.one_player import cover_pixmap, palette_from_image
            cover = cover_pixmap(data) if data else QPixmap()
            self.colours = palette_from_image(cover.toImage()) if not cover.isNull() else []
        if self.service is not None:
            self.set_state(self.service.request(media))  # gemerkt: sofort, sonst kommt er über changed nach
        else:
            self.set_state(self.state)

    def _service_changed(self, state: dict) -> None:
        """Nur den Stand des eigenen Songs übernehmen; andere Player haben ihre eigenen Songtexte."""
        if shiboken6.isValid(self) and state.get("key") == self._own_key():
            self.set_state(state)

    def _own_key(self) -> str:
        media = self.media or {}
        if not media.get("title"):
            return ""
        return song_key(media["title"], media.get("artist", ""), float(media.get("duration") or 0))

    def set_state(self, state: dict) -> None:
        if not shiboken6.isValid(self):
            return
        self.state = dict(state)
        lyrics = state.get("lyrics") if state.get("status") == "found" else None
        if lyrics is not self.lyrics:
            self.lyrics = lyrics
            self._layout_width = 0
            self._current = -1
            self._scroll = 0.0
            self._offsets, self._emphasis = [], []
        available = state.get("status") in ("found", "searching") and self._matches_media()
        if available != self._available:
            self._available = available
            self.available_changed.emit(available)
        self._wake()

    def _matches_media(self) -> bool:
        key = self._own_key()
        return bool(key) and key == self.state.get("key")

    @property
    def available(self) -> bool:
        return self._available

    # --- Zeit -----------------------------------------------------------------------
    def position(self) -> float:
        if not self.media:
            return 0.0
        offset = float(self.ctx.config.get("lyrics.offset_ms", 0) or 0) / 1000
        return position_now(self.media) + offset

    def _animated(self) -> bool:
        settings = self.ctx.config.get("animations") or {}
        from ui.animation import is_reduced
        return bool(settings.get("enabled", True)) and not is_reduced(settings)

    def _wake(self) -> None:
        self._timer.setInterval(FRAME_MS)
        if self.isVisible() and not self._timer.isActive():
            self._last_frame = time.monotonic()
            self._timer.start()
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._wake()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()

    # --- Aufbau der Zeilen ------------------------------------------------------------
    def _font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(SIZES[self.mode])
        font.setWeight(QFont.Weight.Bold)
        return font

    def _text_width(self) -> int:
        return max(40, self.width() - 2 * self._margin())

    def _margin(self) -> int:
        return 14 if self.backdrop else 4

    def _build_rows(self) -> None:
        """Jede Zeile einmal als Bild, scharf und unscharf; neu nur bei anderer Breite oder anderem Text."""
        width = self._text_width()
        self._layout_width = width
        self._rows = []
        if not self.lyrics:
            return
        font = self._font()
        metrics = QFontMetricsF(font)
        ratio = self.devicePixelRatioF() or 1.0
        y = 0.0
        gap = SIZES[self.mode] * 0.75
        for moment, text in self.lyrics.lines:
            shown = text or "♪"
            if not text and self.lyrics.synced:
                shown = ""  # Pause: dort erscheinen die Punkte
            rect = metrics.boundingRect(QRectF(0, 0, width, 10000), int(Qt.TextFlag.TextWordWrap), shown or " ")
            height = math.ceil(rect.height()) + 4 if shown else SIZES[self.mode] * 1.2
            image = QImage(math.ceil(width * ratio), math.ceil(height * ratio), QImage.Format.Format_ARGB32_Premultiplied)
            image.setDevicePixelRatio(ratio)
            image.fill(Qt.GlobalColor.transparent)
            if shown:
                painter = QPainter(image)
                painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
                painter.setFont(font)
                painter.setPen(QColor("white"))
                painter.drawText(QRectF(0, 2, width, height), int(Qt.TextFlag.TextWordWrap), shown)
                painter.end()
            sharp = QPixmap.fromImage(image)
            self._rows.append({"time": moment, "text": text, "height": height, "y": y, "sharp": sharp,
                               "soft": blurred(sharp) if shown else sharp})
            y += height + gap
        self._offsets = [row["y"] for row in self._rows]
        self._emphasis = [0.0] * len(self._rows)

    # --- Ablauf ---------------------------------------------------------------------
    def _target_index(self, position: float) -> int:
        if not self.lyrics or not self.lyrics.synced:
            return -1
        return line_at(self.lyrics.times, position)

    def _frame(self) -> None:
        if not shiboken6.isValid(self) or not self.isVisible():
            self._timer.stop()
            return
        now = time.monotonic()
        elapsed = min(0.1, now - self._last_frame)
        self._last_frame = now
        self._phase += elapsed
        if self._layout_width != self._text_width():
            self._build_rows()
        position = self.position()
        current = self._target_index(position)
        animated = self._animated()
        self._current = current
        target = self._scroll_target(position)
        if now >= self._manual_until:
            self._scroll = approach(self._scroll, target, SCROLL_RATE if animated else 0, elapsed)
        settled = True
        for index, row in enumerate(self._rows):
            goal = row["y"] - self._scroll
            rate = line_rate(index, current) if animated else 0
            self._offsets[index] = approach(self._offsets[index], goal, rate, elapsed)
            focus = 1.0 if index == current else 0.0
            self._emphasis[index] = approach(self._emphasis[index] * 100, focus * 100, EMPHASIS_RATE if animated else 0,
                                             elapsed) / 100
            settled = settled and self._offsets[index] == goal and self._emphasis[index] in (0.0, 1.0)
        playing = bool((self.media or {}).get("playing"))
        searching = self.state.get("status") == "searching"
        if not playing and settled and not searching and now >= self._manual_until:
            self._timer.stop()  # alles steht: kein Neuzeichnen, bis sich etwas ändert
        synced = bool(self.lyrics and self.lyrics.synced)
        pause = synced and pause_at(self.lyrics.lines, position) is not None
        still = settled and not searching and not pause and now >= self._manual_until and \
            (synced or not self.lyrics)  # ungetaktete Texte rollen langsam weiter
        changed = (current, round(self._scroll)) != getattr(self, "_drawn", None)
        self._timer.setInterval(IDLE_MS if still else FRAME_MS)
        if changed or not still:
            self._drawn = (current, round(self._scroll))
            self.update()

    def _scroll_target(self, position: float) -> float:
        if not self._rows:
            return 0.0
        anchor = self.height() * ANCHOR[self.mode]
        if self.lyrics and not self.lyrics.synced:  # ohne Zeiten: gleichmäßig durch den Song rollen
            duration = float((self.media or {}).get("duration") or 0)
            total = self._rows[-1]["y"] + self._rows[-1]["height"] - self.height() * 0.6
            return max(0.0, total * (position / duration if duration else 0.0))
        index = max(0, self._current)
        row = self._rows[min(index, len(self._rows) - 1)]
        if self.mode == "lines":
            anchor -= row["height"] / 2
        return row["y"] - anchor

    # --- Zeichnen -------------------------------------------------------------------
    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self.backdrop:
            self._paint_backdrop(painter)
        status = self.state.get("status")
        if status == "searching" or not self._matches_media():
            if status == "searching" and self._matches_media():
                self._paint_message(painter, i18n.translate("Songtext wird gesucht …"), pulse=True)
            return
        if status != "found" or not self.lyrics:
            self._paint_message(painter, i18n.translate("Kein Songtext gefunden"))
            return
        if self.lyrics.instrumental:
            self._paint_message(painter, "♪  " + i18n.translate("Instrumental") + "  ♪")
            return
        if self._layout_width != self._text_width():
            self._build_rows()
        layer = QImage(self.size() * self.devicePixelRatioF(), QImage.Format.Format_ARGB32_Premultiplied)
        layer.setDevicePixelRatio(self.devicePixelRatioF())
        layer.fill(Qt.GlobalColor.transparent)
        lines = QPainter(layer)
        lines.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self.mode == "line":
            self._paint_single(lines)
        else:
            self._paint_list(lines)
        self._fade_edges(lines)
        lines.end()
        painter.drawImage(0, 0, layer)

    def _paint_list(self, painter: QPainter) -> None:
        margin = self._margin()
        blur_on = bool(self.ctx.config.get("lyrics.blur", True))
        synced = self.lyrics.synced
        position = self.position()
        pause = pause_at(self.lyrics.lines, position) if synced else None
        for index, row in enumerate(self._rows):
            top = self._offsets[index] if index < len(self._offsets) else row["y"]
            if top > self.height() or top + row["height"] < 0:
                continue
            emphasis = self._emphasis[index] if synced and index < len(self._emphasis) else 0.0
            distance = index - self._current if synced else 0
            alpha = 0.85 if not synced else idle_alpha(distance) + (1 - idle_alpha(distance)) * emphasis
            if index == self._hover and synced:
                alpha = max(alpha, 0.7)
            scale = IDLE_SCALE + (ACTIVE_SCALE - IDLE_SCALE) * (emphasis if synced else 1.0)
            soft = blur_amount(distance, blur_on and synced and index != self._hover) * (1 - emphasis)
            painter.save()
            painter.translate(margin, top)
            painter.scale(scale, scale)  # links verankert: die Zeile wächst nach rechts
            if emphasis > 0.05:  # leichtes Leuchten um die gesungene Zeile
                painter.setOpacity(0.35 * emphasis)
                painter.drawPixmap(QPointF(0, 1), row["soft"])
            if soft < 1:
                painter.setOpacity(alpha * (1 - soft))
                painter.drawPixmap(QPointF(0, 0), row["sharp"])
            if soft > 0:
                painter.setOpacity(alpha * soft)
                painter.drawPixmap(QPointF(0, 0), row["soft"])
            painter.restore()
        if pause:
            self._paint_dots(painter, pause, position)

    def _paint_single(self, painter: QPainter) -> None:
        """Kleinste Größe: aktuelle Zeile oben, die nächste klein und blass darunter; der Wechsel blendet über."""
        margin = self._margin()
        position = self.position()
        synced = self.lyrics.synced
        index = max(0, self._current) if synced else 0
        pause = pause_at(self.lyrics.lines, position) if synced else None
        if pause:
            self._paint_dots(painter, pause, position, top=4.0)
        elif index < len(self._rows):
            row = self._rows[index]
            emphasis = self._emphasis[index] if index < len(self._emphasis) else 1.0
            painter.setOpacity(0.4 + 0.6 * emphasis)
            painter.drawPixmap(QPointF(margin, 4 + 8 * (1 - emphasis)), row["sharp"])
            top = 4 + row["height"] + 2
        else:
            top = 4.0
        following = next((n for n in range(index + 1, len(self._rows)) if self._rows[n]["text"]), None)
        if pause:
            following = next((n for n in range(max(0, self._current) + (0 if self._current < 0 else 1), len(self._rows))
                              if self._rows[n]["text"]), None)
            top = 4 + SIZES[self.mode] * 1.6
        if following is not None and top < self.height():
            painter.save()
            painter.setOpacity(IDLE_ALPHA)
            painter.translate(margin, top)
            painter.scale(0.82, 0.82)
            painter.drawPixmap(QPointF(0, 0), self._rows[following]["sharp"])
            painter.restore()

    def _paint_dots(self, painter: QPainter, pause: tuple[float, float], position: float, top: float | None = None) -> None:
        """Drei Punkte, die sich mit der Pause nacheinander füllen und dabei sanft atmen; kurz vor dem Einsatz
        werden sie kleiner und verschwinden."""
        start, end = pause
        progress = max(0.0, min(1.0, (position - start) / max(0.01, end - start)))
        if top is None:
            following = line_at(self.lyrics.times, position) + 1
            index = min(max(0, following), len(self._rows) - 1)
            top = self._offsets[index] - SIZES[self.mode] * 1.4 if self._rows else 0.0
            if self._current < 0:
                top = self.height() * ANCHOR[self.mode] - SIZES[self.mode] * 0.6
        size = SIZES[self.mode] * 0.42
        breathe = 1 + 0.12 * math.sin(self._phase * 3.2)
        vanish = min(1.0, (1 - progress) / 0.08)  # die letzten 8 %: zusammenziehen
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        for number in range(3):
            fill = max(0.0, min(1.0, progress * 3 - number))
            painter.setOpacity((0.3 + 0.7 * fill) * vanish)
            painter.setBrush(QColor("white"))
            radius = size / 2 * breathe * (0.6 + 0.4 * vanish)
            center = QPointF(self._margin() + size / 2 + number * size * 1.7, top + size)
            painter.drawEllipse(center, radius, radius)
        painter.restore()

    def _fade_edges(self, painter: QPainter) -> None:
        if self.mode == "line":
            return
        fade = QLinearGradient(0, 0, 0, self.height())
        edge = FADE if self.mode == "full" else 0.28
        fade.setColorAt(0.0, QColor(0, 0, 0, 0))
        fade.setColorAt(edge, QColor(0, 0, 0, 255))
        fade.setColorAt(1 - edge, QColor(0, 0, 0, 255))
        fade.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        painter.setOpacity(1.0)
        painter.fillRect(self.rect(), fade)

    def _paint_message(self, painter: QPainter, text: str, pulse: bool = False) -> None:
        painter.save()
        font = self._font()
        font.setPixelSize(max(12, SIZES[self.mode] - 4))
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        alpha = 0.45 + (0.25 * math.sin(self._phase * 3) if pulse else 0.0)
        painter.setOpacity(max(0.15, alpha))
        painter.setPen(QColor("white"))
        flags = int(Qt.AlignmentFlag.AlignCenter if self.mode != "line" else Qt.AlignmentFlag.AlignLeft) | int(Qt.TextFlag.TextWordWrap)
        painter.drawText(QRectF(self.rect()).adjusted(self._margin(), 0, -self._margin(), 0), flags, text)
        painter.restore()

    def _paint_backdrop(self, painter: QPainter) -> None:
        """Hintergrund aus den Cover-Farben: zwei weiche Farbflecken, die langsam wandern."""
        rect = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(rect, 14, 14)
        painter.save()
        painter.setClipPath(path)
        colours = self.colours or [QColor(70, 80, 120), QColor(40, 40, 60)]
        base = QColor(colours[0])
        base = base.darker(260)
        painter.fillRect(rect, base)
        for number, colour in enumerate((colours + colours)[:2]):
            angle = self._phase * 0.18 + number * math.pi
            center = QPointF(rect.width() * (0.5 + 0.35 * math.cos(angle)), rect.height() * (0.45 + 0.3 * math.sin(angle * 1.3)))
            glow = QRadialGradient(center, max(rect.width(), rect.height()) * 0.7)
            tint = QColor(colour)
            tint = tint.darker(140)
            tint.setAlpha(170)
            glow.setColorAt(0.0, tint)
            tint.setAlpha(0)
            glow.setColorAt(1.0, tint)
            painter.fillRect(rect, glow)
        painter.fillRect(rect, QColor(0, 0, 0, 60))  # damit weiße Schrift auf hellen Covern lesbar bleibt
        painter.restore()

    # --- Maus -----------------------------------------------------------------------
    def _row_at(self, y: float) -> int:
        for index, row in enumerate(self._rows):
            top = self._offsets[index] if index < len(self._offsets) else row["y"]
            if top <= y <= top + row["height"]:
                return index
        return -1

    def mouseMoveEvent(self, event) -> None:
        hover = self._row_at(event.position().y()) if self.lyrics and self.lyrics.synced and self.mode != "line" else -1
        if hover != self._hover:
            self._hover = hover
            self.setCursor(Qt.CursorShape.PointingHandCursor if hover >= 0 else Qt.CursorShape.ArrowCursor)
            self._wake()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = -1
        self._wake()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._hover >= 0 and self.media:
            moment = self._rows[self._hover]["time"]
            offset = float(self.ctx.config.get("lyrics.offset_ms", 0) or 0) / 1000
            self.ctx.media.seek(max(0.0, moment - offset + 0.05), self.media.get("app", ""))
            self._manual_until = 0.0
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event) -> None:
        if not self._rows or self.mode == "line":
            return super().wheelEvent(event)
        self._scroll -= event.angleDelta().y() / 120 * SIZES[self.mode] * 2.2
        last = self._rows[-1]["y"] + self._rows[-1]["height"]
        self._scroll = max(-self.height() * 0.5, min(self._scroll, last - self.height() * 0.3))
        self._manual_until = time.monotonic() + MANUAL_MS / 1000
        self._wake()
        event.accept()
