"""Leisten-Designer für die Einstellungen: eine kleine Leiste wie in echt. Klick schaltet ein Symbol an oder aus,
Ziehen ändert die Reihenfolge, alles gleitet weich an seinen Platz. Wie der Uhr-Platz-Wähler, nur für die Symbole."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QApplication, QWidget

SLOT = 40  # Breite eines Symbols in der Vorschau
GLIDE_MS = 160


@dataclass
class Item:
    key: str
    label: str
    glyph: str
    on: bool
    fixed: bool = False  # nicht abschaltbar (z. B. die App-Icons der Taskbar)
    wide: int = 1  # so viele Plätze breit


class BarDesigner(QWidget):
    toggled = Signal(str, bool)
    reordered = Signal(list)

    def __init__(self, items: list[Item], dark: bool = True, accent: str = "#8B5CF6"):
        super().__init__()
        self.items = items
        self.dark = dark
        self.accent = QColor(accent)
        self.setMouseTracking(True)
        self.setMinimumHeight(96)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._press: tuple[str, QPointF] | None = None
        self._drag = ""
        self._drag_x = 0.0
        self._hover = ""
        self._shown_x: dict[str, float] = {}  # aktuell gezeichnete Position, gleitet zur Zielposition
        self._from: dict[str, float] = {}
        self.glide = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=GLIDE_MS)
        self.glide.valueChanged.connect(self._step)
        self._targets()
        self._shown_x = dict(self._target)

    # --- Geometrie -----------------------------------------------------------
    def bar_rect(self) -> QRectF:
        width = sum(item.wide for item in self.items) * SLOT + 24
        left = max(8.0, (self.width() - width) / 2)
        return QRectF(left, 18, min(width, self.width() - 16), 44)

    def _targets(self) -> None:
        bar = self.bar_rect()
        x = bar.left() + 12
        self._target = {}
        for item in self.items:
            self._target[item.key] = x
            x += item.wide * SLOT

    def item_at(self, x: float) -> str:
        for item in self.items:
            left = self._shown_x.get(item.key, 0)
            if left <= x < left + item.wide * SLOT:
                return item.key
        return ""

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._targets()
        self._shown_x = dict(self._target)

    def _animate(self) -> None:
        self._targets()
        self._from = dict(self._shown_x)
        self.glide.stop()
        self.glide.start()

    def _step(self, value) -> None:
        value = float(value)
        for key, target in self._target.items():
            if key == self._drag:
                continue
            start = self._from.get(key, target)
            self._shown_x[key] = start + (target - start) * (1 - (1 - value) ** 3)
        self.update()

    # --- Maus ----------------------------------------------------------------
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            key = self.item_at(event.position().x())
            if key:
                self._press = (key, event.position())

    def mouseMoveEvent(self, event) -> None:
        point = event.position()
        if self._press and not self._drag and (point - self._press[1]).manhattanLength() >= QApplication.startDragDistance():
            self._drag = self._press[0]
            self._grab = point.x() - self._shown_x[self._drag]
        if self._drag:
            self._drag_x = point.x() - self._grab
            self._shown_x[self._drag] = self._drag_x
            self._move_dragged()
            self.update()
            return
        hover = self.item_at(point.x()) if self.bar_rect().contains(point) else ""
        if hover != self._hover:
            self._hover = hover
            label = next((item.label for item in self.items if item.key == hover), "")
            self.setToolTip(label)
            self.update()

    def _move_dragged(self) -> None:
        dragged = next(item for item in self.items if item.key == self._drag)
        center = self._drag_x + dragged.wide * SLOT / 2
        others = [item for item in self.items if item.key != self._drag]
        index = sum(self._target[item.key] + item.wide * SLOT / 2 < center for item in others)
        order = others[:index] + [dragged] + others[index:]
        if [item.key for item in order] != [item.key for item in self.items]:
            self.items = order
            self._animate()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._drag:
            self._drag = ""
            self._animate()
            self.reordered.emit([item.key for item in self.items])
        elif self._press:
            item = next((item for item in self.items if item.key == self._press[0]), None)
            if item is not None and not item.fixed:
                item.on = not item.on
                self.toggled.emit(item.key, item.on)
                self.update()
        self._press = None

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._hover = ""
        self.update()

    # --- Zeichnen -----------------------------------------------------------
    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink = QColor(255, 255, 255) if self.dark else QColor(20, 23, 29)
        bar = self.bar_rect()
        painter.setPen(QPen(QColor(ink.red(), ink.green(), ink.blue(), 40), 1))
        painter.setBrush(QColor(ink.red(), ink.green(), ink.blue(), 18))
        painter.drawRoundedRect(bar, 14, 14)
        font = QFont("Segoe Fluent Icons")
        font.setPixelSize(17)
        for item in sorted(self.items, key=lambda i: i.key == self._drag):  # das gezogene obenauf
            x = self._shown_x.get(item.key, 0)
            cell = QRectF(x + 3, bar.top() + 5, item.wide * SLOT - 6, bar.height() - 10)
            lifted = item.key == self._drag
            if lifted:
                cell.translate(0, -6)
            if item.key == self._hover or lifted:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(ink.red(), ink.green(), ink.blue(), 36))
                painter.drawRoundedRect(cell, 9, 9)
            if lifted:
                painter.setPen(QPen(self.accent, 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(cell, 9, 9)
            painter.setPen(QColor(ink.red(), ink.green(), ink.blue(), 235 if item.on else 70))
            if item.wide > 1:  # Platzhalter für mehrere App-Icons
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(ink.red(), ink.green(), ink.blue(), 120))
                for number in range(item.wide):
                    painter.drawRoundedRect(QRectF(cell.left() + number * SLOT + 8, cell.top() + 7, SLOT - 22, cell.height() - 14), 5, 5)
            else:
                painter.setFont(font)
                painter.drawText(cell, Qt.AlignmentFlag.AlignCenter, item.glyph)
            if not item.on:  # durchgestrichen: ausgeschaltet
                painter.setPen(QPen(QColor(229, 72, 77, 200), 2))
                painter.drawLine(QPointF(cell.left() + 9, cell.bottom() - 8), QPointF(cell.right() - 9, cell.top() + 8))
        painter.setPen(QColor(ink.red(), ink.green(), ink.blue(), 140))
        small = QFont(self.font())
        small.setPixelSize(11)
        painter.setFont(small)
        painter.drawText(QRectF(0, bar.bottom() + 8, self.width(), 18), Qt.AlignmentFlag.AlignCenter,
                         "Klick: an/aus  ·  Ziehen: Reihenfolge")


ZONE_NAMES = {"left": "Links", "center": "Mitte", "right": "Rechts"}
ROW_HEIGHT = 46
ROW_GAP = 8
LABEL_WIDTH = 64


class ZoneDesigner(QWidget):
    """Die Topbar in drei Reihen: links, Mitte, rechts. Klick schaltet ein Modul an oder aus, Ziehen ordnet es um,
    auch in eine andere Reihe. Alles gleitet weich an seinen Platz, wie im Leisten-Designer darüber."""
    toggled = Signal(str, bool)
    rearranged = Signal(dict)

    def __init__(self, zones: dict[str, list[Item]], dark: bool = True, accent: str = "#8B5CF6"):
        super().__init__()
        self.zones = {zone: list(zones.get(zone, [])) for zone in ZONE_NAMES}
        self.dark = dark
        self.accent = QColor(accent)
        self.setMouseTracking(True)
        self.setMinimumHeight(len(ZONE_NAMES) * (ROW_HEIGHT + ROW_GAP) + 34)
        self.setMinimumWidth(360)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._press: tuple[str, QPointF] | None = None
        self._drag = ""
        self._grab = QPointF()
        self._hover = ""
        self._target: dict[str, QPointF] = {}
        self._shown: dict[str, QPointF] = {}
        self._from: dict[str, QPointF] = {}
        self.glide = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=GLIDE_MS)
        self.glide.valueChanged.connect(self._step)
        self._targets()
        self._shown = dict(self._target)

    @property
    def items(self) -> list[Item]:
        return [item for zone in ZONE_NAMES for item in self.zones[zone]]

    def keys(self) -> dict[str, list[str]]:
        return {zone: [item.key for item in items] for zone, items in self.zones.items()}

    # --- Geometrie -----------------------------------------------------------
    def row_rect(self, zone: str) -> QRectF:
        index = list(ZONE_NAMES).index(zone)
        return QRectF(LABEL_WIDTH, 6 + index * (ROW_HEIGHT + ROW_GAP), max(40.0, self.width() - LABEL_WIDTH - 8), ROW_HEIGHT)

    def slot(self) -> float:
        """So breit ist ein Modul; bei vielen Modulen in einer Reihe werden alle etwas schmaler."""
        most = max([sum(item.wide for item in items) for items in self.zones.values()] + [1])
        return max(24.0, min(float(SLOT), (self.row_rect("left").width() - 24) / most))

    def zone_at(self, y: float) -> str:
        return min(ZONE_NAMES, key=lambda zone: abs(self.row_rect(zone).center().y() - y))

    def _targets(self) -> None:
        slot = self.slot()
        self._target = {}
        for zone, items in self.zones.items():
            row = self.row_rect(zone)
            width = sum(item.wide for item in items) * slot
            x = {"left": row.left() + 12, "center": row.center().x() - width / 2, "right": row.right() - 12 - width}[zone]
            for item in items:
                self._target[item.key] = QPointF(x, row.top())
                x += item.wide * slot

    def item_at(self, point: QPointF) -> str:
        slot = self.slot()
        for item in self.items:
            corner = self._shown.get(item.key)
            if corner is not None and QRectF(corner.x(), corner.y(), item.wide * slot, ROW_HEIGHT).contains(point):
                return item.key
        return ""

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._targets()
        self._shown = dict(self._target)

    def _animate(self) -> None:
        self._targets()
        self._from = dict(self._shown)
        self.glide.stop()
        self.glide.start()

    def _step(self, value) -> None:
        ease = 1 - (1 - float(value)) ** 3
        for key, target in self._target.items():
            if key == self._drag:
                continue
            start = self._from.get(key, target)
            self._shown[key] = start + (target - start) * ease
        self.update()

    # --- Maus ----------------------------------------------------------------
    def _find(self, key: str) -> tuple[str, Item]:
        return next((zone, item) for zone, items in self.zones.items() for item in items if item.key == key)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            key = self.item_at(event.position())
            if key:
                self._press = (key, event.position())

    def mouseMoveEvent(self, event) -> None:
        point = event.position()
        if self._press and not self._drag and (point - self._press[1]).manhattanLength() >= QApplication.startDragDistance():
            self._drag = self._press[0]
            self._grab = point - self._shown[self._drag]
        if self._drag:
            self._shown[self._drag] = point - self._grab
            self._move_dragged(point)
            self.update()
            return
        hover = self.item_at(point)
        if hover != self._hover:
            self._hover = hover
            self.setToolTip(next((item.label for item in self.items if item.key == hover), ""))
            self.update()

    def _move_dragged(self, point: QPointF) -> None:
        zone, dragged = self._find(self._drag)
        # die Uhr der Mitte bleibt in der Mitte, sie lässt sich dort nur umstellen
        target = "center" if dragged.fixed else self.zone_at(point.y())
        slot = self.slot()
        center = self._shown[self._drag].x() + dragged.wide * slot / 2
        others = [item for item in self.zones[target] if item.key != self._drag]
        index = sum(self._target[item.key].x() + item.wide * slot / 2 < center for item in others)
        zones = {name: [item for item in items if item.key != self._drag] for name, items in self.zones.items()}
        zones[target] = others[:index] + [dragged] + others[index:]
        if self.keys() != {name: [item.key for item in items] for name, items in zones.items()}:
            self.zones = zones
            self._animate()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._drag:
            self._drag = ""
            self._animate()
            self.rearranged.emit(self.keys())
        elif self._press:
            found = next((item for item in self.items if item.key == self._press[0]), None)
            if found is not None and not found.fixed:
                found.on = not found.on
                self.toggled.emit(found.key, found.on)
                self.update()
        self._press = None

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._hover = ""
        self.update()

    # --- Zeichnen -----------------------------------------------------------
    def paintEvent(self, _event) -> None:
        from core.i18n import translate
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink = QColor(255, 255, 255) if self.dark else QColor(20, 23, 29)
        small = QFont(self.font())
        small.setPixelSize(11)
        target_zone = self.zone_at(self._shown[self._drag].y() + ROW_HEIGHT / 2) if self._drag else ""
        for zone, name in ZONE_NAMES.items():
            row = self.row_rect(zone)
            lit = zone == target_zone
            painter.setPen(QPen(self.accent if lit else QColor(ink.red(), ink.green(), ink.blue(), 40), 2 if lit else 1))
            painter.setBrush(QColor(ink.red(), ink.green(), ink.blue(), 18))
            painter.drawRoundedRect(row, 14, 14)
            painter.setFont(small)
            painter.setPen(QColor(ink.red(), ink.green(), ink.blue(), 160))
            painter.drawText(QRectF(0, row.top(), LABEL_WIDTH - 8, row.height()),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, translate(name))
            if not self.zones[zone]:
                painter.setPen(QColor(ink.red(), ink.green(), ink.blue(), 70))
                painter.drawText(row, Qt.AlignmentFlag.AlignCenter, translate("Hierher ziehen"))
        font = QFont("Segoe Fluent Icons")
        font.setPixelSize(17)
        slot = self.slot()
        for item in sorted(self.items, key=lambda i: i.key == self._drag):  # das gezogene obenauf
            corner = self._shown.get(item.key, QPointF())
            cell = QRectF(corner.x() + 3, corner.y() + 5, item.wide * slot - 6, ROW_HEIGHT - 10)
            lifted = item.key == self._drag
            if lifted:
                cell.translate(0, -4)
            if item.key == self._hover or lifted:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(ink.red(), ink.green(), ink.blue(), 36))
                painter.drawRoundedRect(cell, 9, 9)
            if lifted:
                painter.setPen(QPen(self.accent, 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(cell, 9, 9)
            painter.setPen(QColor(ink.red(), ink.green(), ink.blue(), 235 if item.on else 70))
            painter.setFont(font)
            painter.drawText(cell, Qt.AlignmentFlag.AlignCenter, item.glyph)
            if not item.on:  # durchgestrichen: ausgeschaltet
                painter.setPen(QPen(QColor(229, 72, 77, 200), 2))
                painter.drawLine(QPointF(cell.left() + 7, cell.bottom() - 7), QPointF(cell.right() - 7, cell.top() + 7))
        painter.setPen(QColor(ink.red(), ink.green(), ink.blue(), 140))
        painter.setFont(small)
        bottom = self.row_rect("right").bottom()
        painter.drawText(QRectF(0, bottom + 8, self.width(), 18), Qt.AlignmentFlag.AlignCenter,
                         translate("Klick: an/aus  ·  Ziehen: Reihenfolge und Bereich"))
