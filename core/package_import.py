"""Pakete importieren („Import from Package“): neue oder geänderte PopWin-Dateien aus einer .popwinpkg- oder .zip-Datei.

Ein Paket enthält `popwin-feature.json` (Manifest) und die Dateien unter `files/<pfad>`.
- Format 1: Pfad, SHA-256 und Größe je Datei. Format 2 zusätzlich `base_sha256`, den Stand der Datei, auf dem das Paket
  aufbaut (oder null für neue Dateien). Daran erkennt der Import Dateien, die man selbst geändert hat.
- `signature` (optional): Ed25519 über das Manifest ohne die Signatur. Weil das Manifest die Prüfsumme jeder Datei
  enthält, deckt sie den ganzen Inhalt ab. Signierte Pakete mit bekanntem Schlüssel gelten als vertrauenswürdig.

Wohin geschrieben wird: aus dem Quellordner direkt in die Dateien, in der installierten EXE ins Overlay
(siehe core/overlay.py). Vor jedem Schreiben sichert der Import den alten Stand; „Rückgängig“ stellt ihn wieder her.
Reine Logik, ohne Oberfläche."""
from __future__ import annotations

import base64
import difflib
import hashlib
import json
import logging
import shutil
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from core import ed25519, start_guard
from core.paths import FROZEN

log = logging.getLogger(__name__)
FORMAT = "popwin-feature"
MANIFEST = "popwin-feature.json"
SUFFIX = ".popwinpkg"
MAX_FILES = 2000
MAX_BYTES = 64 * 1024 * 1024
# Öffentliche Prüfschlüssel; der geheime Teil liegt nie im Repo.
TRUSTED_KEYS = {"popwin-1": "1ae4b63a42f6be6d82ae7eec617049cf9abb889aa9a1e789fce0cf504a8d3a26"}
# Was ein Paket ändern darf: Programmteile, Themes, Sprachdateien und Doku. Nie Einstellungen, Daten, Version oder
# Skripte, die Windows direkt ausführen würde.
ALLOWED_TOP = {"core", "ui", "assets", "themes", "explorer", "editor", "terminal", "studio", "stream", "tts", "wallpaper",
               "extensions", "tests", "tools", "docs"}
ALLOWED_FILES = {"main.py", "popwin_lite.py", "config/config_manager.py", "README.md", "README.de.md", "FEATURES.md",
                 "TESTANLEITUNG.md", "CHANGELOG.md", "CLAUDE.md", "requirements.txt"}
BLOCKED_FILES = {"core/version.py"}
BLOCKED_SUFFIXES = {".bat", ".cmd", ".exe", ".dll", ".ps1", ".vbs", ".lnk", ".msi", ".reg", ".pyd", ".scr"}


class PackageError(ValueError):
    """Die Datei ist kein (gültiges) PopWin-Paket; der Text erklärt, warum."""


@dataclass
class Package:
    source: Path
    manifest: dict
    files: dict[str, bytes]
    signer: str = ""  # Name des bekannten Schlüssels, leer = unsigniert oder unbekannt
    bad_signature: bool = False  # signiert, aber die Signatur passt nicht (verändert?)

    @property
    def name(self) -> str:
        return str(self.manifest.get("name") or self.source.stem)

    @property
    def changelog(self) -> list[str]:
        return [str(line) for line in self.manifest.get("changelog") or []]

    @property
    def deleted(self) -> list[str]:
        return [str(path) for path in self.manifest.get("deleted") or []]


@dataclass
class Change:
    path: str
    kind: str  # new, update, same, local (selbst geändert), delete
    local: bytes | None = None
    incoming: bytes | None = None
    older: bool = False  # das Paket bringt einen Stand mit, den ein späterer Import schon ersetzt hat

    @property
    def needs_choice(self) -> bool:
        return self.kind == "local"


@dataclass
class Record:
    folder: Path
    name: str
    created: float
    root: str
    written: list[str] = field(default_factory=list)  # überschrieben oder neu angelegt
    added: list[str] = field(default_factory=list)  # davon vorher nicht vorhanden
    deleted: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)  # selbst geändert und bewusst behalten
    undone: bool = False


# --- Pfade ---------------------------------------------------------------------------------
def allowed(path: str) -> bool:
    pure = PurePosixPath(path)
    if not path or pure.is_absolute() or ".." in pure.parts or "\\" in path or ":" in path:
        return False
    if path in BLOCKED_FILES or pure.suffix.lower() in BLOCKED_SUFFIXES:
        return False
    if path in ALLOWED_FILES:
        return True
    return len(pure.parts) > 1 and pure.parts[0] in ALLOWED_TOP


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- Signatur ------------------------------------------------------------------------------
def canonical(manifest: dict) -> bytes:
    """Das Manifest ohne Signatur in fester Form; genau diese Bytes werden signiert."""
    rest = {key: value for key, value in manifest.items() if key != "signature"}
    return json.dumps(rest, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sign_manifest(manifest: dict, key_id: str, secret: bytes) -> dict:
    signature = ed25519.sign(secret, canonical(manifest))
    return {**manifest, "signature": {"key": key_id, "ed25519": base64.b64encode(signature).decode("ascii")}}


def check_signature(manifest: dict, keys: dict[str, str] | None = None) -> tuple[str, bool]:
    """(Schlüsselname, Signatur kaputt). Unsigniert oder unbekannter Schlüssel: ("", False)."""
    keys = TRUSTED_KEYS if keys is None else keys
    signature = manifest.get("signature")
    if not isinstance(signature, dict):
        return "", False
    key_id = str(signature.get("key") or "")
    public = keys.get(key_id)
    if not public:
        return "", False
    try:
        raw = base64.b64decode(str(signature.get("ed25519") or ""), validate=True)
    except ValueError:
        return "", True
    if ed25519.verify(bytes.fromhex(public), canonical(manifest), raw):
        return key_id, False
    return "", True


# --- Lesen -----------------------------------------------------------------------------------
def read(source: Path) -> Package:
    source = Path(source)
    try:
        archive = zipfile.ZipFile(source)
    except (OSError, zipfile.BadZipFile) as exc:
        raise PackageError("Die Datei ist kein PopWin-Paket (kein gültiges Archiv).") from exc
    with archive:
        try:
            manifest = json.loads(archive.read(MANIFEST).decode("utf-8"))
        except KeyError as exc:
            raise PackageError("Im Paket fehlt die Beschreibung (popwin-feature.json).") from exc
        except ValueError as exc:
            raise PackageError("Die Beschreibung im Paket ist beschädigt.") from exc
        if not isinstance(manifest, dict) or manifest.get("format") != FORMAT or manifest.get("version") not in (1, 2):
            raise PackageError("Dieses Paketformat kennt PopWin nicht.")
        entries = manifest.get("files")
        if not isinstance(entries, list) or len(entries) > MAX_FILES:
            raise PackageError("Die Dateiliste im Paket ist ungültig.")
        files: dict[str, bytes] = {}
        total = 0
        for entry in entries:
            path = str((entry or {}).get("path") or "")
            if not allowed(path):
                raise PackageError(f"Das Paket will eine Datei ändern, die es nicht darf: {path}")
            try:
                data = archive.read(f"files/{path}")
            except KeyError as exc:
                raise PackageError(f"Im Paket fehlt die Datei {path}.") from exc
            total += len(data)
            if total > MAX_BYTES:
                raise PackageError("Das Paket ist zu groß.")
            if sha256(data) != entry.get("sha256"):
                raise PackageError(f"Die Datei {path} im Paket ist beschädigt oder wurde verändert.")
            files[path] = data
        for path in manifest.get("deleted") or []:
            if not allowed(str(path)):
                raise PackageError(f"Das Paket will eine Datei löschen, die es nicht darf: {path}")
    signer, bad = check_signature(manifest)
    return Package(source, manifest, files, signer, bad)


# --- Plan ----------------------------------------------------------------------------------
def _current(root: Path, path: str, pending: dict[str, bytes | None] | None) -> bytes | None:
    """Stand einer Datei: wie ihn frühere Pakete der Warteschlange hinterlassen, sonst wie er auf der Platte liegt."""
    if pending is not None and path in pending:
        return pending[path]
    target = root / path
    return target.read_bytes() if target.is_file() else None


def older_states(backups: Path, root: Path) -> dict[str, set[str]]:
    """Pfad -> Prüfsummen aller Stände, die frühere Importe ersetzt haben: aus ihren Sicherungen und aus den Ständen,
    die ihre Pakete als überholt kannten."""
    states: dict[str, set[str]] = {}
    for record in records(backups):
        if record.undone or Path(record.root) != Path(root):
            continue
        for path in record.written + record.deleted:
            saved = record.folder / "files" / path
            if saved.is_file():
                states.setdefault(path, set()).add(sha256(saved.read_bytes()))
        try:
            _add_known(states, json.loads((record.folder / FILES_FILE).read_text(encoding="utf-8")), set(record.kept))
        except (OSError, ValueError):
            continue  # Import aus einem PopWin, das die Liste noch nicht aufhob
    return states


def _add_known(states: dict[str, set[str]], entries: list[dict], skip: set[str]) -> None:
    for entry in entries:
        if entry["path"] not in skip:
            states.setdefault(entry["path"], set()).update(
                {entry.get("base_sha256"), *(entry.get("known_sha256") or [])} - {None, entry.get("sha256")})


def older_after(states: dict[str, set[str]], package: Package, keep: set[str]) -> dict[str, set[str]]:
    """Wie `older_states`, wenn dieses Paket der Warteschlange auch noch importiert ist."""
    result = {path: set(known) for path, known in states.items()}
    _add_known(result, package.manifest.get("files", []), keep)
    return result


def plan(package: Package, root: Path, pending: dict[str, bytes | None] | None = None,
         older: dict[str, set[str]] | None = None) -> list[Change]:
    """Was der Import an jeder Datei täte. „local“ heißt: selbst geändert oder neuer als das Paket (`Change.older`), der
    Mensch entscheidet. `pending`: Stände, die Pakete davor in der Warteschlange schon schreiben (Pfad -> Inhalt,
    None = gelöscht). `older`: überholte Stände aus `older_states`."""
    changes = []
    entries = {entry["path"]: entry for entry in package.manifest["files"]}
    for path, data in package.files.items():
        local = _current(root, path, pending)
        entry = entries[path]
        if local is None:
            kind = "new"
        elif sha256(local) == entry["sha256"]:
            kind = "same"
        elif package.manifest.get("version", 1) >= 2:
            base = entry.get("base_sha256")
            known = {base, *(entry.get("known_sha256") or [])} - {None}  # Multipaket: auch jeder Zwischenstand
            kind = "update" if sha256(local) in known else "local"
        else:
            kind = "update"  # Format 1 kennt den Ausgangsstand nicht
        # Kennt das Paket den jetzigen Stand, will es ihn bewusst ersetzen, auch wenn es ein früherer Inhalt ist.
        old = kind in ("local", "update") and entry["sha256"] in (older or {}).get(path, ())
        if old and package.manifest.get("version", 1) < 2:
            kind = "local"
        changes.append(Change(path, kind, local, data, old and kind == "local"))
    for path in package.deleted:
        local = _current(root, path, pending)
        if local is not None:
            changes.append(Change(path, "delete", local, None))
    return sorted(changes, key=lambda change: change.path)


def after(changes: list[Change], keep: set[str], pending: dict[str, bytes | None]) -> dict[str, bytes | None]:
    """Stände nach diesem Paket, für die Vorschau des nächsten in der Warteschlange."""
    result = dict(pending)
    for change in changes:
        if change.kind != "same" and change.path not in keep:
            result[change.path] = change.incoming
    return result


def builds_on(newer: list[dict], older: list[dict]) -> bool:
    """Kennt `newer` (Dateiliste eines Manifests) einen Stand, den `older` schreibt, als überholt?"""
    made = {entry["path"]: entry.get("sha256") for entry in older}
    return any(made.get(entry["path"]) not in (None, entry.get("sha256"))
               and made[entry["path"]] in (entry.get("base_sha256"), *(entry.get("known_sha256") or []))
               for entry in newer)


def superseded_by(package: Package, backups: Path, root: Path) -> str:
    """Name eines schon importierten Pakets, das neuer ist als dieses, sonst leer."""
    files = package.manifest.get("files", [])
    for record in records(backups):
        if record.undone or Path(record.root) != Path(root):
            continue
        try:
            known = json.loads((record.folder / FILES_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # Import aus einem PopWin, das die Liste noch nicht aufhob
        if builds_on(known, files) and not builds_on(files, known):
            return record.name
    return ""


def chain_order(packages: list[Package]) -> list[Package]:
    """Reihenfolge, in der die Pakete aufeinander aufbauen: B kommt nach A, wenn B als Ausgangs- oder Zwischenstand
    einer Datei kennt, was A dort hinschreibt. Sonst bleibt die bisherige Reihenfolge (stabil)."""
    files = [pkg.manifest.get("files", []) for pkg in packages]
    before = {index: {earlier for earlier in range(len(packages))
                      if earlier != index and builds_on(files[index], files[earlier])} for index in range(len(packages))}
    ordered: list[int] = []
    waiting = list(range(len(packages)))
    while waiting:
        ready = next((i for i in waiting if not (before[i] - set(ordered))), waiting[0])  # Kreis: einfach weiter
        ordered.append(ready)
        waiting.remove(ready)
    return [packages[index] for index in ordered]


# --- Neustart ausstehend --------------------------------------------------------------------
FILES_FILE = "files.json"  # Dateiliste des Manifests je Import, für superseded_by
PENDING_FILE = "neustart-ausstehend.json"


def mark_restart_pending(backups: Path, names: list[str]) -> None:
    """Pakete sind integriert, PopWin läuft aber noch mit dem alten Stand."""
    target = Path(backups) / PENDING_FILE
    known = restart_pending(backups)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(known + [n for n in names if n not in known], ensure_ascii=False), encoding="utf-8")
    except OSError as exc:
        log.info("Neustart-Merker nicht gespeichert: %s", exc)


def restart_pending(backups: Path) -> list[str]:
    try:
        names = json.loads((Path(backups) / PENDING_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [str(name) for name in names] if isinstance(names, list) else []


def clear_restart_pending(backups: Path) -> None:
    """Beim Start: Jetzt läuft der neue Stand."""
    (Path(backups) / PENDING_FILE).unlink(missing_ok=True)


def diff_text(change: Change, context: int = 3) -> str:
    """Unterschied zwischen der eigenen Datei und dem Paketstand, als lesbarer Text."""
    def lines(data: bytes | None) -> list[str]:
        if data is None:
            return []
        return data.decode("utf-8", errors="replace").splitlines(keepends=True)
    result = difflib.unified_diff(lines(change.local), lines(change.incoming), f"meine/{change.path}",
                                  f"paket/{change.path}", n=context)
    return "".join(result) or "(keine Unterschiede im Text)"


# --- Anwenden und Rückgängig ----------------------------------------------------------------
def _safe_name(name: str) -> str:
    # Erst kürzen, dann Ränder weg: Windows schneidet Leerzeichen und Punkte am Ende eines Ordnernamens still ab,
    # dann fehlt der Ordner beim Weiterschreiben (WinError 3).
    clean = "".join(char if char.isalnum() or char in "-_ " else "_" for char in name)[:40].strip(" ._")
    return clean or "paket"


def apply(package: Package, changes: list[Change], keep: set[str], root: Path, backups: Path) -> Record:
    """Schreibt alle Änderungen außer den behaltenen. Erst wenn alle alten Stände gesichert sind und das Protokoll liegt,
    wird geschrieben: So lässt sich auch ein mittendrin abgebrochener Import zurücknehmen. Schlägt etwas fehl, wird
    zurückgerollt."""
    folder = backups / f"{time.strftime('%Y%m%d-%H%M%S')}-{_safe_name(package.name)}"
    suffix = 2
    while folder.exists():
        folder = folder.with_name(f"{folder.name}-{suffix}")
        suffix += 1
    (folder / "files").mkdir(parents=True)
    record = Record(folder, package.name, time.time(), str(root))
    todo = [change for change in changes if change.kind != "same" and change.path not in keep]
    record.kept = [change.path for change in changes if change.kind != "same" and change.path in keep]
    record.deleted = [change.path for change in todo if change.kind == "delete"]
    record.written = [change.path for change in todo if change.kind != "delete"]
    record.added = [change.path for change in todo if change.kind != "delete" and change.local is None]
    for change in todo:
        if change.local is not None:
            start_guard.write_atomic(folder / "files" / change.path, change.local)
    _save(record)
    if not FROZEN:  # die EXE schützt core/overlay.py
        start_guard.arm(backups, folder.name)
    try:
        for change in todo:
            if change.kind == "delete":
                (root / change.path).unlink(missing_ok=True)
            else:
                start_guard.write_atomic(root / change.path, change.incoming or b"")
    except OSError:
        undo(record)
        raise
    if package.manifest.get("origin") != "build_sync":  # ein Abgleich geht hin und her, da ist nichts älter
        (folder / FILES_FILE).write_text(json.dumps(package.manifest.get("files", [])), encoding="utf-8")
    return record


def _save(record: Record) -> None:
    data = {key: value for key, value in record.__dict__.items() if key != "folder"}
    (record.folder / "record.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_record(folder: Path) -> Record:
    data = json.loads((folder / "record.json").read_text(encoding="utf-8"))
    return Record(folder=folder, **data)


def records(backups: Path) -> list[Record]:
    """Alle Importe, neueste zuerst."""
    found = []
    if backups.is_dir():
        for folder in sorted(backups.iterdir(), reverse=True):
            try:
                found.append(load_record(folder))
            except (OSError, ValueError, TypeError):
                continue
    return found


def last_record(backups: Path) -> Record | None:
    return next((record for record in records(backups) if not record.undone), None)


def undo(record: Record) -> None:
    """Stellt den Stand vor dem Import wieder her: gesicherte Dateien zurück, neu angelegte weg."""
    start_guard.restore(record.folder)
    record.undone = True


def remove_source(source: Path) -> bool:
    """Original-Paket nach dem Import löschen (in den Papierkorb, wenn möglich)."""
    try:
        from core import win_api
        if hasattr(win_api, "move_to_recycle_bin"):
            return bool(win_api.move_to_recycle_bin([str(source)]))
    except Exception:  # ohne Papierkorb (etwa außerhalb von Windows): endgültig löschen
        pass
    try:
        Path(source).unlink()
        return True
    except OSError:
        return False


def target_root() -> Path:
    """Wohin ein Import schreibt: in der EXE ins Overlay, sonst direkt in den Quellordner."""
    from core.paths import ROOT
    if FROZEN:
        from core.overlay import OVERLAY_DIR
        return OVERLAY_DIR
    return ROOT


def clear_backups(backups: Path, keep: int = 10) -> None:
    """Nur die letzten `keep` Importe aufheben, dazu alle, die noch auf Probe laufen."""
    on_probe = start_guard.probe(backups).get("records", [])
    for record in records(backups)[keep:]:
        if record.folder.name in on_probe:
            continue
        shutil.rmtree(record.folder, ignore_errors=True)
