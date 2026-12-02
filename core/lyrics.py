"""Songtexte zum laufenden Song, zeitgestempelt von LRCLIB (lrclib.net, frei, ohne Key).

An LRCLIB gehen nur Künstler und Titel. Gefundene Texte (und „nichts gefunden“) bleiben im Datenordner, ein Song wird
also nur einmal gesucht. Bei Videos und langen Stücken (Podcasts) sucht PopWin gar nicht erst."""
from __future__ import annotations

import bisect
import hashlib
import json
import logging
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from core.paths import DATA_DIR

log = logging.getLogger(__name__)

API = "https://lrclib.net/api/search"
AGENT = "PopWin (https://github.com/michig-code/PopWin)"
TIMEOUT = 8
CACHE_DIR = DATA_DIR / "lyrics"
MISS_DAYS = 3  # „nichts gefunden“ gilt so lange, danach wird neu gesucht (LRCLIB wächst)
MIN_SECONDS, MAX_SECONDS = 30, 15 * 60  # kürzer: Klingelton/Vorschau, länger: Podcast, Hörbuch, Mix
DURATION_SLACK = 4.0  # so weit darf die Länge des Treffers abweichen
# Apps, die Filme und Serien spielen: dort gibt es keine Songtexte
VIDEO_APPS = ("netflix", "disney", "primevideo", "amazonvideo", "zunevideo", "crunchyroll", "plex", "vlc", "twitch",
              "potplayer", "mpc-hc", "jellyfin", "joyn", "rtlplus", "waipu", "zattoo", "dazn", "appletv")
TIMESTAMP = re.compile(r"\[(\d{1,3}):(\d{1,2}(?:[.:]\d{1,3})?)\]")
OFFSET_TAG = re.compile(r"\[offset:\s*([+-]?\d+)\s*\]", re.IGNORECASE)
NOISE = re.compile(r"\s*[\(\[][^\)\]]*(official|video|audio|lyrics?|lyric video|visualizer|remaster(ed)?|hd|4k|mv|"
                   r"explicit|clean|live|version|edit|mono|stereo)[^\)\]]*[\)\]]", re.IGNORECASE)
FEAT = re.compile(r"\s*[\(\[]?\s*(feat\.?|ft\.?|featuring|with)\s+[^\)\]]*[\)\]]?", re.IGNORECASE)
DASH_TAIL = re.compile(r"\s+-\s+(.*remaster.*|.*version.*|live.*|mono|stereo|radio edit|single edit)$", re.IGNORECASE)
TOPIC = re.compile(r"\s*-\s*topic$|\s*vevo$|\s*official$", re.IGNORECASE)


@dataclass
class Lyrics:
    lines: list[tuple[float, str]] = field(default_factory=list)  # (Sekunde, Text); ohne Zeiten alle 0.0
    synced: bool = False
    instrumental: bool = False

    @property
    def times(self) -> list[float]:
        return [moment for moment, _text in self.lines]

    def to_json(self) -> dict:
        return {"lines": self.lines, "synced": self.synced, "instrumental": self.instrumental}

    @classmethod
    def from_json(cls, data: dict) -> "Lyrics":
        return cls([(float(t), str(x)) for t, x in data.get("lines", [])], bool(data.get("synced")),
                   bool(data.get("instrumental")))


# --- Reine Hilfen ---------------------------------------------------------------------
def parse_lrc(text: str) -> list[tuple[float, str]]:
    """LRC-Text in (Sekunde, Zeile), sortiert. Mehrere Zeitstempel je Zeile und [offset:±ms] werden beachtet; eine leere
    Zeile mit Zeitstempel bleibt als Pause stehen."""
    offset = 0.0
    found = OFFSET_TAG.search(text or "")
    if found:
        offset = int(found.group(1)) / 1000  # positiv heißt: Text kommt früher
    lines: list[tuple[float, str]] = []
    for raw in (text or "").splitlines():
        stamps = TIMESTAMP.findall(raw)
        if not stamps:
            continue
        words = TIMESTAMP.sub("", raw).strip()
        words = re.sub(r"<\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?>", "", words).strip()  # Wortzeiten (erweitertes LRC)
        for minutes, seconds in stamps:
            moment = int(minutes) * 60 + float(seconds.replace(":", "."))
            lines.append((max(0.0, round(moment - offset, 3)), words))
    lines.sort(key=lambda line: line[0])
    while lines and not lines[-1][1]:
        lines.pop()  # eine Pause am Ende hat nichts zu zeigen
    return lines


def plain_lines(text: str) -> list[tuple[float, str]]:
    return [(0.0, line.strip()) for line in (text or "").splitlines()]


def line_at(times: list[float], position: float) -> int:
    """Index der Zeile, die bei `position` gesungen wird; -1 vor der ersten."""
    return bisect.bisect_right(times, position) - 1


def progress_in_line(times: list[float], index: int, position: float, duration: float) -> float:
    """Wie weit die Zeile `index` schon ist, 0 bis 1. Die letzte Zeile endet nach höchstens 6 Sekunden."""
    if index < 0 or index >= len(times):
        return 0.0
    end = times[index + 1] if index + 1 < len(times) else min(duration or times[index] + 6, times[index] + 6)
    length = max(0.01, end - times[index])
    return max(0.0, min(1.0, (position - times[index]) / length))


def pause_at(lines: list[tuple[float, str]], position: float, minimum: float = 5.0) -> tuple[float, float] | None:
    """(Anfang, Ende) einer längeren Pause ohne Gesang, in der `position` liegt: vor der ersten Zeile oder bei einer
    leeren Zeile. Sonst None. In der Pause zeigt die Ansicht drei Punkte."""
    if not lines:
        return None
    times = [t for t, _ in lines]
    index = line_at(times, position)
    if index < 0:
        start, end = 0.0, times[0]
    elif not lines[index][1] and index + 1 < len(lines):
        start, end = times[index], times[index + 1]
    else:
        return None
    return (start, end) if end - start >= minimum else None


def lyrics_wanted(media: dict | None) -> bool:
    """Musik ja, Videos und lange Stücke (Podcasts, Hörbücher) nein."""
    if not media or not media.get("title"):
        return False
    app = (media.get("app") or "").lower().replace(" ", "")
    if any(name in app for name in VIDEO_APPS):
        return False
    duration = float(media.get("duration") or 0)
    return duration == 0 or MIN_SECONDS <= duration <= MAX_SECONDS


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "").lower()
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^\w]+", " ", text).strip()


def search_terms(title: str, artist: str) -> tuple[str, str]:
    """Titel und Künstler, wie LRCLIB sie kennt: ohne „(Official Video)“, „- Remastered 2011“, „feat. …“. Bei Videos
    steht oft „Künstler - Titel“ im Titel und der Kanal als Künstler."""
    title = re.sub(r"\s+[–—|]\s+", " - ", title or "")
    title = DASH_TAIL.sub("", NOISE.sub("", title)).strip()
    artist = TOPIC.sub("", artist or "").strip()
    if " - " in title:
        left, right = (part.strip() for part in title.split(" - ", 1))
        squash = lambda text: _plain(text).replace(" ", "")  # noqa: E731 - Kanalnamen schreiben oft zusammen
        if artist and squash(right) and (squash(right) in squash(artist) or squash(artist) in squash(right)):
            title = left  # „Titel - Künstler“
        elif not artist or squash(artist) in squash(left) or squash(left) in squash(artist):
            artist, title = left, right
    title = FEAT.sub("", title).strip(" -")
    artist = re.split(r"\s*(?:,|&| x | feat\.? | ft\.? )\s*", artist, maxsplit=1)[0].strip()
    return title, artist


def song_key(title: str, artist: str, duration: float) -> str:
    title, artist = search_terms(title, artist)
    return f"{_plain(artist)}|{_plain(title)}|{round(duration or 0)}"


def _similar(first: str, second: str) -> float:
    a, b = set(_plain(first).split()), set(_plain(second).split())
    return len(a & b) / max(1, len(a | b))


def pick_result(results: list[dict], title: str, artist: str, duration: float) -> dict | None:
    """Der beste Treffer: passende Länge, ähnlicher Titel und Künstler, zeitgestempelt vor reinem Text."""
    best, best_score = None, 0.0
    for item in results or []:
        if not (item.get("syncedLyrics") or item.get("plainLyrics") or item.get("instrumental")):
            continue
        length = float(item.get("duration") or 0)
        if duration and length and abs(length - duration) > DURATION_SLACK:
            continue
        same_title = _similar(item.get("trackName", ""), title)
        if same_title < 0.5:
            continue
        score = 2 * same_title
        if artist:
            score += _similar(item.get("artistName", ""), artist)
        if score < 1.0:
            continue
        score += 0.5 if item.get("syncedLyrics") else 0.0
        if duration and length:
            score += 0.3 * (1 - abs(length - duration) / DURATION_SLACK)
        if score > best_score:
            best, best_score = item, score
    return best


def lyrics_from(item: dict | None) -> Lyrics | None:
    if not item:
        return None
    if item.get("instrumental"):
        return Lyrics([], False, True)
    if item.get("syncedLyrics"):
        lines = parse_lrc(item["syncedLyrics"])
        if lines:
            return Lyrics(lines, True)
    if item.get("plainLyrics"):
        return Lyrics(plain_lines(item["plainLyrics"]), False)
    return None


def fetch(title: str, artist: str, duration: float, opener=urllib.request.urlopen) -> Lyrics | None:
    """Fragt LRCLIB. None heißt: nichts Passendes. Netzfehler werfen OSError (dann wird nichts gemerkt)."""
    title, artist = search_terms(title, artist)
    if not title:
        return None
    query = {"track_name": title, "artist_name": artist} if artist else {"q": title}
    request = urllib.request.Request(f"{API}?{urllib.parse.urlencode(query)}", headers={"User-Agent": AGENT})
    try:
        with opener(request, timeout=TIMEOUT) as answer:
            results = json.loads(answer.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise OSError(f"LRCLIB antwortet mit {exc.code}") from exc
    except ValueError as exc:
        raise OSError("LRCLIB: unlesbare Antwort") from exc
    return lyrics_from(pick_result(results if isinstance(results, list) else [], title, artist, duration))


class LyricsCache:
    """Ein JSON je Song im Datenordner. Gemerkt wird auch „nichts gefunden“, aber nur für ein paar Tage."""

    def __init__(self, folder: Path = CACHE_DIR):
        self.folder = Path(folder)

    def _file(self, key: str) -> Path:
        return self.folder / (hashlib.sha1(key.encode("utf-8")).hexdigest()[:20] + ".json")

    def get(self, key: str, now: float | None = None) -> tuple[bool, Lyrics | None]:
        """(bekannt, Text). bekannt=False heißt: noch nie gesucht oder „nichts gefunden“ ist abgelaufen."""
        try:
            data = json.loads(self._file(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False, None
        if data.get("missing"):
            fresh = (now or time.time()) - float(data.get("stamp", 0)) < MISS_DAYS * 86400
            return fresh, None
        try:
            return True, Lyrics.from_json(data)
        except (TypeError, ValueError):
            return False, None

    def put(self, key: str, lyrics: Lyrics | None) -> None:
        data = lyrics.to_json() if lyrics else {"missing": True}
        data.update(key=key, stamp=time.time())
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            target = self._file(key)
            temporary = target.with_suffix(".tmp")
            temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            temporary.replace(target)
        except OSError as exc:
            log.info("Songtext nicht gespeichert: %s", exc)

    def clear(self) -> None:
        for file in self.folder.glob("*.json"):
            file.unlink(missing_ok=True)


class LyricsService(QObject):
    """Songtexte für beliebig viele Songs gleichzeitig (mehrere Player). `changed(state)` meldet jede Änderung;
    state: {"key", "status", "lyrics"}, status ist "off", "searching", "found" oder "none". `state` ist der Stand des
    Songs, den Windows gerade als aktuell meldet (für Widgets), `state_for(media)` der eines beliebigen."""
    changed = Signal(object)
    _done = Signal(str, object, bool)  # Schlüssel, Lyrics oder None, merken?

    def __init__(self, config, cache: LyricsCache | None = None, parent=None):
        super().__init__(parent)
        self.config = config
        self.cache = cache or LyricsCache()
        self.state: dict = {"key": "", "status": "off", "lyrics": None}
        self.states: dict[str, dict] = {}  # je Song, nur im Speicher
        self._asked: set[str] = set()  # in dieser Sitzung schon gesucht (auch bei Netzfehler nicht dauernd neu)
        self._done.connect(self._finished)

    def enabled(self) -> bool:
        return bool(self.config.get("lyrics.enabled", True))

    def key_of(self, media: dict | None) -> str:
        if not self.enabled() or not lyrics_wanted(media):
            return ""
        return song_key(media["title"], media.get("artist", ""), float(media.get("duration") or 0))

    def state_for(self, media: dict | None) -> dict:
        key = self.key_of(media)
        return self.states.get(key, {"key": key, "status": "off", "lyrics": None}) if key else \
            {"key": "", "status": "off", "lyrics": None}

    def request(self, media: dict | None) -> dict:
        """Songtext für diesen Song besorgen (Speicher, sonst im Hintergrund suchen) und den Stand liefern."""
        key = self.key_of(media)
        if not key:
            return {"key": "", "status": "off", "lyrics": None}
        if key in self.states:
            return self.states[key]
        known, lyrics = self.cache.get(key)
        if known:
            return self._set(key, "found" if lyrics else "none", lyrics)
        if not self.config.get("lyrics.online", True) or key in self._asked:
            return self._set(key, "none", None)
        self._asked.add(key)
        state = self._set(key, "searching", None)
        title, artist, duration = media["title"], media.get("artist", ""), float(media.get("duration") or 0)
        threading.Thread(target=self._search, args=(key, title, artist, duration), daemon=True,
                         name="Songtext").start()
        return state

    def follow(self, media: dict | None) -> None:
        """Der Song, den Windows als aktuell meldet (Medien-Widget, Widget „Songtext“)."""
        state = self.request(media)
        if state is not self.state:
            self.state = state
            if not state["key"]:
                self.changed.emit(state)

    def _search(self, key: str, title: str, artist: str, duration: float) -> None:
        try:
            found, remember = fetch(title, artist, duration), True
        except OSError as exc:
            log.info("Songtext nicht geladen: %s", exc)
            found, remember = None, False
        try:
            self._done.emit(key, found, remember)
        except RuntimeError:  # PopWin wurde inzwischen beendet
            pass

    def _finished(self, key: str, lyrics, remember: bool) -> None:
        if remember:
            self.cache.put(key, lyrics)
        self._set(key, "found" if lyrics else "none", lyrics)

    def _set(self, key: str, status: str, lyrics) -> dict:
        state = {"key": key, "status": status, "lyrics": lyrics}
        self.states[key] = state
        if self.state.get("key") == key:
            self.state = state
        self.changed.emit(state)
        return state

    def forget(self) -> None:
        """Gemerkte Songtexte löschen (Einstellungen)."""
        self.cache.clear()
        self._asked.clear()
        self.states.clear()
        self.state = {"key": "", "status": "off", "lyrics": None}
        self.changed.emit(self.state)
