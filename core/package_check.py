"""Prüft vor einem Paket-Import, ob die Programmteile danach noch zusammenpassen.

Ein älteres Paket nach einem neueren bringt alte Dateien zurück, die Namen an Stellen suchen, wo sie nicht mehr sind.
PopWin startet dann gar nicht mehr und kann den Import auch nicht mehr selbst zurücknehmen. Deshalb wird vorher
nachgesehen: Ist jede Datei lesbares Python, und gibt es alles, was sie aus anderen PopWin-Teilen importiert?
Gemeldet wird nur, was durch den Import neu kaputtginge. Fehler, die erst beim Benutzen auftreten, findet das nicht."""
from __future__ import annotations

import ast
import importlib.util
from collections.abc import Callable
from pathlib import Path

from core.package_import import ALLOWED_TOP

TOPS = tuple(sorted((ALLOWED_TOP | {"config"}) - {"assets", "themes", "docs", "tests", "tools"}))
ENTRY_FILES = ("main.py", "popwin_lite.py")
Pending = dict[str, "bytes | None"]


class _State:
    """Der Programmstand auf der Platte, überlagert von dem, was der Import schreiben würde. Geparst wird je Inhalt
    nur einmal, `cache` teilen sich der Stand davor und der danach."""

    def __init__(self, root: Path, pending: Pending, cache: dict, fallback: Callable[[str], bool]):
        self.root, self.pending, self.cache, self.fallback = root, pending, cache, fallback

    def read(self, path: str) -> bytes | None:
        if path in self.pending:
            return self.pending[path]
        target = self.root / path
        return target.read_bytes() if target.is_file() else None

    def tree(self, path: str) -> ast.Module | SyntaxError | None:
        data = self.read(path)
        if data is None:
            return None
        if data not in self.cache:
            try:
                self.cache[data] = ast.parse(data)
            except (SyntaxError, ValueError) as exc:
                self.cache[data] = exc if isinstance(exc, SyntaxError) else SyntaxError(str(exc))
        return self.cache[data]

    def module_file(self, module: str) -> str:
        base = module.replace(".", "/")
        return next((path for path in (f"{base}/__init__.py", f"{base}.py") if self.read(path) is not None), "")

    def exists(self, module: str) -> bool:
        base = module.replace(".", "/")
        return bool(self.module_file(module)) or (self.root / base).is_dir() \
            or any(path.startswith(base + "/") and data is not None for path, data in self.pending.items()) \
            or self.fallback(module)

    def files(self) -> list[str]:
        found = {path for path in ENTRY_FILES if self.read(path) is not None}
        for top in TOPS:
            for file in (self.root / top).rglob("*.py"):
                found.add(file.relative_to(self.root).as_posix())
        found |= {path for path in self.pending if path.endswith(".py") and path.split("/")[0] in (*TOPS, *ENTRY_FILES)}
        return sorted(path for path in found if self.pending.get(path, b"") is not None)


def _names(tree: ast.Module) -> set[str] | None:
    """Alles, was ein Modul oben anlegt; None, wenn sich das nicht sicher sagen lässt (import *, __getattr__)."""
    names: set[str] = set()
    waiting: list[ast.AST] = list(tree.body)
    while waiting:
        node = waiting.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
            continue  # was darin steht, gehört nicht zum Modul
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.name == "*":
                    return None
                names.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.Global):
            names.update(node.names)
        waiting.extend(ast.iter_child_nodes(node))
    for node in ast.walk(tree):
        if isinstance(node, ast.Global):  # „global X“ in einer Funktion legt X auch im Modul an
            names.update(node.names)
    return None if "__getattr__" in names else names


def _ours(module: str) -> bool:
    return module.split(".")[0] in TOPS


def _affected(state: _State) -> list[str]:
    """Nur was der Import ändert, und Dateien, die davon etwas nennen: Alles andere kann er nicht kaputtmachen."""
    stems = {Path(path).stem if not path.endswith("/__init__.py") else path.split("/")[-2]
             for path in state.pending if path.endswith(".py")}
    words = [stem.encode() for stem in stems]
    return [path for path in state.files()
            if path in state.pending or any(word in (state.read(path) or b"") for word in words)]


def _problems(state: _State, paths: list[str]) -> set[tuple[str, str, str]]:
    """(Datei, gesuchter Name, Modul) je kaputtem Import; ein Syntaxfehler hat leeren Namen und leeres Modul."""
    found = set()
    exported: dict[str, set[str] | None] = {}
    for path in paths:
        tree = state.tree(path)
        if tree is None:
            continue  # gab es vor dem Import noch nicht
        if isinstance(tree, SyntaxError):
            found.add((path, "", ""))
            continue
        package = path.split("/")[:-1]
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found |= {(path, "", alias.name) for alias in node.names
                          if _ours(alias.name) and not state.exists(alias.name)}
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if node.level:
                    module = ".".join(package[:len(package) - node.level + 1] + ([module] if module else []))
                if not _ours(module):
                    continue
                if not state.exists(module):
                    found.add((path, "", module))
                    continue
                source = state.module_file(module)
                if module not in exported:
                    target = state.tree(source) if source else None
                    exported[module] = _names(target) if isinstance(target, ast.Module) else None
                    if not source and not state.fallback(module):
                        exported[module] = set()  # Ordner ohne __init__.py: nur Untermodule
                known = exported[module]
                if known is None:
                    continue
                found |= {(path, alias.name, module) for alias in node.names
                          if alias.name != "*" and alias.name not in known and not state.exists(f"{module}.{alias.name}")}
    return found


def _built_in(module: str) -> bool:
    """In der EXE liegen die meisten Teile im Programm selbst und nicht als Datei im Overlay."""
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError, AttributeError):
        return False


def new_problems(root: Path, pending: Pending, frozen: bool = False) -> list[tuple[str, str, str]]:
    """Was nach dem Import nicht mehr zusammenpasst, vorher aber gepasst hat. `pending`: Pfad -> neuer Inhalt oder None
    für gelöscht (wie package_import.after). `frozen`: `root` ist das Overlay der EXE, der Rest steckt im Programm."""
    cache: dict = {}
    fallback = _built_in if frozen else (lambda _module: False)
    state = _State(root, pending, cache, fallback)
    after = _problems(state, _affected(state))
    if not after:
        return []
    return sorted(after - _problems(_State(root, {}, cache, fallback), sorted({path for path, _name, _module in after})))
