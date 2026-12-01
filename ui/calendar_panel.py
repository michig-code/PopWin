"""Kalender beim Klick auf die Uhr: Monatsansicht mit Kalenderwoche, Feiertagen und Terminen aus Windows."""
from __future__ import annotations

from datetime import date

from PySide6.QtCore import QEvent, QObject, QLocale, Qt
from PySide6.QtWidgets import QButtonGroup, QGridLayout, QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget

from core import i18n
from core.calendar_events import AppointmentLoader
from core.holidays import holidays, iso_week, month_grid
from ui.base import G, IconButton, PopupPanel, set_prop

MAX_ROWS = 6  # so viele Termine stehen unter dem Kalender, der Rest als „… und N weitere“


def shift_month(year: int, month: int, step: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + step
    return index // 12, index % 12 + 1


class CalendarPanel(PopupPanel):
    """Klappt an der Uhr auf, die man angeklickt hat. Termine werden pro angezeigtem Monat einmal gelesen."""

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

        self.grid = QGridLayout()
        self.grid.setSpacing(2)
        locale = QLocale()
        week_label = QLabel("KW", objectName="Muted", alignment=Qt.AlignmentFlag.AlignCenter)
        self.grid.addWidget(week_label, 0, 0)
        for column in range(7):
            name = locale.dayName(column + 1, QLocale.FormatType.ShortFormat)  # Qt zählt ab Montag = 1
            self.grid.addWidget(QLabel(name, objectName="Muted", alignment=Qt.AlignmentFlag.AlignCenter), 0, column + 1)
        self.weeks: list[QLabel] = []
        self.cells: list[QToolButton] = []
        group = QButtonGroup(self)
        for row in range(6):
            week = QLabel(objectName="CalWeek", alignment=Qt.AlignmentFlag.AlignCenter)
            self.grid.addWidget(week, row + 1, 0)
            self.weeks.append(week)
            for column in range(7):
                cell = QToolButton(self.panel, objectName="CalDay")
                cell.setCheckable(True)
                cell.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                cell.setFixedSize(38, 34)
                cell.clicked.connect(lambda _checked=False, index=len(self.cells): self._pick(index))
                group.addButton(cell)
                self.grid.addWidget(cell, row + 1, column + 1)
                self.cells.append(cell)
        self.body.addLayout(self.grid)

        self.day_title = QLabel(objectName="Heading")
        self.body.addWidget(self.day_title)
        self.list = QVBoxLayout()
        self.list.setSpacing(3)
        self.body.addLayout(self.list)
        self.note = QLabel(objectName="Muted", wordWrap=True)
        self.body.addWidget(self.note)
        self._days: list[date] = []

    # --- Bedienung -------------------------------------------------------------
    def toggle_at(self, anchor: QWidget, prepare=None) -> None:
        if not (self.isVisible() and not self.animator.closing):
            self.show_today(load=False)
        super().toggle_at(anchor, prepare)
        if self.isVisible():
            self._load()

    def turn(self, step: int) -> None:
        self.year, self.month = shift_month(self.year, self.month, step)
        self._fill()
        self._load()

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
            self._fill_day()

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
        for cell, day in zip(self.cells, self._days):
            marked = bool(self.appointments.get(day))
            cell.setText(f"{day.day}\n•" if marked else str(day.day))
            cell.setChecked(day == self.selected)
            cell.setToolTip(i18n.translate(free[day]) if day in free else "")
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
        rows: list[str] = []
        free = self._holidays()
        if day in free:
            rows.append(i18n.translate(free[day]))
        rows += [item.label(i18n.translate("Ganztägig"), i18n.translate("(ohne Titel)"))
                 for item in self.appointments.get(day, [])]
        if not rows:
            rows.append(i18n.translate("Keine Termine"))
        for text in rows[:MAX_ROWS]:
            self.list.addWidget(QLabel(text, objectName="CalEvent", wordWrap=True))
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
