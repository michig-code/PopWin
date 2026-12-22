"""Malt das Liquid Glass des Themes „Liquid“ unter Leisten, Fenster, Widgets und ihre Knöpfe (Rechnung: core/glass.py).

Was hinter einem Fenster liegt, kommt vom Bildschirm: bei Fenstern, die gerade aufgehen, kurz bevor man sie sieht, bei
Leisten und Widgets mit einer Aufnahme, in der sie selbst fehlen. Bewegt sich der Hintergrund, übernimmt danach
ui/glass_live.py und liefert laufend neue Bilder. Kann der Rechner das nicht, bleibt es bei der ruhenden Fassung: neu nur
beim Öffnen, Verschieben und wenn das Hintergrundbild wechselt."""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path

import shiboken6
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, QSizeF, Qt, QTimer
from PySide6.QtGui import QImage, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QAbstractButton, QAbstractScrollArea, QApplication, QMenu, QWidget

from core import win_api
from core.glass import SHADOW_ROOM, Spring, plate, readable, soften
from core.glass_gl import Plate
from ui.animation import is_reduced
from ui.glass_live import Job, LiveGlass, Still

log = logging.getLogger(__name__)
SURFACES = ("Bar", "Panel", "Desklet")
OWN_LOOK = ("PlayerPopup", "HomeScreen")  # malen ihre Flächen selbst
RADIUS = {"Bar": 30, "Panel": 28, "Desklet": 28}
DEPTH, BUTTON_DEPTH, TILE_DEPTH = 24, 15, 20
INK = {"dark": (10, 20, 22), "light": (248, 251, 250)}
TEXT = {"dark": (244, 246, 243), "light": (15, 30, 33)}
GROUND = {"dark": (12, 23, 25), "light": (228, 235, 233)}  # wenn sich der Bildschirm nicht lesen lässt
PANEL, BUTTON, HOVER, BRIGHT, BRIGHT_HOVER, DISABLED = 0.52, 0.50, 0.34, 0.90, 0.97, 0.45
READABLE = {"dark": 92, "light": 196}  # so hell (dunkel) darf die Fläche unter der Schrift höchstens sein
MAX_INK = 0.82
GLASS_BUTTONS = frozenset({"Primary", "Secondary", "QuickTile", "TaskButton", "StartButton", "Trash"})
BAR_ONLY = frozenset({"TaskButton", "StartButton", "Trash"})
ROOM = 48  # so viel mehr als das Fenster wird aufgenommen, dann reicht das Bild auch nach kleinen Verschiebungen
SETTLE_MS, FRAME_MS, WATCH_MS, START_MS = 110, 16, 3000, 1500


def _pixmap(data, ratio: float) -> QPixmap:
    height, width = data.shape[:2]
    pixmap = QPixmap.fromImage(QImage(data.tobytes(), width, height, width * 4, QImage.Format.Format_RGBA8888_Premultiplied))
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def draw_stretched(painter: QPainter, area: QRectF, picture: QPixmap | QImage, cap: float, spot: QRect | None = None) -> None:
    """Zeichnet eine Platte in anderer Größe: Ecken und Ränder behalten ihre Form, nur die Mitte dehnt sich.
    `spot` ist ihr Platz im Bild, in echten Pixeln."""
    ratio = picture.devicePixelRatio()
    spot = spot or picture.rect()
    width, height = spot.width(), spot.height()
    draw = painter.drawImage if isinstance(picture, QImage) else painter.drawPixmap
    cap = min(cap, area.width() / 2, area.height() / 2, width / ratio / 2, height / ratio / 2)
    edge = cap * ratio
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    for x, w, sx, sw in ((area.left(), cap, 0, edge), (area.left() + cap, area.width() - 2 * cap, edge, width - 2 * edge),
                         (area.right() - cap, cap, width - edge, edge)):
        for y, h, sy, sh in ((area.top(), cap, 0, edge), (area.top() + cap, area.height() - 2 * cap, edge, height - 2 * edge),
                             (area.bottom() - cap, cap, height - edge, edge)):
            if w > 0 and h > 0:
                draw(QRectF(x, y, w, h), picture, QRectF(spot.x() + sx, spot.y() + sy, max(sw, 1), max(sh, 1)))


class Behind:
    """Der Ausschnitt des Bildschirms hinter einem Fenster, scharf und weich."""

    def __init__(self, area: QRect, ratio: float, image, soft=None):
        self.area, self.ratio, self.sharp = area, ratio, image
        self.soft = soften(image, ratio) if soft is None else soft
        self.still: Still | None = None

    @classmethod
    def take(cls, screen, area: QRect) -> "Behind | None":
        """None, wenn sich der Bildschirm nicht lesen lässt."""
        import numpy
        frame = screen.geometry()
        area = area.adjusted(-ROOM, -ROOM, ROOM, ROOM).intersected(frame)
        if area.isEmpty():
            return None
        shot = screen.grabWindow(0, area.x() - frame.x(), area.y() - frame.y(), area.width(), area.height()).toImage()
        if shot.isNull():
            return None
        shot = shot.convertToFormat(QImage.Format.Format_RGB888)
        data = numpy.frombuffer(shot.constBits(), numpy.uint8).reshape(shot.height(), shot.bytesPerLine())
        return cls(area, shot.width() / area.width(), data[:, :shot.width() * 3].reshape(shot.height(), shot.width(), 3).copy())

    @classmethod
    def plain(cls, area: QRect, ratio: float, color: tuple[int, int, int]) -> "Behind":
        import numpy
        size = (max(1, round(area.height() * ratio)), max(1, round(area.width() * ratio)), 3)
        return cls(area, ratio, numpy.full(size, color, numpy.uint8), numpy.full(size, color, numpy.float32))

    def ink_for(self, rect: QRect, strength: float, mode: str) -> float:
        """Wie viel Glasfarbe es über dieser Stelle braucht, damit Schrift lesbar bleibt."""
        x, y = rect.x() - self.area.x(), rect.y() - self.area.y()
        part = self.soft[max(0, int(y * self.ratio)):int((y + rect.height()) * self.ratio):8,
                         max(0, int(x * self.ratio)):int((x + rect.width()) * self.ratio):8]
        return readable(part, strength, INK[mode], READABLE[mode], MAX_INK)

    def plate(self, rect: QRect, radius: float, depth: float, ink, strength: float, shadow: bool) -> QPixmap:
        ratio = self.ratio
        data = plate(self.sharp, self.soft, round((rect.x() - self.area.x()) * ratio), round((rect.y() - self.area.y()) * ratio),
                     max(2, round(rect.width() * ratio)), max(2, round(rect.height() * ratio)), radius, depth, ink, strength, ratio, shadow)
        return _pixmap(data, ratio)


class _Button:
    """Die Glasplatte unter einem Knopf samt Gelee-Federung (Werte aus Knopf.qml in Hydra AI)."""

    def __init__(self):
        self.key = None
        self.pixmap: QPixmap | None = None
        self.x, self.y = Spring(1, 5, 0.18), Spring(1, 5, 0.16)

    def aim(self, button: QAbstractButton) -> None:
        if button.isDown() and button.isEnabled():
            self.x.target, self.y.target = 1.05, 0.86
        else:
            self.x.target = self.y.target = 1.03 if button.underMouse() and button.isEnabled() else 1.0


@dataclass
class _Live:
    """Das letzte Bild vom bewegten Hintergrund: alle Platten des Fensters nebeneinander in einem Bild."""
    job: Job
    image: QImage
    spots: dict  # wem eine Platte gehört: ihr Platz im Bild


class GlassLayer(QObject):
    """Hängt an einem Fenster und malt das Glas unter dessen Fläche."""

    def __init__(self, ctx, window: QWidget, surface: QWidget, theme_name: str = ""):
        super().__init__(window)
        self.ctx, self.window, self.surface, self.theme_name = ctx, window, surface, theme_name
        self.behind: Behind | None = None
        self.base: QPixmap | None = None
        self._base_key = None
        self._buttons: dict[QAbstractButton, _Button] = {}
        self._stepped = 0.0
        self.live: _Live | None = None
        self._posted = False
        self._unseen = False  # ein Live-Bild wartet aufs Malen
        self._front: QImage | None = None  # Texte und Symbole über dem Glas, solange sich dort nichts ändert
        self._only_front = False
        self._settle = QTimer(self, singleShot=True, interval=SETTLE_MS)
        self._settle.timeout.connect(self.settle)
        self._frames = QTimer(self, interval=FRAME_MS)
        self._frames.setTimerType(Qt.TimerType.PreciseTimer)
        self._frames.timeout.connect(self._step)
        window.installEventFilter(self)
        if surface is not window:
            surface.installEventFilter(self)
        if self.stays():
            _Watch.get().add(self)
        if window.isVisible():
            self.refresh()
        surface.update()

    # --- Zustand ---------------------------------------------------------------------------
    @property
    def mode(self) -> str:
        return "light" if self.ctx.theme.mode == "light" else "dark"

    def stays(self) -> bool:
        """Leisten und Widgets stehen lange da; alles andere geht auf und wieder zu."""
        return self.surface.objectName() in ("Bar", "Desklet")

    def area(self) -> QRectF:
        special = getattr(self.window, "glass_area", None)
        return special() if special is not None else QRectF(self.surface.rect())

    def _global(self, rect: QRectF) -> QRect:
        return rect.toRect().translated(self.surface.mapToGlobal(QPoint(0, 0)))

    def remove(self) -> None:
        for widget in (self.window, self.surface, *self._buttons):
            if shiboken6.isValid(widget):
                widget.removeEventFilter(self)
        _Watch.get().drop(self)
        LiveGlass.get().drop(self)
        self._settle.stop()
        self._frames.stop()
        if shiboken6.isValid(self.surface):
            self.surface.update()
        self.deleteLater()

    # --- Hintergrund -----------------------------------------------------------------------
    def _goes_live(self) -> bool:
        return not LiveGlass.get().broken and self.ctx.config.get("performance.level") != "saver" and self.surface.property("bare") is not True

    def refresh(self, still: bool = False) -> bool:
        """Nimmt neu auf, was hinter dem Fenster liegt. False: gerade nicht möglich, das alte Bild bleibt.
        `still`: auch bei Leisten und Widgets, die ihr Bild sonst gleich live bekommen und dafür nicht selbst rechnen müssen."""
        if not shiboken6.isValid(self.window) or not shiboken6.isValid(self.surface):
            return True
        area = self._global(self.area())
        if self.stays() and not still and self._goes_live():
            if self.behind is None or not self.behind.area.contains(area):
                self.behind = Behind.plain(area, self.window.devicePixelRatioF(), GROUND[self.mode])
                self._forget()
            return True
        screen = self.window.screen()
        taken = None
        if not self.window.testAttribute(Qt.WidgetAttribute.WA_Mapped):  # Windows zeigt es noch nicht
            taken = Behind.take(screen, area)
        else:
            hwnd = int(self.window.winId())
            if self.surface.objectName() == "Desklet" and not self._uncovered(hwnd, area, screen):
                return False
            with win_api.left_out_of_capture(hwnd) as clean:
                if clean:
                    taken = Behind.take(screen, area)
        if taken is not None:
            self.behind = taken
        elif self.behind is None or not self.behind.area.contains(area):
            self.behind = Behind.plain(area, self.window.devicePixelRatioF(), GROUND[self.mode])
        self._forget()
        return True

    @staticmethod
    def _uncovered(hwnd: int, area: QRect, screen) -> bool:
        ratio, frame = screen.devicePixelRatio(), screen.geometry()  # Qt: Ursprung in echten Pixeln, Abstände skaliert
        return win_api.is_uncovered(hwnd, frame.x() + (area.x() - frame.x()) * ratio, frame.y() + (area.y() - frame.y()) * ratio,
                                    area.width() * ratio, area.height() * ratio)

    def _forget(self) -> None:
        self._base_key = None
        for state in self._buttons.values():
            state.key = None
        self.surface.update()
        if self.live is not None:
            self._post_soon()

    def settle(self) -> None:
        """Nach dem letzten Verschieben oder Wachsen: mit dem Bild an der neuen Stelle neu rechnen."""
        if not shiboken6.isValid(self.window) or not shiboken6.isValid(self.surface) or not self.window.isVisible():
            return
        animator = getattr(self.window, "animator", None)
        if animator is not None and animator.running:
            self._settle.start()
            return
        area = self._global(self.area())
        covered = self.behind is not None and self.behind.area.contains(area.intersected(self.window.screen().geometry()))
        if not covered:
            self.refresh()
        self._collect()
        if self.live is None:
            self._render_base()
            for button in list(self._buttons):
                if button.isVisible():
                    self._render_button(button, fresh=True)
            self.surface.update()
        self._post()

    # --- Bewegter Hintergrund --------------------------------------------------------------
    def _job(self) -> Job | None:
        """Alles, was der Glas-Faden wissen muss: wo die Platten liegen und welche Farbe sie haben."""
        area, screen = self.area(), self.window.screen()
        if area.width() < 2 or area.height() < 2 or screen is None:
            return None
        ratio, frame = screen.devicePixelRatio(), screen.geometry()
        base, room = self._global(area), DEPTH + 8
        scene = base.adjusted(-room, -room, room, room).intersected(frame)
        if scene.isEmpty():
            return None

        def pixels(rect: QRect) -> tuple[int, int, int, int]:
            return (round((rect.x() - scene.x()) * ratio), round((rect.y() - scene.y()) * ratio),
                    max(2, round(rect.width() * ratio)), max(2, round(rect.height() * ratio)))
        keys, adapts = [None], [True]
        plates = [Plate(*pixels(base), self.radius(area), DEPTH, INK[self.mode], PANEL, False)]
        for button in self._buttons:
            rect = self._place(button) if shiboken6.isValid(button) and button.isVisibleTo(self.surface) else QRect()
            if rect.width() < 8 or rect.height() < 8:
                continue
            ink, strength = self._face(button)
            keys.append(button)
            adapts.append(ink == INK[self.mode])
            plates.append(Plate(*pixels(self._global(QRectF(rect))), *self._button_form(button, rect), ink, strength, True))
        return Job(int(self.window.winId()), frame.x() + round((scene.x() - frame.x()) * ratio),
                   frame.y() + round((scene.y() - frame.y()) * ratio), round(scene.width() * ratio), round(scene.height() * ratio),
                   ratio, tuple(plates), tuple(keys), tuple(adapts), READABLE[self.mode], MAX_INK, self.stays(),
                   self.surface.objectName() == "Desklet")

    def _post(self) -> None:
        self._posted = False
        if not shiboken6.isValid(self.window) or not shiboken6.isValid(self.surface) or not self.window.isVisible():
            return
        live = LiveGlass.get()
        if not self._goes_live():
            live.drop(self)
            if self.live is not None:
                self.refresh(still=True)
            self._end_live()
            return
        job = self._job()
        if job is not None:
            live.post(self, job, self._still())

    def _post_soon(self) -> None:
        if not self._posted:
            self._posted = True
            QTimer.singleShot(0, self, self._post)

    def _still(self) -> Still | None:
        if self.behind is None or self.stays():
            return None
        if self.behind.still is None:
            area, frame = self.behind.area, self.window.screen().geometry()
            self.behind.still = Still(self.behind.sharp, frame.x() + round((area.x() - frame.x()) * self.behind.ratio),
                                      frame.y() + round((area.y() - frame.y()) * self.behind.ratio))
        return self.behind.still

    def take_live(self, job: Job | None, image: QImage | None, spots) -> None:
        if not shiboken6.isValid(self.surface) or not self.window.isVisible():
            return
        if image is None:
            if self.stays():  # dahinter liegt etwas, das sich nicht live aufnehmen lässt: wenigstens ein Standbild davon
                self.refresh(still=True)
            self._end_live()
            return
        image.setDevicePixelRatio(job.ratio)
        self.live = _Live(job, image, {key: QRect(*spot) for key, spot in zip(job.keys, spots)})
        if not self._show_fast():
            self._unseen = True
            self.surface.update()

    def _show_fast(self) -> bool:
        """Tauscht nur das Glas aus und legt das fertige Bild der Knöpfe und Texte wieder darüber. Über Qt würde bei
        jedem Bild jeder Knopf und jeder Text im Fenster neu gezeichnet, und das kostet ein Vielfaches."""
        begun = time.perf_counter()
        store, handle, spot = self.window.backingStore(), self.window.windowHandle(), self.live.spots[None]
        area, ratio = self.area(), self.live.job.ratio
        if (store is None or handle is None or not handle.isExposed() or store.size() != self.window.size()
                or abs(spot.width() - area.width() * ratio) >= 1.5 or abs(spot.height() - area.height() * ratio) >= 1.5):
            return False
        place = QRect(self.surface.mapTo(self.window, QPoint(0, 0)), self.surface.size())
        if self._front is None:
            self._front = self._draw_front()
        region = QRegion(place)
        store.beginPaint(region)
        painter = QPainter(store.paintDevice())
        try:
            painter.setClipRegion(region)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.fillRect(place, Qt.GlobalColor.transparent)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            painter.translate(place.topLeft())
            self._paint_glass(painter, self.surface.rect())
            painter.drawImage(0, 0, self._front)
        finally:
            painter.end()
            store.endPaint()
        store.flush(region)
        LiveGlass.get().painted(self, (time.perf_counter() - begun) * 1000)
        return True

    def _draw_front(self) -> QImage:
        ratio = self.surface.devicePixelRatioF()
        front = QImage((QSizeF(self.surface.size()) * ratio).toSize(), QImage.Format.Format_ARGB32_Premultiplied)
        front.setDevicePixelRatio(ratio)
        front.fill(Qt.GlobalColor.transparent)
        self._only_front = True
        try:
            self.surface.render(front, QPoint(0, 0), QRegion(), QWidget.RenderFlag.DrawChildren)
        finally:
            self._only_front = False
        return front

    def _end_live(self) -> None:
        if self.live is not None:
            self.live = None
            self._forget()
            self._settle.start()

    def _seen(self, begun: float) -> None:
        LiveGlass.get().painted(self, (time.perf_counter() - begun) * 1000)

    # --- Platten ---------------------------------------------------------------------------
    def _collect(self) -> None:
        """Welche Knöpfe bekommen Glas? In Listen zum Scrollen nicht, dort würden die Platten über den Rand ragen."""
        bar = self.surface.objectName() == "Bar"
        found = [] if isinstance(self.surface, QMenu) else [
            button for button in self.surface.findChildren(QAbstractButton)
            if button.objectName() in GLASS_BUTTONS and (bar or button.objectName() not in BAR_ONLY)
            and button.window() is self.window and not self._scrolls(button)]
        for button in [known for known in self._buttons if known not in found]:
            del self._buttons[button]
            if shiboken6.isValid(button):
                button.removeEventFilter(self)
        for button in found:
            if button not in self._buttons:
                self._buttons[button] = _Button()
                button.installEventFilter(self)

    def _scrolls(self, button: QWidget) -> bool:
        parent = button.parentWidget()
        while parent is not None and parent is not self.surface:
            if isinstance(parent, QAbstractScrollArea):
                return True
            parent = parent.parentWidget()
        return False

    def radius(self, area: QRectF) -> float:
        wanted = 14 if isinstance(self.surface, QMenu) else RADIUS.get(self.surface.objectName(), 28)
        return min(wanted, area.width() / 2, area.height() / 2)

    def _render_base(self) -> None:
        area = self.area()
        if area.width() < 2 or area.height() < 2:
            return
        if self.behind is None:
            self.behind = Behind.plain(self._global(area), self.window.devicePixelRatioF(), GROUND[self.mode])
        rect = self._global(area)
        key = (rect, self.mode)
        if key == self._base_key:
            return
        strength = self.behind.ink_for(rect, PANEL, self.mode)
        self.base = self.behind.plate(rect, self.radius(area), DEPTH, INK[self.mode], strength, False)
        self._base_key = key

    def _face(self, button: QAbstractButton) -> tuple:
        """(Farbe, Deckkraft) je nach Zustand: Wichtiges und Eingeschaltetes ist ein heller Tropfen."""
        over = button.isEnabled() and button.underMouse()
        name = button.objectName()
        if name == "Primary" or name == "QuickTile" and button.isChecked():
            return TEXT[self.mode], BRIGHT_HOVER if over else BRIGHT
        if name == "TaskButton" and button.property("focused"):
            return TEXT[self.mode] if self.mode == "dark" else INK["light"], 0.34 if self.mode == "dark" else BRIGHT
        return INK[self.mode], HOVER if over else BUTTON

    def _place(self, button: QAbstractButton) -> QRect:
        rect = QRect(button.mapTo(self.surface, QPoint(0, 0)), button.size())
        return rect.adjusted(2, 1, -2, -1) if self.surface.objectName() == "Bar" else rect

    @staticmethod
    def _button_form(button: QAbstractButton, rect: QRect) -> tuple[float, float]:
        """Radius und Tiefe"""
        tile = button.objectName() == "QuickTile"
        return min(24.0 if tile else rect.height() / 2, rect.height() / 2, rect.width() / 2), TILE_DEPTH if tile else BUTTON_DEPTH

    def _render_button(self, button: QAbstractButton, fresh: bool = False) -> _Button | None:
        state = self._buttons.get(button)
        rect = self._place(button)
        if state is None or self.behind is None or rect.width() < 8 or rect.height() < 8:
            return None
        ink, strength = self._face(button)
        spot = self._global(QRectF(rect))
        key = (spot, ink, strength)
        if key == state.key:
            return state
        if state.key is not None and not fresh and state.key[1:] == key[1:]:
            self._settle.start()  # bewegt oder gewachsen: vorerst das alte Bild, gleich neu
            return state
        if ink == INK[self.mode]:
            strength = self.behind.ink_for(spot, strength, self.mode)
        state.pixmap = self.behind.plate(spot, *self._button_form(button, rect), ink, strength, True)
        state.key = key
        return state

    # --- Malen -----------------------------------------------------------------------------
    def paint(self, event) -> None:
        if self.surface.property("bare") is True:  # Musik-Widget ohne eigene Fläche
            return
        begun = time.perf_counter()
        painter = QPainter(self.surface)
        self._paint_glass(painter, event.rect())
        painter.end()
        if self._unseen:
            self._unseen = False
            QTimer.singleShot(0, self, lambda: self._seen(begun))  # danach haben auch die Knöpfe und Texte darüber gemalt

    def _paint_glass(self, painter: QPainter, part: QRect) -> None:
        self._paint_base(painter)
        room = SHADOW_ROOM
        for button in self._buttons:
            if not shiboken6.isValid(button) or not button.isVisibleTo(self.surface):
                continue
            rect = QRectF(self._place(button))
            if not part.intersects(rect.adjusted(-room, -room, room, room).toAlignedRect()):
                continue
            picture, spot, same = self._button_picture(button, rect)
            if picture is None:
                continue
            state = self._buttons[button]
            painter.save()
            if not button.isEnabled():
                painter.setOpacity(DISABLED)
            painter.translate(rect.center())
            if state.x.value != 1 or state.y.value != 1:
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                painter.scale(state.x.value, state.y.value)
            full = rect.translated(-rect.center()).adjusted(-room, -room, room, room)
            if not same:
                draw_stretched(painter, full, picture, room + rect.height() / 2, spot)
            elif isinstance(picture, QImage):
                painter.drawImage(full.topLeft(), picture, QRectF(spot))
            else:
                painter.drawPixmap(full.topLeft(), picture)
            painter.restore()

    def _paint_base(self, painter: QPainter) -> None:
        area = self.area()
        if self.live is not None:
            spot, ratio = self.live.spots[None], self.live.job.ratio
            if abs(spot.width() - area.width() * ratio) < 1.5 and abs(spot.height() - area.height() * ratio) < 1.5:
                painter.drawImage(area.topLeft(), self.live.image, QRectF(spot))
            else:
                draw_stretched(painter, area, self.live.image, self.radius(area), spot)
                self._settle.start()
            return
        if self.base is None or self._base_key is None:
            self._collect()
            self._render_base()
        if self.base is None:
            return
        if self._base_key and self._base_key[0].size() == area.toRect().size():
            painter.drawPixmap(area.topLeft(), self.base)
        else:
            draw_stretched(painter, area, self.base, self.radius(area))
            self._settle.start()

    def _button_picture(self, button: QAbstractButton, rect: QRectF) -> tuple:
        """(Bild, Platz darin, passt die Größe) für die Platte unter einem Knopf"""
        if self.live is None:
            state = self._render_button(button)
            if state is None or state.pixmap is None:
                return None, None, False
            return state.pixmap, None, state.key[0].size() == rect.toRect().size()
        spot = self.live.spots.get(button)
        if spot is None:
            self._post_soon()  # gerade erst erschienen
            return None, None, False
        plate = self.live.job.plates[self.live.job.keys.index(button)]
        if (plate.ink, plate.strength) != self._face(button):
            self._post_soon()
        ratio = self.live.job.ratio
        same = abs(plate.width - rect.width() * ratio) < 1.5 and abs(plate.height - rect.height() * ratio) < 1.5
        return self.live.image, spot, same

    def _step(self) -> None:
        if not shiboken6.isValid(self.surface):
            self._frames.stop()
            return
        now = time.perf_counter()
        elapsed, self._stepped = (now - self._stepped) * 1000, now
        busy = False
        for button, state in self._buttons.items():
            if state.x.value == state.x.target and state.y.value == state.y.target:
                continue
            moving = [state.x.step(elapsed), state.y.step(elapsed)]
            busy = busy or any(moving)
            if shiboken6.isValid(button):
                self._update_button(button)
        if not busy:
            self._frames.stop()

    def _update_button(self, button: QAbstractButton) -> None:
        room = SHADOW_ROOM + 4
        self.surface.update(self._place(button).adjusted(-room, -room, room, room))

    def _wobble(self, button: QAbstractButton) -> None:
        state = self._buttons.get(button)
        if state is None:
            return
        state.aim(button)
        config = self.ctx.config
        still = (config.get("performance.level") == "saver" or not (config.get("animations") or {}).get("enabled", True)
                 or is_reduced(config.get("animations")))
        if still:
            for spring in (state.x, state.y):
                spring.value, spring.target, spring.speed = 1.0, 1.0, 0.0
        elif not self._frames.isActive():
            self._stepped = time.perf_counter() - FRAME_MS / 1000
            self._frames.start()
        self._update_button(button)

    POINTER = frozenset({QEvent.Type.Enter, QEvent.Type.Leave, QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease})
    LAYOUT = frozenset({QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.LayoutRequest})

    def eventFilter(self, watched, event) -> bool:
        kind = event.type()
        if watched is self.window and kind == QEvent.Type.UpdateRequest:
            self._front = None  # irgendetwas im Fenster malt sich neu
        if watched is self.surface and kind == QEvent.Type.Paint:
            if self._only_front:
                return False
            self._front = None
            try:
                self.paint(event)
            except Exception:  # ein Fehler hier darf kein Fenster unbrauchbar machen
                log.exception("Glas ließ sich nicht malen")
        elif watched is self.window and kind == QEvent.Type.Show:
            self.refresh()
            self._settle.start()
            if self.stays():
                QTimer.singleShot(START_MS, self, self.refresh)  # beim Start steht oft noch die Taskbar von Windows da
        elif watched is self.window and kind == QEvent.Type.Hide:
            LiveGlass.get().drop(self)
            self.live, self._front, self._unseen = None, None, False
            self._base_key = None
        elif kind in self.LAYOUT and (watched is self.window or watched is self.surface):
            self._settle.start()
            if self.live is not None:
                self._post_soon()
        elif kind in self.POINTER and watched in self._buttons:
            QTimer.singleShot(0, self, lambda: shiboken6.isValid(watched) and self._wobble(watched))  # erst danach stimmt isDown()
        return False


class _Watch(QObject):
    """Ein ruhiger Takt für alle Leisten und Widgets: Hat sich das Hintergrundbild geändert, sehen sie neu hin."""
    _instance: "_Watch | None" = None

    @classmethod
    def get(cls) -> "_Watch":
        if cls._instance is None or not shiboken6.isValid(cls._instance):
            cls._instance = cls(QApplication.instance())
        return cls._instance

    def __init__(self, parent):
        super().__init__(parent)
        self.layers: set[GlassLayer] = set()
        self.waiting: set[GlassLayer] = set()
        self._seen = self._stamp()
        self._timer = QTimer(self, interval=WATCH_MS)
        self._timer.timeout.connect(self.look)

    def add(self, layer: GlassLayer) -> None:
        self.layers.add(layer)
        self._timer.start()
        layer.destroyed.connect(lambda _=None, gone=layer: self.drop(gone))

    def drop(self, layer: GlassLayer) -> None:
        self.layers.discard(layer)
        self.waiting.discard(layer)
        if not self.layers and shiboken6.isValid(self._timer):
            self._timer.stop()

    @staticmethod
    def _stamp() -> float:
        try:
            return (Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Themes/TranscodedWallpaper").stat().st_mtime
        except OSError:
            return 0.0

    def look(self) -> None:
        stamp = self._stamp()
        if stamp != self._seen:
            self._seen = stamp
            self.waiting |= self.layers
        for layer in list(self.waiting):
            if not shiboken6.isValid(layer) or layer.window.isVisible() and (layer.live is not None or layer.refresh()):
                self.waiting.discard(layer)


def _attach(ctx, window: QWidget, surface: QWidget, wanted: bool, theme_name: str) -> None:
    layer = getattr(window, "_glass", None)
    if layer is not None and (not wanted or not shiboken6.isValid(layer) or layer.surface is not surface):
        if shiboken6.isValid(layer):
            layer.remove()
        layer = window._glass = None
    if wanted and layer is None:
        window._glass = GlassLayer(ctx, window, surface, theme_name)
    elif layer is not None:
        layer._forget()  # Hell und Dunkel


def sync(window: QWidget) -> None:
    """Nach jedem Stilwechsel: Glas anhängen, erneuern oder abnehmen."""
    if not window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground) or type(window).__name__ in OWN_LOOK:
        return
    surface = next((child for name in SURFACES if (child := window.findChild(QWidget, name)) is not None), None)
    if surface is not None:
        _attach(window.ctx, window, surface, window.meta().get("glass") == "1", window.theme_name)


def sync_menu(ctx, menu: QMenu, wanted: bool) -> None:
    _attach(ctx, menu, menu, wanted, "")


def look_now(window: QWidget) -> None:
    """Das Fenster kam gerade nach vorn; was hinter seinem Glas liegt, ist jetzt etwas anderes."""
    if getattr(window, "_glass", None) is not None:
        LiveGlass.get().look_now()
