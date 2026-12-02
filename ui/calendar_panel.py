"""Kalender beim Klick auf die Uhr: Monatsansicht mit Kalenderwoche, Feiertagen und Terminen aus Windows."""
from __future__ import annotations

from datetime import date

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QLocale, QPoint, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QPainter, QPixmap, QRegion
from PySide6.QtWidgets import (
    QButtonGroup, QGraphicsOpacityEffect, QGridLayout, QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget,
)

from core import i18n
from core import win_api
from core.calendar_events import CALENDAR_APP, AppointmentAdder, AppointmentLoader
from core.holidays import holidays, iso_week, month_grid
from ui.animation import duration_of
from ui.base import G, IconButton, PopupPanel, set_prop, themed_menu

MAX_ROWS = 6  # so viele Termine stehen unter dem Kalender, der Rest als „… und N weitere“
WEEK_WIDTH = 28  # Spalte mit der Kalenderwoche
DAY_SIZE = (38, 34)
WHEEL_STEP = 120  # ein Raster des Mausrads blättert einen Monat; Touchpads liefern kleinere Schritte, die sich sammeln


def shift_month(year: int, month: int, step: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + step
    return index // 12, index % 12 + 1


def wheel_months(collected: int, delta: int) -> tuple[int, int]:
    """Gesammelte Raddrehung plus `delta` → (zu blätternde Monate, Rest). Nach unten drehen blättert vorwärts."""
    total = collected + delta
    months = -int(total / WHEEL_STEP)  # Richtung Null runden, der Rest bleibt für den nächsten Dreh
    return months, total + months * WHEEL_STEP


def snap(widget: QWidget) -> QPixmap:
    """Bild der Monatsansicht auf durchsichtigem Grund, ohne den Hintergrund des Panels."""
    ratio = widget.devicePixelRatioF()
    pixmap = QPixmap(max(1, round(widget.width() * ratio)), max(1, round(widget.height() * ratio)))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    widget.render(pixmap, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
    return pixmap


class MonthSlide(QWidget):
    """Der alte Monat gleitet hinaus, der neue von der anderen Seite herein, wie beim Scrollen."""

    def __init__(self, host: QWidget, old: QPixmap, new: QPixmap, forward: bool):
        super().__init__(host.parentWidget())
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.old, self.new, self.forward = old, new, forward
        self.progress = 0.0
        self.setGeometry(host.geometry())
        self.raise_()
        self.show()

    def set_progress(self, value: float) -> None:
        self.progress = value
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setClipRect(self.rect())
        height = self.height()
        direction = -1 if self.forward else 1  # vorwärts: der alte Monat geht nach oben, der neue kommt von unten
        shift = round(direction * height * self.progress)
        painter.setOpacity(1.0 - self.progress * 0.6)
        painter.drawPixmap(QRectF(0, shift, self.width(), height), self.old, QRectF(self.old.rect()))
        painter.setOpacity(0.4 + self.progress * 0.6)
        painter.drawPixmap(QRectF(0, shift - direction * height, self.width(), height), self.new, QRectF(self.new.rect()))
        painter.end()


class EventLabel(QLabel):
    """Ein Termin in der Liste unter dem Kalender; ein Klick öffnet die Kalender-App von Windows."""

    def __init__(self, text: str, opened):
        super().__init__(text, objectName="CalEvent", wordWrap=True)
        self._opened = opened
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(i18n.translate("In der Kalender-App öffnen"))

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self._opened()
        super().mouseReleaseEvent(event)


class CalendarPanel(PopupPanel):
    """Klappt mittig an der Uhr auf, die man angeklickt hat. Termine werden pro angezeigtem Monat einmal gelesen.
    Mausrad und Touchpad blättern weich durch die Monate."""
    UNDER_ANCHOR = True

    def __init__(self, ctx):
        super().__init__(ctx)
        self.setFixedWidth(340)
        today = date.today()
        self.year, self.month = today.year, today.month
        self.selected = today
        self.appointments: dict = {}
        self._loaded_for: tuple[int, int] | None = None
        self._loader: AppointmentLoader | None = None

        head = QHBoxLayout()
        self.title = QLabel(objectName="PanelTitle")
        back = IconButton(G.PREV, "Voriger Monat")
        back.clicked.connect(lambda: self.turn(-1))
        now = IconButton(G.CALENDAR, "Heute")
        now.clicked.connect(self.show_today)
        forward = IconButton(G.NEXT, "Nächster Monat")
        forward.clicked.connect(lambda: self.turn(1))
        head.addWidget(self.title, 1)
        head.addWidget(back)
        head.addWidget(now)
        head.addWidget(forward)
        self.body.addLayout(head)

        header = QGridLayout()  # Wochentage stehen fest, nur die Tage gleiten beim Blättern
        header.setSpacing(2)
        self.month_view = QWidget(self.panel)  # eigenes Widget, damit es beim Blättern als Ganzes gleiten kann
        self.grid = QGridLayout(self.month_view)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(2)
        self._wheel = 0
        self._slide: MonthSlide | None = None
        self._slide_animation: QVariantAnimation | None = None
        locale = QLocale()
        week_label = QLabel("KW", objectName="Muted", alignment=Qt.AlignmentFlag.AlignCenter)
        week_label.setFixedWidth(WEEK_WIDTH)
        header.addWidget(week_label, 0, 0)
        for column in range(7):
            name = locale.dayName(column + 1, QLocale.FormatType.ShortFormat)  # Qt zählt ab Montag = 1
            label = QLabel(name, objectName="Muted", alignment=Qt.AlignmentFlag.AlignCenter)
            label.setFixedWidth(DAY_SIZE[0])  # gleiche Spalten wie die Tage darunter
            header.addWidget(label, 0, column + 1)
        self.body.addLayout(header)
        self.weeks: list[QLabel] = []
        self.cells: list[QToolButton] = []
        group = QButtonGroup(self)
        group.setExclusive(False)  # die Markierung setzt _mark; exklusiv hielte die Gruppe sonst den alten Platz fest
        for row in range(6):
            week = QLabel(objectName="CalWeek", alignment=Qt.AlignmentFlag.AlignCenter)
            week.setFixedWidth(WEEK_WIDTH)
            self.grid.addWidget(week, row + 1, 0)
            self.weeks.append(week)
            for column in range(7):
                cell = QToolButton(self.month_view, objectName="CalDay")
                cell.setCheckable(True)
                cell.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                cell.setFixedSize(*DAY_SIZE)
                cell.clicked.connect(lambda _checked=False, index=len(self.cells): self._pick(index))
                cell.installEventFilter(self)  # Doppelklick legt einen Termin an
                cell.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                cell.customContextMenuRequested.connect(lambda _pos, index=len(self.cells): self._day_menu(index))
                group.addButton(cell)
                self.grid.addWidget(cell, row + 1, column + 1)
                self.cells.append(cell)
        self.body.addWidget(self.month_view)

        self.day_title = QLabel(objectName="Heading")
        self.body.addWidget(self.day_title)
        self.list = QVBoxLayout()
        self.list.setSpacing(3)
        self.body.addLayout(self.list)
        self.note = QLabel(objectName="Muted", wordWrap=True)
        self.body.addWidget(self.note)
        self._days: list[date] = []
        self._adder: AppointmentAdder | None = None

    # --- Bedienung -------------------------------------------------------------
    def toggle_at(self, anchor: QWidget, prepare=None) -> None:
        if not (self.isVisible() and not self.animator.closing):
            self.show_today(load=False)
        super().toggle_at(anchor, prepare)
        if self.isVisible():
            self._load()

    def turn(self, step: int) -> None:
        if not step:
            return
        self._end_slide()
        animate = self.isVisible() and duration_of(self.ctx.config) > 0
        old = snap(self.month_view) if animate else None
        self.year, self.month = shift_month(self.year, self.month, step)
        self._fill()
        self._load()
        if old is not None:
            self._start_slide(old, step > 0)

    def wheelEvent(self, event) -> None:
        """Mausrad oder Touchpad: weich durch die Monate blättern."""
        delta = event.angleDelta().y() or event.pixelDelta().y()
        months, self._wheel = wheel_months(self._wheel, delta)
        for _ in range(abs(months)):  # schnell gedreht: jeder Monat einzeln, die laufende Bewegung wird abgeschlossen
            self.turn(1 if months > 0 else -1)
        event.accept()

    def _start_slide(self, old: QPixmap, forward: bool) -> None:
        self.layout().activate()
        new = snap(self.month_view)
        hidden = QGraphicsOpacityEffect(self.month_view)
        hidden.setOpacity(0.0)  # die echten Tage warten unsichtbar, bis die Bilder angekommen sind
        self.month_view.setGraphicsEffect(hidden)
        self._slide = MonthSlide(self.month_view, old, new, forward)
        animation = self._slide_animation = QVariantAnimation(self)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setDuration(max(140, round(duration_of(self.ctx.config) * 1.1)))
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.valueChanged.connect(lambda value: self._slide.set_progress(float(value)) if self._slide else None)
        animation.finished.connect(self._end_slide)
        animation.start()

    def _end_slide(self) -> None:
        animation, self._slide_animation = self._slide_animation, None
        if animation is not None:
            animation.stop()
            animation.deleteLater()
        slide, self._slide = self._slide, None
        if slide is not None:
            slide.hide()
            slide.deleteLater()
        if self.month_view.graphicsEffect() is not None:
            self.month_view.setGraphicsEffect(None)

    def hideEvent(self, event) -> None:
        self._end_slide()
        self._wheel = 0
        super().hideEvent(event)

    def show_today(self, load: bool = True) -> None:
        today = date.today()
        self.year, self.month, self.selected = today.year, today.month, today
        self._fill()
        if load:
            self._load()

    def _pick(self, index: int) -> None:
        self.selected = self._days[index]
        if self.selected.month != self.month:  # Klick auf einen Tag des Nachbarmonats blättert dorthin
            self.year, self.month = self.selected.year, self.selected.month
            self._fill()
            self._load()
        else:
            self._mark()
            self._fill_day()

    # --- Termine anlegen und öffnen ---------------------------------------------------
    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.MouseButtonDblClick and watched in self.cells:
            self.add_appointment(self._days[self.cells.index(watched)])
            return True
        return super().eventFilter(watched, event)

    def _day_menu(self, index: int) -> None:
        day = self._days[index]
        menu = themed_menu(self.ctx, self)
        menu.addAction(i18n.translate("Termin hinzufügen"), lambda: self.add_appointment(day))
        menu.popup(self.cells[index].mapToGlobal(self.cells[index].rect().center()))

    def add_appointment(self, day: date) -> None:
        """Neuer ganztägiger Termin am `day` über Windows: Termindialog oder, wenn Windows ihn verweigert, eine
        .ics-Datei, die die Kalender-App zum Speichern anbietet. Danach liest der Kalender die Termine neu."""
        if self._adder is not None and self._adder.isRunning():
            return
        self.selected = day
        self._mark()
        self._adder = AppointmentAdder(day, self)
        self._adder.finished_with.connect(self._added)
        self._adder.start()

    def _added(self, result: str) -> None:
        if result and result != "dialog":
            win_api.shell_open(result)
        self._loaded_for = None  # beim nächsten Öffnen oder Blättern die Termine neu lesen
        if self.isVisible():
            self._load()

    def _open_calendar_app(self) -> None:
        win_api.shell_open(CALENDAR_APP)
        self.dismiss()

    def _mark(self) -> None:
        for cell, day in zip(self.cells, self._days):
            cell.setChecked(day == self.selected)

    # --- Inhalt ------------------------------------------------------------------
    def _state(self) -> str:
        return self.ctx.config.get("calendar.state", "") or ""

    def _holidays(self) -> dict:
        days = {}
        for year in {self.year - 1, self.year, self.year + 1}:  # die Ränder des Rasters liegen in Nachbarjahren
            days.update(holidays(year, self._state()))
        return days

    def _fill(self) -> None:
        locale = QLocale()
        self.title.setText(f"{locale.standaloneMonthName(self.month, QLocale.FormatType.LongFormat)} {self.year}")
        today = date.today()
        free = self._holidays()
        self._days = [day for week in month_grid(self.year, self.month) for day in week]
        for row in range(6):
            self.weeks[row].setText(str(iso_week(self._days[row * 7])))
        self._mark()
        for cell, day in zip(self.cells, self._days):
            marked = bool(self.appointments.get(day))
            cell.setText(f"{day.day}\n•" if marked else str(day.day))
            hint = i18n.translate("Doppelklick oder Rechtsklick: Termin hinzufügen")
            cell.setToolTip(f"{i18n.translate(free[day])}\n{hint}" if day in free else hint)
            set_prop(cell, "today", day == today)
            set_prop(cell, "other", day.month != self.month)
            set_prop(cell, "holiday", day in free or day.weekday() == 6)
        self._fill_day()

    def _fill_day(self) -> None:
        while self.list.count():
            item = self.list.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        day = self.selected
        locale = QLocale()
        self.day_title.setText(locale.toString(day, QLocale.FormatType.LongFormat))
        rows: list[tuple[str, bool]] = []  # (Text, ist ein Termin aus Windows)
        free = self._holidays()
        if day in free:
            rows.append((i18n.translate(free[day]), False))
        rows += [(item.label(i18n.translate("Ganztägig"), i18n.translate("(ohne Titel)")), True)
                 for item in self.appointments.get(day, [])]
        if not rows:
            rows.append((i18n.translate("Keine Termine"), False))
        for text, appointment in rows[:MAX_ROWS]:
            self.list.addWidget(EventLabel(text, self._open_calendar_app) if appointment
                                else QLabel(text, objectName="CalEvent", wordWrap=True))
        if len(rows) > MAX_ROWS:
            self.list.addWidget(QLabel(i18n.translate("… und {} weitere").replace("{}", str(len(rows) - MAX_ROWS)),
                                       objectName="Muted"))
        self.adjustSize()

    def _load(self) -> None:
        """Termine des angezeigten Rasters lesen, wenn eingeschaltet und noch nicht da."""
        if not self.ctx.config.get("calendar.appointments", True):
            self.appointments = {}
            self.note.setText("")
            return
        if self._loaded_for == (self.year, self.month) or (self._loader is not None and self._loader.isRunning()):
            return
        self._loader = AppointmentLoader(self._days[0], self._days[-1], self)
        wanted = (self.year, self.month)
        self._loader.loaded.connect(lambda days, error: self._loaded(wanted, days, error))
        self._loader.start()

    def _loaded(self, wanted: tuple[int, int], days: dict, error: str) -> None:
        self._loaded_for = wanted if not error else None
        self.appointments = days if wanted == (self.year, self.month) else self.appointments
        self.note.setText(i18n.translate("Termine aus Windows sind nicht verfügbar. Erlaube PopWin den Kalender-Zugriff "
                                         "unter Windows-Einstellungen → Datenschutz → Kalender.") if error else "")
        if wanted == (self.year, self.month):
            self._fill()
        elif self.isVisible():  # inzwischen weitergeblättert: den neuen Monat nachladen
            self._load()


class OpensCalendar(QObject):
    """Macht eine Uhr anklickbar: Ein Linksklick öffnet oder schließt den Kalender an ihr."""

    def __init__(self, ctx, clock: QWidget):
        super().__init__(clock)
        self.ctx = ctx
        self.clock = clock
        clock.installEventFilter(self)
        clock.setCursor(Qt.CursorShape.PointingHandCursor)

    def eventFilter(self, watched, event) -> bool:
        if (event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton
                and watched.rect().contains(event.position().toPoint())
                and self.ctx.config.get("calendar.enabled", True)):
            calendar = getattr(self.ctx, "calendar", None)
            if calendar is not None:
                calendar.toggle_at(self.clock)
                return True
        return False
