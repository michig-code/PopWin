"""Termine aus dem Windows-Kalender (Kalender-App, Outlook-Konten in Windows), nur lesend. Nichts verlässt den PC.

Windows fragt beim ersten Zugriff nach der Erlaubnis. Wird sie verweigert oder fehlt die Schnittstelle, bleibt die
Liste leer und der Kalender zeigt nur Tage und Feiertage."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from PySide6.QtCore import QThread, Signal

log = logging.getLogger(__name__)
MAX_APPOINTMENTS = 300
TIMEOUT = 8.0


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
