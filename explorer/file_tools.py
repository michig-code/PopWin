"""Werkzeuge für den PopWin Explorer: doppelte Dateien finden und viele Dateien auf einmal umbenennen.
Reine Logik mit dem Dateisystem, ohne Fenster; gelöscht wird hier nichts."""
from __future__ import annotations

import hashlib
import os
import re
import uuid
from dataclasses import dataclass, field

HEAD_BYTES = 64 * 1024  # erst nur der Anfang: die meisten gleich großen Dateien unterscheiden sich schon dort
CHUNK = 1024 * 1024
INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


# --- Duplikate ----------------------------------------------------------------------
def _digest(path: str, limit: int | None = None, cancelled=lambda: False) -> str | None:
    hasher = hashlib.blake2b(digest_size=20)
    remaining = limit
    try:
        with open(path, "rb") as file:
            while remaining is None or remaining > 0:
                if cancelled():
                    return None
                chunk = file.read(CHUNK if remaining is None else min(CHUNK, remaining))
                if not chunk:
                    break
                hasher.update(chunk)
                if remaining is not None:
                    remaining -= len(chunk)
    except OSError:
        return None
    return hasher.hexdigest()


def collect_files(roots: list[str], recursive: bool = True, cancelled=lambda: False) -> list[str]:
    """Alle Dateien in den Ordnern; versteckte Ordner und Verknüpfungen auf Ordner werden nicht betreten."""
    found: list[str] = []
    for root in roots:
        if os.path.isfile(root):
            found.append(root)
            continue
        for folder, folders, files in os.walk(root, onerror=lambda _error: None):
            if cancelled():
                return found
            folders[:] = [name for name in folders if recursive and not name.startswith(".")
                          and not os.path.islink(os.path.join(folder, name))]
            found += [os.path.join(folder, name) for name in files]
    return found


def find_duplicates(paths: list[str], progress=lambda done, total: None, cancelled=lambda: False) -> list[list[str]]:
    """Gruppen von Dateien mit genau gleichem Inhalt, größte zuerst. Erst nach Größe, dann nach dem Anfang,
    erst zuletzt wird der ganze Inhalt gelesen. Leere Dateien zählen nie als doppelt."""
    by_size: dict[int, list[str]] = {}
    for path in dict.fromkeys(paths):
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        if size > 0:
            by_size.setdefault(size, []).append(path)
    candidates = [(size, group) for size, group in by_size.items() if len(group) > 1]
    total = sum(len(group) for _size, group in candidates)
    done = 0
    groups: list[tuple[int, list[str]]] = []
    for size, group in sorted(candidates, reverse=True):
        heads: dict[str, list[str]] = {}
        for path in group:
            if cancelled():
                return [paths for _size, paths in groups]
            digest = _digest(path, HEAD_BYTES, cancelled)
            done += 1
            progress(done, total)
            if digest is not None:
                heads.setdefault(digest, []).append(path)
        for same_head in heads.values():
            if len(same_head) < 2:
                continue
            if size <= HEAD_BYTES:  # der Anfang war schon die ganze Datei
                groups.append((size, sorted(same_head)))
                continue
            full: dict[str, list[str]] = {}
            for path in same_head:
                digest = _digest(path, None, cancelled)
                if digest is not None:
                    full.setdefault(digest, []).append(path)
            groups += [(size, sorted(same)) for same in full.values() if len(same) > 1]
    return [paths for _size, paths in groups]


def all_but_newest(group: list[str]) -> list[str]:
    """Zum Vormerken: alle Dateien einer Gruppe außer der zuletzt geänderten."""
    def changed(path: str) -> float:
        try:
            return os.path.getmtime(path)
        except OSError:
            return 0.0
    newest = max(group, key=changed)
    return [path for path in group if path != newest]


# --- Massen-Umbenennen --------------------------------------------------------------
@dataclass
class RenameRule:
    mode: str = "replace"  # replace, affix, number, case
    find: str = ""
    replace: str = ""
    regex: bool = False
    ignore_case: bool = True
    prefix: str = ""
    suffix: str = ""
    pattern: str = "{name} {n}"  # Nummerieren: {name} alter Name, {n} Nummer, {n:03} mit führenden Nullen
    start: int = 1
    case: str = "lower"  # lower, upper, title
    keep_extension: bool = True


@dataclass
class RenamePlan:
    pairs: list[tuple[str, str]] = field(default_factory=list)  # (alt, neu), nur Namen, ohne Ordner
    problems: dict[str, str] = field(default_factory=dict)  # neuer Name -> Grund

    @property
    def ok(self) -> bool:
        return not self.problems and any(old != new for old, new in self.pairs)


def _split(name: str, keep_extension: bool) -> tuple[str, str]:
    if not keep_extension:
        return name, ""
    stem, extension = os.path.splitext(name)
    return (stem, extension) if stem else (name, "")


def _number(pattern: str, stem: str, number: int) -> str:
    def fill(match: re.Match) -> str:
        width = match.group(1)
        return f"{number:0{int(width)}d}" if width else str(number)
    text = re.sub(r"\{n(?::0?(\d+))?\}", fill, pattern)
    return text.replace("{name}", stem)


def new_name(name: str, rule: RenameRule, index: int) -> str:
    stem, extension = _split(name, rule.keep_extension)
    if rule.mode == "replace":
        if rule.find:
            flags = re.IGNORECASE if rule.ignore_case else 0
            find = rule.find if rule.regex else re.escape(rule.find)
            try:
                stem = re.sub(find, rule.replace.replace("\\", "\\\\") if not rule.regex else rule.replace, stem, flags=flags)
            except re.error:
                pass  # ungültiger Ausdruck: die Vorschau zeigt dann einfach keine Änderung
    elif rule.mode == "affix":
        stem = f"{rule.prefix}{stem}{rule.suffix}"
    elif rule.mode == "number":
        stem = _number(rule.pattern, stem, rule.start + index)
    elif rule.mode == "case":
        stem = {"upper": stem.upper(), "title": stem.title()}.get(rule.case, stem.lower())
    return f"{stem}{extension}"


def name_problem(name: str) -> str:
    """Warum Windows diesen Namen nicht annimmt; leer, wenn er passt."""
    if not name.strip():
        return "Name ist leer"
    if INVALID.search(name):
        return "Verbotenes Zeichen"
    if name.rstrip(" .") != name:
        return "Endet mit Punkt oder Leerzeichen"
    if os.path.splitext(name)[0].lower() in RESERVED:
        return "Von Windows reserviert"
    if len(name) > 255:
        return "Name ist zu lang"
    return ""


def rename_plan(names: list[str], rule: RenameRule, existing: list[str]) -> RenamePlan:
    """Neue Namen für `names` (in dieser Reihenfolge nummeriert) und was dagegen spricht. `existing` sind alle
    Namen im Ordner; nur solche, die nicht selbst umbenannt werden, blockieren. Groß/klein zählt wie bei Windows nicht."""
    plan = RenamePlan()
    plan.pairs = [(name, new_name(name, rule, index)) for index, name in enumerate(names)]
    moving = {name.lower() for name in names}
    staying = {name.lower() for name in existing} - moving
    seen: dict[str, int] = {}
    for _old, new in plan.pairs:
        seen[new.lower()] = seen.get(new.lower(), 0) + 1
    for old, new in plan.pairs:
        problem = name_problem(new)
        if not problem and seen[new.lower()] > 1:
            problem = "Kommt mehrmals vor"
        if not problem and new.lower() in staying and new.lower() != old.lower():
            problem = "Gibt es schon"
        if problem:
            plan.problems[new] = problem
    return plan


def apply_renames(folder: str, pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Benennt in zwei Schritten um: erst alle auf einen Zwischennamen, dann auf den neuen. So klappen auch Tausch-Fälle
    (a↔b). Liefert die tatsächlich erledigten Paare; schlägt etwas fehl, wird das Bisherige zurückgedreht."""
    changes = [(old, new) for old, new in pairs if old != new]
    temporary: list[tuple[str, str, str]] = []
    done: list[tuple[str, str]] = []
    try:
        for old, new in changes:
            middle = f".popwin-{uuid.uuid4().hex[:8]}-{old}"
            os.rename(os.path.join(folder, old), os.path.join(folder, middle))
            temporary.append((old, middle, new))
        for old, middle, new in temporary:
            os.rename(os.path.join(folder, middle), os.path.join(folder, new))
            done.append((old, new))
    except OSError:
        finished = {old for old, _new in done}
        for old, new in reversed(done):  # zurück: erst die fertigen …
            try:
                os.rename(os.path.join(folder, new), os.path.join(folder, old))
            except OSError:
                pass
        for old, middle, _new in temporary:  # … dann die, die noch einen Zwischennamen tragen
            if old not in finished:
                try:
                    os.rename(os.path.join(folder, middle), os.path.join(folder, old))
                except OSError:
                    pass
        raise
    return done


def undo_renames(folder: str, done: list[tuple[str, str]]) -> None:
    """Nimmt `apply_renames` zurück, ebenfalls in zwei Schritten."""
    apply_renames(folder, [(new, old) for old, new in done])
