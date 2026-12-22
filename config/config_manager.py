"""Persistente Einstellungen: Laden, Validieren, atomar Speichern, API-Key."""
from __future__ import annotations

import copy
import json
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal

from core.ai_providers import default_models as _ai_models
from core.paths import DATA_DIR

log = logging.getLogger(__name__)

SETTINGS_PATH = DATA_DIR / "settings.json"
UI_SCALE_RANGE = (75, 200)


def read_ui_scale(path: Path = SETTINGS_PATH) -> int:
    """Größe der Oberfläche in Prozent, direkt aus settings.json: Sie muss feststehen, bevor es die Qt-App gibt."""
    try:
        value = json.loads(path.read_text(encoding="utf-8")).get("ui_scale", 100)
        value = int(value)
    except (OSError, ValueError, TypeError, AttributeError):
        return 100
    return min(UI_SCALE_RANGE[1], max(UI_SCALE_RANGE[0], value))
KEYRING_SERVICE = "PopWin"
KEYRING_USER = "gemini_api_key"
DEFAULT_DEBOUNCE_MS = 300


def session_path_for(path: Path) -> Path:
    """Ausweichdatei, solange settings.json beim Start gesperrt war."""
    return path.with_name(f"{path.stem}.session.json")

SAVE_BACKOFF_S = (0.03, 0.06, 0.12, 0.2, 0.3, 0.4)
LOAD_BACKOFF_S = (0.04, 0.08, 0.15, 0.25)
RETRY_SAVE_DELAY_MS = 1000
RETRY_SAVE_MAX_DELAY_MS = 30000
MAX_DEFERRED_RETRIES = 5  # danach mit dem längsten Abstand weiter versuchen, bis es klappt

THEMES = ("aurora", "liquid_glass", "pop_basic", "clean", "minimalist", "tiles_graphite", "tiles_obsidian", "tiles_frost",
          "glass_clear", "glass_smoke", "neon_night", "liquid")
CUSTOM_THEME_PREFIX = "custom_"  # eigene Themes aus dem Theme-Editor (core/theme_maker.py)
# Ausgemusterte Stile -> der ähnlichste, der geblieben ist
REMOVED_THEMES = {"tiles_glass": "tiles_obsidian", "tiles_nova": "tiles_obsidian", "tiles_neon": "tiles_graphite",
                  "tiles_amber": "tiles_graphite", "tiles_ocean": "tiles_frost", "glass_rose": "glass_clear",
                  "glass_emerald": "glass_clear", "glass_prism": "glass_clear", "glass_liquid": "liquid_glass"}


GEMINI_DEFAULT = "gemini-3.5-flash-lite"
GEMINI_CHAINS = (("launcher", "search_models"), ("launcher", "repair_models"), ("nova", "models"))


def migrate_gemini_models(data: dict) -> None:
    """Alte Gemini-Modelle (1.x, 2.x) in gespeicherten Ketten werden zu gemini-3.5-flash-lite; doppelte fallen weg."""
    for section, key in GEMINI_CHAINS:
        holder = data.get(section)
        if not isinstance(holder, dict) or not isinstance(holder.get(key), str):
            continue
        chain = []
        for model in (part.strip() for part in holder[key].split(",")):
            if model.startswith(("gemini-1", "gemini-2")):
                model = GEMINI_DEFAULT
            if model and model not in chain:
                chain.append(model)
        holder[key] = ",".join(chain) or DEFAULTS[section][key]


def migrate_themes(data: dict) -> None:
    """Wer einen ausgemusterten Stil eingestellt hatte, bekommt den ähnlichsten; überall, wo ein Stil stehen kann."""
    def swap(holder: dict, key: str) -> None:
        if isinstance(holder, dict) and holder.get(key) in REMOVED_THEMES:
            holder[key] = REMOVED_THEMES[holder[key]]
    swap(data, "theme")
    for section in ("context_menu", "launcher"):
        swap(data.get(section), "theme")
    swap(data.get("monitor_shared"), "theme")
    for profile in (data.get("monitors") or {}).values():
        swap(profile, "theme")
_TERMINAL = "shell:AppsFolder\\Microsoft.WindowsTerminal_8wekyb3d8bbwe!App"

DEFAULTS: dict[str, Any] = {
    "first_run": True,
    "language": "system",  # "system" = Windows-Anzeigesprache, sonst ein Code aus assets/lang
    "ui_scale": 100,  # Größe der ganzen Oberfläche in Prozent, wirkt beim nächsten Start (UI_SCALE_RANGE)
    "hide_missing_hardware": True,
    "network": {"hourly_test": False},
    # pause_covered: ruht, solange Fenster den Desktop verdecken; pause_on_battery: ruht ohne Netzteil
    # rotate_minutes: alle so viele Minuten der nächste Hintergrund, 0 = immer derselbe
    "wallpaper": {"enabled": False, "file": "", "screens": "all", "source": "auto", "pause_covered": True,
                  "pause_on_battery": True, "rotate_minutes": 0, "rotate_shuffle": False},
    # Hell und Dunkel nach Uhrzeit; ab Werk aus, dann gilt die Einstellung von Windows
    "auto_mode": {"enabled": False, "light_from": "07:00", "dark_from": "19:00"},
    # Taskbar-Player im One-UI-Stil (ui/one_player.py). card: waves, color, compact; missing: grey oder hide für Knöpfe,
    # die eine App nicht kann; open_*: wie sich die Karte öffnet
    "player": {"card": "waves", "stacked": True, "open_click": True, "open_hover": True, "open_drag": False,
               "shuffle": True, "repeat": True, "seek": True, "plus": True, "device": True, "missing": "grey",
               "oneui_switched": False},  # Merker: klassische Player einmal auf One UI umgestellt
    # Fenster-Regeln: feste Plätze je Programm (rules), zuletzt gemerkte Plätze (last, bleibt privat) und
    # keep_out_of_bars: neue Fenster nie halb unter Topbar oder Taskbar
    "window_rules": {"enabled": True, "remember": True, "keep_out_of_bars": True, "rules": [], "last": {}},
    "diagnostics": {"hints": True, "freeze_watch": True, "guard": True,
                    "paused": {}, "crashes": {}},
    "brightness": {"enabled": True},
    # Profile (core/profiles.py): list in Rangfolge, active = geltendes, baseline = Ausgangswerte, manual = Handwechsel
    "profiles": {"enabled": True, "list": [], "active": "", "baseline": {}, "manual": None, "presets_moved": False},
    # Paket importieren: das Original-Paket danach in den Papierkorb (ab Werk aus)
    "packages": {"delete_source": False},
    # Live-Bild (ui/live_view.py): immer oben ab Werk an, Platz und Größe je App; Ecken "square" | "small" | "round";
    # ist die App selbst vorne: "badge" (abgedunkelt mit Symbol), "hide" (ausblenden) oder "none";
    # im Spiel (game_input, games = eigene Einstellung je Programm): siehe GAME_INPUT in ui/live_view.py
    "live_view": {"on_top": True, "places": {}, "corners": "round", "snap": True, "when_front": "badge",
                  "zones": True, "gap": 8, "tuck": True, "game_input": "auto", "games": {}},
    # Devbuild-Abgleich (core/build_sync.py): Ordner des anderen Builds und was mitgeht; bleibt privat
    "dev_sync": {"folder": "", "features": True, "settings": True, "nova": True},
    # Songtexte (core/lyrics.py): online = bei LRCLIB suchen, offset_ms = Text früher (+) oder später (-) zeigen,
    # card = Songtext-Knopf in der One-UI-Karte, blur = gedimmte Zeilen unscharf
    "lyrics": {"enabled": True, "online": True, "offset_ms": 0, "card": True, "blur": True},
    # Frei belegte Tastenkürzel (core/shortcuts.py): bindings Aktion -> Kürzel, apps und snippets je {keys, target/text}
    "shortcuts": {"enabled": True, "bindings": {}, "apps": [], "snippets": []},  # Helligkeitsregler pro Monitor in den Schnelleinstellungen  # bei Fehlern einen kurzen Hinweis zeigen
    # Kalender an der Uhr; state: Bundesland-Kürzel aus core.holidays.STATES, leer = nur bundesweite Feiertage
    "calendar": {"enabled": True, "appointments": True, "state": ""},
    "music_history": {"enabled": True},  # Musik-Verlauf (core/music_history.py), bleibt auf dem PC
    # Wetter in der Topbar (core/weather.py, Open-Meteo): city = eingegebener Ort; place, latitude, longitude und
    # found_for merkt PopWin nach der Ortssuche, damit nur einmal gesucht wird
    "weather": {"city": "", "place": "", "latitude": None, "longitude": None, "found_for": ""},
    "privacy": {"online_check": True, "clipboard_history": False,  # Verlauf: nur im RAM, ab Werk aus
                "hide_in_capture": False},  # Nova, Meldungen und Live-Bilder fehlen in Streams (core/private_windows.py)
    "shelf": {"enabled": False},  # Ablage in der Taskbar (core/shelf.py)
    # Schnee von Dezember bis Februar, Feuerwerk an Silvester (core/season.py); amount: wenig, normal, viel
    "season": {"enabled": False, "snow": True, "fireworks": True, "amount": "normal"},
    "keep_icons_off_widgets": False,
    "popwin_file_dialog": False,
    "rust_core": False,  # Beta: Hooks und Fenster-Abfragen in Rust (core/native.py), wirkt nach Neustart
    "desktop_groups": {"style": "off", "layout": {"order": [], "groups": {}}},
    "animations": {"enabled": True, "duration": 220, "reduced": False},
    # saver: keine Animationen, seltener nachsehen; balanced: wie bisher; beautiful: alle Effekte
    # game_mode: Leisten ruhen hinter Vollbild-Spielen
    "performance": {"level": "balanced", "game_mode": True, "overload_hint": True},
    # Spiele-Bibliothek (core/game_library.py): manual = von Hand hinzugefügte {"name","exe"}, hidden = ausgeblendete Kennungen,
    # stats = Kennung -> {"last_played","launches","seconds"} (Spielzeit folgt später), sort: "name" oder "recent"
    "game_library": {"enabled": True, "manual": [], "hidden": [], "stats": {}, "sort": "name"},
    # FPS- und Leistungs-Overlay (ui/fps_overlay.py, Messung core/fps_monitor.py): when "game" | "always",
    # corner top_left | top_right | bottom_left | bottom_right, size in %, opacity des Hintergrunds in %;
    # asked = beim Einschalten schon nach PresentMon/Freigabe gefragt, granted = Freigabe erteilt (wirkt nach Neuanmeldung)
    "fps_overlay": {"enabled": False, "when": "game", "corner": "top_left", "size": 100, "opacity": 70,
                    "values": {"fps": True, "low": True, "frametime": True, "cpu": True, "gpu": True, "ram": True},
                    "asked": False, "granted": False},
    "windows_trim": {},  # Windows entlasten: Kennung aus core.process_trim -> an/aus
    "theme": "aurora",
    "mode": "dark",
    "icon_tiles": "theme",  # Kacheln um die Taskbar-Icons: theme = wie im UI-Stil, on, off
    "tile_shape": "theme",  # Form der Kacheln: theme = wie im UI-Stil, round = komplett rund
    "monitor_mode": "sync",
    "monitor_shared": {},
    "monitors": {},
    "bar_screens": {
        "topbar": {"mode": "all", "screens": []},
        "taskbar": {"mode": "all", "screens": []},
    },
    "extensions": {
        "enabled": {},
        "discord": {"monitors": [], "layout": "windows", "size": 1080, "fps": 15},
        "keystack": {"settings": {}, "bindings": None},  # KeyStack: Kürzel, None = Beispiele beim ersten Start
        # --- [Antigravity Start] TexttoSpeech for Windows Standardwerte ---
        "tts_for_windows": {
            "voice": "auto",
            "robot_style": "cyber",
            "rate": 0,
            "ui_theme": "cyber",
            "hotkey": "alt+y",
            "scream_auto": True,
            "scream_boost": 280,
            "virtual_volume": 100,
            "headphone_volume": 85,
            "headphone_device": "default",
            "virtual_device": "auto",
            "input_device": "auto",
            "mic_passthrough": False,
            "respect_fullscreen": False,
            "window_pos": [],
        },
        # --- [Antigravity Ende] ---
    },
    # Beta: Die PopWin-Apps ersetzen ihre Windows-Gegenstücke erst, wenn man sie einzeln einschaltet.
    "replacements": {"explorer": False, "editor": False, "terminal": False, "studio": False},
    "notifications": {"clear_on_open": True, "side": "right", "width": 380, "group": True, "show_count": True, "hidden": []},
    "taskbar": {
        "folders": [],  # Ordner in der Taskbar (core/taskbar_folders.py)
        "folders_per_monitor": False,  # an: jeder Ordner gehört zur Taskbar, auf der er entstand
        "windows_pins_imported": False,
        "window_filter": "smart",
        "pin_scope": "all",
        "sync_icons": False,
        "screen_pins": {},
        "order": {},
        "preview": True,
        "drag_switch": True,  # beim Ziehen über einem Task hinhalten wechselt zur App
        "magnify": False,  # Beta: Icons wachsen wie am Mac, wenn die Maus darüber fährt
        "pinned": [
            {"name": "Explorer", "target": "explorer.exe"},
            {"name": "Terminal", "target": _TERMINAL, "exe": "windowsterminal.exe"},
        ],
    },
    "context_menu": {
        "enabled": True,
        "size": "normal",
        "font_size": 13,
        "icon_size": 16,
        "opacity": 0.98,
        "theme": "",
    },
    "launcher": {
        "hotkey": "alt+space",
        "override_win_s": False,
        "ai_fallback": True,
        "gemini_model": "gemini-3.5-flash-lite",  # alte Einstellung, wird nicht mehr gelesen
        "search_models": "gemini-3.5-flash-lite,gemini-flash-lite-latest,gemini-3.1-flash-lite",
        "repair_models": "gemini-3.5-flash,gemini-3-flash-preview,gemini-3.6-flash,gemini-3.5-flash-lite",
        "ai_actions": True,
        "task_side": "right",
        "voice_seconds": 12,
        "live_actions": True,
        "situation_actions": True,
        "quick_answers": True,  # Rechner, Umrechnen und „timer 10“ direkt in der Suche
        "file_search": True,  # Dateien nach Namen in Desktop, Dokumente, Downloads, Bilder
        "web_search": "duckduckgo",  # Suchmaschine für „w …“; core.quick_answers.SEARCH_ENGINES
        "width": 640,
        "position": "upper",
        "screen": "cursor",
        "max_results": 8,
        "input_font": 18,
        "result_font": 13,
        "opacity": 1.0,
        "theme": "",
        "show_icons": True,
        "show_commands": True,
        "placeholder": "Suchen, Befehl ausführen oder ? für KI",
    },
    "start_menu": {
        "win_key": "home",
        "win_key_screen": "cursor",  # cursor, primary
        "layout": "grid",  # Aussehen: grid, list, tiles, strip, search (ui/start_menu.py VARIANTS)
        "columns": 4,
        "icon_size": 36,
        "width": 420,
        "pinned": [
            {"name": "Explorer", "target": "explorer.exe"},
            {"name": "Terminal", "target": _TERMINAL},
            {"name": "Editor", "target": "shell:AppsFolder\\Microsoft.WindowsNotepad_8wekyb3d8bbwe!App"},
            {"name": "Rechner", "target": "shell:AppsFolder\\Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"},
            {"name": "Paint", "target": "shell:AppsFolder\\Microsoft.Paint_8wekyb3d8bbwe!App"},
            {"name": "Task-Manager", "target": "taskmgr.exe"},
            {"name": "Einstellungen", "target": "ms-settings:"},
            {"name": "Systemsteuerung", "target": "control.exe"},
        ],
    },
    "widgets": [],
    "widgets_visible": True,
    "nova": {
        "enabled": True,  # Nein im Setup: Knöpfe und Tastenkürzel weg, Nova wartet in den Einstellungen
        "hotkey": "ctrl+alt+n",
        "economy": "sparsam",
        "sidebar_open": False,  # Bereichsleiste im Nova-Panel ausgeklappt (Menü-Knopf im Kopf)
        "summarize": True,  # lange Chats: älteren Teil zusammenfassen statt vergessen
        "from_search": True,
        "side": "right",
        "screen": "cursor",  # cursor, primary oder ein bestimmter Bildschirm
        "reserve_space": True,
        "width": 420,
        "look": "popwin",
        "keep_open": True,
        "speak": False,
        "speak_engine": "live",  # live: mit Stimme läuft Nova über Gemini Live; tts: normales Modell und Vorlese-Stimme
        "voice": "Zephyr",
        "voice_style": "",  # Sprechweise in Worten, etwa „ruhig und etwas langsamer“
        "persona": "",  # aktive KI-Persönlichkeit, leer: Nova
        "personas": [],  # eigene Persönlichkeiten: {id, name, text, voice, voice_style, color, symbol}
        "nova_voice": "",  # Stimme, Farbe und Symbol von Nova selbst, solange eine andere spricht
        "nova_voice_style": "",
        "nova_color": "",
        "nova_symbol": "",
        "live_model": "gemini-3.8-live",  # [Antigravity: Aktualisiert von gemini-3.1-flash-live-preview auf gemini-3.8-live]
        "listen_silence": 1.0,  # Sekunden Pause, nach denen Nova merkt, dass man fertig ist
        "listen_followup": True,  # fragt Nova zurück, hört sie gleich wieder zu
        "listen_live": True,  # beim Diktat live zeigen, was verstanden wurde
        "listen_auto_stop": True,
        "artifacts_notify": True,
        "artifacts_tab": True,
        "connections": {},  # Name -> Felder und Hilfeseite; die Werte liegen nur im Windows-Anmeldespeicher
        "allow_memory": True,
        "allow_screen": True,
        "allow_input": False,
        "models": "gemini-3.5-flash,gemini-3.6-flash,gemini-3-flash-preview,gemini-3.5-flash-lite",
        # Neue Nova (4.8, core/nova): Arbeitsweise wie ein Agent
        "approval_mode": "fragen",  # fragen, bearbeiten oder auto (core/nova/permissions.py)
        "tool_rules": {},  # Werkzeug -> erlauben, fragen oder aus; fehlt es, gilt der Modus
        "work_folder": "",  # leer: Dokumente\Nova
        "max_steps": 40,  # Werkzeug-Schritte pro Aufgabe, danach fragt Nova, ob sie weitermachen soll
        "max_cost": 0.5,  # geschätzte Euro pro Aufgabe, danach fragt Nova
        "section": "chat",  # zuletzt offener Bereich der Seitenleiste
        # Sprache (core/nova/voice): Stimmen aller Anbieter, Taste halten, Weckwort, Live-Gespräch, Hörproben
        "voice_provider": "",  # Anbieter der Vorlese-Stimme; nova.voice darf ihn als Präfix tragen ("openai:coral")
        "voice_samples": True,  # nach der Einrichtung je Stimme eine Hörprobe aufnehmen (nova/data/hoerproben)
        "mic": True,  # aus: Nova hört gar nicht zu (keine Taste, kein Weckwort, kein Gespräch)
        "ptt": True,  # Taste halten zum Sprechen, global
        "ptt_key": "f9",
        "wake_word": False,  # Weckwort offline mit Vosk; das Modell lädt PopWin erst nach Zustimmung
        "wake_phrase": "nova",
        "wake_device": "",  # Mikrofon für Weckwort und Diktat, leer: Standard (aber kein Bluetooth-Headset)
        "live_interrupt": True,  # im Gespräch darf man Nova ins Wort fallen (nicht mit Bluetooth-Headset)
        "live_sounds": True,  # kleiner Ton, wenn ein Live-Gespräch beginnt und endet
        "listen_after_answer": True,  # Live-Gespräch: nach Novas Antwort weiter zuhören, sonst endet es danach
        "live_idle_seconds": 10,  # so lange wartet Nova nach ihrer Antwort auf eine neue Frage
        "openai_live_model": "",  # leer: gpt-realtime-2.1 und Rückfälle (core/nova/voice/live.py)
        "xai_voices": [],  # was xAI zuletzt an Stimmen gemeldet hat (neue und eigene Grok-Stimmen)
        "xai_live_model": "",  # leer: grok-voice-latest
    },
    "ai": {  # welcher KI-Anbieter Suche und Nova antwortet (core/ai_providers.py); die Keys liegen im Anmeldespeicher
        "search_provider": "gemini",
        "nova_provider": "gemini",
        "models": _ai_models(),  # Anbieter -> {"search": Kette, "nova": Kette}; Gemini nutzt launcher.search_models und nova.models
    },
    "shell": {"hide_native_taskbar": True, "saved_taskbar_state": None},
    "updates": {"auto_check": True, "skipped": "", "seen": "", "features_seen": []},  # seen: Version, deren „Was ist neu“ schon lief; features_seen: core/new_features.py
    "app_usage": {},  # [Antigravity: App-Nutzungshäufigkeit für Such-Ranking]
}

MONITOR_DEFAULTS: dict[str, Any] = {
    "theme": "",
    "topbar_position": "top",
    "taskbar_position": "bottom",
    "center": "none",  # title oder none; die Uhr hat ihren eigenen Platz (clock_place)
    "clock_place": "top_right",
    "dock_tools": "off",  # Beta: off, hover, always
    "dock_stack_order": "clock_below",  # clock_below oder tools_below: wer von Uhr und Symbolleiste näher an der Taskbar sitzt
    "dock_tools_items": ["start", "search", "nova", "trash", "desktop"],  # top_right, top_center, dock_left, dock_center, dock_right, none
    "show_user": True,
    "show_workspaces": True,
    "show_quick": True,
    "show_nova": False,  # der Nova-Knopf sitzt in der Taskbar; hier nur auf Wunsch
    "show_notifications": True,
    "show_windows": True,
    "user_click": "account",  # account: Benutzer-Bereich, windows: gleich die offenen Fenster
    "topbar_auto_hide": False,
    "show_tray": True,
    "show_cloud": True,
    "show_mic": True,
    "show_network": True,
    "show_bluetooth": True,
    "show_battery": True,
    "show_volume": True,
    "show_language": True,  # Sprachanzeige wie „DEU“, nur wenn mehr als ein Tastatur-Layout da ist
    "show_project": True,  # Knopf „Bildschirm projizieren“ (Win+P)
    "show_snip": True,  # Knopf fürs Ausschneide-Tool
    # Module der Topbar: was in top_left oder top_center steht, sitzt links bzw. in der Mitte ("middle" = Uhr oder
    # Fenstertitel der Mitte), alles andere rechts in der Reihenfolge von top_order (ui/topbar.py, top_zones)
    "top_left": ["user", "workspaces"],
    "top_center": ["middle"],
    "show_cpu": False,
    "show_ram": False,
    "show_weather": False,
    "show_top_text": False,
    "top_text": "",  # eigener Text als Modul
    "top_order": ["tray", "cloud", "mic", "lang", "network", "bluetooth", "battery", "volume", "project", "snip",
                  "quick", "nova", "bell"],
    "topbar_height": 0,  # 0 = Höhe des Themes
    "clock_style": "both",  # both, time, date
    "clock_lines": "two",  # two, one
    "clock_seconds": True,
    "auto_hide": False,  # beim ersten Start soll alles zu sehen sein und bleiben
    "edge_level": 3,
    "reserve_space": True,
    "show_media": True,
    "show_shelf": True,  # Ablage, sobald sie eingeschaltet ist (shelf.enabled)
    "show_recycle": True,
    "show_nova_button": True,
    "show_start": True,
    "show_search": True,
    "show_desktop": False,
    "start_style": "home",  # home, windows, logo
    "search_style": "icon",  # icon, pill, field, wide
    "media_style": "oneui_pill",  # oneui_pill, oneui_slim (ui/one_player.py), full, compact, controls, cover
    "media_width": 250,
    "task_indicator": "bar",  # bar, dot, none
    "task_labels": False,
    "task_counts": False,
    "task_badges": True,  # roter Punkt mit der Zahl offener Benachrichtigungen am App-Icon
    "task_title_badges": True,  # dazu die Zahl aus dem Fenstertitel, z. B. „(3) Discord“ (core/task_progress.py)
    "task_progress": True,  # Fortschrittsbalken am Icon, gelesen aus der Windows-Taskleiste (nur Windows 11)
    "icon_size": 26,
    "icon_spacing": 3,
    "dock_height": 0,  # 0 = Höhe des Themes
    "dock_style": "full",
    "dock_floating": False,  # schwebende runde Pille mit Abstand zum Rand
    # Reihenfolge der festen Knöpfe der Taskbar; "apps" steht für die App-Icons. Was davor steht, sitzt links neben
    # den Apps, der Rest rechts. Lässt sich direkt auf der Taskbar per Drag-and-drop umstellen.
    "dock_order": ["start", "search", "apps", "media", "nova", "shelf", "trash", "desktop"],
    "dock_gap": 10,  # Abstand der schwebenden Pille zum Bildschirmrand in Pixeln
    "dock_align": "center",
}
# Diese Felder verändern, welche Leisten es gibt; die übrigen übernehmen die Leisten direkt.
STRUCTURAL_FIELDS = ("theme", "topbar_position", "taskbar_position")


CLASSIC_PLAYER_STYLES = ("full", "compact", "controls", "cover")


def switch_player_once(data: dict) -> None:
    """Mit 4.6 wird der One-UI-Player Standard. Wer früher einen klassischen Stil gewählt hatte, bekommt einmal die
    Pille; wer danach wieder „Klassisch“ wählt, behält das, denn der Merker verhindert ein zweites Umstellen."""
    player = data.setdefault("player", {})
    if player.get("oneui_switched"):
        return
    for profile in (data.get("monitor_shared") or {}, *(data.get("monitors") or {}).values()):
        if profile.get("media_style") in CLASSIC_PLAYER_STYLES:
            profile["media_style"] = "oneui_pill"
    player["oneui_switched"] = True


def migrate_clock(profile: dict) -> None:
    """Früher konnten die Uhr rechts und die Uhr in der Mitte gleichzeitig laufen. Jetzt gibt es einen Platz;
    wer beide hatte, behält die rechte."""
    if "clock_place" in profile:
        return
    if profile.pop("show_clock", True):
        profile["clock_place"] = "top_right"
    elif profile.get("center", "clock") == "clock":
        profile["clock_place"] = "top_center"
    else:
        profile["clock_place"] = "none"
    if profile.get("center", "clock") == "clock":
        profile["center"] = "none"
    profile.pop("center_seconds", None)


def _merge(defaults: dict, loaded: dict) -> dict:
    """Mischt geladene Werte in die Defaults; falsche Typen fallen auf den Default zurück."""
    merged = copy.deepcopy(defaults)
    for key, value in loaded.items():
        if key not in defaults:
            merged[key] = value
        elif isinstance(defaults[key], dict):
            if isinstance(value, dict):
                merged[key] = _merge(defaults[key], value)
        elif defaults[key] is None or isinstance(value, type(defaults[key])):
            merged[key] = value
        elif isinstance(defaults[key], float) and isinstance(value, int):
            merged[key] = float(value)
    return merged


def _is_immutable_same(old: Any, new: Any) -> bool:
    """Prüft auf exakte Typ- und Wertgleichheit für unveränderliche Skalare."""
    return isinstance(new, (str, int, float, bool, type(None))) and type(old) is type(new) and old == new


MONITOR_UNDO = "@monitor"  # Pfad im Rückgängig für ein Feld eines Monitor-Profils: @monitor␟Schlüssel␟Feld
_SEP = "\x1f"
UNDO_LIMIT = 50
UNDO_MERGE_SECONDS = 0.6  # schnelle Schritte am selben Feld (Regler ziehen, tippen) sind ein einziger Schritt
# Was PopWin selbst verwaltet, gehört nicht ins Rückgängig: Reihenfolgen, Statistik, gemerkte Plätze, Zustände
UNDO_SKIPPED = ("taskbar.order", "live_view.places", "notifications.hidden", "taskbar.windows_pins_imported", "app_usage", "window_rules.last", "shell.", "updates.",
                "profiles.active", "profiles.baseline", "first_run", "mode")


def undo_skipped(dotted: str) -> bool:
    return any(dotted == entry or (entry.endswith(".") and dotted.startswith(entry)) for entry in UNDO_SKIPPED)


class UndoStack:
    """Die letzten Änderungen als (Pfad, alter Wert). Reine Logik, die Zeit kommt von außen."""

    def __init__(self, limit: int = UNDO_LIMIT, merge_seconds: float = UNDO_MERGE_SECONDS):
        self.limit = limit
        self.merge_seconds = merge_seconds
        self.steps: list[tuple[str, Any, float]] = []

    def record(self, dotted: str, old: Any, now: float) -> None:
        if self.steps and self.steps[-1][0] == dotted and now - self.steps[-1][2] <= self.merge_seconds:
            self.steps[-1] = (dotted, self.steps[-1][1], now)  # der älteste Wert bleibt, die Zeit läuft weiter
            return
        self.steps.append((dotted, copy.deepcopy(old), now))
        del self.steps[:-self.limit]

    def pop(self) -> tuple[str, Any] | None:
        if not self.steps:
            return None
        dotted, old, _now = self.steps.pop()
        return dotted, old

    def last_path(self) -> str:
        return self.steps[-1][0] if self.steps else ""


class ConfigManager(QObject):
    changed = Signal(str)
    undo_changed = Signal()  # der Stapel für Rückgängig ist gewachsen oder geschrumpft

    def __init__(self, path: Path = SETTINGS_PATH, debounce_ms: int = 0):
        super().__init__()
        self.path = path
        self._debounce_ms = max(0, int(debounce_ms))
        self._dirty = False
        self._deferred_retries = 0
        self._save_timer: QTimer | None = None
        # Konnte die vorhandene settings.json beim Start nicht gelesen werden (OneDrive-Sperre, nur in der Cloud,
        # Virenscanner), stehen nur Standardwerte im Speicher. Die dürfen die echte Datei nie überschreiben.
        self._load_failed = False
        self._load_failed_logged = False
        self._locked_backup_done = False
        if self._debounce_ms > 0:
            self._ensure_timer()
        self.data = self._load()
        self.undo_stack = UndoStack()
        # Nur, was jemand in den Einstellungen ändert, kommt ins Rückgängig; das Fenster schaltet das an und aus.
        self.record_changes = False

    def _ensure_timer(self) -> QTimer | None:
        if self._debounce_ms <= 0 or QCoreApplication.instance() is None:
            return None
        if self._save_timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._on_save_timer)
            self._save_timer = timer
        self._save_timer.setInterval(self._debounce_ms)
        return self._save_timer

    def _load(self) -> dict:
        loaded: dict[str, Any] = {}
        for attempt in range(len(LOAD_BACKOFF_S) + 1):
            try:
                parsed = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(parsed, dict):
                    raise ValueError("settings.json ist kein Objekt")
                loaded = parsed
                break
            except FileNotFoundError:
                loaded = {}
                break
            except ValueError as exc:
                # Kaputte Datei nicht überschreiben, sondern zur Fehlersuche aufheben.
                log.warning("settings.json unlesbar (%s) - nutze Standardwerte", exc)
                try:
                    self.path.replace(self.path.with_suffix(".broken.json"))
                except OSError:
                    pass
                # Nur bei kaputtem JSON aufs neueste Backup zurückgreifen - nie bei gesperrter Datei (OSError, unten),
                # sonst überschriebe ein altes Backup die echten Einstellungen.
                loaded = self._newest_backup()
                break
            except OSError as exc:
                if attempt < len(LOAD_BACKOFF_S):
                    time.sleep(LOAD_BACKOFF_S[attempt])
                    continue
                log.warning("settings.json gesperrt/unlesbar (%s) - nutze Standardwerte, Speichern bleibt gesperrt", exc)
                self._load_failed = True
                loaded = {}
        if not self._load_failed:
            # Reste einer früheren gesperrten Sitzung: Die echte Datei ist wieder lesbar und gilt.
            try:
                self.session_path.unlink()
            except OSError:
                pass
        data = _merge(DEFAULTS, loaded)
        migrate_themes(data)
        migrate_gemini_models(data)
        if data["theme"] not in THEMES and not str(data["theme"]).startswith(CUSTOM_THEME_PREFIX):
            data["theme"] = DEFAULTS["theme"]
        if data["mode"] not in ("dark", "light"):
            data["mode"] = "dark"
        if data["monitor_mode"] not in ("sync", "separate"):
            data["monitor_mode"] = "sync"
        for profile in (data["monitor_shared"], *data["monitors"].values()):
            migrate_clock(profile)
        switch_player_once(data)
        return data

    @property
    def session_path(self) -> Path:
        return session_path_for(self.path)

    def _write_blocked(self) -> bool:
        """True, solange die echte settings.json nicht geladen werden konnte.

        Ist sie inzwischen lesbar, wird sie gesichert und das Schreiben bleibt trotzdem für diese Sitzung gesperrt:
        Im Speicher stehen nur Standardwerte, die echten Einstellungen lädt der nächste Start.
        Fehlt die Datei inzwischen ganz, gibt es nichts zu schützen.
        Solange gesperrt ist, landet der Stand in settings.session.json (liest auch der Taskleisten-Wächter)."""
        if not self._load_failed:
            return False
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            self._load_failed = False
            return False
        except OSError:
            raw = None
        if raw is not None and not self._locked_backup_done:
            self._locked_backup_done = True
            stamp = time.strftime("%Y%m%d-%H%M%S")
            backup = self.path.with_name(f"{self.path.stem}.locked-{stamp}.json")
            try:
                backup.write_bytes(raw)
            except OSError:
                pass
        if not self._load_failed_logged:
            self._load_failed_logged = True
            log.warning("settings.json wurde beim Start nicht geladen - Änderungen dieser Sitzung gehen nur nach %s, "
                        "damit die echten Einstellungen erhalten bleiben. Ein Neustart von PopWin lädt sie wieder.",
                        self.session_path.name)
        return True

    def _write_atomic(self, blocking: bool = True) -> bool:
        """Schreibt settings.json atomar. `blocking=False` macht genau einen Versuch ohne Warten,
        damit der GUI-Thread nie hängt; wiederholt wird dann über den Speicher-Timer."""
        target = self.session_path if self._write_blocked() else self.path
        backoff = SAVE_BACKOFF_S if blocking else ()
        tmp: str | None = None
        replaced = False
        last_exc: OSError | None = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = json.dumps(self.data, indent=2, ensure_ascii=False)
            for attempt in range(len(backoff) + 1):
                created_tmp: str | None = None
                try:
                    fd, created_tmp = tempfile.mkstemp(
                        dir=self.path.parent,
                        prefix=".settings.",
                        suffix=".tmp",
                    )
                    try:
                        fh = os.fdopen(fd, "w", encoding="utf-8")
                    except OSError:
                        try:
                            os.close(fd)
                        except OSError:
                            pass
                        raise
                    with fh:
                        fh.write(payload)
                        fh.flush()
                        try:
                            os.fsync(fh.fileno())
                        except OSError:
                            pass
                    tmp = created_tmp
                    break
                except OSError as exc:
                    last_exc = exc
                    if created_tmp:
                        try:
                            os.unlink(created_tmp)
                        except OSError:
                            pass
                    if attempt < len(backoff):
                        time.sleep(backoff[attempt])
                    else:
                        log.warning("settings.json konnte nicht gespeichert werden (%s)", last_exc)
                        return False

            for attempt in range(len(backoff) + 1):
                try:
                    os.replace(tmp, target)
                    replaced = True
                    self._dirty = False
                    self._deferred_retries = 0
                    return True
                except (PermissionError, OSError) as exc:
                    last_exc = exc
                    if attempt < len(backoff):
                        time.sleep(backoff[attempt])
            log.warning("settings.json konnte nicht gespeichert werden (%s)", last_exc)
            return False
        except OSError as exc:
            log.warning("settings.json konnte nicht gespeichert werden (%s)", exc)
            return False
        finally:
            if not replaced and tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    def enable_debounce(self, debounce_ms: int = DEFAULT_DEBOUNCE_MS) -> None:
        self._debounce_ms = max(0, int(debounce_ms))
        self._ensure_timer()

    def save(self, immediate: bool = True) -> bool:
        self._dirty = True
        timer = None if immediate or self._debounce_ms <= 0 else self._ensure_timer()
        if timer is None:
            if self._save_timer is not None and self._save_timer.isActive():
                self._save_timer.stop()
            return self._write_atomic()
        timer.start(self._debounce_ms)
        return True

    def _request_save(self) -> None:
        self.save(immediate=self._debounce_ms <= 0)

    def _on_save_timer(self) -> None:
        if not self._dirty:
            return
        if self._write_atomic(blocking=False):
            return
        if self._save_timer is None:
            return
        # Wachsender Abstand (1 s, 2 s, 4 s ... höchstens 30 s), aber nie aufgeben, solange etwas offen ist.
        step = min(self._deferred_retries, MAX_DEFERRED_RETRIES)
        self._deferred_retries += 1
        self._save_timer.start(min(RETRY_SAVE_DELAY_MS * (2 ** step), RETRY_SAVE_MAX_DELAY_MS))

    def flush(self) -> bool:
        if self._save_timer is not None and self._save_timer.isActive():
            self._save_timer.stop()
        if not self._dirty:
            return True
        return self._write_atomic()
    def _newest_backup(self) -> dict:
        """Ist settings.json kaputt, geht es mit dem neuesten lesbaren Backup weiter statt mit Standardwerten."""
        for file in list_backups(self.path.parent / "backups"):
            try:
                loaded = json.loads(file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(loaded, dict):
                log.warning("Einstellungen aus dem Backup %s wiederhergestellt", file.name)
                return loaded
        return {}

    @staticmethod
    def default_of(dotted: str) -> Any:
        """Der Auslieferungswert einer Einstellung, für die Zurücksetzen-Knöpfe."""
        node: Any = DEFAULTS
        for part in dotted.split("."):
            node = node[part]
        return node

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value: Any, notify: bool = True, record: bool | None = None) -> None:
        """`record`: None = ins Rückgängig, wenn gerade aufgezeichnet wird; False = nie (Profile, Automatik)."""
        parts = dotted.split(".")
        node = self.data
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        leaf = parts[-1]
        unchanged = leaf in node and _is_immutable_same(node[leaf], value)
        if (record if record is not None else self.record_changes) and leaf in node and not undo_skipped(dotted) \
                and node[leaf] != value:
            self.undo_stack.record(dotted, node[leaf], time.monotonic())
            self.undo_changed.emit()
        node[leaf] = value
        if not unchanged:
            self._request_save()
        if notify:
            self.changed.emit(dotted)

    def undo(self) -> str:
        """Nimmt die letzte aufgezeichnete Änderung zurück; liefert ihren Pfad, leer, wenn nichts da war."""
        step = self.undo_stack.pop()
        if step is None:
            return ""
        dotted, old = step
        if dotted.startswith(MONITOR_UNDO + _SEP):
            _tag, key, field = dotted.split(_SEP, 2)
            self.set_monitor(key or None, field, old, record=False)
        else:
            self.set(dotted, old, record=False)
        self.undo_changed.emit()
        return dotted

    def set_screen_pins(self, key: str, pins: list[dict]) -> None:
        """Eigener Weg, weil Monitornamen wie \\\\.\\DISPLAY1 Punkte enthalten."""
        self.data["taskbar"]["screen_pins"][key] = pins
        self.set("taskbar.screen_pins", self.data["taskbar"]["screen_pins"])

    # --- Monitore -----------------------------------------------------------
    def bar_on(self, kind: str, key: str, primary: bool) -> bool:
        """Soll die Leiste ("topbar"/"taskbar") auf diesem Monitor erscheinen?"""
        choice = self.data["bar_screens"][kind]
        if choice["mode"] == "primary":
            return primary
        return choice["mode"] != "custom" or key in choice["screens"]

    def set_bar_screens(self, kind: str, mode: str, screens: list[str]) -> None:
        self.data["bar_screens"][kind] = {"mode": mode, "screens": screens}
        self._request_save()
        self.changed.emit("monitors")

    @property
    def synced(self) -> bool:
        return self.data["monitor_mode"] == "sync"

    def shared_profile(self) -> dict:
        return {**MONITOR_DEFAULTS, **self.data["monitor_shared"]}

    def monitor(self, key: str | None = None) -> dict:
        """Das geltende Profil: im Sync-Modus für alle gleich, sonst das des Monitors."""
        if self.synced or key is None:
            return self.shared_profile()
        return {**self.shared_profile(), **self.data["monitors"].get(key, {})}

    def set_monitor(self, key: str | None, field: str, value: Any, record: bool | None = None) -> None:
        if self.synced or key is None:
            target = self.data["monitor_shared"]
        else:
            # Ein neuer Monitor startet als Kopie des gemeinsamen Profils.
            target = self.data["monitors"].setdefault(key, self.shared_profile())
        old = target.get(field, self.monitor(None if self.synced else key).get(field))  # fehlt er, galt der Standard
        if (record if record is not None else self.record_changes) and old is not None and old != value:
            scope = "" if self.synced or key is None else key
            self.undo_stack.record(_SEP.join((MONITOR_UNDO, scope, field)), old, time.monotonic())
            self.undo_changed.emit()
        if not (field in target and _is_immutable_same(target[field], value)):
            target[field] = value
            self._request_save()
        self.changed.emit("monitors" if field in STRUCTURAL_FIELDS else "profile")

    def set_monitor_mode(self, mode: str) -> None:
        """Einzelprofile bleiben beim Wechsel erhalten und gelten beim Zurückwechseln wieder."""
        if mode in ("sync", "separate") and mode != self.data["monitor_mode"]:
            self.data["monitor_mode"] = mode
            self._request_save()
            self.changed.emit("monitors")

    def copy_profile_to_all(self, key: str, keys: list[str]) -> None:
        profile = self.monitor(key)
        self.data["monitor_shared"] = dict(profile)
        for other in keys:
            self.data["monitors"][other] = dict(profile)
        self._request_save()
        self.changed.emit("monitors")

    def models(self, kind: str) -> list[str]:
        """Modell-Kette "search" oder "repair", frei editierbar als Komma-Liste."""
        return [m.strip() for m in self.get(f"launcher.{kind}_models", "").split(",") if m.strip()]

    # --- Gemini-Key: im Windows-Anmeldeinformationsspeicher, nie in settings.json ---
    def api_key(self, user: str = KEYRING_USER) -> str:
        try:
            import keyring
            return keyring.get_password(KEYRING_SERVICE, user) or ""
        except Exception as exc:
            log.warning("Keyring nicht lesbar: %s", exc)
            return ""

    def set_api_key(self, key: str, user: str = KEYRING_USER) -> bool:
        try:
            import keyring
            if key:
                keyring.set_password(KEYRING_SERVICE, user, key)
            elif keyring.get_password(KEYRING_SERVICE, user):
                keyring.delete_password(KEYRING_SERVICE, user)
            return True
        except Exception as exc:
            log.error("Keyring nicht beschreibbar: %s", exc)
            return False

    # --- [Antigravity Start: App-Nutzungshäufigkeit für Such-Ranking (Rest: Claude Code)] ---
    def record_app_launch(self, name: str, target: str = "") -> None:
        usage = self.data.setdefault("app_usage", {})
        dirty = False
        for raw in (name, target):
            key = raw.lower().strip()
            if key:
                entry = usage.get(key)
                if isinstance(entry, dict):
                    entry["count"] = entry.get("count", 0) + 1
                elif isinstance(entry, (int, float)):
                    usage[key] = {"count": int(entry) + 1}
                else:
                    usage[key] = {"count": 1}
                dirty = True
        if dirty:
            self.save()

    def get_app_usage(self) -> dict[str, int]:
        raw = self.data.get("app_usage", {})
        result: dict[str, int] = {}
        for k, v in raw.items():
            if isinstance(v, dict):
                result[k] = int(v.get("count", 0))
            elif isinstance(v, (int, float)):
                result[k] = int(v)
        return result
    # --- [Antigravity Ende: App-Nutzungshäufigkeit für Such-Ranking] ---


# --- Einstellungen teilen: Export, Import und Presets -------------------------------
EXPORT_FORMAT = "popwin-settings"
EXPORT_VERSION = 1
PRESETS_DIR = DATA_DIR / "presets"
# Was nur auf diesen PC passt oder privat ist, wandert nie in eine geteilte Datei
PRIVATE_KEYS = ("first_run", "monitors", "app_usage", "shell", "updates", "widgets", "monitor_mode")
PRIVATE_PATHS = ("taskbar.screen_pins", "taskbar.order", "taskbar.windows_pins_imported", "nova.connections",
                 "window_rules.last", "shortcuts.snippets", "profiles.baseline", "profiles.manual", "profiles.active",
                 "profiles.presets_moved",
                 "wallpaper.file", "notifications.hidden", "desktop_groups.layout", "privacy", "dev_sync",
                 "diagnostics.paused", "diagnostics.crashes")


def shareable(data: dict) -> dict:
    """Kopie der Einstellungen ohne Privates und ohne das, was nur auf diesem PC Sinn ergibt."""
    shared = copy.deepcopy(data)
    for key in PRIVATE_KEYS:
        shared.pop(key, None)
    for dotted in PRIVATE_PATHS:
        *parents, last = dotted.split(".")
        node = shared
        for part in parents:
            node = node.get(part) if isinstance(node, dict) else None
        if isinstance(node, dict):
            node.pop(last, None)
    return shared


def apply_shared(current: dict, shared: dict) -> dict:
    """Mischt geteilte Einstellungen über die eigenen; Privates und Falsches bleiben wie sie sind."""
    incoming = shareable(shared)
    migrate_themes(incoming)  # eine Datei von einem Freund mit älterem PopWin
    merged = _merge(current, incoming)
    for key in PRIVATE_KEYS:  # _merge übernimmt unbekannte Schlüssel; Privates nie
        if key in current:
            merged[key] = copy.deepcopy(current[key])
    for dotted in PRIVATE_PATHS:
        *parents, last = dotted.split(".")
        source, target = current, merged
        for part in parents:
            source = source.get(part, {}) if isinstance(source, dict) else {}
            target = target.get(part) if isinstance(target, dict) else None
        if isinstance(target, dict) and isinstance(source, dict) and last in source:
            target[last] = copy.deepcopy(source[last])
    return merged


def export_document(data: dict, name: str = "") -> dict:
    return {"format": EXPORT_FORMAT, "version": EXPORT_VERSION, "name": name, "settings": shareable(data)}


def read_document(text: str) -> tuple[str, dict]:
    """Name und Einstellungen aus einer geteilten Datei; ValueError, wenn es keine PopWin-Datei ist."""
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("Die Datei ist kein gültiges JSON.") from exc
    if not isinstance(document, dict) or document.get("format") != EXPORT_FORMAT:
        raise ValueError("Das ist keine PopWin-Einstellungsdatei.")
    settings = document.get("settings")
    if not isinstance(settings, dict):
        raise ValueError("In der Datei stehen keine Einstellungen.")
    return str(document.get("name") or ""), settings


def preset_file(name: str, folder: Path = PRESETS_DIR) -> Path:
    """Dateiname für ein Preset; Zeichen, die Windows in Dateinamen verbietet, fallen weg."""
    clean = "".join(char for char in name.strip() if char not in '<>:"/\\|?*' and ord(char) >= 32).strip(" .")
    if not clean:
        raise ValueError("Bitte gib dem Preset einen Namen.")
    return folder / f"{clean[:60]}.json"


def list_presets(folder: Path = PRESETS_DIR) -> list[str]:
    return sorted((file.stem for file in folder.glob("*.json")), key=str.lower) if folder.is_dir() else []


def _write_json(path: Path, document: dict) -> None:
    """Atomar schreiben; eine kurz gesperrte Zieldatei (OneDrive, Virenscanner) bekommt ein paar Wiederholungen."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(document, fh, indent=2, ensure_ascii=False)
        for attempt in range(len(SAVE_BACKOFF_S) + 1):
            try:
                os.replace(tmp, path)
                tmp = ""
                return
            except OSError:
                if attempt >= len(SAVE_BACKOFF_S):
                    raise
                time.sleep(SAVE_BACKOFF_S[attempt])
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def export_settings(config: "ConfigManager", path: Path, name: str = "") -> None:
    _write_json(Path(path), export_document(config.data, name))


def save_preset(config: "ConfigManager", name: str, folder: Path = PRESETS_DIR) -> Path:
    path = preset_file(name, folder)
    _write_json(path, export_document(config.data, name.strip()))
    return path


def import_settings(config: "ConfigManager", path: Path) -> str:
    """Übernimmt eine geteilte Datei oder ein Preset; gibt dessen Namen zurück."""
    name, settings = read_document(Path(path).read_text(encoding="utf-8"))
    config.data = apply_shared(config.data, settings)
    config.save()
    config.changed.emit("monitors")
    config.changed.emit("profile")
    return name


BACKUP_DIR = DATA_DIR / "backups"
BACKUPS_KEPT = 5


def list_backups(folder: Path = BACKUP_DIR) -> list[Path]:
    """Neueste zuerst. Der Dateiname trägt Datum und Uhrzeit, deshalb genügt die Sortierung nach Namen."""
    return sorted(folder.glob("settings-*.json"), key=lambda file: file.name, reverse=True) if folder.is_dir() else []


def backup_settings(path: Path = SETTINGS_PATH, folder: Path | None = None, stamp: str = "", keep: int = BACKUPS_KEPT) -> Path | None:
    """Hebt eine Kopie der Einstellungen auf und behält die letzten `keep`. Unverändertes und Unlesbares wird nicht
    noch einmal gesichert: Sonst verdrängten fünf gleiche oder eine kaputte Datei die brauchbaren Stände."""
    folder = folder or path.parent / "backups"
    try:
        text = path.read_text(encoding="utf-8")
        if not isinstance(json.loads(text), dict):
            return None
    except (OSError, ValueError):
        return None
    existing = list_backups(folder)
    try:
        if existing and existing[0].read_text(encoding="utf-8") == text:
            return None
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"settings-{stamp or time.strftime('%Y%m%d-%H%M%S')}.json"
        target.write_text(text, encoding="utf-8")
        for old in list_backups(folder)[keep:]:
            old.unlink(missing_ok=True)
    except OSError as exc:
        log.warning("Einstellungs-Backup nicht möglich: %s", exc)
        return None
    return target


def restore_backup(config: "ConfigManager", file: Path) -> None:
    """Holt einen gesicherten Stand zurück. Der gemerkte Zustand der Windows-Taskleiste bleibt der von jetzt:
    Mit dem alten Wert käme sie beim Beenden nicht richtig zurück."""
    loaded = json.loads(Path(file).read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("Das Backup enthält keine Einstellungen.")
    taskbar_state = config.data.get("shell", {}).get("saved_taskbar_state")
    _write_json(config.path, loaded)
    config._load_failed = False  # die Datei war eben schreibbar; ab jetzt gilt sie wieder (auch statt settings.session.json)
    config.data = config._load()
    config.data["shell"]["saved_taskbar_state"] = taskbar_state
    config.save()
    config.changed.emit("monitors")
    config.changed.emit("profile")


def delete_preset(name: str, folder: Path = PRESETS_DIR) -> None:
    preset_file(name, folder).unlink(missing_ok=True)
