"""Merkliste geparkter Fenster (Live-Bild: statt minimieren aus dem Bild geschoben).

Steht in einer kleinen Datei im Datenordner, damit nach einem Absturz von PopWin der Wächter (core/taskbar_watchdog.py)
jedes geparkte Fenster an seinen Platz zurückholt. Ohne PopWin bliebe es sonst bis auf einen schmalen Streifen
außerhalb des Bildschirms."""
from __future__ import annotations

import json
import logging
from pathlib import Path

from core.paths import DATA_DIR

log = logging.getLogger(__name__)

PARK_FILE = DATA_DIR / "geparkte-fenster.json"


def load(path: Path | None = None) -> list[dict]:
    try:
        data = json.loads(Path(path or PARK_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [entry for entry in data if isinstance(entry, dict) and entry.get("hwnd")] if isinstance(data, list) else []


def save(entries: list[dict], path: Path | None = None) -> None:
    path = Path(path or PARK_FILE)
    try:
        if entries:
            Path(path).write_text(json.dumps(entries), encoding="utf-8")
        else:
            Path(path).unlink(missing_ok=True)
    except OSError as exc:
        log.warning("Geparkte Fenster nicht gemerkt: %s", exc)


def restore_all(path: Path | None = None) -> int:
    """Alle gemerkten Fenster zurückholen (ohne sie nach vorn zu holen) und die Liste leeren."""
    from core import win_api
    entries = load(path)
    for entry in entries:
        try:
            win_api.unpark_window(entry, activate=False)
        except OSError:
            continue
    save([], path)
    return len(entries)
