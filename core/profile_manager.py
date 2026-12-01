"""Wendet Profile an: sieht nach, welches gerade gilt, und setzt oder stellt die Bereiche zurück.
Die Entscheidung selbst trifft core/profiles.py; hier steht nur, was jeder Bereich in PopWin und Windows bedeutet."""
from __future__ import annotations

import copy
import logging
import time

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QGuiApplication

from core import profiles
from core.monitor_manager import screen_key
from core.window_rules import exe_key

log = logging.getLogger(__name__)
CHECK_MS = 60_000  # Uhrzeit-Auslöser: jede Minute nachsehen; Apps und Bildschirme melden sich selbst


class ProfileManager(QObject):
    changed = Signal(str)  # Name des jetzt geltenden Profils, leer = keins

    def __init__(self, ctx):
        super().__init__(ctx)
        self.ctx = ctx
        self._timer = QTimer(self, interval=CHECK_MS)
        self._timer.timeout.connect(self.evaluate)
        self._evaluate_soon = QTimer(self, singleShot=True, interval=400)
        self._evaluate_soon.timeout.connect(self.evaluate)
        ctx.config.changed.connect(lambda key: (key.startswith("profiles.list") or key == "profiles.enabled")
                                   and self._evaluate_soon.start())

    def _settings(self) -> dict:
        return self.ctx.config.get("profiles") or {}

    def profiles(self) -> list[dict]:
        return [profile for profile in self._settings().get("list") or [] if profile.get("name")]

    @property
    def active(self) -> str:
        return self._settings().get("active", "")

    def start(self) -> None:
        self._timer.start()
        self._evaluate_soon.start()

    def poke(self) -> None:
        """Fenster oder Bildschirme haben sich geändert: gleich (gebündelt) neu entscheiden."""
        if self._settings().get("enabled", True):
            self._evaluate_soon.start()

    # --- Zustand ---------------------------------------------------------------------
    def state(self) -> dict:
        now = time.localtime()
        apps = {exe_key(window.exe) for window in self.ctx.windows() if window.exe}
        screens = {screen_key(screen) for screen in QGuiApplication.screens()}
        return {"apps": apps, "weekday": now.tm_wday, "minute": now.tm_hour * 60 + now.tm_min, "screens": screens}

    def evaluate(self) -> None:
        settings = self._settings()
        if not settings.get("enabled", True):
            if settings.get("baseline"):
                self._switch("")  # abgeschaltet: alles zurück auf den Ausgangsstand
            return
        name, manual = profiles.choose(self.profiles(), self.state(), settings.get("manual"))
        if manual != settings.get("manual"):
            self.ctx.config.set("profiles.manual", manual, notify=False, record=False)
        if name != settings.get("active", ""):
            self._switch(name)

    # --- Von Hand ----------------------------------------------------------------------
    def choose(self, name: str) -> None:
        """Wechsel von Hand; er hält, bis bei einem Auslöser etwas anders wird."""
        self.ctx.config.set("profiles.manual", profiles.manual_choice(name, self.profiles(), self.state()),
                            notify=False, record=False)
        self._switch(name)

    def next_profile(self) -> None:
        self.choose(profiles.next_name(self.profiles(), self.active))

    def capture(self, areas: list[str]) -> dict:
        """Die jetzigen Werte der Bereiche, für ein neues Profil „aus den aktuellen Einstellungen“."""
        return {area: copy.deepcopy(self._current(area)) for area in areas if area in profiles.AREAS}

    # --- Bereiche ----------------------------------------------------------------------
    def _current(self, area: str):
        paths = profiles.AREAS[area][1]
        if paths:
            return {path: copy.deepcopy(self.ctx.config.get(path)) for path in paths}
        if area == "mode":
            return self.ctx.theme.mode
        if area == "quiet":
            from core import quick_settings
            return bool(quick_settings.do_not_disturb())
        if area == "volume":
            from core import system_status
            volume = system_status.read_volume()
            return volume[0] if volume else None
        return None

    def _write(self, area: str, value) -> None:
        if value is None:
            return
        paths = profiles.AREAS[area][1]
        if paths:
            for path, item in (value or {}).items():
                if path in paths:
                    self.ctx.config.set(path, copy.deepcopy(item), record=False)
            if area == "bars":
                self.ctx.config.changed.emit("monitors")
            if area == "theme":
                self.ctx.theme.changed.emit()
            return
        if area == "mode":
            self.ctx.set_dark_mode(value)
        elif area == "quiet":
            from core import quick_settings
            quick_settings.set_do_not_disturb(bool(value))
        elif area == "volume":
            from core import system_status
            system_status.write_volume(int(value))

    def _switch(self, name: str) -> None:
        profile = next((item for item in self.profiles() if item["name"] == name), None)
        writes, baseline = profiles.plan_switch(profile, self._settings().get("baseline") or {}, self._current)
        for area, value in writes:
            try:
                self._write(area, value)
            except Exception:  # ein Bereich darf den Wechsel der anderen nicht verhindern
                log.exception("Profil-Bereich %s nicht gesetzt", area)
        self.ctx.config.set("profiles.baseline", baseline, notify=False, record=False)
        self.ctx.config.set("profiles.active", name if profile is not None else "", record=False)
        log.info("Profil: %s", name or "keins")
        self.changed.emit(name if profile is not None else "")

    def sets_mode(self) -> bool:
        """Setzt das geltende Profil Hell oder Dunkel? Dann pausiert die Uhrzeit-Automatik."""
        profile = next((item for item in self.profiles() if item["name"] == self.active), None)
        return bool(profile and "mode" in (profile.get("areas") or []))
