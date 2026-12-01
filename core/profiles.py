"""Profile wie „Arbeit“ oder „Gaming“: Sie ändern nur die angekreuzten Bereiche und schalten von Hand oder von selbst um.

Auslöser: eine App läuft, eine Uhrzeit an bestimmten Wochentagen, ein bestimmter Bildschirm-Aufbau. Treffen mehrere
Profile zu, gewinnt das oberste der selbst sortierten Liste. Ein Wechsel von Hand gilt, bis sich bei einem Auslöser
etwas ändert. Vor dem ersten Profil merkt sich PopWin die Ausgangswerte der berührten Bereiche und stellt sie wieder
her, sobald kein Profil mehr zutrifft. Reine Logik; was die Bereiche im System bedeuten, steht in profile_manager."""
from __future__ import annotations

import copy

from core.schedule import parse_clock

# Bereich -> Config-Pfade; Bereiche ohne Pfade sind Zustände von Windows (siehe profile_manager.SYSTEM_AREAS)
AREAS: dict[str, tuple[str, tuple[str, ...]]] = {
    "all": ("Alle Einstellungen", ()),  # was früher ein Preset war: alles Teilbare, außer den Profilen selbst
    "theme": ("Design und Theme", ("theme", "tile_shape", "icon_tiles")),
    "mode": ("Hell oder Dunkel", ()),
    "wallpaper": ("Hintergrund", ("wallpaper",)),
    "bars": ("Leisten", ("monitor_mode", "monitor_shared", "monitors", "bar_screens")),
    "widgets": ("Widgets", ("widgets", "widgets_visible")),
    "quiet": ("Nicht stören", ()),
    "performance": ("Leistungsstufe", ("performance",)),
    "volume": ("Lautstärke", ()),
}


def in_window(minute: int, start: int, end: int) -> bool:
    """Liegt `minute` im Zeitfenster? Endet es vor dem Anfang, geht es über Mitternacht (22:00 bis 06:00)."""
    if start == end:
        return True  # ganzer Tag
    return start <= minute < end if start < end else minute >= start or minute < end


def schedule_matches(entry: dict, weekday: int, minute: int) -> bool:
    """`weekday` 0 = Montag. Bei Fenstern über Mitternacht zählt der Morgen noch zum Vortag."""
    start, end = parse_clock(entry.get("from", "00:00"), 0), parse_clock(entry.get("to", "00:00"), 0)
    days = set(entry.get("days") or range(7))
    if not in_window(minute, start, end):
        return False
    if start > end and minute < end:  # nach Mitternacht: der Tag, an dem das Fenster begann
        weekday = (weekday - 1) % 7
    return weekday in days


def triggers_of(profile: dict, state: dict) -> tuple[bool, bool, bool]:
    """(App läuft, Uhrzeit passt, Bildschirme passen) für dieses Profil; ein nicht genutzter Auslöser ist False."""
    triggers = profile.get("triggers") or {}
    apps = {app.lower() for app in triggers.get("apps") or [] if app}
    running = apps & set(state.get("apps", ()))
    timed = any(schedule_matches(entry, state.get("weekday", 0), state.get("minute", 0))
                for entry in triggers.get("schedule") or [])
    screens = set(triggers.get("screens") or [])
    return bool(running), timed, bool(screens) and screens == set(state.get("screens", ()))


def matches(profile: dict, state: dict) -> bool:
    return profile.get("enabled", True) and any(triggers_of(profile, state))


def signature(profiles: list[dict], state: dict) -> tuple:
    """Welche Auslöser gerade zutreffen; ändert sich das, endet ein Wechsel von Hand."""
    return tuple(triggers_of(profile, state) for profile in profiles)


def automatic_profile(profiles: list[dict], state: dict) -> str:
    """Das oberste zutreffende Profil der Liste, sonst leer."""
    return next((profile["name"] for profile in profiles if matches(profile, state)), "")


def choose(profiles: list[dict], state: dict, manual: dict | None) -> tuple[str, dict | None]:
    """Welches Profil gilt, und ob der Wechsel von Hand noch hält. `manual` = {"name", "signature"} oder None."""
    now = signature(profiles, state)
    if manual is not None and list(manual.get("signature", ())) == [list(item) for item in now]:
        names = {profile["name"] for profile in profiles}
        if manual.get("name", "") in names or manual.get("name") == "":
            return manual["name"], manual
    return automatic_profile(profiles, state), None


def manual_choice(name: str, profiles: list[dict], state: dict) -> dict:
    return {"name": name, "signature": [list(item) for item in signature(profiles, state)]}


def plan_switch(profile: dict | None, baseline: dict, current) -> tuple[list[tuple[str, object]], dict]:
    """Was beim Wechsel zu `profile` (None = kein Profil) zu setzen ist, als Liste (Bereich, Wert), und die neue
    Ausgangslage. `current(area)` liefert den jetzigen Wert eines Bereichs. Bereiche, die das neue Profil nicht
    ändert, bekommen ihren Ausgangswert zurück; neu berührte merken sich vorher ihren jetzigen Wert."""
    baseline = copy.deepcopy(baseline)
    wanted = dict((profile or {}).get("values") or {})
    areas = [area for area in (profile or {}).get("areas") or [] if area in AREAS and area in wanted]
    writes: list[tuple[str, object]] = []
    for area in list(baseline):
        if area not in areas:
            writes.append((area, baseline.pop(area)))
    for area in areas:
        if area not in baseline:
            baseline[area] = copy.deepcopy(current(area))
        writes.append((area, copy.deepcopy(wanted[area])))
    return writes, baseline


def next_name(profiles: list[dict], active: str) -> str:
    """Reihum: Profil für Profil, danach „kein Profil“ und wieder von vorn."""
    names = [profile["name"] for profile in profiles if profile.get("enabled", True)] + [""]
    return names[(names.index(active) + 1) % len(names)] if active in names else names[0]


def without_profiles(settings: dict) -> dict:
    """„Alle Einstellungen“ umfasst nie die Profile selbst; sonst überschriebe ein Profil die Liste, in der es steht."""
    return {key: copy.deepcopy(value) for key, value in (settings or {}).items() if key != "profiles"}


def presets_to_profiles(existing: list[dict], presets: list[tuple[str, dict]]) -> list[dict]:
    """Frühere Presets als Profile „Alle Einstellungen“ ohne Auslöser, also nur von Hand. Gleichnamige bleiben, wie sie
    sind; ein Preset mit demselben Namen wie ein Profil kommt nicht doppelt hinzu."""
    result = copy.deepcopy(existing)
    taken = {profile["name"].lower() for profile in result}
    for name, settings in presets:
        if not name.strip() or name.strip().lower() in taken:
            continue
        result.append({"name": name.strip(), "enabled": True, "areas": ["all"],
                       "values": {"all": without_profiles(settings)}, "triggers": {}})
        taken.add(name.strip().lower())
    return result


def unique_name(name: str, profiles: list[dict]) -> str:
    taken = {profile["name"].lower() for profile in profiles}
    base, number = name.strip() or "Profil", 2
    candidate = base
    while candidate.lower() in taken:
        candidate = f"{base} {number}"
        number += 1
    return candidate
