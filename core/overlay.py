"""Importierte Pakete in der installierten PopWin.exe.

In der EXE liegen Code, Themes und Sprachdateien eingepackt; ein Paket kann sie dort nicht ersetzen. Stattdessen landen
seine Dateien im Overlay-Ordner unter AppData, und PopWin lädt beim Start zuerst von dort. Beim Arbeiten aus dem
Quellordner gibt es kein Overlay: Dort ersetzt ein Paket die Dateien direkt.

Sicherheitsnetze:
- Nach einem Update der EXE passen alte Pakete nicht mehr; das Overlay wird dann beiseitegelegt.
- Kam PopWin beim letzten Start mit Overlay nicht hoch, wird das Overlay ebenfalls beiseitegelegt, damit niemand durch
  ein kaputtes Paket ausgesperrt ist. Die Dateien bleiben im Ordner `overlay-aus-…` erhalten."""
from __future__ import annotations

import importlib.abc
import importlib.util
import json
import logging
import sys
import time
from pathlib import Path

from core.paths import DATA_DIR, FROZEN, ROOT

log = logging.getLogger(__name__)
OVERLAY_DIR = DATA_DIR / "overlay"
STATE_FILE = "overlay.json"
GUARD_FILE = ".startet"  # liegt nur während des Starts da; findet ihn der nächste Start, ging etwas schief
disabled_reason = ""  # warum das Overlay bei diesem Start beiseitegelegt wurde (für einen Hinweis in der Oberfläche)
_active = False


def active() -> bool:
    return _active


def resource(relative: str) -> Path:
    """Pfad einer Datei aus PopWin (z. B. „themes/aurora.qss“): aus dem Overlay, wenn ein Paket sie geliefert hat."""
    if _active:
        candidate = OVERLAY_DIR / relative
        if candidate.is_file():
            return candidate
    return ROOT / relative


class OverlayFinder(importlib.abc.MetaPathFinder):
    """Findet Module zuerst im Overlay; alles andere lädt weiter aus der EXE."""

    def __init__(self, root: Path):
        self.root = root

    def find_spec(self, fullname, path=None, target=None):
        parts = fullname.split(".")
        folder = self.root.joinpath(*parts)
        if (folder / "__init__.py").is_file():
            return importlib.util.spec_from_file_location(fullname, folder / "__init__.py",
                                                          submodule_search_locations=[str(folder)])
        module = self.root.joinpath(*parts[:-1], parts[-1] + ".py")
        if module.is_file():
            return importlib.util.spec_from_file_location(fullname, module)
        return None


def _set_aside(reason: str, root: Path = OVERLAY_DIR) -> None:
    global disabled_reason
    target = root.with_name(f"overlay-aus-{time.strftime('%Y%m%d-%H%M%S')}")
    try:
        root.rename(target)
        log.warning("Overlay beiseitegelegt (%s): %s", reason, target)
    except OSError as exc:
        log.error("Overlay ließ sich nicht beiseitelegen (%s): %s", reason, exc)
    disabled_reason = reason


def check(root: Path, version: str, guard: bool = True) -> str:
    """Prüft das Overlay vor dem Start: leer = benutzen, sonst der Grund, es beiseitezulegen."""
    if guard and (root / GUARD_FILE).exists():
        return "start"
    try:
        state = json.loads((root / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""  # ohne Angabe: benutzen (etwa ein Overlay, das gerade erst angelegt wird)
    if state.get("version") and state.get("version") != version:
        return "update"
    return ""


def install(root: Path = OVERLAY_DIR, frozen: bool = FROZEN, guard: bool = True) -> bool:
    """Ganz früh beim Start aufrufen, vor allen anderen PopWin-Modulen. Nur in der EXE und nur mit Overlay aktiv.
    `guard` nur für PopWin selbst: Die Apps (Explorer, Editor …) starten, während PopWin läuft, und dürfen den
    Startschutz weder anlegen noch als Fehlstart deuten."""
    global _active
    if _active or not frozen or not root.is_dir():
        return _active
    from core.version import VERSION
    reason = check(root, VERSION, guard)
    if reason and (guard or reason == "update"):
        if guard:
            _set_aside(reason, root)
        return False
    if guard:
        try:
            (root / GUARD_FILE).write_text(str(time.time()), encoding="ascii")
        except OSError:
            pass
    sys.meta_path.insert(0, OverlayFinder(root))
    _active = True
    log.info("Overlay aktiv: %s", root)
    return True


def started(root: Path = OVERLAY_DIR) -> None:
    """PopWin ist sauber hochgekommen: Der Startschutz kann weg."""
    if _active:
        (root / GUARD_FILE).unlink(missing_ok=True)


def run_newer_main(current: str, root: Path = OVERLAY_DIR) -> bool:
    """Bringt ein Paket ein neues main.py mit, läuft dieses statt des eingebauten. True, wenn es gelaufen ist."""
    candidate = root / "main.py"
    if not _active or not candidate.is_file() or Path(current).resolve() == candidate.resolve():
        return False
    import runpy
    runpy.run_path(str(candidate), run_name="__main__")
    return True


def mark_version(root: Path = OVERLAY_DIR) -> None:
    """Nach einem Import: festhalten, für welche PopWin-Version das Overlay gilt."""
    from core.version import VERSION
    root.mkdir(parents=True, exist_ok=True)
    (root / STATE_FILE).write_text(json.dumps({"version": VERSION}), encoding="utf-8")
