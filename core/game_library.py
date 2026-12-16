"""Spiele-Bibliothek: findet installierte Spiele (Steam, Epic, GOG) und kennt manuell hinzugefügte.

Die Suche (Dateisystem, Registry) läuft im Hintergrund-Thread; das Ergebnis liegt gecacht in DATA_DIR, damit das Fenster
sofort etwas zeigt und der Neu-Scan beim Öffnen unbemerkt nachzieht. Der Teil bis `scan_all` ist reine Logik.

Nutzerdaten in der Config unter `game_library`:
  manual    Liste {"name", "exe"} der von Hand hinzugefügten Spiele
  hidden    ausgeblendete Spiel-Kennungen
  stats     Kennung -> {"last_played": Zeitstempel, "launches": Anzahl, "seconds": Spielzeit in Sekunden}
Die Spielzeit-Statistik kommt später; "seconds" ist schon da und wird nur noch gefüllt.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import QObject, QThread, Signal

from core.paths import DATA_DIR

log = logging.getLogger(__name__)

CACHE_FILE = DATA_DIR / "game_library.json"
STEAM, EPIC, GOG, MANUAL = "steam", "epic", "gog", "manual"
SOURCE_NAMES = {STEAM: "Steam", EPIC: "Epic", GOG: "GOG", MANUAL: "Manuell"}
SOURCE_COLORS = {STEAM: "#2A475E", EPIC: "#313131", GOG: "#7B3FA0", MANUAL: "#3B6E5A"}
# Steam-Einträge, die keine Spiele sind (Laufzeiten, Werkzeuge)
STEAM_SKIP_IDS = {"228980", "1070560", "1391110", "1628350", "1493710", "1826330", "2180100", "858280", "250820"}
STEAM_SKIP_NAMES = ("steamworks common", "steam linux runtime", "proton ", "proton-", "steamvr", "steam controller configs")
EPIC_MANIFESTS = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"
STEAM_FALLBACK = Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Steam"


@dataclass(frozen=True)
class Game:
    id: str  # "steam:620", "epic:<AppName>", "gog:<id>", "manual:<exe klein>"
    name: str
    source: str
    launch: str  # steam://..., com.epicgames.launcher://... oder Pfad zur .exe
    folder: str = ""  # Installationsordner (zum Öffnen)
    cover: str = ""  # lokale Bilddatei, leer = Platzhalter


# --- VDF / ACF ----------------------------------------------------------------------------------
_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])|//[^\n]*')


def parse_vdf(text: str) -> dict:
    """Valve-Textformat (libraryfolders.vdf, appmanifest_*.acf) -> verschachteltes dict. Kaputtes liefert, was lesbar war."""
    root: dict = {}
    stack = [root]
    pending: str | None = None  # Schlüssel, auf den ein Wert oder ein Block folgt
    for match in _TOKEN.finditer(text):
        string, brace = match.group(1), match.group(2)
        if string is not None:
            string = re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), string)
            if pending is None:
                pending = string
            else:
                stack[-1][pending] = string
                pending = None
        elif brace == "{":
            block: dict = {}
            if pending is not None:
                stack[-1][pending] = block
                pending = None
            stack.append(block)
        elif brace == "}":
            if len(stack) > 1:
                stack.pop()
            pending = None
    return root


def _ci(node: dict, key: str, default=""):
    """Schlüssel ohne Beachtung der Groß-/Kleinschreibung (Valve ist da uneinheitlich)."""
    if not isinstance(node, dict):
        return default
    for name, value in node.items():
        if name.lower() == key.lower():
            return value
    return default


def is_steam_tool(appid: str, name: str) -> bool:
    lowered = name.lower()
    return appid in STEAM_SKIP_IDS or lowered.startswith(STEAM_SKIP_NAMES)


def steam_library_dirs(vdf: dict, steam_root: Path) -> list[Path]:
    """steamapps-Ordner aller Steam-Bibliotheken. Neues Format: Einträge mit "path", altes: Zahl -> Pfad."""
    dirs = [steam_root / "steamapps"]
    folders = _ci(vdf, "libraryfolders", {})
    for key, value in folders.items() if isinstance(folders, dict) else []:
        if not key.isdigit():
            continue
        path = _ci(value, "path") if isinstance(value, dict) else value
        if isinstance(path, str) and path:
            candidate = Path(path) / "steamapps"
            if candidate not in dirs:
                dirs.append(candidate)
    return dirs


def parse_steam_manifest(text: str, steamapps: Path) -> Game | None:
    """Ein appmanifest_*.acf -> Spiel; None bei Werkzeugen, unfertigen Installationen und kaputten Dateien."""
    state = _ci(parse_vdf(text), "AppState", {})
    appid, name, installdir = (str(_ci(state, key)).strip() for key in ("appid", "name", "installdir"))
    if not appid.isdigit() or not name or is_steam_tool(appid, name):
        return None
    flags = str(_ci(state, "StateFlags"))
    if flags.isdigit() and not int(flags) & 4:  # 4 = vollständig installiert
        return None
    return Game(f"steam:{appid}", name, STEAM, f"steam://rungameid/{appid}",
                str(steamapps / "common" / installdir) if installdir else "")


def steam_cover(steam_root: Path, appid: str) -> str:
    """Hochformat-Cover aus dem Steam-Cache. Älteres Layout: <id>_library_600x900.jpg, neueres: <id>/library_600x900.jpg
    (neuerdings noch eine Hash-Ebene dazwischen). Zur Not das Querformat-Header-Bild."""
    cache = steam_root / "appcache" / "librarycache"
    names = ("library_600x900.jpg", "library_600x900_2x.jpg")
    for name in names:
        flat = cache / f"{appid}_{name}"
        if flat.is_file():
            return str(flat)
    folder = cache / appid
    if folder.is_dir():
        for name in names:
            direct = folder / name
            if direct.is_file():
                return str(direct)
        for name in names:
            for found in folder.glob(f"*/{name}"):
                return str(found)
    for flat in (cache / f"{appid}_header.jpg", folder / "header.jpg"):
        if flat.is_file():
            return str(flat)
    return ""


def steam_root() -> Path | None:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            path = Path(winreg.QueryValueEx(key, "SteamPath")[0])
        if path.is_dir():
            return path
    except Exception as exc:  # noqa: BLE001 - kein Steam, keine Registry (Linux-Tests)
        log.debug("Steam-Pfad nicht in der Registry: %s", exc)
    return STEAM_FALLBACK if STEAM_FALLBACK.is_dir() else None


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def find_steam(root: Path | None = None) -> list[Game]:
    root = root or steam_root()
    if root is None:
        return []
    try:
        dirs = steam_library_dirs(parse_vdf(_read(root / "steamapps" / "libraryfolders.vdf")), root)
    except OSError:
        dirs = [root / "steamapps"]
    games: list[Game] = []
    for steamapps in dirs:
        for manifest in sorted(steamapps.glob("appmanifest_*.acf")):
            try:
                game = parse_steam_manifest(_read(manifest), steamapps)
            except OSError as exc:
                log.debug("%s nicht lesbar: %s", manifest, exc)
                continue
            if game:
                appid = game.id.split(":", 1)[1]
                games.append(Game(game.id, game.name, game.source, game.launch, game.folder, steam_cover(root, appid)))
    return games


# --- Epic ---------------------------------------------------------------------------------------
def epic_launch_url(item: dict) -> str:
    """Start-URL des Epic Launchers: Namespace:CatalogItemId:AppName (URL-kodiert); ohne Katalogdaten nur der AppName."""
    app = str(item.get("AppName") or "")
    namespace, catalog = str(item.get("CatalogNamespace") or ""), str(item.get("CatalogItemId") or "")
    key = f"{namespace}:{catalog}:{app}" if namespace and catalog else app
    return f"com.epicgames.launcher://apps/{quote(key, safe='')}?action=launch&silent=true"


def parse_epic_item(text: str) -> Game | None:
    """Ein *.item-Manifest -> Spiel; Add-ons, DLC und Anwendungen ohne Spiele-Kategorie fallen weg."""
    try:
        item = json.loads(text)
    except ValueError:
        return None
    if not isinstance(item, dict):
        return None
    app, name = str(item.get("AppName") or ""), str(item.get("DisplayName") or "")
    if not app or not name or item.get("bIsIncompleteInstall"):
        return None
    if item.get("MainGameAppName") and item.get("MainGameAppName") != app:  # DLC
        return None
    categories = [str(c).lower() for c in item.get("AppCategories") or []]
    if categories and "games" not in categories:
        return None
    return Game(f"epic:{app}", name, EPIC, epic_launch_url(item), str(item.get("InstallLocation") or ""))


def find_epic(manifests: Path = EPIC_MANIFESTS) -> list[Game]:
    games = []
    if not manifests.is_dir():
        return games
    for path in sorted(manifests.glob("*.item")):
        try:
            game = parse_epic_item(_read(path))
        except OSError:
            continue
        if game:
            games.append(game)
    return games


# --- GOG ----------------------------------------------------------------------------------------
def find_gog() -> list[Game]:
    """GOG Galaxy trägt installierte Spiele unter HKLM\\SOFTWARE\\WOW6432Node\\GOG.com\\Games\\<id> ein."""
    games = []
    try:
        import winreg
        base = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\GOG.com\Games")
    except Exception:  # noqa: BLE001
        return games
    with base:
        index = 0
        while True:
            try:
                sub = winreg.EnumKey(base, index)
            except OSError:
                break
            index += 1
            try:
                with winreg.OpenKey(base, sub) as key:
                    values = {n: winreg.QueryValueEx(key, n)[0] for n in ("gameName", "path", "exe", "launchCommand")
                              if _has_value(key, n)}
            except OSError:
                continue
            game = gog_game(sub, values)
            if game:
                games.append(game)
    return games


def _has_value(key, name: str) -> bool:
    import winreg
    try:
        winreg.QueryValueEx(key, name)
        return True
    except OSError:
        return False


def gog_game(game_id: str, values: dict) -> Game | None:
    name, folder = str(values.get("gameName") or ""), str(values.get("path") or "")
    # exe zuerst: launchCommand steht bei GOG oft in Anführungszeichen samt Parametern
    exe = str(values.get("exe") or "").strip().strip('"')
    if not exe:
        command = str(values.get("launchCommand") or "").strip()
        exe = command[1:].split('"', 1)[0] if command.startswith('"') else command.split(" ", 1)[0]
    if not name or not exe:
        return None
    if not os.path.isabs(exe) and folder:
        exe = os.path.join(folder, exe)
    return Game(f"gog:{game_id}", name, GOG, exe, folder)


# --- Manuell, Gesamtliste, Cache ---------------------------------------------------------------
def manual_game(entry: dict) -> Game | None:
    exe, name = str(entry.get("exe") or ""), str(entry.get("name") or "")
    if not exe:
        return None
    return Game(f"manual:{exe.lower()}", name or Path(exe).stem, MANUAL, exe, str(Path(exe).parent))


def merge_games(found: list[Game], manual: list[dict]) -> list[Game]:
    """Gefundenes plus Manuelles; doppelte Kennungen fallen weg, Reihenfolge nach Name."""
    unique: dict[str, Game] = {}
    for game in found + [g for g in map(manual_game, manual) if g]:
        unique.setdefault(game.id, game)
    return sorted(unique.values(), key=lambda g: g.name.lower())


def scan_all() -> list[Game]:
    """Alle Quellen, jede für sich abgesichert: Fehlt eine, laufen die anderen weiter."""
    found: list[Game] = []
    for finder in (find_steam, find_epic, find_gog):
        try:
            found += finder()
        except Exception as exc:  # noqa: BLE001
            log.warning("Spielesuche %s fehlgeschlagen: %s", finder.__name__, exc)
    return found


def load_cache(path: Path = CACHE_FILE) -> list[Game]:
    try:
        rows = json.loads(path.read_text(encoding="utf-8")).get("games", [])
        return [Game(**{k: str(v) for k, v in row.items() if k in Game.__dataclass_fields__}) for row in rows]
    except (OSError, ValueError, TypeError, AttributeError):
        return []


def save_cache(games: list[Game], path: Path = CACHE_FILE) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps({"scanned": time.time(), "games": [asdict(g) for g in games]}, ensure_ascii=False),
                        encoding="utf-8")
        os.replace(temp, path)
    except OSError as exc:
        log.warning("Spiele-Cache nicht schreibbar: %s", exc)


def visible(games: list[Game], hidden: list[str] | set[str], query: str = "") -> list[Game]:
    needle = query.lower().strip()
    return [g for g in games if g.id not in hidden and needle in g.name.lower()]


def sort_games(games: list[Game], mode: str, stats: dict) -> list[Game]:
    """mode "recent": zuletzt gespielte zuerst, nie gespielte danach nach Name; sonst nach Name."""
    by_name = sorted(games, key=lambda g: g.name.lower())
    if mode != "recent":
        return by_name
    return sorted(by_name, key=lambda g: -float((stats.get(g.id) or {}).get("last_played") or 0))


def record_start(stats: dict, game_id: str, now: float | None = None) -> dict:
    """Neue Statistik nach einem Start aus PopWin. "seconds" bleibt für die spätere Spielzeit-Anzeige unberührt."""
    entry = dict(stats.get(game_id) or {})
    entry["last_played"] = now if now is not None else time.time()
    entry["launches"] = int(entry.get("launches") or 0) + 1
    entry.setdefault("seconds", 0)
    return {**stats, game_id: entry}


def placeholder_color(name: str) -> str:
    """Stabile Farbe je Name für Kacheln ohne Cover."""
    hue = sum(ord(c) * (i + 1) for i, c in enumerate(name)) % 360
    from PySide6.QtGui import QColor
    return QColor.fromHsl(hue, 90, 70).name()


class _Scanner(QThread):
    done = Signal(list)

    def __init__(self, manual: list[dict], parent=None):
        super().__init__(parent)
        self.manual = manual

    def run(self) -> None:
        try:
            self.done.emit(scan_all())
        except Exception as exc:  # noqa: BLE001
            log.warning("Spielesuche fehlgeschlagen: %s", exc)
            self.done.emit([])


class GameLibrary(QObject):
    """Hält die gefundenen Spiele (aus dem Cache sofort, dann frisch gescannt) und die Nutzerdaten in der Config."""
    changed = Signal()

    def __init__(self, ctx):
        super().__init__(ctx)
        self.ctx = ctx
        self.found: list[Game] = load_cache()
        self._scanner: _Scanner | None = None

    # --- Config-Zugriff ---
    def _get(self, key: str, default):
        return self.ctx.config.get(f"game_library.{key}", default)

    @property
    def enabled(self) -> bool:
        return bool(self._get("enabled", True))

    def games(self) -> list[Game]:
        return merge_games(self.found, self._get("manual", []) or [])

    def shown(self, query: str = "", sort: str | None = None) -> list[Game]:
        stats = self._get("stats", {}) or {}
        return sort_games(visible(self.games(), self._get("hidden", []) or [], query), sort or self._get("sort", "name"), stats)

    def hidden_games(self) -> list[Game]:
        hidden = set(self._get("hidden", []) or [])
        return [g for g in self.games() if g.id in hidden]

    # --- Scannen im Hintergrund ---
    def refresh(self) -> None:
        if self._scanner is not None and self._scanner.isRunning():
            return
        self._scanner = _Scanner(self._get("manual", []) or [], self)
        self._scanner.done.connect(self._scanned)
        self._scanner.finished.connect(self._scanner.deleteLater)
        self._scanner.start()

    def _scanned(self, found: list) -> None:
        self._scanner = None
        if found != self.found:
            self.found = found
            save_cache(found)
            self.changed.emit()

    def shutdown(self) -> None:
        if self._scanner is not None:
            self._scanner.wait(2000)

    # --- Aktionen ---
    def start(self, game: Game) -> bool:
        from core import win_api
        ok = win_api.shell_open(game.launch, cwd=game.folder if os.path.isdir(game.folder) else None)
        if ok:
            stats = self._get("stats", {}) or {}
            self.ctx.config.set("game_library.stats", record_start(stats, game.id), record=False)
            self.changed.emit()
        return ok

    def open_folder(self, game: Game) -> None:
        from core import win_api
        if game.folder and os.path.isdir(game.folder):
            win_api.shell_open(game.folder)

    def hide(self, game: Game, hidden: bool = True) -> None:
        ids = [i for i in (self._get("hidden", []) or []) if i != game.id]
        self.ctx.config.set("game_library.hidden", ids + [game.id] if hidden else ids)
        self.changed.emit()

    def add_manual(self, exe: str) -> None:
        manual = list(self._get("manual", []) or [])
        if any(str(m.get("exe", "")).lower() == exe.lower() for m in manual):
            return
        self.ctx.config.set("game_library.manual", manual + [{"name": Path(exe).stem, "exe": exe}])
        self.changed.emit()

    def remove_manual(self, game: Game) -> None:
        manual = [m for m in (self._get("manual", []) or []) if f"manual:{str(m.get('exe', '')).lower()}" != game.id]
        self.ctx.config.set("game_library.manual", manual)
        self.changed.emit()

    def search(self, query: str, limit: int = 3) -> list[Game]:
        """Für die Suche: Spiele, deren Name den Text enthält; Namensanfang zuerst."""
        needle = query.lower().strip()
        if len(needle) < 2 or not self.enabled:
            return []
        hits = self.shown(needle)
        hits.sort(key=lambda g: (not g.name.lower().startswith(needle), len(g.name)))
        return hits[:limit]
