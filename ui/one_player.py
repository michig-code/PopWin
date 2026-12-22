"""Taskbar-Player im Stil von Samsung One UI.

Geschlossen steht in der Taskbar eine Pille (Cover, laufender Titel, Zurück/Play/Weiter) oder nur das Cover. Ein Klick,
kurzes Verweilen oder Hochziehen öffnet die Karte darüber; ein Klick daneben oder ein Fensterwechsel schließt sie.
Die Karte gibt es als „One UI Wellen“, „Farbkarte“ und „Kompakt“; spielen mehrere Apps, liegen sie gestapelt darunter.
Knöpfe, die eine App laut Windows nicht kann, werden ausgegraut oder ausgeblendet. Gilt nur für die Taskbar.

Malt seine Flächen selbst, deshalb lässt ui/glass.py (Theme „Liquid“) die Karte aus."""
from __future__ import annotations

import colorsys
import math
import threading
import time

import shiboken6

from PySide6.QtCore import (
    QEasingCurve, QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, QSizeF, Qt, QTimer, QVariantAnimation, Signal,
)
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontMetrics, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
    QRadialGradient, QRegion,
)
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from core import i18n
from core.media_controller import position_now
from ui.animation import duration_of
from ui.base import G, PopupPanel, icon_for_target, themed_menu

PILL_STYLE, SLIM_STYLE = "oneui_pill", "oneui_slim"
ONE_STYLES = (PILL_STYLE, SLIM_STYLE)
CARDS = ("waves", "color", "compact")
CARD_WIDTH = 380
CARD_RADIUS = 24
SLIM_WIDTH = 44
HOVER_MS = 250  # so lange auf der Pille verweilen, bis die Karte aufgeht
DEVICE_MAX_AGE = 10.0  # Sekunden, so lange gilt der gemerkte Name des Audiogeräts
DRAG_START = 8  # Pixel, ab denen ein Druck auf die Pille als Hochziehen zählt
DRAG_FULL = 70  # Pixel Hochziehen für eine ganz offene Karte
DRAG_OPEN = 0.35  # so weit gezogen bleibt die Karte beim Loslassen offen
WAVE_MS = 33
MARQUEE_MS = 30
MARQUEE_PAUSE = 1.5  # Sekunden Stillstand am Anfang, bevor ein langer Titel losläuft
MAX_STACK = 3  # so viele weitere Apps stehen unter der vorderen Karte
BOUNCE_ROOM = 14  # durchsichtiger Rand um die Karten, in den sie beim Federn kurz hineinwächst
OPEN_CURVE = QEasingCurve(QEasingCurve.Type.OutBack)
OPEN_CURVE.setOvershoot(1.0)  # kurzer Bounce, etwa 4 % über das Ziel; bei 0,25 s wirkt mehr zappelig
SWAP_CURVE = QEasingCurve(QEasingCurve.Type.OutBack)
SWAP_CURVE.setOvershoot(0.7)  # Karteikarten-Tausch: kurz übers Ziel, dann liegt die Karte
CLOSE_CURVE = QEasingCurve(QEasingCurve.Type.InBack)
CLOSE_CURVE.setOvershoot(0.9)
FALLBACK_ACCENT = "#4FB9C6"
REPEAT_GLYPHS = {0: "", 1: "", 2: ""}  # RepeatAll, RepeatOne, RepeatAll
SHUFFLE_GLYPH, PLUS_GLYPH, DEVICE_GLYPH = "", "", ""
HISTORY_GLYPH = "\uE81C"  # Uhr mit Rückpfeil (Segoe Fluent Icons „History“)


# --- Reine Hilfen ------------------------------------------------------------------
def format_time(seconds: float) -> str:
    """2:05, ab einer Stunde 1:02:05."""
    total = max(0, int(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"


def button_state(wanted: bool, available: bool, missing: str) -> str:
    """„show“, „grey“ oder „hide“: abgeschaltet heißt weg; kann die App es nicht, entscheidet die Einstellung."""
    if not wanted:
        return "hide"
    if available:
        return "show"
    return "grey" if missing == "grey" else "hide"


def drag_progress(start: QPoint, now: QPoint, edge: str) -> float:
    """Wie weit die Karte herausgezogen ist (0 bis 1): weg von der Leiste, also bei unten liegender Taskbar nach oben."""
    distance = {"bottom": start.y() - now.y(), "top": now.y() - start.y(),
                "left": now.x() - start.x(), "right": start.x() - now.x()}.get(edge, start.y() - now.y())
    return max(0.0, min(1.0, distance / DRAG_FULL))


def song_now(position: float, duration: float, playing: bool, elapsed: float) -> float:
    if playing:
        position += max(0.0, elapsed)
    return max(0.0, min(position, duration)) if duration > 0 else 0.0


def accent_from_image(image: QImage) -> QColor:
    """Die kräftigste Farbe des Covers, hell genug für eine leuchtende Leiste auf dunklem Grund."""
    if image.isNull():
        return QColor(FALLBACK_ACCENT)
    small = image.scaled(24, 24, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    best, best_score = None, 0.0
    for y in range(small.height()):
        for x in range(small.width()):
            color = small.pixelColor(x, y)
            h, s, v = color.hsvHueF(), color.hsvSaturationF(), color.valueF()
            score = s * s * v
            if h >= 0 and score > best_score:
                best, best_score = color, score
    if best is None or best_score < 0.04:  # fast grau: die Leiste bleibt in PopWin-Türkis
        return QColor(FALLBACK_ACCENT)
    h, s, v = best.hsvHueF(), best.hsvSaturationF(), best.valueF()
    return QColor.fromHsvF(h, min(1.0, max(0.55, s)), max(0.85, v))


def palette_from_image(image: QImage, count: int = 3) -> list[QColor]:
    """Die kräftigsten, deutlich verschiedenen Farben des Covers für die Wellen (rot, lila, blau …).
    Fehlen Farben (fast graues Cover), kommen gedrehte Töne der Hauptfarbe dazu."""
    accent = accent_from_image(image)
    if image.isNull():
        return [accent] + [shifted(accent, step * 0.12) for step in range(1, count)]
    small = image.scaled(32, 32, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    bins: dict[int, list[float]] = {}  # Farbton-Fach (12 Stück) -> Gewicht, Summen von H, S, V
    for y in range(small.height()):
        for x in range(small.width()):
            color = small.pixelColor(x, y)
            h, sat, val = color.hsvHueF(), color.hsvSaturationF(), color.valueF()
            weight = sat * sat * val
            if h < 0 or weight < 0.05:
                continue
            entry = bins.setdefault(int(h * 12) % 12, [0.0, 0.0, 0.0, 0.0])
            entry[0] += weight
            entry[1] += h * weight
            entry[2] += sat * weight
            entry[3] += val * weight
    ranked = sorted(bins.items(), key=lambda item: item[1][0], reverse=True)
    colours: list[QColor] = []
    for _bin, (weight, h, sat, val) in ranked:
        hue = h / weight
        if any(min(abs(hue - c.hsvHueF()), 1 - abs(hue - c.hsvHueF())) < 0.07 for c in colours):
            continue  # zu ähnlich zu einer schon gewählten Farbe
        colours.append(QColor.fromHsvF(hue, min(1.0, max(0.55, sat / weight)), max(0.85, val / weight)))
        if len(colours) == count:
            break
    step = 1
    while len(colours) < count:
        colours.append(shifted(colours[0] if colours else accent, step * 0.12))
        step += 1
    return colours


def wave_height(t: float, centre: float, spread: float) -> float:
    """Ein weicher Hügel bei `centre` (Anteil der gespielten Strecke), gedämpft zu beiden Enden:
    links klein, in der Mitte am höchsten, am Jetzt-Punkt wieder flach."""
    t = max(0.0, min(1.0, t))
    ends = min(1.0, t * 2.5) ** 1.2 * min(1.0, (1.0 - t) * 9.0) ** 0.8  # links langsam an, kurz vor dem Punkt steil ab
    return ends * math.exp(-((t - centre) / spread) ** 2)


def shifted(color: QColor, hue: float) -> QColor:
    """Dieselbe Farbe, im Farbkreis um `hue` (0 bis 1) gedreht, für die mehrfarbigen Wellen."""
    r, g, b = color.redF(), color.greenF(), color.blueF()
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    r, g, b = colorsys.hls_to_rgb((h + hue) % 1.0, l, s)
    return QColor.fromRgbF(r, g, b)


def card_background(color: QColor) -> QColor:
    """Die Farbkarte: Cover-Farbe, dunkel genug für weiße Schrift."""
    h, s, v = color.hsvHueF(), color.hsvSaturationF(), color.valueF()
    return QColor.fromHsvF(max(0.0, h), min(1.0, s * 0.8), min(v, 0.42))


def stack_order(sessions: list[dict], front: str) -> list[dict]:
    """Die gewählte App vorn, danach die übrigen in der Reihenfolge von Windows."""
    return sorted(sessions, key=lambda session: session.get("app") != front)


def pill_session(current: dict | None, sessions: list[dict], chosen: str) -> dict | None:
    """Was die Pille zeigt: die zuletzt in der Karte gewählte App. Ist die pausiert und spielt eine andere, zeigt sie die
    spielende. Ohne Wahl, oder wenn die gewählte App weg ist, das, was Windows als aktuell meldet."""
    known = [session for session in sessions if session.get("title")]
    picked = next((session for session in known if chosen and session.get("app") == chosen), None)
    if picked is None or picked.get("playing"):
        return picked or current
    if current is not None and current.get("playing") and current.get("app") != chosen:
        return current
    return next((session for session in known if session.get("playing")), picked)


def round_pen(color: QColor, width: float) -> QPen:
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    return pen


COVER_MAX = 640  # größer zeigt es der Player nirgends


def cover_pixmap(data: bytes) -> QPixmap:
    """Gleich verkleinert geladen: Manche Apps liefern 3000 Pixel, und jeder weitere Schritt rechnete damit."""
    pixmap = QPixmap()
    if data:
        pixmap.loadFromData(data)
        if max(pixmap.width(), pixmap.height()) > COVER_MAX:
            pixmap = pixmap.scaled(COVER_MAX, COVER_MAX, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
    return pixmap


def square(pixmap: QPixmap, side: int, radius: float) -> QPixmap:
    """Mittig quadratisch zugeschnitten und abgerundet; viele Streams liefern 16:9."""
    if pixmap.isNull():
        return QPixmap()
    ratio = 2
    scaled = pixmap.scaled(side * ratio, side * ratio, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                           Qt.TransformationMode.SmoothTransformation)
    x, y = (scaled.width() - side * ratio) // 2, (scaled.height() - side * ratio) // 2
    cut = scaled.copy(x, y, side * ratio, side * ratio)
    result = QPixmap(side * ratio, side * ratio)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, side * ratio, side * ratio), radius * ratio, radius * ratio)
    painter.setClipPath(path)
    painter.drawPixmap(0, 0, cut)
    painter.end()
    result.setDevicePixelRatio(ratio)
    return result


def blurred(pixmap: QPixmap, size: QSize) -> QPixmap:
    """Cover als weicher Kartenhintergrund: stark verkleinert und wieder vergrößert."""
    if pixmap.isNull() or size.isEmpty():
        return QPixmap()
    cover = pixmap.scaled(size, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
    x, y = (cover.width() - size.width()) // 2, (cover.height() - size.height()) // 2
    part = cover.copy(x, y, size.width(), size.height())
    small = part.scaled(max(1, size.width() // 14), max(1, size.height() // 14), Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)
    return small.scaled(size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


def open_close_ms(length: int) -> tuple[int, int]:
    """Dauer zum Aufklappen und Zuklappen der Karte aus der allgemeinen Animationsdauer (Standard 220 ms → 253/176 ms).
    Ohne Animationen 0, also sofort."""
    if length <= 0:
        return 0, 0
    return max(160, round(length * 1.15)), max(120, round(length * 0.8))


class AudioDeviceName(QObject):
    """Name des aktuellen Audiogeräts für die Geräte-Zeile. Das Abfragen über pycaw dauert spürbar, deshalb läuft es in
    einem eigenen Thread, höchstens alle DEVICE_MAX_AGE Sekunden; bis dahin gilt der zuletzt gelesene Name."""
    changed = Signal(str)

    def __init__(self):
        super().__init__()
        self.name = ""
        self._read_at = -DEVICE_MAX_AGE
        self._busy = False

    def refresh(self, force: bool = False) -> None:
        if self._busy or (not force and time.monotonic() - self._read_at < DEVICE_MAX_AGE):
            return
        self._busy = True
        self._read_at = time.monotonic()
        threading.Thread(target=self._read, name="PopWin-Audiogeraet", daemon=True).start()

    def _read(self) -> None:
        name = ""
        try:
            import comtypes
            comtypes.CoInitialize()
            try:
                from core.system_status import audio_outputs
                name = next((output.name for output in audio_outputs() if output.active), "")
            finally:
                comtypes.CoUninitialize()
        except Exception:  # ohne Audiogeräte (oder ohne pycaw) bleibt „Dieser PC“ stehen
            name = ""
        self._busy = False
        self.name = name
        self.changed.emit(name)  # Qt stellt das Signal im Hauptthread zu


_device_name: AudioDeviceName | None = None


def device_name() -> AudioDeviceName:
    global _device_name
    if _device_name is None:  # erst bei Bedarf, Qt-Objekte nie schon beim Import anlegen
        _device_name = AudioDeviceName()
    return _device_name


# --- Bausteine -----------------------------------------------------------------------
class Marquee(QWidget):
    """Eine Zeile Text mit App-Logo davor; ist sie zu lang, läuft sie langsam durch."""

    def __init__(self, parent=None, size: int = 14, bold: bool = True):
        super().__init__(parent)
        self.text = ""
        self.icon = QPixmap()
        self.color = QColor("#FFFFFF")
        self.offset = 0.0
        self._paused_until = 0.0
        font = QFont(self.font())
        font.setPixelSize(size)
        font.setBold(bold)
        self.setFont(font)
        self.setFixedHeight(size + 8)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._timer = QTimer(self, interval=MARQUEE_MS)
        self._timer.timeout.connect(self._step)
        self.centered = False

    def set_content(self, text: str, icon: QPixmap | None = None) -> None:
        # Kein QPixmap() als Standardwert: Der entstünde schon beim Import, vor der Qt-App, und Qt bricht dann ab.
        if text != self.text:
            self.text = text
            self.offset = 0.0
            self._paused_until = time.monotonic() + MARQUEE_PAUSE
        self.icon = icon if icon is not None else QPixmap()
        self._sync_timer()
        self.update()

    def _icon_width(self) -> int:
        return 0 if self.icon.isNull() else self.height() - 6 + 6

    def _overflow(self) -> bool:
        return QFontMetrics(self.font()).horizontalAdvance(self.text) > self.width() - self._icon_width()

    def _sync_timer(self) -> None:
        if self.isVisible() and self._overflow():
            self._timer.start()
        else:
            self._timer.stop()
            self.offset = 0.0

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_timer()

    def _step(self) -> None:
        if time.monotonic() < self._paused_until:
            return
        width = QFontMetrics(self.font()).horizontalAdvance(self.text) + 40
        self.offset += 0.8
        if self.offset >= width:
            self.offset = 0.0
            self._paused_until = time.monotonic() + MARQUEE_PAUSE
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        metrics = QFontMetrics(self.font())
        text_width = metrics.horizontalAdvance(self.text)
        icon_side = self.height() - 6
        total = (icon_side + 6 if not self.icon.isNull() else 0) + text_width
        x = (self.width() - total) / 2 if self.centered and total <= self.width() else 0.0
        if not self.icon.isNull():
            painter.drawPixmap(QRectF(x, 3, icon_side, icon_side).toRect(), self.icon)
            x += icon_side + 6
        painter.setClipRect(QRectF(x, 0, self.width() - x, self.height()))
        painter.setPen(self.color)
        baseline = (self.height() + metrics.ascent() - metrics.descent()) / 2
        if self._overflow():
            start = x - self.offset
            painter.drawText(QPointF(start, baseline), self.text)
            painter.drawText(QPointF(start + text_width + 40, baseline), self.text)
        else:
            painter.drawText(QPointF(x, baseline), self.text)
        painter.end()


class WaveBar(QWidget):
    """Fortschritt wie bei One UI: Gespieltes als bunte, leise wogende Wellen, dahinter eine dünne Linie,
    ein leuchtender Punkt an der Stelle. Ziehen oder Klicken spult, wenn die App es erlaubt."""
    seek = Signal(float)  # Anteil 0 bis 1

    def __init__(self, parent=None, height: int = 30):
        super().__init__(parent)
        self.setFixedHeight(height)
        self.value = 0.0
        self.accent = QColor(FALLBACK_ACCENT)
        self.colours: list[QColor] = [self.accent]
        self.playing = False
        self.seekable = False
        self.animated = True
        self.phase = 0.0
        self._dragging: float | None = None
        self._timer = QTimer(self, interval=WAVE_MS)
        self._timer.timeout.connect(self._step)

    def set_state(self, value: float, playing: bool, accent: QColor, seekable: bool,
                  colours: list[QColor] | None = None) -> None:
        self.value = max(0.0, min(1.0, value))
        self.playing = playing
        self.accent = accent
        self.colours = colours or [accent]
        self.seekable = seekable
        self.setCursor(Qt.CursorShape.PointingHandCursor if seekable else Qt.CursorShape.ArrowCursor)
        self._sync_timer()
        self.update()

    def _sync_timer(self) -> None:
        if self.isVisible() and self.playing and self.animated:
            self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def _step(self) -> None:
        self.phase = (self.phase + 0.12) % (math.tau * 100)
        self.update()

    def _ratio(self, x: float) -> float:
        margin = 9
        return max(0.0, min(1.0, (x - margin) / max(1.0, self.width() - 2 * margin)))

    def mousePressEvent(self, event) -> None:
        if self.seekable and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = self._ratio(event.position().x())
            self.update()

    def mouseMoveEvent(self, event) -> None:
        if self._dragging is not None:
            self._dragging = self._ratio(event.position().x())
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging is not None:
            ratio = self._dragging
            self._dragging = None
            self.value = ratio
            self.seek.emit(ratio)
            self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        margin = 9.0
        mid = self.height() - 10
        width = self.width() - 2 * margin
        value = self._dragging if self._dragging is not None else self.value
        knob = margin + width * value
        painter.setPen(round_pen(QColor(255, 255, 255, 80), 2))
        painter.drawLine(QPointF(knob, mid), QPointF(margin + width, mid))
        if knob > margin + 1:
            height = self.height() - 14  # die Hügel ragen deutlich über die Linie, wie bei One UI
            span = knob - margin
            steps = max(12, int(span / 3))
            # Mehrere Hügel in den Farben des Covers: links flach, zum Jetzt-Punkt hin aufgetürmt, am Punkt selbst
            # wieder flach. Sie wandern und atmen langsam; wo sie sich überlappen, mischen sich die Farben.
            hills = [self.colours[index % len(self.colours)] for index in range(max(4, len(self.colours) + 2))]
            for layer, colour in enumerate(hills):
                share = layer / max(1, len(hills) - 1)
                centre = 0.45 + 0.4 * share + 0.05 * math.sin(self.phase * 0.4 + layer * 2.3)
                spread = 0.10 + 0.04 * math.sin(self.phase * 0.31 + layer * 1.1)
                size = (0.55 + 0.45 * share) * (0.7 + 0.3 * math.sin(self.phase * 0.7 + layer * 1.7))
                path = QPainterPath(QPointF(margin, mid))
                for step in range(steps + 1):
                    t = step / steps
                    path.lineTo(QPointF(margin + span * t, mid - height * size * wave_height(t, centre, spread)))
                path.lineTo(QPointF(knob, mid))
                path.closeSubpath()
                fill = QColor(colour)
                fill.setAlpha(200)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(fill)
                # Aufhellend übereinander: Wo sich Hügel überlappen, mischen sich ihre Farben zu neuen (rot + blau = lila).
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Screen if layer
                                           else QPainter.CompositionMode.CompositionMode_SourceOver)
                painter.drawPath(path)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            line = QLinearGradient(QPointF(margin, 0), QPointF(knob, 0))  # die gespielte Strecke in der Cover-Farbe
            faint = QColor(self.accent)
            faint.setAlpha(90)
            line.setColorAt(0.0, faint)
            line.setColorAt(0.2, self.accent)
            line.setColorAt(1.0, self.accent)
            pen = QPen(QBrush(line), 4)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLine(QPointF(margin, mid), QPointF(knob, mid))
        glow = QRadialGradient(QPointF(knob, mid), 14)
        halo = QColor(self.accent)
        halo.setAlpha(140)
        glow.setColorAt(0.0, halo)
        halo.setAlpha(0)
        glow.setColorAt(1.0, halo)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(glow))
        painter.drawEllipse(QPointF(knob, mid), 14, 14)
        painter.setPen(QPen(QColor("#FFFFFF"), 2))
        painter.setBrush(self.accent)
        painter.drawEllipse(QPointF(knob, mid), 7, 7)
        painter.end()


class CardButton(QPushButton):
    """Runder Knopf mit Symbol; ausgegraut bleibt er sichtbar, nimmt aber keine Klicks an."""

    def __init__(self, glyph: str, tip: str, parent=None, size: int = 40, filled: bool = False):
        super().__init__(glyph, parent)
        self.setToolTip(tip)
        self.setFixedSize(size, size)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        background = "rgba(255, 255, 255, 0.14)" if filled else "transparent"
        self.setStyleSheet(
            f"QPushButton {{ font-family: 'Segoe Fluent Icons', 'Segoe MDL2 Assets'; font-size: {size // 2 - 2}px;"
            f" color: #FFFFFF; background: {background}; border: none; border-radius: {size // 2}px; }}"
            " QPushButton:hover { background: rgba(255, 255, 255, 0.22); }"
            " QPushButton:disabled { color: rgba(255, 255, 255, 0.32); background: transparent; }"
            " QPushButton[active=\"true\"] { color: #FFFFFF; background: rgba(255, 255, 255, 0.26); }")

    def apply(self, state: str) -> None:
        self.setVisible(state != "hide")
        self.setEnabled(state == "show")

    def set_active(self, active: bool) -> None:
        if self.property("active") != active:
            self.setProperty("active", active)
            self.style().unpolish(self)
            self.style().polish(self)


# --- Verlauf in der Karte ------------------------------------------------------------
class HistoryOverlay(QWidget):
    """Deckt die Karte ab und zeigt den Musik-Verlauf; „Zurück“ bringt den Player wieder, wie beim Songtext."""
    closed = Signal()

    def __init__(self, ctx, card: QWidget):
        super().__init__(card)
        from ui.music_history_view import HistoryView
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 14)
        layout.setSpacing(6)
        back = CardButton(G.PREV, i18n.translate("Zurück"), self, 30)
        back.clicked.connect(self.closed)
        title = QLabel(i18n.translate("Verlauf"), self)
        title.setStyleSheet("color: #FFFFFF; font-size: 15px; font-weight: 600;")
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.addWidget(back)
        head.addWidget(title, 1)
        layout.addLayout(head)
        self.view = HistoryView(ctx, dark=True, parent=self)
        layout.addWidget(self.view, 1)
        self.hide()

    def reload(self) -> None:
        self.view.set_period(self.view.period)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(14, 16, 22, 235))
        painter.drawRoundedRect(QRectF(self.rect()), CARD_RADIUS, CARD_RADIUS)
        painter.end()


# --- Karte eines Players -----------------------------------------------------------
class PlayerCard(QWidget):
    """Eine App, die gerade Musik oder Video spielt, in der gewählten Variante."""
    picked = Signal(str)  # die Karte hinten wurde angeklickt: diese App nach vorn

    def __init__(self, ctx, variant: str, mini: bool = False, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.variant = variant if variant in CARDS else "waves"
        self.mini = mini  # eine Karte hinten im Stapel: nur Cover, Titel und Play
        self.session: dict = {}
        self.accent = QColor(FALLBACK_ACCENT)
        self.colours: list[QColor] = [self.accent]
        self._cover = QPixmap()
        self._cover_data = b""
        self._background = QPixmap()
        self._position = (0.0, 0.0, False, time.monotonic())
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setFixedWidth(CARD_WIDTH)
        self._build()
        self._ticker = QTimer(self, interval=500)
        self._ticker.timeout.connect(self._tick)

    def _options(self) -> dict:
        return self.ctx.config.get("player") or {}

    def _build(self) -> None:
        options = self._options()
        outer = QVBoxLayout(self)
        compact = self.variant == "compact"
        outer.setContentsMargins(18, 10 if self.mini else 14, 18, 10 if self.mini else 12)
        outer.setSpacing(4)
        self.device = QLabel(self)
        self.device.setStyleSheet("color: rgba(255, 255, 255, 0.85); font-size: 12px; font-weight: 600;")
        self.device_button = CardButton(DEVICE_GLYPH, i18n.translate("Ausgabegerät wählen"), self, 30)
        self.device_button.clicked.connect(self._device_menu)
        self.history = None
        self.history_button = CardButton(HISTORY_GLYPH, i18n.translate("Verlauf"), self, 30)
        self.history_button.clicked.connect(self._open_history)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.addWidget(self.device, 1)
        top.addWidget(self.history_button)
        top.addWidget(self.device_button)
        show_history = bool(self.ctx.config.get("music_history.enabled")) and not compact and not self.mini
        self.history_button.setVisible(show_history)
        show_device = bool(options.get("device", True)) and not compact and not self.mini
        self.device.setVisible(show_device)
        if show_device:
            device_name().changed.connect(self._show_device)
        self.device_button.setVisible(show_device)
        if show_device or show_history:
            outer.addLayout(top)

        self.cover = QLabel(self)
        side = 40 if self.mini else 64
        self.cover.setFixedSize(side, side)
        self.title = Marquee(self, 15 if not self.mini else 13)
        self.title.centered = self.variant == "waves" and not self.mini
        self.artist = QLabel(self)
        self.artist.setStyleSheet("color: rgba(255, 255, 255, 0.72); font-size: 13px;")
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(12)
        with_cover = self.mini or self.variant == "color"
        self.cover.setVisible(with_cover)
        if with_cover:
            head.addWidget(self.cover)
        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(0)
        texts.addStretch(1)
        texts.addWidget(self.title)
        texts.addWidget(self.artist)
        texts.addStretch(1)
        self.artist.setVisible(self.variant == "color" or self.mini)
        head.addLayout(texts, 1)
        self.mini_play = CardButton(G.PLAY, i18n.translate("Wiedergabe/Pause"), self, 36, filled=True)
        self.mini_play.setVisible(self.mini)
        self.mini_play.clicked.connect(lambda: self.ctx.media.play_pause(self.session.get("app", "")))
        if self.mini:
            head.addWidget(self.mini_play)
        outer.addLayout(head)
        if self.mini:
            return

        self.wave = WaveBar(self, 34 if compact else 46)  # hoch genug, damit sich die Hügel auftürmen können
        self.wave.seek.connect(self._seek)
        self.wave.animated = self.ctx.config.get("performance.level", "balanced") != "saver"
        outer.addWidget(self.wave)
        self.lyrics = None
        if not compact and self.ctx.config.get("lyrics.card", True):
            from ui.lyrics_view import LyricsView
            # gesungene Zeile, darunter klein die nächste; Song und Zeit kommen von der App dieser Karte
            self.lyrics = LyricsView(self.ctx, "line", parent=self, own_media=True)
            self._lyrics_placed = False
            self.lyrics.setFixedHeight(48)
            self.lyrics.hide()
            self.lyrics.available_changed.connect(lambda _on: self._show_lyrics())
            outer.addWidget(self.lyrics)
        self.times = QHBoxLayout()
        self.elapsed = QLabel(self)
        self.total = QLabel(self)
        for label in (self.elapsed, self.total):
            label.setStyleSheet("color: rgba(255, 255, 255, 0.7); font-size: 11px;")
        self.times.setContentsMargins(4, 0, 4, 0)
        self.times.addWidget(self.elapsed)
        self.times.addStretch(1)
        self.times.addWidget(self.total)
        if not compact:
            outer.addLayout(self.times)
        self.elapsed.setVisible(not compact)
        self.total.setVisible(not compact)

        size = 38 if compact else 44
        self.shuffle = CardButton(SHUFFLE_GLYPH, i18n.translate("Zufallswiedergabe"), self, size)
        self.prev = CardButton(G.PREV, i18n.translate("Zurück"), self, size, filled=True)
        self.play = CardButton(G.PLAY, i18n.translate("Wiedergabe/Pause"), self, size + 8, filled=True)
        self.next = CardButton(G.NEXT, i18n.translate("Weiter"), self, size, filled=True)
        self.repeat = CardButton(REPEAT_GLYPHS[0], i18n.translate("Wiederholen"), self, size)
        self.plus = CardButton(PLUS_GLYPH, i18n.translate("Zur Playlist hinzufügen (bietet Windows nicht an)"), self, size)
        app = lambda: self.session.get("app", "")  # noqa: E731 - die App kann wechseln, also erst beim Klick lesen
        self.shuffle.clicked.connect(lambda: self.ctx.media.set_shuffle(not self.session.get("shuffle"), app()))
        self.prev.clicked.connect(lambda: self.ctx.media.previous(app()))
        self.play.clicked.connect(lambda: self.ctx.media.play_pause(app()))
        self.next.clicked.connect(lambda: self.ctx.media.next(app()))
        self.repeat.clicked.connect(self._cycle_repeat)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 2, 0, 0)
        buttons.setSpacing(10)
        buttons.addStretch(1)
        for button in (self.shuffle, self.prev, self.play, self.next, self.repeat, self.plus):
            buttons.addWidget(button)
        buttons.addStretch(1)
        outer.addLayout(buttons)

    # --- Inhalt ---------------------------------------------------------------
    def set_session(self, session: dict) -> None:
        self.session = session
        if session.get("thumbnail", b"") != self._cover_data:
            self._cover_data = session.get("thumbnail", b"")
            self._cover = cover_pixmap(self._cover_data)
            self._background = QPixmap()
            image = self._cover.toImage()
            self.accent = accent_from_image(image) if not self._cover.isNull() else QColor(FALLBACK_ACCENT)
            self.colours = palette_from_image(image if not self._cover.isNull() else QImage())
            self.cover.setPixmap(square(self._cover, self.cover.width(), 10))
        icon = icon_for_target(f"shell:AppsFolder\\{session.get('app')}") if session.get("app") else QIcon()
        logo = icon.pixmap(32, 32) if not icon.isNull() else QPixmap()
        title, artist = session.get("title", ""), session.get("artist", "")
        joined = f"{title} - {artist}" if artist and self.variant == "waves" and not self.mini else title
        self.title.set_content(joined, logo if self.variant == "waves" and not self.mini else QPixmap())
        self.artist.setText(QFontMetrics(self.artist.font()).elidedText(artist, Qt.TextElideMode.ElideRight, 220))
        playing = bool(session.get("playing"))
        self.mini_play.setText(G.PAUSE if playing else G.PLAY)
        if self.mini:
            self.update()
            return
        options = self._options()
        caps = session.get("caps") or {}
        missing = options.get("missing", "grey")
        self.play.setText(G.PAUSE if playing else G.PLAY)
        self.play.apply(button_state(True, caps.get("play", True), missing))
        self.prev.apply(button_state(True, caps.get("previous", True), missing))
        self.next.apply(button_state(True, caps.get("next", True), missing))
        self.shuffle.apply(button_state(options.get("shuffle", True), caps.get("shuffle", False), missing))
        self.shuffle.set_active(bool(session.get("shuffle")))
        self.repeat.setText(REPEAT_GLYPHS.get(int(session.get("repeat") or 0), REPEAT_GLYPHS[0]))
        self.repeat.apply(button_state(options.get("repeat", True), caps.get("repeat", False), missing))
        self.repeat.set_active(bool(session.get("repeat")))
        self.plus.apply(button_state(options.get("plus", True), False, missing))  # Windows kennt kein „Zur Playlist“
        duration = float(session.get("duration") or 0)
        show_seek = bool(options.get("seek", True)) and duration > 0
        self.wave.setVisible(show_seek)
        self.elapsed.setVisible(show_seek and self.variant != "compact")
        self.total.setVisible(show_seek and self.variant != "compact")
        self._position = (position_now(session), duration, playing, time.monotonic())  # nicht vom alten Stand neu zählen
        self._tick()
        if playing and duration > 0 and self.isVisible():
            self._ticker.start()
        else:
            self._ticker.stop()
        self._show_device(device_name().name)
        if self.lyrics is not None:
            self.lyrics.set_media(session)
        self._show_lyrics()
        self.update()

    def _show_lyrics(self) -> None:
        """Eine neue Karte (auch nach dem Tausch) setzt die Zeile sofort; danach nur noch bei geschlossener Karte,
        offen würde sie sonst mitten in der Animation springen."""
        if self.lyrics is None or not shiboken6.isValid(self.lyrics):
            return
        if self._lyrics_placed and self.window().isVisible():
            return
        self._lyrics_placed = True
        self.lyrics.setVisible(self.lyrics.available)

    def _open_history(self) -> None:
        """Legt die Verlaufsansicht über die Karte; gelesen wird erst jetzt, nicht beim Aufbau der Karte."""
        if self.history is None:
            self.history = HistoryOverlay(self.ctx, self)
            self.history.closed.connect(self._close_history)
        self.history.setGeometry(self.rect())
        self.history.reload()
        self.history.show()
        self.history.raise_()

    def _close_history(self) -> None:
        if self.history is not None:
            self.history.hide()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if getattr(self, "history", None) is not None:
            self.history.setGeometry(self.rect())

    def _show_device(self, name: str) -> None:
        """Nur den gemerkten Namen zeigen; gelesen wird im Hintergrund (AudioDeviceName), nie beim Öffnen."""
        self.device.setText(name or i18n.translate("Dieser PC"))

    def _tick(self) -> None:
        if self.mini:
            return
        position, duration, playing, since = self._position
        now = song_now(position, duration, playing, time.monotonic() - since)
        caps = self.session.get("caps") or {}
        self.wave.set_state(now / duration if duration else 0.0, playing, self.accent, bool(caps.get("seek")), self.colours)
        self.elapsed.setText(format_time(now))
        self.total.setText(format_time(duration))

    def _seek(self, ratio: float) -> None:
        duration = self._position[1]
        if duration > 0:
            self.ctx.media.seek(ratio * duration, self.session.get("app", ""))
            self._position = (ratio * duration, duration, self._position[2], time.monotonic())

    def _cycle_repeat(self) -> None:
        from core.media_controller import next_repeat
        self.ctx.media.set_repeat(next_repeat(self.session.get("repeat")), self.session.get("app", ""))

    def _device_menu(self) -> None:
        from core import system_status
        menu = themed_menu(self.ctx, self)
        try:
            outputs = system_status.audio_outputs()
        except Exception:
            outputs = []
        for output in outputs:
            action = menu.addAction(output.name)
            action.setCheckable(True)
            action.setChecked(output.active)
            action.triggered.connect(lambda _checked=False, device=output.id: self._switch_device(device))
        if not outputs:
            menu.addAction(i18n.translate("Keine Audiogeräte gefunden")).setEnabled(False)
        menu.popup(self.device_button.mapToGlobal(QPoint(0, self.device_button.height())))

    def _switch_device(self, device: str) -> None:
        from core import system_status
        try:
            system_status.set_audio_output(device)
        except OSError:
            pass
        QTimer.singleShot(300, lambda: device_name().refresh(force=True))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        position, duration, playing, _since = self._position
        if not self.mini and playing and duration > 0:
            self._ticker.start()  # Inhalt steht schon, nur die Zeitleiste läuft wieder
            self._tick()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._ticker.stop()
        if self.history is not None:
            self.history.hide()  # beim nächsten Öffnen steht wieder der Player da

    def mouseReleaseEvent(self, event) -> None:
        if self.mini and event.button() == Qt.MouseButton.LeftButton:
            self.picked.emit(self.session.get("app", ""))
        super().mouseReleaseEvent(event)

    def prepare(self) -> None:
        """Den unscharfen Hintergrund schon vor dem Öffnen rechnen, damit das erste Bild ohne Wartezeit kommt."""
        if self.variant == "waves" and not self.mini and not self._cover.isNull() and not self.size().isEmpty():
            if self._background.isNull() or self._background.size() != self.size():
                self._background = blurred(self._cover, self.size())

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        radius = CARD_RADIUS if not self.mini else 18
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        painter.setClipPath(path)
        if self.variant == "color" or (self.mini and self.variant != "compact"):
            painter.fillRect(self.rect(), card_background(self.accent))
        elif self.variant == "waves" and not self._cover.isNull():
            if self._background.isNull() or self._background.size() != self.size():
                self._background = blurred(self._cover, self.size())
            painter.drawPixmap(0, 0, self._background)
            painter.fillRect(self.rect(), QColor(0, 0, 0, 120))
        else:
            painter.fillRect(self.rect(), QColor(24, 26, 32, 240))
        painter.setClipping(False)
        painter.setPen(QPen(QColor(255, 255, 255, 30), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.end()


# --- Karteikarten-Tausch ------------------------------------------------------------
def lerp_rect(a: QRectF, b: QRectF, t: float) -> QRectF:
    return QRectF(a.x() + (b.x() - a.x()) * t, a.y() + (b.y() - a.y()) * t,
                  a.width() + (b.width() - a.width()) * t, a.height() + (b.height() - a.height()) * t)


def swap_fade(t: float) -> float:
    """Wie weit das neue Bild das alte schon verdeckt: erst nach einem kurzen Stück Weg, dann zügig."""
    return max(0.0, min(1.0, (t - 0.15) / 0.55))


class CardSwap(QWidget):
    """Standbilder der Karten gleiten von ihrem alten an ihren neuen Platz und blenden dabei in die neue Karte über.
    Die Karte, die nach vorn kommt, liegt oben und wächst; die andere rutscht kleiner und etwas dunkler nach hinten."""

    def __init__(self, parent: QWidget, moves: list[dict]):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.moves = sorted(moves, key=lambda move: move["rising"])  # nach vorn kommende Karte zuletzt, also oben
        self.progress = 0.0
        self.setGeometry(parent.rect())
        self.raise_()
        self.show()

    def set_progress(self, value: float) -> None:
        self.progress = value
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        eased = SWAP_CURVE.valueForProgress(self.progress)
        fade = swap_fade(self.progress)
        for move in self.moves:
            rect = lerp_rect(move["old"], move["new"], eased)
            if not move["rising"]:  # nach hinten: kurz etwas kleiner, wie eine Karte, die unter den Stapel rutscht
                dip = 0.04 * math.sin(math.pi * min(1.0, self.progress))
                rect = rect.adjusted(rect.width() * dip, rect.height() * dip, -rect.width() * dip, -rect.height() * dip)
            radius = move["old_radius"] + (move["new_radius"] - move["old_radius"]) * min(1.0, max(0.0, eased))
            path = QPainterPath()
            path.addRoundedRect(rect, radius, radius)
            painter.save()
            painter.setClipPath(path)
            for pixmap, opacity in ((move["old_pix"], 1.0 - fade), (move["new_pix"], fade)):
                if pixmap is not None and not pixmap.isNull() and opacity > 0.01:
                    painter.setOpacity(opacity * move.get("alpha", 1.0))
                    painter.drawPixmap(rect, pixmap, QRectF(pixmap.rect()))
            if not move["rising"]:
                painter.setOpacity(0.25 * math.sin(math.pi * min(1.0, self.progress)))
                painter.fillPath(path, QColor(0, 0, 0))
            painter.restore()
        painter.end()


PILL_LOOKS = {"oneui_pill": "One UI: Pille mit Titel", "oneui_slim": "One UI: nur Cover",
              "full": "Klassisch: Cover, Titel und Knöpfe", "compact": "Klassisch: Titel und Knöpfe"}
CARD_LOOKS = {"waves": "One UI Wellen", "color": "Farbkarte", "compact": "Kompakt"}


def player_menu(ctx, parent: QWidget, theme_name: str = "", bar=None):
    """Rechtsklick auf die Pille oder die Karte: die Player-Einstellungen direkt zum Umschalten."""
    menu = themed_menu(ctx, parent, theme_name)
    config = ctx.config
    options = config.get("player") or {}

    def choices(title: str, items: dict, current, store) -> None:
        sub = menu.addMenu(i18n.translate(title))
        for value, label in items.items():
            action = sub.addAction(i18n.translate(label))
            action.setCheckable(True)
            action.setChecked(value == current)
            action.triggered.connect(lambda _=False, v=value: store(v))

    def toggle(target, label: str, key: str, default: bool = True) -> None:
        action = target.addAction(i18n.translate(label))
        action.setCheckable(True)
        action.setChecked(bool(options.get(key, default)))
        action.triggered.connect(lambda checked, k=key: config.set(f"player.{k}", checked))

    screen = getattr(bar, "screen_id", None)
    if bar is not None and hasattr(bar, "option"):
        choices("Aussehen des Players", PILL_LOOKS, bar.option("media_style"),
                lambda v: config.set_monitor(screen, "media_style", v))
    choices("Aufgeklappte Karte", CARD_LOOKS, options.get("card", "waves"), lambda v: config.set("player.card", v))
    toggle(menu, "Mehrere Apps gestapelt zeigen", "stacked")
    lyrics = menu.addAction(i18n.translate("Songtext anzeigen"))  # gleiche Einstellung wie unter Player › Songtexte
    lyrics.setCheckable(True)
    lyrics.setChecked(bool(config.get("lyrics.card", True)))
    lyrics.triggered.connect(lambda checked: config.set("lyrics.card", checked))
    opening = menu.addMenu(i18n.translate("Öffnen"))
    toggle(opening, "Öffnen per Klick", "open_click")
    toggle(opening, "Öffnen beim Verweilen", "open_hover")
    toggle(opening, "Öffnen durch Hochziehen", "open_drag", False)
    buttons = menu.addMenu(i18n.translate("Knöpfe"))
    for key, label in (("seek", "Spul-Leiste mit Zeiten"), ("shuffle", "Knopf Zufallswiedergabe"),
                       ("repeat", "Knopf Wiederholen"), ("plus", "Knopf „+“ (zur Playlist)"),
                       ("device", "Audiogerät oben in der Karte")):
        toggle(buttons, label, key)
    choices("Knöpfe, die die App nicht kann", {"grey": "Ausgegraut zeigen", "hide": "Ausblenden"},
            options.get("missing", "grey"), lambda v: config.set("player.missing", v))
    menu.addSeparator()
    menu.addAction(i18n.translate("Player-Einstellungen …"), lambda: ctx.open_settings_at("Player (One UI)"))
    if bar is not None:
        menu.addAction(i18n.translate("Taskbar-Einstellungen"), lambda: ctx.open_settings_at("Taskbar"))
    return menu


def ramp(t: float, start: float, end: float) -> float:
    """0 bis `start`, dann gleichmäßig auf 1 bis `end`."""
    return max(0.0, min(1.0, (t - start) / (end - start)))


def background_of(widget: QWidget) -> QPixmap:
    """Nur was das Widget selbst malt (Hintergrund und Rand), ohne seine Kinder."""
    ratio = widget.devicePixelRatioF()
    pixmap = QPixmap(round(widget.width() * ratio), round(widget.height() * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    widget.render(pixmap, QPoint(), QRegion(), QWidget.RenderFlag(0))
    return pixmap


def snap(widget: QWidget) -> QPixmap:
    """Bild eines Teils auf durchsichtigem Grund; grab() malte den Fensterhintergrund als Kasten mit."""
    ratio = widget.devicePixelRatioF()
    pixmap = QPixmap(max(1, round(widget.width() * ratio)), max(1, round(widget.height() * ratio)))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    widget.render(pixmap, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
    return pixmap


class MorphLayer(QWidget):
    """Die Pille wird zur Karte wie bei One UI: Ihr Hintergrund wächst zur Karte, Cover, Titel und Knöpfe fliegen an
    ihren Platz in der Karte, der Rest der Karte blendet zum Schluss ein, die kleinen Karten gleiten zuletzt herein.
    Beim Schließen läuft alles rückwärts. `size` 0 = Pille, 1 = Karte; über 1 federt die Karte nur von der Leiste weg,
    nie zur Seite oder in die Leiste, damit die Icons daneben unberührt bleiben."""

    def __init__(self, parent: QWidget, edge: str, pill: QRectF, pill_bg: QPixmap, card: QRectF, card_bg: QPixmap,
                 pairs: list, extras: list, minis: list):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.edge = edge
        self.pill, self.pill_bg, self.card, self.card_bg = pill, pill_bg, card, card_bg
        self.pairs = pairs  # [(Bild in der Pille, Platz dort, Bild in der Karte oder None, Platz in der Karte)]
        self.extras = extras  # [(Bild, Platz)] nur in der Karte
        self.minis = minis  # [(Bild, Platz)] die kleinen Karten der anderen Apps
        self.size = 0.0
        self.setGeometry(parent.rect())
        self.raise_()
        self.show()

    def set_size(self, size: float) -> None:
        self.size = size
        self.update()

    def shape(self) -> tuple[QRectF, float]:
        size = max(0.0, self.size)
        a, b = self.pill, self.card
        if size <= 1.0:
            rect = lerp_rect(a, b, size)
        else:  # Nachfedern nur von der Leiste weg
            grow = (size - 1.0) * (b.height() if self.edge in ("bottom", "top") else b.width())
            rect = QRectF(b)
            if self.edge == "top":
                rect.setBottom(b.bottom() + grow)
            elif self.edge == "left":
                rect.setRight(b.right() + grow)
            elif self.edge == "right":
                rect.setLeft(b.left() - grow)
            else:
                rect.setTop(b.top() - grow)
        radius = a.height() / 2 + (CARD_RADIUS - a.height() / 2) * min(1.0, size)
        return rect, radius

    def paintEvent(self, _event) -> None:
        rect, radius = self.shape()
        if rect.width() < 1 or rect.height() < 1:
            return
        t = max(0.0, min(1.0, self.size))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        painter.save()
        painter.setClipPath(path)
        for pixmap, opacity in ((self.pill_bg, 1.0 - ramp(t, 0.05, 0.45)), (self.card_bg, ramp(t, 0.0, 0.4))):
            if opacity > 0.01 and not pixmap.isNull():
                painter.setOpacity(opacity)
                painter.drawPixmap(rect, pixmap, QRectF(pixmap.rect()))
        eased = OPEN_CURVE.valueForProgress(t) if t < 1 else 1.0
        for start_pix, start, end_pix, end in self.pairs:
            place = lerp_rect(start, end, min(1.0, eased))
            for pixmap, opacity in ((start_pix, 1.0 - ramp(t, 0.15, 0.6)), (end_pix, ramp(t, 0.3, 0.85))):
                if pixmap is not None and opacity > 0.01 and not pixmap.isNull():
                    painter.setOpacity(opacity)
                    painter.drawPixmap(place, pixmap, QRectF(pixmap.rect()))
        late = ramp(t, 0.55, 1.0)
        if late > 0.01:
            painter.setOpacity(late)
            for pixmap, place in self.extras:
                painter.drawPixmap(place.translated(0, (1.0 - late) * 8), pixmap, QRectF(pixmap.rect()))
        painter.restore()
        last = ramp(t, 0.6, 1.0)
        if last > 0.01:  # die kleinen Karten gleiten zuletzt herein, außerhalb der wachsenden Form
            painter.setOpacity(last)
            for pixmap, place in self.minis:
                shift = (1.0 - last) * 14 * (-1 if self.edge == "top" else 1)
                painter.drawPixmap(place.translated(0, shift), pixmap, QRectF(pixmap.rect()))
        painter.end()


# --- Die aufgeklappte Karte über der Taskbar ---------------------------------------------
class PlayerPopup(PopupPanel):
    """Die große Karte unten über der Pille, darüber die übrigen Apps als schmale Karten. Geht zu bei Klick daneben
    oder Fensterwechsel."""
    front_changed = Signal(str)  # in der Karte eine andere App gewählt; die Pille zeigt sie nach dem Zuklappen

    def __init__(self, ctx, theme_name: str = ""):
        super().__init__(ctx, theme_name)
        self.panel.setStyleSheet("#Panel { background: transparent; border: none; }")
        self.body.setContentsMargins(BOUNCE_ROOM, BOUNCE_ROOM, BOUNCE_ROOM, BOUNCE_ROOM)
        self.body.setSpacing(6)
        self.front = ""  # App der vorderen Karte
        self._after_grow = None  # was nach dem Wachsen oder Schrumpfen passiert (etwa verstecken)
        self._from, self._target, self._progress = 0.0, 1.0, 0.0
        self.sessions: list[dict] = []
        self.cards: list[PlayerCard] = []
        self._stack_key: tuple = ()
        self._margins = (BOUNCE_ROOM,) * 4  # links, oben, rechts, unten; beim Öffnen reicht das Fenster bis über die Pille
        self._grow_layer: GrowLayer | None = None
        self._settle_queued = False
        self._own_sizes: set[tuple[int, int]] = set()  # Größen, die PopWin dem Fenster zuletzt selbst gegeben hat
        self._watched_handle = None

    def native_backdrop(self) -> bool:
        return False  # die Karten malen ihren Hintergrund selbst, ein Windows-Blur gäbe ein eckiges Rechteck dahinter

    def set_sessions(self, sessions: list[dict]) -> None:
        self.sessions = [session for session in sessions if session.get("title")]
        self.rebuild()  # auch versteckt: beim Öffnen steht die Karte dann schon fertig da

    def rebuild(self) -> None:
        options = self.ctx.config.get("player") or {}
        variant = options.get("card", "waves")
        ordered = stack_order(self.sessions, self.front)
        if not options.get("stacked", True):
            ordered = ordered[:1]
        ordered = ordered[:1 + MAX_STACK]
        anchor = getattr(self, "_anchor", None)
        edge = getattr(anchor.window(), "edge", "bottom") if anchor is not None else "bottom"
        shape = (variant, edge, tuple(session.get("app") for session in ordered), tuple(sorted(options.items())),
                 bool(self.ctx.config.get("lyrics.card", True)), bool(self.ctx.config.get("music_history.enabled")))
        if shape != self._stack_key:
            self._stack_key = shape
            for card in self.cards:
                self.body.removeWidget(card)
                card.hide()
                card.deleteLater()
            self.cards = []
            for index, session in enumerate(ordered):
                card = PlayerCard(self.ctx, variant, mini=index > 0, parent=self.panel)
                if index:
                    card.setFixedWidth(CARD_WIDTH - 24 * index)  # weiter hinten etwas schmaler, wie ein Stapel
                    card.picked.connect(self.bring_to_front)
                # Die große Karte sitzt an der Leiste, die hinteren stehen auf der anderen Seite (meist darüber).
                if edge == "top":
                    self.body.addWidget(card, 0, Qt.AlignmentFlag.AlignHCenter)
                else:
                    self.body.insertWidget(0, card, 0, Qt.AlignmentFlag.AlignHCenter)
                self.cards.append(card)
        for card, session in zip(self.cards, ordered):
            card.set_session(session)
        if self.is_open() and self._grow_layer is None:
            self._settle()  # offen: neue oder weggefallene Karten wachsen zur Seite weg von der Leiste, nicht über sie
        else:
            self.adjustSize()
        if not self.isVisible():
            self.layout().activate()  # Größen der Karten festlegen, damit prepare die richtige Größe kennt
            for card in self.cards:
                card.prepare()

    def bring_to_front(self, app: str) -> None:
        """Andere App nach vorn. Bei offener Karte tauschen die Karten wie Karteikarten die Plätze."""
        if app == self.front and self.cards and self.cards[0].session.get("app") == app:
            return
        self._finish_swap()
        length = round(open_close_ms(duration_of(self.ctx.config))[0] * 1.2)
        before = {}
        if self.isVisible() and length and len(self.cards) > 1 and self._grow_layer is None:
            before = {card.session.get("app"): (self._rect_of(card), card.grab(), card.mini) for card in self.cards}
        self.front = app
        self.rebuild()
        self.front_changed.emit(app)
        if before:
            self._swap(before, length)

    def _rect_of(self, card: QWidget) -> QRectF:
        return QRectF(QRectF(card.rect()).translated(QPointF(card.mapTo(self, QPoint(0, 0)))))

    def _swap(self, before: dict, length: int) -> None:
        for card in self.cards:
            card.show()  # neue Karten zeigt Qt sonst erst später; bis dahin hätten sie keine Größe
        self.body.activate()
        self.layout().activate()
        moves = []
        for card in self.cards:
            new_rect = self._rect_of(card)
            app = card.session.get("app")
            old_rect, old_pix, old_mini = before.get(app, (new_rect, None, card.mini))
            moves.append({"old": old_rect, "new": new_rect, "old_pix": old_pix, "new_pix": card.grab(),
                          "rising": old_mini and not card.mini, "alpha": 1.0,
                          "old_radius": 18 if old_mini else CARD_RADIUS, "new_radius": 18 if card.mini else CARD_RADIUS})
        hidden = QGraphicsOpacityEffect(self.panel)
        hidden.setOpacity(0.0)  # die echten Karten warten unsichtbar, bis die Bilder angekommen sind
        self.panel.setGraphicsEffect(hidden)
        self._swap_layer = CardSwap(self, moves)
        animation = self._swap_animation = QVariantAnimation(self)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setDuration(length)
        animation.valueChanged.connect(lambda value: self._swap_layer.set_progress(float(value)))
        animation.finished.connect(self._finish_swap)
        animation.start()

    def _finish_swap(self) -> None:
        """Tausch abschließen (auch vorzeitig, wenn schon die nächste App gewählt wird)."""
        animation = getattr(self, "_swap_animation", None)
        if animation is not None:
            self._swap_animation = None
            animation.stop()
            animation.deleteLater()
        layer = getattr(self, "_swap_layer", None)
        if layer is not None:
            self._swap_layer = None
            layer.hide()
            layer.deleteLater()
        if self.panel.graphicsEffect() is not None and getattr(self, "_grow_layer", None) is None:
            self.panel.setGraphicsEffect(None)  # während die Karte wächst, bleiben die echten Karten unsichtbar
        if layer is not None:
            self._queue_settle()

    def open_at(self, anchor: QWidget) -> None:
        if not self.sessions:
            return
        if self.ctx.config.get("player.device", True):
            device_name().refresh()  # im Hintergrund; die Zeile zeigt bis dahin den gemerkten Namen
        self._place(anchor)
        self._grow_to(1.0)

    def _place(self, anchor: QWidget) -> None:
        """Karte an ihren Platz über der Pille stellen, noch ganz in die Pille zusammengezogen. Das Fenster reicht bis
        über die Pille, damit die Karte genau aus ihr wächst und beim Schließen wieder in ihr verschwindet."""
        self._finish_swap()
        self._end_layer()
        self._closing = False  # wieder geöffnet, während sie noch zuging
        self._own_sizes = set()
        self._set_margins((BOUNCE_ROOM,) * 4)
        self._anchor = anchor  # vor rebuild: die Leiste bestimmt, auf welcher Seite die hinteren Karten stehen
        self.rebuild()
        self.show_at(anchor, bar_gap=8)
        self.animator._animation.stop()  # statt Einblenden wächst die Karte aus der Pille, siehe _grow_to
        edge = getattr(anchor.window(), "edge", "bottom")
        room = {"bottom": QPoint(0, BOUNCE_ROOM), "top": QPoint(0, -BOUNCE_ROOM),
                "left": QPoint(-BOUNCE_ROOM, 0), "right": QPoint(BOUNCE_ROOM, 0)}.get(edge, QPoint(0, BOUNCE_ROOM))
        self.move(self.pos() + room)  # der Federrand liegt zur Leiste hin, die Karte selbst steht wie gewohnt
        self.setWindowOpacity(1.0)
        self._anchor = anchor
        self._center_on(anchor, edge)
        self._reach_over(anchor)
        self._progress = 0.0
        self._start_layer()
        self._shape(0.0)
        if isinstance(anchor, OnePill):  # die Leiste wird gleichzeitig mit der Karte weich breiter
            anchor.widen(True, open_close_ms(duration_of(self.ctx.config))[0])

    def _center_on(self, anchor: QWidget, edge: str) -> None:
        """Die große Karte mittig über die Pille (bei einer Seitenleiste mittig daneben), damit sie gleichmäßig aus ihr
        herauswächst. Am Bildschirmrand bleibt der ganze Stapel 4 px innen."""
        if not self.cards:
            return
        for card in self.cards:
            card.show()
        self.body.activate()
        self.layout().activate()
        front = self.cards[0]
        card = QRect(front.mapTo(self, QPoint(0, 0)), front.size())
        stack = self._card_rect().toRect()
        pill = self._pill_global(anchor)
        room = anchor.screen().availableGeometry()
        x, y = self.x(), self.y()
        # Die große Karte steht genau dort, wo die Pille ist, und ragt von dort über die Leiste hinaus.
        if edge == "left":
            x = pill.left() - card.left()
        elif edge == "right":
            x = pill.right() - card.right()
        elif edge == "top":
            y = pill.top() - card.top()
        else:
            y = pill.bottom() - card.bottom()
        if edge in ("left", "right"):
            y = pill.center().y() - card.center().y()
            y = min(max(y, room.top() + 4 - stack.top()), room.bottom() - 4 - stack.bottom())
        else:
            x = pill.center().x() - card.center().x()
            x = min(max(x, room.left() + 4 - stack.left()), room.right() - 4 - stack.right())
        self.move(x, y)

    def follow_slot(self) -> None:
        """Der Platz der Pille wird breiter oder schmaler: Karte waagerecht mittig darüber halten."""
        anchor = getattr(self, "_anchor", None)
        if anchor is None or not self.isVisible() or not self.cards:
            return
        front = self.cards[0]
        card_centre = front.mapToGlobal(QPoint(0, 0)).x() + front.width() / 2
        pill_centre = anchor.mapToGlobal(QPoint(0, 0)).x() + anchor.width() / 2
        shift = round(pill_centre - card_centre)
        if shift:
            self.move(self.x() + shift, self.y())

    def _set_margins(self, margins: tuple) -> None:
        self._margins = tuple(int(m) for m in margins)
        self.body.setContentsMargins(*self._margins)

    def _reach_over(self, anchor: QWidget) -> None:
        """Fenster so vergrößern, dass es die Pille mit abdeckt; die Karten bleiben dabei genau an ihrem Platz."""
        own = self.geometry()
        pill = self._pill_global(anchor)
        both = own.united(pill)
        left, top, right, bottom = self._margins
        self._set_margins((left + own.left() - both.left(), top + own.top() - both.top(),
                           right + both.right() - own.right(), bottom + both.bottom() - own.bottom()))
        self._own_sizes.add((both.width(), both.height()))
        self.setGeometry(both)

    @staticmethod
    def _pill_global(anchor: QWidget) -> QRect:
        """Platz der Pille auf dem Bildschirm, so wie er bei ruhender Leiste ist. Fährt die Leiste gerade ein (etwa
        beim Öffnen per Hover über eine ausgeblendete Leiste), stünde die Karte sonst um den Rest der Fahrt zu tief."""
        bar = anchor.window()
        offset = round(getattr(bar, "slide_offset", 0) / max(anchor.devicePixelRatio(), 1.0))
        shift = QPoint(offset, 0) if getattr(bar, "edge", "bottom") in ("left", "right") else QPoint(0, offset)
        return QRect(anchor.mapToGlobal(QPoint(0, 0)) - shift, anchor.size())

    def _queue_settle(self) -> None:
        if not self._settle_queued:
            self._settle_queued = True
            QTimer.singleShot(0, self._settle)

    def _settle(self) -> None:
        """Offene Karte neu an die Pille setzen und das Fenster genau so groß wie die Karten machen. Wechselt Windows
        das Fenster auf einen Bildschirm mit anderer Skalierung, ändert es dessen Größe; ohne das stünde die Karte dann
        zu tief (über den Bildschirmrand hinaus) oder eine hintere Karte würde mit dem freien Platz größer."""
        self._settle_queued = False
        anchor = getattr(self, "_anchor", None)
        if (anchor is None or not shiboken6.isValid(anchor) or not self.is_open() or not self.cards
                or self._grow_layer is not None or getattr(self, "_swap_layer", None) is not None):
            return  # während einer Animation stimmen deren Bilder nur mit der alten Größe; danach kommt _settle erneut
        edge = getattr(anchor.window(), "edge", "bottom")
        self.layout().activate()
        if self.size() == self.sizeHint() and self._at_pill(anchor, edge):
            return  # steht schon richtig; kein Umbau, der kurz flackern könnte
        self._set_margins((BOUNCE_ROOM,) * 4)
        self.layout().activate()
        hint = self.sizeHint()
        self._own_sizes = {(hint.width(), hint.height())}
        self.resize(hint)
        self._center_on(anchor, edge)
        self._reach_over(anchor)

    def _at_pill(self, anchor: QWidget, edge: str) -> bool:
        """Schließt die große Karte an der Leistenseite genau mit der Pille ab?"""
        front = self.cards[0]
        card = QRect(front.mapToGlobal(QPoint(0, 0)), front.size())
        pill = self._pill_global(anchor)
        return {"left": card.left() == pill.left(), "right": card.right() == pill.right(),
                "top": card.top() == pill.top()}.get(edge, card.bottom() == pill.bottom())

    def showEvent(self, event) -> None:
        super().showEvent(event)
        handle = self.windowHandle()
        if handle is not None and handle is not self._watched_handle:
            self._watched_handle = handle
            handle.screenChanged.connect(self._screen_changed)

    def _screen_changed(self, _screen) -> None:
        self._queue_settle()
        QTimer.singleShot(150, self._queue_settle)  # Windows passt die Größe für die neue Skalierung teils erst danach an

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        size = (event.size().width(), event.size().height())
        if self.is_open() and self._own_sizes and size not in self._own_sizes:
            self._queue_settle()  # Windows (andere Skalierung) oder Qt hat die Größe geändert, nicht PopWin

    def _start_layer(self) -> None:
        """Teile von Pille und Karte aufnehmen; bis zum Ende der Animation zeigt nur die Ebene etwas."""
        if self._grow_layer is not None or not self.cards:
            return
        for card in self.cards:
            card.show()
        self.body.activate()
        self.layout().activate()
        anchor = getattr(self, "_anchor", None)
        front = self.cards[0]

        def where(widget: QWidget) -> QRectF:
            return QRectF(QPointF(widget.mapTo(self, QPoint(0, 0))), QSizeF(widget.size()))

        card_rect = where(front)
        card_bg = background_of(front)
        pill_rect = self._pill_rect()
        pill_bg, parts = (anchor.parts() if isinstance(anchor, OnePill) else (QPixmap(), {}))
        shift = pill_rect.topLeft()  # Teile der Pille kommen relativ zur Pille in normaler Breite
        pairs, used = [], set()
        for name in ("cover", "title", "prev", "play", "next"):
            if name not in parts:
                continue
            pixmap, rect = parts[name]
            start = rect.translated(shift)
            target = getattr(front, name, None)
            if target is not None and target.isVisibleTo(front):
                pairs.append((pixmap, start, snap(target), where(target)))
                used.add(name)
            elif name == "cover":  # ohne Cover in der Karte wird es zum unscharfen Hintergrund
                pairs.append((pixmap, start, None, card_rect))
        extras = []
        for name in ("artist", "cover", "title", "prev", "play", "next", "shuffle", "repeat", "plus", "wave", "elapsed",
                     "total", "device", "device_button"):
            widget = getattr(front, name, None)
            if name not in used and widget is not None and widget.isVisibleTo(front) and widget.width() > 0:
                extras.append((snap(widget), where(widget)))
        minis = [(card.grab(), where(card)) for card in self.cards[1:]]
        hidden = QGraphicsOpacityEffect(self.panel)
        hidden.setOpacity(0.0)
        self.panel.setGraphicsEffect(hidden)
        edge = getattr(anchor.window(), "edge", "bottom") if anchor is not None else "bottom"
        self._grow_layer = MorphLayer(self, edge, pill_rect, pill_bg, card_rect, card_bg, pairs, extras, minis)
        if isinstance(anchor, OnePill):
            anchor.set_hollow(True)  # die Pille ist jetzt die Karte

    def _end_layer(self) -> None:
        layer, self._grow_layer = self._grow_layer, None
        if layer is not None:
            layer.hide()
            layer.deleteLater()
        if self.panel.graphicsEffect() is not None:
            self.panel.setGraphicsEffect(None)

    def wheelEvent(self, event) -> None:
        """Mausrad blättert durch die Apps im Stapel."""
        apps = [session.get("app") for session in stack_order(self.sessions, self.front)]
        if len(apps) > 1:
            step = 1 if event.angleDelta().y() < 0 else -1
            self.bring_to_front(apps[step % len(apps)])
        event.accept()

    # --- Aus der Pille wachsen ------------------------------------------------------------
    def _card_rect(self) -> QRectF:
        """Die Karten ohne den durchsichtigen Rand (Federweg und Platz über der Pille)."""
        left, top, right, bottom = self._margins
        return QRectF(self.rect()).adjusted(left, top, -right, -bottom)

    def _pill_rect(self) -> QRectF:
        """Die Pille in Koordinaten des Fensters; das Fenster reicht beim Öffnen bis über sie."""
        anchor = getattr(self, "_anchor", None)
        if anchor is None:
            full = self._card_rect()
            return QRectF(full.center().x() - 40, full.bottom() - 30, 80, 30)
        rect = QRectF(QPointF(self.mapFromGlobal(self._pill_global(anchor).topLeft())), QSizeF(anchor.size()))
        home = anchor.home_width() if isinstance(anchor, OnePill) else anchor.width()
        if home < rect.width():  # ihr Platz ist für die Karte verbreitert; die Pille selbst steht mittig darin
            rect = QRectF(rect.center().x() - home / 2, rect.top(), home, rect.height())
        return rect

    def _shape(self, size: float) -> None:
        """Größe der Verwandlung: 0 = Pille, 1 = Karte, etwas über 1 = kurz übers Ziel hinaus (Bounce)."""
        if self._grow_layer is not None:
            self._grow_layer.set_size(size)

    def _reveal(self, progress: float) -> None:
        """Direkt nach `progress` (beim Hochziehen): ohne Federn, die Karte hängt an der Maus."""
        self._progress = max(0.0, min(1.0, progress))
        self._shape(1 - (1 - self._progress) ** 2)

    def _grow_to(self, target: float, after=None) -> None:
        """Weich zu `target` (1 = offen, 0 = in der Pille). Öffnen federt leicht über das Ziel hinaus und zurück,
        Schließen holt kurz Schwung und zieht sich dann zusammen. Ohne Animationen sofort."""
        animation = getattr(self, "_grow", None)
        if animation is None:
            animation = self._grow = QVariantAnimation(self)
            animation.setStartValue(0.0)
            animation.setEndValue(1.0)
            animation.valueChanged.connect(lambda value: self._step(float(value)))
            animation.finished.connect(self._grown)
        animation.stop()
        self._after_grow = after
        self._from = self._progress
        self._target = target
        open_ms, close_ms = open_close_ms(duration_of(self.ctx.config))
        if not open_ms:
            self._progress = target
            self._shape(target)
            if after is not None:
                after()
            elif target >= 1.0:
                self._end_layer()
                self._queue_settle()
            return
        base = open_ms if target > self._from else close_ms  # Öffnen etwas länger, damit der Bounce sichtbar bleibt
        animation.setDuration(max(100, round(base * max(0.4, abs(target - self._from)))))
        animation.setEasingCurve(QEasingCurve.Type.Linear)  # die Kurven stecken in _step
        animation.start()

    def _grown(self) -> None:
        if self._after_grow is not None:
            self._after_grow()
        elif self._target >= 1.0:
            self._end_layer()  # offen: ab jetzt die echten Karten
            self._queue_settle()  # falls Windows die Größe während der Animation geändert hat

    def _step(self, t: float) -> None:
        if self._target > self._from:  # öffnen: OutBack, leicht übers Ziel und zurück
            eased = OPEN_CURVE.valueForProgress(t)
        else:  # schließen: InBack, kurz größer, dann in die Pille
            eased = CLOSE_CURVE.valueForProgress(t)
        size = self._from + (self._target - self._from) * eased
        self._progress = max(0.0, min(1.0, size))
        self._shape(size)

    def dismiss(self) -> None:
        """Zurück in die Pille schrumpfen und dann verschwinden."""
        if not self.isVisible() or getattr(self, "_closing", False):
            return
        self._closing = True
        self._finish_swap()
        self._start_layer()  # Standbild der Karten, das in die Pille zurückschrumpft
        anchor = getattr(self, "_anchor", None)
        if isinstance(anchor, OnePill):  # und die Leiste wird gleichzeitig weich wieder schmal
            anchor.widen(False, open_close_ms(duration_of(self.ctx.config))[1])

        def gone() -> None:
            self._closing = False
            self.hide()
            self._progress = 0.0

        self._grow_to(0.0, gone)

    def hideEvent(self, event) -> None:
        self._finish_swap()
        self._end_layer()
        anchor = getattr(self, "_anchor", None)
        if isinstance(anchor, OnePill) and shiboken6.isValid(anchor):
            if anchor._slot_wide:
                anchor.widen(False, 0)  # falls die Leiste noch breit ist (etwa ohne Schließ-Animation versteckt)
            anchor.set_hollow(False)  # die Karte ist wieder die Pille
        self._set_margins((BOUNCE_ROOM,) * 4)
        super().hideEvent(event)

    def contextMenuEvent(self, event) -> None:
        anchor = getattr(self, "_anchor", None)
        bar = anchor.window() if anchor is not None else None
        menu = player_menu(self.ctx, self, getattr(self, "theme_name", ""), bar)
        menu.popup(event.globalPos())
        event.accept()

    def mousePressEvent(self, event) -> None:
        """Klick auf die (leere) Pillen-Stelle schließt die Karte, falls Windows den Klick nicht durchreicht."""
        if self._pill_rect().contains(event.position()) and not self._card_rect().contains(event.position()):
            self.dismiss()
            return
        super().mousePressEvent(event)

    def is_open(self) -> bool:
        return self.isVisible() and not getattr(self, "_closing", False)

    # --- Hochziehen -------------------------------------------------------------------
    def follow_drag(self, anchor: QWidget, progress: float, edge: str) -> None:
        """Während des Ziehens wächst die Karte mit der Maus aus der Pille, statt mit einer festen Animation."""
        if not self.is_open():
            if not self.sessions:
                return
            self._place(anchor)
        animation = getattr(self, "_grow", None)
        if animation is not None:
            animation.stop()
        self._reveal(progress)

    def finish_drag(self, progress: float) -> None:
        if not self.isVisible():
            return
        if progress >= DRAG_OPEN:
            self._grow_to(1.0)
        else:
            self.dismiss()


# --- Die Pille in der Taskbar ------------------------------------------------------------
class OnePill(QWidget):
    """Geschlossener Player in der Taskbar. Lebt in der Now-Playing-Box, damit Reihenfolge und Symbolleiste gleich bleiben."""
    slot_moved = Signal()  # der Platz der Pille wurde breiter oder schmaler; die Karte darüber bleibt mittig

    def __init__(self, ctx, box: QWidget):
        super().__init__(box)
        self.ctx = ctx
        self.box = box
        self.style_name = PILL_STYLE
        self.media: dict | None = None
        self.accent = QColor(FALLBACK_ACCENT)
        self._cover = QPixmap()
        self._cover_data = b""
        self._press: QPoint | None = None
        self._progress = 0.0
        self._dragging = False
        self.popup: PlayerPopup | None = None
        self.hollow = False
        self._home_width = 0  # Breite der Pille, solange ihr Platz für die Karte verbreitert ist
        self._slot_wide = False
        self._slot_animation: QVariantAnimation | None = None
        self.chosen = ""  # in der Karte gewählte App
        self._windows_media: dict | None = None  # was Windows als aktuell meldet
        self._all_sessions: list[dict] = []
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 3, 6, 3)
        row.setSpacing(6)
        self.cover = QLabel(self)
        self.cover.setFixedSize(26, 26)
        self.cover.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.title = Marquee(self, 12, bold=False)
        self.prev = CardButton(G.PREV, i18n.translate("Zurück"), self, 26)
        self.play = CardButton(G.PLAY, i18n.translate("Wiedergabe/Pause"), self, 28)
        self.next = CardButton(G.NEXT, i18n.translate("Weiter"), self, 26)
        self.prev.clicked.connect(lambda: ctx.media.previous(self._app()))  # gilt der App, die die Pille zeigt
        self.play.clicked.connect(lambda: ctx.media.play_pause(self._app()))
        self.next.clicked.connect(lambda: ctx.media.next(self._app()))
        row.addWidget(self.cover)
        row.addWidget(self.title, 1)
        for button in (self.prev, self.play, self.next):
            row.addWidget(button)
        self._hover = QTimer(self, singleShot=True, interval=HOVER_MS)
        self._hover.timeout.connect(self._hover_open)
        ctx.media.sessions_updated.connect(self._sessions)

    def _options(self) -> dict:
        return self.ctx.config.get("player") or {}

    def set_hollow(self, hollow: bool) -> None:
        """Bei offener Karte ist die Pille leer: Sie hat sich in die Karte verwandelt. Der Platz bleibt frei."""
        if hollow == self.hollow:
            return
        self.hollow = hollow
        if hollow:
            effect = QGraphicsOpacityEffect(self)
            effect.setOpacity(0.0)
            self.setGraphicsEffect(effect)
        else:
            self.setGraphicsEffect(None)

    def snapshot(self) -> QPixmap:
        """Bild der Pille in ihrer normalen Breite, auch wenn sie gerade leer und ihr Platz breiter ist."""
        hollow, size = self.hollow, self.size()
        self.set_hollow(False)
        self.resize(self.home_width(), size.height())
        pixmap = self.grab()
        self.resize(size)
        self.set_hollow(hollow)
        return pixmap

    def parts(self) -> tuple[QPixmap, dict]:
        """Hintergrund und einzelne Teile (Cover, Titel, Knöpfe) der Pille in normaler Breite, mit ihrem Platz in der
        Pille. Daraus fliegen sie beim Aufklappen an ihren Platz in der Karte."""
        hollow, size = self.hollow, self.size()
        self.set_hollow(False)
        self.resize(self.home_width(), size.height())
        self.layout().activate()
        background = background_of(self)
        found = {}
        for name in ("cover", "title", "prev", "play", "next"):
            widget = getattr(self, name)
            if widget.isVisibleTo(self) and widget.width() > 0:
                found[name] = (snap(widget), QRectF(widget.geometry()))
        self.resize(size)
        self.layout().activate()
        self.set_hollow(hollow)
        return background, found

    def home_width(self) -> int:
        """Breite der Pille, wenn ihr Platz nicht für die Karte verbreitert ist."""
        return self._home_width or self.box.width()

    def widen(self, wide: bool, duration: int) -> None:
        """Platz der Pille in der Taskbar weich auf Kartenbreite ziehen (wide) oder zurück. Eine Taskbar, die nur so
        breit wie ihr Inhalt ist, wächst dabei mit; die Höhe bleibt. Seitenleisten bleiben, wie sie sind."""
        if not shiboken6.isValid(self.box) or self._edge() in ("left", "right"):
            return  # beim Beenden kann die Taskbar schon weg sein
        if wide and not self._home_width:
            self._home_width = self.box.width()
        if not self._home_width:
            return
        target = max(self._home_width, CARD_WIDTH) if wide else self._home_width
        bar = self.window()
        if wide and hasattr(bar, "hold_wide"):  # Fenster der Leiste einmal auf Endbreite, dann wächst nur der Inhalt
            bar.hold_wide(target - self.box.width())
        animation = self._slot_animation
        if animation is None:
            animation = self._slot_animation = QVariantAnimation(self)
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)  # die Leiste gleitet, sie federt nicht
            # gerade Schritte: der Inhalt steht mittig, ungerade ließen ihn um ein halbes Pixel hin und her springen
            animation.valueChanged.connect(lambda value: self._set_slot(2 * round(float(value) / 2)))
            animation.finished.connect(self._slot_done)
        animation.stop()
        self._slot_wide = wide
        if self.box.width() == target:  # schon richtig breit (etwa eine Leiste über die ganze Breite): nichts bewegen
            self._slot_done()
            return
        if duration <= 0:
            self._set_slot(target)
            self._slot_done()
            return
        animation.setStartValue(float(self.box.width()))
        animation.setEndValue(float(target))
        animation.setDuration(duration)
        animation.start()

    def _set_slot(self, width: int) -> None:
        """Ein Schritt beim Verbreitern. Hält die Leiste ihr Fenster fest (hold_wide), wächst nur ihr Inhalt."""
        if width == self.box.width():
            return
        self.box.setFixedWidth(width)
        self.box.updateGeometry()  # sonst rechnet das Layout der Leiste noch mit der alten Breite
        self.setGeometry(self.box.rect())
        bar = self.window()
        if getattr(bar, "_held", False):
            bar.recenter()  # nur Inhalt mittig halten und Hintergrund nachziehen, das Fenster bleibt, wie es ist
        else:
            self._refit_bar()
        self.slot_moved.emit()

    def _refit_bar(self) -> None:
        bar = self.window()
        if not shiboken6.isValid(bar):
            return
        fits = getattr(bar, "_fits_content", lambda: True)()
        if not fits and hasattr(bar, "_align_icons"):  # nur eine Leiste über die ganze Breite verteilt ihre Icons neu
            bar._align_icons()
        if hasattr(bar, "_fit_width"):  # eine schmale Leiste wächst mit
            bar._fit_width()

    def _slot_done(self) -> None:
        if not self._slot_wide:
            self._home_width = 0  # wieder die normale Pille; ihre Breite bestimmt ab jetzt wieder die Box
            bar = self.window()
            if hasattr(bar, "release_wide"):
                bar.release_wide()  # einmal wieder genau so breit wie der Inhalt
        QTimer.singleShot(0, self._refit_bar)  # nach Qts eigenem Nachrechnen noch einmal messen, dann stimmt es sicher

    def set_style(self, style: str) -> None:
        self.style_name = style
        slim = style == SLIM_STYLE
        for widget in (self.cover, self.title, self.prev, self.next, self.play):
            widget.setVisible(not slim)  # schmal malt die Pille Cover und Play selbst
        self.update_media(self.media)

    def width_for(self, full_width: int) -> int:
        return SLIM_WIDTH if self.style_name == SLIM_STYLE else full_width

    def _app(self) -> str:
        return (self.media or {}).get("app", "")

    def choose(self, app: str) -> None:
        self.chosen = app
        self._show(pill_session(self._windows_media, self._all_sessions, self.chosen))

    def update_media(self, media: dict | None) -> None:
        """Stand von Windows; gezeigt wird aber die in der Karte gewählte App (siehe pill_session)."""
        self._windows_media = media
        self._show(pill_session(media, self._all_sessions, self.chosen) if media else media)

    def _show(self, media: dict | None) -> None:
        self.media = media
        if not media:
            return
        data = media.get("thumbnail", b"")
        if data != self._cover_data:
            self._cover_data = data
            self._cover = cover_pixmap(data)
            self.accent = accent_from_image(self._cover.toImage()) if not self._cover.isNull() else QColor(FALLBACK_ACCENT)
            side = self.cover.width()
            self.cover.setPixmap(square(self._cover, side, side / 2))
        text = f"{media.get('title', '')} · {media.get('artist', '')}".strip(" ·")
        self.title.color = QColor("#FFFFFF") if self._dark() else QColor("#1B1F27")
        self.title.set_content(text)
        self.play.setText(G.PAUSE if media.get("playing") else G.PLAY)
        self.setToolTip(text)
        self.update()
        if self.popup is None:
            QTimer.singleShot(0, self._ensure_popup)  # Karte schon jetzt unsichtbar bauen, nicht erst beim Klick

    def _dark(self) -> bool:
        return getattr(self.ctx.theme, "mode", "dark") != "light"

    def _sessions(self, sessions) -> None:
        self._all_sessions = list(sessions or [])
        if self.chosen and not any(session.get("app") == self.chosen for session in self._all_sessions):
            self.chosen = ""  # die gewählte App spielt nichts mehr: zurück zu dem, was Windows meldet
        if self._windows_media:
            self._show(pill_session(self._windows_media, self._all_sessions, self.chosen))
        if self.popup is not None:
            self.popup.set_sessions(sessions)

    # --- Öffnen ---------------------------------------------------------------------
    def _ensure_popup(self) -> PlayerPopup:
        fresh = self.popup is None
        if fresh:
            self.popup = PlayerPopup(self.ctx, getattr(self.window(), "theme_name", ""))
            self.window().destroyed.connect(self.popup.deleteLater)
            self.popup.front_changed.connect(self.choose)
            self.slot_moved.connect(self.popup.follow_slot)
        if fresh or not self.popup.sessions:  # danach hält sessions_updated die Karten aktuell
            sessions = [self.media] if self.media else []
            self.popup.set_sessions(getattr(self.ctx.media, "last_sessions", None) or sessions)
            if not self.popup.sessions and self.media:
                self.popup.set_sessions(sessions)
        return self.popup

    def _edge(self) -> str:
        return getattr(self.window(), "edge", "bottom")

    def toggle(self) -> None:
        popup = self._ensure_popup()
        if popup.is_open():
            popup.dismiss()
        else:
            popup.front = (self.media or {}).get("app", "")
            popup.open_at(self)

    def _hover_open(self) -> None:
        popup = self._ensure_popup()
        if self.underMouse() and not popup.is_open():
            popup.front = (self.media or {}).get("app", "")
            popup.open_at(self)

    def enterEvent(self, event) -> None:
        if self._options().get("open_hover", True):
            self._hover.start()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover.stop()
        super().leaveEvent(event)

    def contextMenuEvent(self, event) -> None:
        bar = self.window()
        menu = player_menu(self.ctx, self, getattr(bar, "theme_name", ""), bar)
        menu.popup(event.globalPos())
        event.accept()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.globalPosition().toPoint()
            self._dragging = False
            self._progress = 0.0
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._press is not None and event.buttons() & Qt.MouseButton.LeftButton and self._options().get("open_drag", False):
            point = event.globalPosition().toPoint()
            progress = drag_progress(self._press, point, self._edge())
            if not self._dragging and progress * DRAG_FULL >= DRAG_START:
                self._dragging = True
                self._hover.stop()
            if self._dragging:
                self._progress = progress
                popup = self._ensure_popup()
                popup.front = (self.media or {}).get("app", "")
                popup.follow_drag(self, progress, self._edge())
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging:
            self._dragging = False
            self._press = None
            if self.popup is not None:
                self.popup.finish_drag(self._progress)
            event.accept()
            return
        clicked = self._press is not None and self.rect().contains(event.position().toPoint())
        self._press = None
        if clicked and event.button() == Qt.MouseButton.LeftButton:
            self._hover.stop()
            if self._options().get("open_click", True):
                self.toggle()
            elif self.style_name == SLIM_STYLE:
                self.ctx.media.play_pause()  # schmal und ohne Klick zum Öffnen: der Klick spielt oder pausiert
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 2, -1, -2)
        radius = rect.height() / 2
        base = card_background(self.accent) if self._dark() else QColor(255, 255, 255, 220)
        base.setAlpha(235 if self._dark() else 220)
        painter.setPen(QPen(QColor(255, 255, 255, 36) if self._dark() else QColor(0, 0, 0, 30), 1))
        painter.setBrush(base)
        painter.drawRoundedRect(rect, radius, radius)
        if self.style_name == SLIM_STYLE and self.media:
            side = min(rect.height() - 4, 32)
            centre = QRectF(rect.center().x() - side / 2, rect.center().y() - side / 2, side, side)
            if not self._cover.isNull():
                painter.drawPixmap(centre.toRect(), square(self._cover, int(side), side / 2))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 110))
            painter.drawEllipse(centre)
            font = QFont("Segoe Fluent Icons")
            font.setFamilies(["Segoe Fluent Icons", "Segoe MDL2 Assets"])
            font.setPixelSize(12)
            painter.setFont(font)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(centre, Qt.AlignmentFlag.AlignCenter, G.PAUSE if self.media.get("playing") else G.PLAY)
        painter.end()

    def event(self, event) -> bool:
        if (event.type() == QEvent.Type.Hide and self.popup is not None and shiboken6.isValid(self.popup)
                and self.popup.isVisible()):  # beim Beenden kann die Karte schon gelöscht sein
            self.popup.dismiss()
        return super().event(event)
