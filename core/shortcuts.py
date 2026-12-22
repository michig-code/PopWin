"""Frei belegbare Tastenkürzel: was es gibt, wie Kürzel geschrieben werden und welche sich in die Quere kommen.
Reine Logik; ausgeführt wird in main.py (`PopWinApp.run_shortcut`), registriert in core/shell_hooks.py."""
from __future__ import annotations

# Kennung -> (Beschriftung, Gruppe). Die Gruppen ordnen die Einstellungsseite.
ACTIONS: dict[str, tuple[str, str]] = {
    "search": ("Suche öffnen", "PopWin"),
    "nova": ("Nova öffnen oder schließen", "PopWin"),
    "home": ("Home-Menü öffnen", "PopWin"),
    "settings": ("PopWin-Einstellungen", "PopWin"),
    "dark": ("Hell und Dunkel umschalten", "PopWin"),
    "widgets": ("Widgets zeigen oder verstecken", "PopWin"),
    "quiet": ("Nicht stören umschalten", "PopWin"),
    "profile_next": ("Nächstes Profil", "PopWin"),
    "fps_overlay": ("FPS-Overlay an/aus", "PopWin"),
    "shelf": ("Ablage öffnen", "PopWin"),
    "clips": ("Zwischenablage-Verlauf öffnen", "PopWin"),
    "tile_left": ("Fenster: linke Hälfte", "Fenster"),
    "tile_right": ("Fenster: rechte Hälfte", "Fenster"),
    "tile_top_left": ("Fenster: oben links", "Fenster"),
    "tile_top_right": ("Fenster: oben rechts", "Fenster"),
    "tile_bottom_left": ("Fenster: unten links", "Fenster"),
    "tile_bottom_right": ("Fenster: unten rechts", "Fenster"),
    "tile_max": ("Fenster: maximieren", "Fenster"),
    "next_monitor": ("Fenster: auf den nächsten Bildschirm", "Fenster"),
    "on_top": ("Fenster: immer im Vordergrund an/aus", "Fenster"),
    "live_view": ("Live-Bild des Fensters vorne", "Fenster"),
    "live_view_next_corner": ("Live-Bild in die nächste Ecke", "Fenster"),
    "live_view_next_screen": ("Live-Bild auf den nächsten Bildschirm", "Fenster"),
    "audio_next": ("Nächstes Audiogerät", "Audio und Medien"),
    "mic_mute": ("Mikrofon stumm oder an", "Audio und Medien"),
    "play_pause": ("Wiedergabe/Pause", "Audio und Medien"),
    "media_next": ("Nächster Titel", "Audio und Medien"),
    "media_previous": ("Voriger Titel", "Audio und Medien"),
    "volume_up": ("Lauter", "Audio und Medien"),
    "volume_down": ("Leiser", "Audio und Medien"),
    "desktop_next": ("Nächster virtueller Desktop", "Virtuelle Desktops"),
    "desktop_previous": ("Voriger virtueller Desktop", "Virtuelle Desktops"),
    **{f"desktop_{number}": (f"Virtueller Desktop {number}", "Virtuelle Desktops") for number in range(1, 5)},
    "screenshot": ("Screenshot-Werkzeug", "Screenshot und Projektion"),
    "record": ("Bildschirmaufnahme (Snipping Tool)", "Screenshot und Projektion"),
    "project": ("Projizieren (wie Win+P)", "Screenshot und Projektion"),
    "lock": ("PC sperren", "System"),
    "sleep": ("Energie sparen", "System"),
    "taskmgr": ("Task-Manager", "System"),
    "empty_trash": ("Papierkorb leeren", "System"),
}
GROUPS = ("PopWin", "Fenster", "Audio und Medien", "Virtuelle Desktops", "Screenshot und Projektion", "System")
MODIFIER_ORDER = ("ctrl", "alt", "shift", "win")
ALIASES = {"strg": "ctrl", "control": "ctrl", "umschalt": "shift", "windows": "win", "meta": "win", "leertaste": "space",
           "pfeil links": "left", "pfeil rechts": "right", "pfeil hoch": "up", "pfeil runter": "down", "entf": "delete",
           "einfg": "insert", "pos1": "home", "bild auf": "pageup", "bild ab": "pagedown", "esc": "esc"}
FIRST_ID = 100  # Hotkey-Kennungen der frei belegten Kürzel; darunter liegen Launcher, Notfall und Nova


def normalize(text: str) -> str:
    """„Alt + Strg + R“ -> „ctrl+alt+r“: feste Reihenfolge, Kleinbuchstaben, ohne Leerzeichen. Leer bleibt leer."""
    parts = [ALIASES.get(part.strip().lower(), part.strip().lower()) for part in text.split("+") if part.strip()]
    if not parts:
        return ""
    modifiers = [modifier for modifier in MODIFIER_ORDER if modifier in parts]
    keys = [part for part in parts if part not in MODIFIER_ORDER]
    return "+".join(modifiers + keys)


def entries(settings: dict) -> list[tuple[str, str, str]]:
    """Alle belegten Kürzel als (Kürzel, Art, Ziel): Art „action“ (Kennung aus ACTIONS), „app“ (Ziel) oder „text“."""
    if not settings.get("enabled", True):
        return []
    result: list[tuple[str, str, str]] = []
    for action, keys in (settings.get("bindings") or {}).items():
        if action in ACTIONS and normalize(keys or ""):
            result.append((normalize(keys), "action", action))
    for app in settings.get("apps") or []:
        if normalize(app.get("keys", "")) and app.get("target"):
            result.append((normalize(app["keys"]), "app", app["target"]))
    for snippet in settings.get("snippets") or []:
        if normalize(snippet.get("keys", "")) and snippet.get("text"):
            result.append((normalize(snippet["keys"]), "text", snippet["text"]))
    return result


def conflicts(items: list[tuple[str, str, str]], reserved: dict[str, str]) -> dict[str, str]:
    """Kürzel, die doppelt belegt sind oder ein festes Kürzel von PopWin treffen: Kürzel -> Grund."""
    problems: dict[str, str] = {}
    seen: set[str] = set()
    taken = {normalize(keys): label for keys, label in reserved.items() if normalize(keys)}
    for keys, _kind, _target in items:
        if keys in taken:
            problems[keys] = f"schon belegt: {taken[keys]}"
        elif keys in seen:
            problems[keys] = "mehrfach vergeben"
        seen.add(keys)
    return problems


def without_conflicts(items: list[tuple[str, str, str]], problems: dict[str, str]) -> list[tuple[str, str, str]]:
    """Registriert wird jedes Kürzel nur einmal und nie eines, das PopWin selbst schon nutzt."""
    result, used = [], set()
    for keys, kind, target in items:
        if keys in used or problems.get(keys, "").startswith("schon belegt"):
            continue
        used.add(keys)
        result.append((keys, kind, target))
    return result
