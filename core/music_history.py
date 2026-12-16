"""Musik-Verlauf: merkt sich, welche Songs gelaufen sind, und rechnet daraus eine Statistik.
Gezählt wird ein Song erst, wenn er MIN_SECONDS lang wirklich gespielt hat (Pause zählt nicht mit).
Gespeichert wird in einer kleinen SQLite-Datei im Datenordner; nichts davon verlässt den PC."""
from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from core.paths import DATA_DIR

DATABASE = DATA_DIR / "music_history.db"
MIN_SECONDS = 30      # kürzer gehört zählt nicht (Durchskippen)
KEEP_DAYS = 400       # ältere Einträge räumt PopWin beim Start weg


@dataclass
class Play:
    started: float   # Unix-Zeit, als der Song anfing
    title: str
    artist: str
    app: str
    seconds: float   # wirklich gehört, ohne Pausen


def media_key(media: dict | None) -> tuple[str, str, str] | None:
    if not media or not media.get("title"):
        return None
    return media.get("title", ""), media.get("artist", ""), media.get("app", "")


class PlayTracker:
    """Reine Logik: bekommt jeden Medien-Stand und liefert fertige Plays, sobald ein Song wechselt oder endet."""

    def __init__(self, clock=time.monotonic, wall=time.time):
        self._clock, self._wall = clock, wall
        self._key: tuple[str, str, str] | None = None
        self._started = 0.0
        self._heard = 0.0
        self._since: float | None = None  # läuft gerade seit (monotonic), None = Pause

    def update(self, media: dict | None) -> Play | None:
        key = media_key(media)
        playing = bool(media and media.get("playing"))
        done = None
        if key != self._key:
            done = self.finish()
            self._key = key
            self._started = self._wall()
            self._heard = 0.0
            self._since = None
        if key is not None:
            if playing and self._since is None:
                self._since = self._clock()
            elif not playing and self._since is not None:
                self._heard += self._clock() - self._since
                self._since = None
        return done

    def finish(self) -> Play | None:
        """Schließt den laufenden Song ab, etwa beim Beenden von PopWin."""
        if self._key is None:
            return None
        heard = self._heard + (self._clock() - self._since if self._since is not None else 0.0)
        title, artist, app = self._key
        self._key, self._since, self._heard = None, None, 0.0
        if heard < MIN_SECONDS:
            return None
        return Play(self._started, title, artist, app, round(heard, 1))


def open_db(path: Path = DATABASE) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(path))
    db.execute("CREATE TABLE IF NOT EXISTS plays (started REAL, title TEXT, artist TEXT, app TEXT, seconds REAL)")
    db.execute("CREATE INDEX IF NOT EXISTS plays_started ON plays(started)")
    return db


@contextmanager
def session(path: Path = DATABASE):
    """Öffnet, schreibt fest und schließt wieder: kein offenes Handle bleibt am Datenordner hängen."""
    with closing(open_db(path)) as db, db:
        yield db


def save(play: Play, path: Path = DATABASE) -> None:
    with session(path) as db:
        db.execute("INSERT INTO plays VALUES (?, ?, ?, ?, ?)",
                   (play.started, play.title, play.artist, play.app, play.seconds))


def load(since: float = 0.0, path: Path = DATABASE) -> list[Play]:
    if not path.exists():
        return []
    with session(path) as db:
        rows = db.execute("SELECT started, title, artist, app, seconds FROM plays WHERE started >= ? "
                          "ORDER BY started DESC", (since,)).fetchall()
    return [Play(*row) for row in rows]


def prune(path: Path = DATABASE, now: float | None = None) -> None:
    if not path.exists():
        return
    limit = (now or time.time()) - KEEP_DAYS * 86400
    with session(path) as db:
        db.execute("DELETE FROM plays WHERE started < ?", (limit,))


def clear(path: Path = DATABASE) -> None:
    if path.exists():
        with session(path) as db:
            db.execute("DELETE FROM plays")


def day_start(now: datetime) -> float:
    return now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def week_start(now: datetime) -> float:
    monday = now - timedelta(days=now.weekday())
    return day_start(monday)


def month_start(now: datetime) -> float:
    return day_start(now.replace(day=1))


def period_start(period: str, now: datetime | None = None) -> float:
    """Beginn von „today“, „week“ oder „month“ (Monat = seit dem Ersten)."""
    now = now or datetime.now()
    return {"week": week_start, "month": month_start}.get(period, day_start)(now)


def summary(plays: list[Play], top: int = 5) -> dict:
    """Minuten, Anzahl, meistgehörte Songs und Künstler (nach Anzahl, bei Gleichstand nach Minuten)."""
    songs: Counter = Counter()
    artists: Counter = Counter()
    song_time: Counter = Counter()
    artist_time: Counter = Counter()
    for play in plays:
        song = (play.title, play.artist)
        songs[song] += 1
        song_time[song] += play.seconds
        if play.artist:
            artists[play.artist] += 1
            artist_time[play.artist] += play.seconds
    rank = lambda counts, times: sorted(counts, key=lambda k: (-counts[k], -times[k]))[:top]
    return {
        "minutes": round(sum(play.seconds for play in plays) / 60),
        "plays": len(plays),
        "songs": [(title, artist, songs[(title, artist)]) for title, artist in rank(songs, song_time)],
        "artists": [(artist, artists[artist]) for artist in rank(artists, artist_time)],
    }


class MusicHistory(QObject):
    """Hängt an MediaController.updated und speichert fertige Plays. Fehler beim Schreiben schlucken wir:
    der Verlauf ist ein Extra und darf den Player nie stören. `saved` meldet, dass sich der Verlauf geändert hat."""
    saved = Signal()

    def __init__(self, enabled=lambda: True, path: Path = DATABASE):
        super().__init__()
        self._enabled = enabled
        self._path = path
        self._tracker = PlayTracker()
        try:
            prune(path)
        except Exception:
            pass

    def follow(self, media: dict | None) -> None:
        if not self._enabled():
            self._tracker.update(None)  # verwirft den laufenden Song, ohne ihn zu speichern
            return
        self._store(self._tracker.update(media))

    def flush(self) -> None:
        self._store(self._tracker.finish())

    def _store(self, play: Play | None) -> None:
        if play is None:
            return
        try:
            save(play, self._path)
        except Exception:
            return
        self.saved.emit()

    def clear(self) -> None:
        """Löscht den ganzen Verlauf und meldet es den offenen Ansichten."""
        try:
            clear(self._path)
        except Exception:
            return
        self.saved.emit()
