"""Termine aus dem Windows-Kalender (Kalender-App, Outlook-Konten in Windows). Nichts verlässt den PC.

PopWin liest nur. Neue Termine legt Windows selbst an: zuerst über seinen Termindialog, und wo Windows den einer
Desktop-App verweigert, über eine kleine .ics-Datei, die die Kalender-App zum Speichern anbietet.
Windows fragt beim ersten Zugriff nach der Erlaubnis. Wird sie verweigert oder fehlt die Schnittstelle, bleibt die
Liste leer und der Kalender zeigt nur Tage und Feiertage."""
from __future__ import annotations

import asyncio
import logging
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from datetime import date, datetime, time, timedelta

from PySide6.QtCore import QThread, Signal

log = logging.getLogger(__name__)
MAX_APPOINTMENTS = 300
TIMEOUT = 8.0
DIALOG_TIMEOUT = 600.0  # so lange darf der Windows-Termindialog offen sein
CALENDAR_APP = "outlookcal:"  # öffnet die Kalender-App von Windows (Kalender bzw. neues Outlook)


@dataclass(frozen=True)
class Appointment:
    start: datetime  # lokale Zeit
    end: datetime
    subject: str
    location: str = ""
    all_day: bool = False

    def label(self, all_day: str = "Ganztägig", untitled: str = "(ohne Titel)") -> str:
        """„09:30–10:00  Besprechung“ oder „Ganztägig  Urlaub“; die Wörter kommen übersetzt vom Aufrufer."""
        when = all_day if self.all_day else f"{self.start:%H:%M}–{self.end:%H:%M}"
        return f"{when}  {self.subject or untitled}"


def by_day(appointments: list[Appointment], first: date, last: date) -> dict[date, list[Appointment]]:
    """Termine je Tag zwischen `first` und `last`; mehrtägige stehen an jedem ihrer Tage. Ganztägige zuerst."""
    days: dict[date, list[Appointment]] = {}
    for item in appointments:
        start = item.start.date()
        # Ein Termin bis genau Mitternacht gehört nicht mehr zum nächsten Tag.
        end = (item.end - timedelta(microseconds=1)).date() if item.end > item.start else start
        day = max(start, first)
        while day <= min(end, last):
            days.setdefault(day, []).append(item)
            day += timedelta(days=1)
    for items in days.values():
        items.sort(key=lambda item: (not item.all_day, item.start, item.subject.lower()))
    return days


async def _read(first: date, last: date) -> list[Appointment]:
    from winsdk.windows.applicationmodel.appointments import (
        AppointmentManager, AppointmentStoreAccessType, FindAppointmentsOptions)
    store = await AppointmentManager.request_store_async(AppointmentStoreAccessType.ALL_CALENDARS_READ_ONLY)
    options = FindAppointmentsOptions()
    options.max_count = MAX_APPOINTMENTS
    start = datetime.combine(first, time.min).astimezone()
    span = datetime.combine(last + timedelta(days=1), time.min).astimezone() - start
    found = await store.find_appointments_async(start, span, options)
    result = []
    for item in found:
        begin = item.start_time.astimezone()  # Windows liefert UTC
        result.append(Appointment(begin.replace(tzinfo=None), (begin + item.duration).replace(tzinfo=None),
                                  item.subject or "", item.location or "", bool(item.all_day)))
    return result


class AppointmentLoader(QThread):
    """Liest die Termine eines Zeitraums im Hintergrund. `loaded(dict, str)`: Termine je Tag und ein Fehlertext."""
    loaded = Signal(object, str)

    def __init__(self, first: date, last: date, parent=None):
        super().__init__(parent)
        self.first = first
        self.last = last

    def run(self) -> None:
        try:
            items = asyncio.run(asyncio.wait_for(_read(self.first, self.last), TIMEOUT))
            self.loaded.emit(by_day(items, self.first, self.last), "")
        except Exception as exc:  # keine Erlaubnis, keine Schnittstelle, Zeitüberschreitung
            log.info("Kalender-Termine nicht lesbar: %r", exc)
            self.loaded.emit({}, str(exc) or type(exc).__name__)


# --- Neuer Termin ----------------------------------------------------------------------
def ics_text(day: date, stamp: datetime | None = None) -> str:
    """Ganztägiger Termin am `day` als iCalendar-Text, ohne Titel; Titel und Uhrzeit trägt man in der App ein."""
    stamp = stamp or datetime.utcnow()
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//PopWin//Kalender//DE", "BEGIN:VEVENT",
             f"UID:{uuid.uuid4()}@popwin", f"DTSTAMP:{stamp:%Y%m%dT%H%M%SZ}", f"DTSTART;VALUE=DATE:{day:%Y%m%d}",
             f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}", "SUMMARY:", "END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(lines) + "\r\n"


def write_ics(day: date, folder: Path | None = None) -> Path:
    path = Path(folder or tempfile.gettempdir()) / f"PopWin Termin {day:%Y-%m-%d}.ics"
    path.write_text(ics_text(day), encoding="utf-8", newline="")
    return path


async def _show_add(day: date) -> str:
    """Windows-Termindialog mit einem ganztägigen Termin am `day`; liefert die Kennung oder leer bei Abbruch."""
    from winsdk.windows.applicationmodel.appointments import Appointment as WinAppointment, AppointmentManager
    from winsdk.windows.foundation import Rect
    item = WinAppointment()
    item.start_time = datetime.combine(day, time.min).astimezone()
    item.duration = timedelta(days=1)
    item.all_day = True
    return await AppointmentManager.show_add_appointment_async(item, Rect(0, 0, 0, 0))


class AppointmentAdder(QThread):
    """Neuer Termin am `day`. `finished_with(str)`: „dialog“ (Windows-Dialog lief), sonst der Pfad einer .ics-Datei,
    die der Aufrufer öffnet, weil Windows den Dialog einer Desktop-App nicht erlaubt hat."""
    finished_with = Signal(str)

    def __init__(self, day: date, parent=None):
        super().__init__(parent)
        self.day = day

    def run(self) -> None:
        try:
            asyncio.run(asyncio.wait_for(_show_add(self.day), DIALOG_TIMEOUT))
            self.finished_with.emit("dialog")
            return
        except Exception as exc:  # Desktop-Apps ohne Fenster-Kennung bekommen den Dialog oft nicht
            log.info("Windows-Termindialog nicht verfügbar, nehme .ics: %r", exc)
        try:
            self.finished_with.emit(str(write_ics(self.day)))
        except OSError as exc:
            log.warning("Termin-Datei nicht anlegbar: %s", exc)
            self.finished_with.emit("")
