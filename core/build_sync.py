"""Zwei Devbuilds abgleichen: Features (Code), Einstellungen und Nova-Daten in beide Richtungen.

Der Ordner des anderen Builds ist ein normaler Ordner (z. B. über Google Drive für Desktop). Verglichen wird mit dem
Stand vom letzten Abgleich (Prüfsummen, hier im Datenordner): Was nur auf einer Seite geändert wurde, wandert zur
anderen; haben beide dasselbe geändert, gewinnt die neuere Änderung. Code holt PopWin über den Paket-Import (Vorschau,
Sicherung, Rückgängig), Code für den anderen Build schreibt es dort ebenfalls als Import mit Sicherung. Einstellungen
für den anderen Build legt es in dessen Eingang; der andere Build übernimmt sie beim nächsten Start."""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from core import package_import

log = logging.getLogger(__name__)

PULL, PUSH, DELETE_HERE, DELETE_THERE = "pull", "push", "delete_here", "delete_there"
SKIP_PARTS = {"__pycache__", ".git", ".venv", "venv", "build", "dist", "release"}
SKIP_SUFFIXES = (".pyc", ".pyo", ".tmp", ".log", ".bak")
NOVA_SKIP = (".env", ".key", ".tmp")  # Keys liegen im Windows-Anmeldespeicher; Reste von Schreibvorgängen nie
STATE_DIR = "abgleich"
INBOX = "abgleich-eingang.json"  # Einstellungen und Hinweis für den anderen Build, übernimmt er beim Start
KINDS = ("features", "settings", "nova")


# --- Wo was liegt -----------------------------------------------------------------------
@dataclass(frozen=True)
class Build:
    """Ein Devbuild aus dem Quellordner: Code im Ordner, Daten unter config/ und nova/data/."""
    root: Path

    @property
    def config_dir(self) -> Path:
        return self.root / "config"

    @property
    def settings(self) -> Path:
        return self.config_dir / "settings.json"

    @property
    def nova(self) -> Path:
        return self.root / "nova" / "data"

    @property
    def backups(self) -> Path:
        return self.config_dir / "package-backups"


def is_build(folder: Path) -> bool:
    return (Path(folder) / "main.py").is_file() and (Path(folder) / "core").is_dir()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- Bestandsaufnahme -------------------------------------------------------------------
def feature_files(root: Path) -> dict[str, tuple[str, float]]:
    """Alle Code-Dateien, die ein Paket ändern dürfte: Pfad -> (Prüfsumme, Änderungszeit)."""
    found: dict[str, tuple[str, float]] = {}
    root = Path(root)
    tops = sorted(package_import.ALLOWED_TOP) + sorted(package_import.ALLOWED_FILES)
    for top in tops:
        start = root / top
        paths = [start] if start.is_file() else (start.rglob("*") if start.is_dir() else [])
        for path in paths:
            if not path.is_file() or path.suffix.lower() in SKIP_SUFFIXES:
                continue
            relative = path.relative_to(root).as_posix()
            if SKIP_PARTS & set(relative.split("/")) or not package_import.allowed(relative):
                continue
            try:
                found[relative] = (digest(path.read_bytes()), path.stat().st_mtime)
            except OSError:
                continue
    return found


def nova_files(folder: Path) -> dict[str, tuple[str, float]]:
    found: dict[str, tuple[str, float]] = {}
    folder = Path(folder)
    if not folder.is_dir():
        return found
    for path in folder.rglob("*"):
        if not path.is_file() or path.name.lower().endswith(NOVA_SKIP) or path.name.startswith("."):
            continue
        try:
            found[path.relative_to(folder).as_posix()] = (digest(path.read_bytes()), path.stat().st_mtime)
        except OSError:
            continue
    return found


def settings_leaves(data: dict) -> dict[str, object]:
    """Einstellungen ohne Privates (config_manager.shareable), flach: „abschnitt.schlüssel“ -> Wert."""
    from config.config_manager import shareable
    leaves: dict[str, object] = {}
    for key, value in shareable(data).items():
        if isinstance(value, dict) and value and all("." not in str(inner) for inner in value):
            for inner, item in value.items():
                leaves[f"{key}.{inner}"] = item
        else:
            leaves[key] = value
    return leaves


def read_settings(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def value_hash(value) -> str:
    return digest(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8"))


# --- Entscheiden ------------------------------------------------------------------------
def diff_states(base: dict[str, str] | None, mine: dict[str, tuple[str, float]],
                theirs: dict[str, tuple[str, float]]) -> list[tuple[str, str]]:
    """(Aktion, Pfad) je Unterschied. base None = erster Abgleich: Fehlendes kommt dazu, sonst gewinnt das Neuere.
    Danach: nur eine Seite geändert -> zur anderen; beide -> das Neuere; gelöscht gegen geändert -> Geändertes bleibt."""
    actions = []
    for path in sorted(set(mine) | set(theirs)):
        m, t = mine.get(path), theirs.get(path)
        if m and t and m[0] == t[0]:
            continue
        newer_here = (m[1] if m else 0) >= (t[1] if t else 0)
        if base is None:
            if m is None:
                actions.append((PULL, path))
            elif t is None:
                actions.append((PUSH, path))
            else:
                actions.append((PUSH if newer_here else PULL, path))
            continue
        b = base.get(path)
        mine_changed = (m[0] if m else None) != b
        theirs_changed = (t[0] if t else None) != b
        if theirs_changed and not mine_changed:
            actions.append((DELETE_HERE if t is None else PULL, path))
        elif mine_changed and not theirs_changed:
            actions.append((DELETE_THERE if m is None else PUSH, path))
        elif mine_changed and theirs_changed:
            if m is None:
                actions.append((PULL, path))  # hier gelöscht, dort geändert: Änderung bleibt
            elif t is None:
                actions.append((PUSH, path))
            else:
                actions.append((PUSH if newer_here else PULL, path))
    return actions


@dataclass
class Plan:
    here: Build
    there: Build
    kinds: tuple[str, ...]
    base: dict
    states: dict = field(default_factory=dict)  # Art -> (meins, deins), je Pfad (Prüfsumme, Zeit)
    actions: dict = field(default_factory=dict)  # Art -> [(Aktion, Pfad)]
    values: dict = field(default_factory=dict)  # Einstellungen: (meine, deine) flach

    def count(self, kind: str, action: str) -> int:
        return sum(1 for done, _path in self.actions.get(kind, []) if done == action)


def state_file(here: Build, there: Build) -> Path:
    name = hashlib.sha1(str(Path(there.root).resolve()).lower().encode("utf-8")).hexdigest()[:12]
    return here.backups / STATE_DIR / f"{name}.json"


def load_base(here: Build, there: Build) -> dict:
    try:
        data = json.loads(state_file(here, there).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_base(here: Build, there: Build, base: dict) -> None:
    target = state_file(here, there)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")


def compare(here: Build, there: Build, kinds: tuple[str, ...] = KINDS) -> Plan:
    plan = Plan(here, there, tuple(kinds), load_base(here, there))
    if "features" in kinds:
        plan.states["features"] = (feature_files(here.root), feature_files(there.root))
    if "nova" in kinds:
        plan.states["nova"] = (nova_files(here.nova), nova_files(there.nova))
    if "settings" in kinds:
        mine, theirs = settings_leaves(read_settings(here.settings)), settings_leaves(read_settings(there.settings))
        plan.values = {"mine": mine, "theirs": theirs}
        times = [p.stat().st_mtime if p.is_file() else 0 for p in (here.settings, there.settings)]
        plan.states["settings"] = ({k: (value_hash(v), times[0]) for k, v in mine.items()},
                                   {k: (value_hash(v), times[1]) for k, v in theirs.items()})
    for kind, (mine, theirs) in plan.states.items():
        known = plan.base.get(kind)
        plan.actions[kind] = diff_states(known if isinstance(known, dict) else None, mine, theirs)
    return plan


# --- Ausführen --------------------------------------------------------------------------
def pull_package(plan: Plan) -> package_import.Package | None:
    """Code vom anderen Build als Paket im Speicher: Vorschau und Import wie jedes Paket. Ausgangsstand ist der
    eigene Stand, Entscheidungen „neuer gewinnt“ sind schon gefallen, also keine Rückfragen."""
    files, entries, deleted = {}, [], []
    mine = plan.states.get("features", ({}, {}))[0]
    for action, path in plan.actions.get("features", []):
        if action == PULL:
            data = (plan.there.root / path).read_bytes()
            files[path] = data
            entries.append({"path": path, "sha256": digest(data), "size": len(data),
                            "base_sha256": mine[path][0] if path in mine else None})
        elif action == DELETE_HERE:
            deleted.append(path)
    if not files and not deleted:
        return None
    manifest = {"format": package_import.FORMAT, "version": 2, "name": f"Vom anderen Build ({plan.there.root.name})",
                "files": entries, "deleted": deleted, "origin": "build_sync"}
    return package_import.Package(plan.there.root, manifest, files, signer="build_sync")


def push_features(plan: Plan) -> int:
    """Code zum anderen Build: dort als Import mit Sicherung (rückgängig machbar), wirkt nach dessen Neustart."""
    files, entries, deleted = {}, [], []
    theirs = plan.states.get("features", ({}, {}))[1]
    for action, path in plan.actions.get("features", []):
        if action == PUSH:
            data = (plan.here.root / path).read_bytes()
            files[path] = data
            entries.append({"path": path, "sha256": digest(data), "size": len(data),
                            "base_sha256": theirs[path][0] if path in theirs else None})
        elif action == DELETE_THERE:
            deleted.append(path)
    if not files and not deleted:
        return 0
    manifest = {"format": package_import.FORMAT, "version": 2, "name": f"Vom anderen Build ({plan.here.root.name})",
                "files": entries, "deleted": deleted, "origin": "build_sync"}
    package = package_import.Package(plan.here.root, manifest, files, signer="build_sync")
    changes = package_import.plan(package, plan.there.root)
    package_import.apply(package, changes, set(), plan.there.root, plan.there.backups)
    return len(files) + len(deleted)


def _copy_with_backup(source: Path | None, target: Path, backup_root: Path, relative: str) -> None:
    if target.is_file():
        keep = backup_root / relative
        keep.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, keep)
    if source is None:
        target.unlink(missing_ok=True)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".abgleich.tmp")
    shutil.copy2(source, temporary)
    os.replace(temporary, target)


def sync_nova(plan: Plan) -> tuple[int, int]:
    """Nova-Daten je Datei kopieren, überschriebenes vorher gesichert (beide Seiten)."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    pulled = pushed = 0
    for action, path in plan.actions.get("nova", []):
        if action in (PULL, DELETE_HERE):
            source = plan.there.nova / path if action == PULL else None
            _copy_with_backup(source, plan.here.nova / path, plan.here.backups / f"abgleich-nova-{stamp}", path)
            pulled += 1
        else:
            source = plan.here.nova / path if action == PUSH else None
            _copy_with_backup(source, plan.there.nova / path, plan.there.backups / f"abgleich-nova-{stamp}", path)
            pushed += 1
    return pulled, pushed


def settings_changes(plan: Plan) -> tuple[dict[str, object], dict[str, object]]:
    """(hierher übernehmen, dorthin schicken) als „pfad“ -> Wert; gelöschte Schlüssel bleiben unberührt."""
    mine, theirs = plan.values.get("mine", {}), plan.values.get("theirs", {})
    incoming = {path: copy.deepcopy(theirs[path]) for action, path in plan.actions.get("settings", [])
                if action == PULL and path in theirs}
    outgoing = {path: copy.deepcopy(mine[path]) for action, path in plan.actions.get("settings", [])
                if action == PUSH and path in mine}
    return incoming, outgoing


def send_to_inbox(there: Build, settings: dict[str, object], note: str) -> None:
    """Einstellungen und Hinweis für den anderen Build; er übernimmt sie beim nächsten Start (take_inbox)."""
    target = there.backups / INBOX
    try:
        current = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        current = {}
    current.setdefault("settings", {}).update(settings)
    if note:
        current.setdefault("notes", []).append(note)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(current, ensure_ascii=False), encoding="utf-8")


def take_inbox(here: Build) -> tuple[dict[str, object], list[str]]:
    """Beim Start: was der andere Build geschickt hat. Die Datei ist danach weg."""
    target = here.backups / INBOX
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, []
    target.unlink(missing_ok=True)
    settings = data.get("settings") if isinstance(data.get("settings"), dict) else {}
    notes = [str(n) for n in data.get("notes", [])] if isinstance(data.get("notes"), list) else []
    return settings, notes


def agreed_base(plan: Plan, skipped: dict[str, set[str]] | None = None) -> dict:
    """Stand nach dem Abgleich für das nächste Mal. Nicht ausgeführte Aktionen (z. B. Import abgebrochen) behalten
    den alten Stand, damit sie beim nächsten Mal wieder auftauchen."""
    skipped = skipped or {}
    base = copy.deepcopy(plan.base)
    for kind, (mine, theirs) in plan.states.items():
        old = base.get(kind) if isinstance(base.get(kind), dict) else {}
        result: dict[str, str] = {}
        decided = dict((path, action) for action, path in plan.actions.get(kind, []))
        for path in set(mine) | set(theirs) | set(old):
            if path in skipped.get(kind, set()):
                if path in old:
                    result[path] = old[path]
                continue
            action = decided.get(path)
            if action is None:
                value = (mine.get(path) or theirs.get(path) or (old.get(path),))[0]
            elif action in (PULL, DELETE_HERE):
                value = theirs[path][0] if path in theirs else None
            else:
                value = mine[path][0] if path in mine else None
            if value:
                result[path] = value
        base[kind] = result
    return base
