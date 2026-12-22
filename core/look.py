"""Look an Freunde schicken: Design, Leisten und Widgets als eine .popwin-look-Datei mit Vorschaubild.

Hinein kommt nur, was hier aufgezählt ist, nicht die ganzen Einstellungen: keine Notizen, keine angehefteten Apps, kein
eigener Text, keine Pfade. Beim Einlesen gilt dasselbe noch einmal, denn die Datei kommt von jemand anderem."""
from __future__ import annotations

import copy
import io
import json
import math
import uuid
import zipfile
from pathlib import Path

from config.config_manager import MONITOR_DEFAULTS
from core import theme_maker

FORMAT, VERSION = "popwin-look", 1
SUFFIX = ".popwin-look"
DESIGN, BARS, WIDGETS = "design", "bars", "widgets"
PARTS = (DESIGN, BARS, WIDGETS)
DESIGN_KEYS = ("theme", "icon_tiles", "tile_shape")  # Hell und Dunkel nicht: Das folgt bei jedem dem eigenen Windows
PRIVATE_BAR_FIELDS = ("top_text", "show_top_text", "show_shelf")
MAX_JSON, MAX_PICTURE = 512 * 1024, 4 * 1024 ** 2
MAX_WIDGETS = 40
MAX_NUMBER = 4000
JSON_NAME, PICTURE_NAME = "look.json", "vorschau.png"


def _plain(value) -> bool:
    if isinstance(value, bool):
        return True
    if isinstance(value, (int, float)):
        return math.isfinite(value) and abs(value) <= MAX_NUMBER
    return isinstance(value, str) and len(value) <= 60 and not any(sign in value for sign in "/\\<>\n")


def clean_bars(values) -> dict:
    """Nur bekannte Felder mit der passenden Art von Wert."""
    result = {}
    for key, value in (values if isinstance(values, dict) else {}).items():
        if key not in MONITOR_DEFAULTS or key in PRIVATE_BAR_FIELDS:
            continue
        default = MONITOR_DEFAULTS[key]
        if isinstance(default, list):
            if isinstance(value, list) and len(value) <= 40 and all(isinstance(item, str) and _plain(item) for item in value):
                result[key] = list(value)
        elif type(value) is type(default) and _plain(value) and not (isinstance(value, int) and value < 0):
            result[key] = value
    return result


def clean_widgets(items) -> list[dict]:
    """Art, Platz (Anteil am Bildschirm) und Aussehen; Inhalte wie Notizen nie."""
    result = []
    for item in (items if isinstance(items, list) else [])[:MAX_WIDGETS]:
        if not isinstance(item, dict) or not isinstance(item.get("type"), str):
            continue
        try:
            place = {key: min(1.0, max(0.0, float(item.get(key, 0.1)))) for key in ("x", "y")}
            opacity = min(1.0, max(0.2, float(item.get("opacity", 1.0))))
        except (TypeError, ValueError):
            continue
        options = item.get("options") if isinstance(item.get("options"), dict) else {}
        result.append({"type": item["type"][:40], **place, "opacity": opacity,
                       "z": "overlay" if item.get("z") == "overlay" else "desktop",
                       "options": {str(key)[:40]: value for key, value in list(options.items())[:30] if _plain(value)}})
    return result


def collect(config, bar_key: str | None, area: tuple[int, int, int, int], custom_folder: Path | None = None) -> dict:
    """Der jetzige Look. `area`: x, y, Breite, Höhe des Hauptbildschirms, `bar_key` dessen Kennung."""
    x, y, width, height = area
    bars = clean_bars(config.monitor(bar_key))
    design = {key: config.get(key) for key in DESIGN_KEYS}
    custom = {name: spec for name in {design["theme"], bars.get("theme", "")} if theme_maker.is_custom(name)
              for spec in [theme_maker.load_spec(name, custom_folder)] if spec}
    widgets = [{**item, "x": (item.get("x", 0) - x) / max(1, width), "y": (item.get("y", 0) - y) / max(1, height)}
               for item in config.get("widgets") or []]
    return {"format": FORMAT, "version": VERSION, DESIGN: design, BARS: bars, WIDGETS: clean_widgets(widgets),
            "themes": copy.deepcopy(custom)}


def write(path: Path, look: dict, name: str, picture: bytes) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(JSON_NAME, json.dumps({**look, "name": name.strip()[:60]}, ensure_ascii=False, indent=1))
        archive.writestr(PICTURE_NAME, picture)


def read(path: Path) -> tuple[dict, bytes]:
    """Geprüfter Look und Vorschaubild; ValueError, wenn die Datei keiner ist."""
    try:
        with zipfile.ZipFile(io.BytesIO(Path(path).read_bytes())) as archive:
            document = json.loads(_member(archive, JSON_NAME, MAX_JSON))
            picture = _member(archive, PICTURE_NAME, MAX_PICTURE) if PICTURE_NAME in archive.namelist() else b""
    except (zipfile.BadZipFile, KeyError, UnicodeDecodeError, json.JSONDecodeError, RuntimeError, NotImplementedError) as exc:
        raise ValueError("Das ist keine PopWin-Look-Datei.") from exc
    if not isinstance(document, dict) or document.get("format") != FORMAT:
        raise ValueError("Das ist keine PopWin-Look-Datei.")
    if not isinstance(document.get("version"), int) or document["version"] > VERSION:
        raise ValueError("Diese Datei kommt aus einem neueren PopWin.")
    design = document.get(DESIGN) if isinstance(document.get(DESIGN), dict) else {}
    themes = document.get("themes") if isinstance(document.get("themes"), dict) else {}
    return {"name": str(document.get("name") or "")[:60],
            DESIGN: {key: design[key] for key in DESIGN_KEYS if isinstance(design.get(key), str) and _plain(design[key])},
            BARS: clean_bars(document.get(BARS)), WIDGETS: clean_widgets(document.get(WIDGETS)),
            "themes": {name: theme_maker.clean_spec(spec) for name, spec in list(themes.items())[:4]
                       if theme_maker.is_custom(name) and isinstance(spec, dict)}}, picture


def _member(archive: zipfile.ZipFile, name: str, limit: int) -> bytes:
    if archive.getinfo(name).file_size > limit:
        raise ValueError("Die Datei ist zu groß.")
    with archive.open(name) as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Die Datei ist zu groß.")
    return data


def apply(config, look: dict, parts: set[str], area: tuple[int, int, int, int], known_themes: set[str], known_widgets: set[str],
          custom_folder: Path | None = None) -> dict:
    """Übernimmt die gewählten Teile und gibt zurück, was `restore` für „Rückgängig“ braucht."""
    before = copy.deepcopy({key: config.data.get(key) for key in (*DESIGN_KEYS, "monitor_shared", "monitors", "widgets")})
    names = {}
    if parts & {DESIGN, BARS}:
        used = ({look[DESIGN].get("theme")} if DESIGN in parts else set()) | ({look[BARS].get("theme")} if BARS in parts else set())
        # Ein eigenes Theme kommt als neues dazu und überschreibt nie eins von hier
        names = {name: theme_maker.save_spec(spec, folder=custom_folder) for name, spec in look["themes"].items() if name in used}
    valid = known_themes | set(names.values())
    if DESIGN in parts:
        for key, value in look[DESIGN].items():
            value = names.get(value, value) if key == "theme" else value
            if key == "theme" and value not in valid:
                continue
            config.data[key] = value
    if BARS in parts:
        bars = dict(look[BARS])
        if "theme" in bars:
            bars["theme"] = names.get(bars["theme"], bars["theme"])
            if bars["theme"] and bars["theme"] not in valid:
                del bars["theme"]
        config.data["monitor_shared"] = {**config.data["monitor_shared"], **bars}
        for own in config.data["monitors"].values():
            own.update(copy.deepcopy(bars))
    if WIDGETS in parts:
        x, y, width, height = area
        kept = [item for item in config.data["widgets"] if item.get("data")]  # Notizen und Ähnliches gehören dir
        new = [{"id": uuid.uuid4().hex[:8], "type": item["type"], "x": x + round(item["x"] * width),
                "y": y + round(item["y"] * height), "z": item["z"], "opacity": item["opacity"], "data": {},
                "options": dict(item["options"])} for item in look[WIDGETS] if item["type"] in known_widgets]
        config.data["widgets"] = kept + new
    config.save()
    return before


def restore(config, before: dict) -> None:
    config.data.update(copy.deepcopy(before))
    config.save()
