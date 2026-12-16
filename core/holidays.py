"""Gesetzliche Feiertage in Deutschland, bundesweit und je Bundesland. Reine Rechnung, ohne Internet."""
from __future__ import annotations

from datetime import date, timedelta

# Kürzel -> Name, für die Auswahl in den Einstellungen
STATES = {
    "BW": "Baden-Württemberg", "BY": "Bayern", "BE": "Berlin", "BB": "Brandenburg", "HB": "Bremen", "HH": "Hamburg",
    "HE": "Hessen", "MV": "Mecklenburg-Vorpommern", "NI": "Niedersachsen", "NW": "Nordrhein-Westfalen",
    "RP": "Rheinland-Pfalz", "SL": "Saarland", "SN": "Sachsen", "ST": "Sachsen-Anhalt", "SH": "Schleswig-Holstein",
    "TH": "Thüringen",
}


def easter(year: int) -> date:
    """Ostersonntag nach der Gaußschen Osterformel (gregorianischer Kalender)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741 - so heißt die Größe in der Formel
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return date(year, month, day)


def _repentance_day(year: int) -> date:
    """Buß- und Bettag: der Mittwoch vor dem 23. November."""
    day = date(year, 11, 22)
    return day - timedelta(days=(day.weekday() - 2) % 7)


def holidays(year: int, state: str = "") -> dict[date, str]:
    """Alle gesetzlichen Feiertage des Jahres: bundesweit, dazu die des Bundeslands `state` (Kürzel wie „BY“)."""
    sunday = easter(year)
    days = {
        date(year, 1, 1): "Neujahr",
        sunday - timedelta(days=2): "Karfreitag",
        sunday + timedelta(days=1): "Ostermontag",
        date(year, 5, 1): "Tag der Arbeit",
        sunday + timedelta(days=39): "Christi Himmelfahrt",
        sunday + timedelta(days=50): "Pfingstmontag",
        date(year, 10, 3): "Tag der Deutschen Einheit",
        date(year, 12, 25): "1. Weihnachtstag",
        date(year, 12, 26): "2. Weihnachtstag",
    }
    regional = (
        (("BW", "BY", "ST"), date(year, 1, 6), "Heilige Drei Könige"),
        (("BE",), date(year, 3, 8), "Internationaler Frauentag"),
        (("BB",), sunday, "Ostersonntag"),
        (("BB",), sunday + timedelta(days=49), "Pfingstsonntag"),
        (("BW", "BY", "HE", "NW", "RP", "SL"), sunday + timedelta(days=60), "Fronleichnam"),
        (("SL",), date(year, 8, 15), "Mariä Himmelfahrt"),
        (("TH",), date(year, 9, 20), "Weltkindertag"),
        (("BB", "HB", "HH", "MV", "NI", "SN", "ST", "SH", "TH"), date(year, 10, 31), "Reformationstag"),
        (("BW", "BY", "NW", "RP", "SL"), date(year, 11, 1), "Allerheiligen"),
        (("SN",), _repentance_day(year), "Buß- und Bettag"),
    )
    for states, day, name in regional:
        if state in states:
            days[day] = name
    if state == "MV" and year >= 2023:  # Frauentag erst seit 2023
        days[date(year, 3, 8)] = "Internationaler Frauentag"
    if state == "TH" and year < 2019:  # Weltkindertag erst seit 2019
        days.pop(date(year, 9, 20), None)
    if state == "BE" and year < 2019:  # Frauentag in Berlin erst seit 2019
        days.pop(date(year, 3, 8), None)
    return days


def month_grid(year: int, month: int) -> list[list[date]]:
    """Sechs Wochen ab dem Montag vor dem Ersten: Zeilen für die Monatsansicht, auch mit Tagen der Nachbarmonate."""
    first = date(year, month, 1)
    start = first - timedelta(days=first.weekday())
    return [[start + timedelta(days=week * 7 + day) for day in range(7)] for week in range(6)]


def iso_week(day: date) -> int:
    return day.isocalendar()[1]
