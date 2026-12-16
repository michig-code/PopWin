"""Wetter für die Topbar, von Open-Meteo (open-meteo.com, frei, ohne Key).

An Open-Meteo gehen nur der eingegebene Ortsname (einmal, zum Finden) und danach die Koordinaten. Abgerufen wird im
Hintergrund und höchstens alle 30 Minuten, und nur, solange eine Topbar das Wetter zeigt."""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from PySide6.QtCore import QLocale, QObject, QTimer, Signal

log = logging.getLogger(__name__)

GEOCODE_API = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_API = "https://api.open-meteo.com/v1/forecast"
AGENT = "PopWin (https://github.com/michig-code/PopWin)"
TIMEOUT = 8
EVERY = 30 * 60  # Sekunden zwischen zwei Abrufen
CHECK_MS = 5 * 60 * 1000  # so oft wird nur nachgesehen, ob ein Abruf fällig ist (ohne Netz)
DAYS = 5

# WMO-Wettercode -> (Symbol, Beschreibung). Die Symbole sind normale Unicode-Zeichen, keine Bilder.
CODES = {
    0: ("☀", "Klar"), 1: ("🌤", "Überwiegend klar"), 2: ("⛅", "Teils bewölkt"), 3: ("☁", "Bedeckt"),
    45: ("🌫", "Neblig"), 48: ("🌫", "Nebel mit Reif"),
    51: ("🌦", "Leichter Nieselregen"), 53: ("🌦", "Nieselregen"), 55: ("🌧", "Starker Nieselregen"),
    56: ("🌧", "Gefrierender Nieselregen"), 57: ("🌧", "Gefrierender Nieselregen"),
    61: ("🌦", "Leichter Regen"), 63: ("🌧", "Regen"), 65: ("🌧", "Starker Regen"),
    66: ("🌧", "Gefrierender Regen"), 67: ("🌧", "Gefrierender Regen"),
    71: ("🌨", "Leichter Schneefall"), 73: ("🌨", "Schneefall"), 75: ("❄", "Starker Schneefall"), 77: ("🌨", "Schneegriesel"),
    80: ("🌦", "Regenschauer"), 81: ("🌧", "Regenschauer"), 82: ("🌧", "Heftige Regenschauer"),
    85: ("🌨", "Schneeschauer"), 86: ("🌨", "Heftige Schneeschauer"),
    95: ("⛈", "Gewitter"), 96: ("⛈", "Gewitter mit Hagel"), 99: ("⛈", "Gewitter mit Hagel"),
}
NIGHT = {0: "☾", 1: "☾"}  # klare Nacht: Mond statt Sonne


def describe(code, day: bool = True) -> tuple[str, str]:
    """(Symbol, Beschreibung) zu einem WMO-Code; Unbekanntes wird ein neutrales Fragezeichen."""
    try:
        code = int(code)
    except (TypeError, ValueError):
        return "?", "Unbekannt"
    symbol, text = CODES.get(code, ("?", "Unbekannt"))
    if not day and code in NIGHT:
        symbol = NIGHT[code]
    return symbol, text


def format_temp(value) -> str:
    """„-3°“; ohne Wert ein Strich."""
    if value is None:
        return "–"
    try:
        return f"{round(float(value))}°"
    except (TypeError, ValueError):
        return "–"


def _get(url: str, query: dict, opener) -> dict:
    request = urllib.request.Request(f"{url}?{urllib.parse.urlencode(query)}", headers={"User-Agent": AGENT})
    try:
        with opener(request, timeout=TIMEOUT) as answer:
            data = json.loads(answer.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise OSError(f"Open-Meteo antwortet mit {exc.code}") from exc
    except ValueError as exc:
        raise OSError("Open-Meteo: unlesbare Antwort") from exc
    if not isinstance(data, dict):
        raise OSError("Open-Meteo: unlesbare Antwort")
    return data


def parse_place(data: dict) -> dict | None:
    """Erster Treffer der Ortssuche als {"place", "latitude", "longitude"}; None, wenn es den Ort nicht gibt."""
    results = data.get("results") or []
    if not results or not isinstance(results[0], dict):
        return None
    first = results[0]
    try:
        latitude, longitude = float(first["latitude"]), float(first["longitude"])
    except (KeyError, TypeError, ValueError):
        return None
    parts = [first.get("name") or ""]
    if first.get("country"):
        parts.append(first["country"])
    return {"place": ", ".join(part for part in parts if part), "latitude": latitude, "longitude": longitude}


def find_place(city: str, language: str = "de", opener=urllib.request.urlopen) -> dict | None:
    """Stadtname -> Koordinaten. Netzfehler werfen OSError."""
    city = (city or "").strip()
    if not city:
        return None
    return parse_place(_get(GEOCODE_API, {"name": city, "count": 1, "language": language or "de", "format": "json"}, opener))


def parse_forecast(data: dict) -> dict:
    """Antwort von Open-Meteo -> {"temp", "code", "day", "days": [(Datum, Code, Max, Min), ...]}."""
    current = data.get("current") or {}
    daily = data.get("daily") or {}
    dates = daily.get("time") or []
    codes = daily.get("weather_code") or []
    highs = daily.get("temperature_2m_max") or []
    lows = daily.get("temperature_2m_min") or []
    days = []
    for index, date in enumerate(dates):
        pick = lambda values: values[index] if index < len(values) else None  # noqa: E731
        days.append((str(date), pick(codes), pick(highs), pick(lows)))
    return {"temp": current.get("temperature_2m"), "code": current.get("weather_code"),
            "day": bool(current.get("is_day", 1)), "days": days}


def fetch_forecast(latitude: float, longitude: float, opener=urllib.request.urlopen) -> dict:
    query = {"latitude": f"{latitude:.4f}", "longitude": f"{longitude:.4f}", "timezone": "auto", "forecast_days": DAYS,
             "current": "temperature_2m,weather_code,is_day",
             "daily": "weather_code,temperature_2m_max,temperature_2m_min"}
    return parse_forecast(_get(FORECAST_API, query, opener))


def due(last_try: float, now: float, location_changed: bool) -> bool:
    """Ein neuer Abruf nur nach 30 Minuten; ein neuer Ort darf sofort."""
    return location_changed or not last_try or now - last_try >= EVERY


class WeatherService(QObject):
    """Ein Dienst für alle Topbars. `changed(state)` meldet jeden neuen Stand; state["status"] ist "off" (kein Ort),
    "loading", "ok", "missing" (Ort nicht gefunden) oder "error" (Netzfehler, der alte Stand bleibt stehen)."""
    changed = Signal(object)
    _done = Signal(object, object, str)  # gefundener Ort oder None, Vorhersage oder None, Fehlertext

    def __init__(self, config, wanted=lambda: True, online=lambda: None, parent=None):
        super().__init__(parent)
        self.config = config
        self.wanted = wanted  # zeigt gerade irgendeine Leiste das Wetter?
        self.online = online  # False: gerade kein Internet, dann gar nicht erst versuchen
        self.state: dict = {"status": "off", "place": "", "forecast": None, "time": 0.0}
        self._last_try = 0.0
        self._location = None  # (Stadt, Breite, Länge) des letzten Abrufs
        self._busy = False
        self._done.connect(self._finished)
        self.timer = QTimer(self, interval=CHECK_MS)
        self.timer.timeout.connect(self.refresh)
        config.changed.connect(self._on_config)

    def _settings(self) -> dict:
        return self.config.get("weather") or {}

    def start(self) -> None:
        """Eine Leiste will das Wetter zeigen: jetzt abrufen, wenn fällig, und ab da regelmäßig nachsehen."""
        if not self.timer.isActive():
            self.timer.start()
        self.refresh(force=True)  # die Leiste steht beim ersten Aufruf evtl. noch nicht in ctx.bars

    def _on_config(self, key: str) -> None:
        if key == "weather.city" or key == "weather":
            self.refresh(force=True)

    def refresh(self, force: bool = False) -> None:
        if self._busy:
            return
        if not force and not self.wanted():
            self.timer.stop()  # niemand zeigt das Wetter: nichts mehr abrufen, bis wieder jemand will
            return
        settings = self._settings()
        city = (settings.get("city") or "").strip()
        if not city:
            self._location = None
            self._set({"status": "off", "place": "", "forecast": None, "time": 0.0})
            return
        latitude, longitude = settings.get("latitude"), settings.get("longitude")
        found_for = settings.get("found_for") or ""
        if found_for.casefold() != city.casefold():
            latitude = longitude = None  # neuer Ort: erst suchen
        location = (city.casefold(), latitude, longitude)
        if not due(self._last_try, time.time(), location != self._location):
            return
        if self.online() is False:
            return  # zählt nicht als Versuch: sobald das Netz wieder da ist, klappt der nächste Blick
        self._last_try = time.time()
        self._location = location
        self._busy = True
        self._loading_city = city
        if self.state["status"] in ("off", "missing"):
            self._set({**self.state, "status": "loading"})
        language = QLocale().name()[:2] or "de"
        threading.Thread(target=self._load, args=(city, latitude, longitude, language), daemon=True,
                         name="Wetter").start()

    def _load(self, city: str, latitude, longitude, language: str) -> None:
        place = forecast = None
        error = ""
        try:
            if latitude is None or longitude is None:
                place = find_place(city, language)
                if place is None:
                    error = "missing"
                else:
                    place["found_for"] = city
                    latitude, longitude = place["latitude"], place["longitude"]
            if not error:
                forecast = fetch_forecast(float(latitude), float(longitude))
        except (OSError, TypeError, ValueError) as exc:
            log.info("Wetter nicht geladen: %s", exc)
            error = "error"
        try:
            self._done.emit(place, forecast, error)
        except RuntimeError:  # PopWin wurde inzwischen beendet
            pass

    def _finished(self, place, forecast, error: str) -> None:
        self._busy = False
        if place:
            current = dict(self._settings())
            current.update(place)
            self.config.set("weather", current, notify=False, record=False)
            self._location = (place["found_for"].casefold(), place["latitude"], place["longitude"])
        if error == "missing":
            self._set({"status": "missing", "place": "", "forecast": None, "time": 0.0})
        elif error:
            self._set({**self.state, "status": "error" if not self.state["forecast"] else "ok"})
        else:
            self._set({"status": "ok", "place": self._settings().get("place", ""), "forecast": forecast,
                       "time": time.time()})
        city = (self._settings().get("city") or "").strip()
        if city.casefold() != getattr(self, "_loading_city", city).casefold():
            self.refresh(force=True)  # während des Abrufs wurde ein anderer Ort eingegeben

    def _set(self, state: dict) -> None:
        if state != self.state:
            self.state = state
            self.changed.emit(state)


def service(ctx) -> WeatherService:
    """Der gemeinsame Dienst; entsteht beim ersten Bedarf, damit PopWin ohne Wetter nichts davon merkt."""
    existing = getattr(ctx, "weather", None)
    if isinstance(existing, WeatherService):
        return existing

    def wanted() -> bool:
        return any(getattr(bar, "shows_weather", lambda: False)() for bar in list(getattr(ctx, "bars", [])))

    def online():
        status = getattr(ctx, "status", None)
        return status.state.get("online") if status is not None else None

    created = WeatherService(ctx.config, wanted, online, ctx if isinstance(ctx, QObject) else None)
    ctx.weather = created
    return created
