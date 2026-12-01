"""Live-Medienanzeige über die Windows Global System Media Transport Controls."""
from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import datetime, timezone

from PySide6.QtCore import QThread, Signal

log = logging.getLogger(__name__)
_PLAYING = 4  # GlobalSystemMediaTransportControlsSessionPlaybackStatus.PLAYING
READ_TIMEOUT = 4.0
RECONNECT_AFTER = 10  # Abfragen ohne Player
SEEK_JUMP = 3.0  # Sekunden: springt die Stelle weiter, hat jemand im Song gespult
RUNNING = ("position", "read_at")  # ändert sich bei jedem Lesen, zählt nicht als neuer Stand


def media_changed(old, new, elapsed: float) -> bool:
    """Neu senden nur, wenn sich wirklich etwas ändert. Dass die Stelle im Song weiterläuft, rechnet die
    Anzeige selbst; nur ein Sprung (Spulen) zählt als Änderung."""
    if not isinstance(old, dict) or not isinstance(new, dict):
        return old != new
    if {k: v for k, v in old.items() if k not in RUNNING} != {k: v for k, v in new.items() if k not in RUNNING}:
        return True
    expected = old.get("position", 0.0) + (elapsed if old.get("playing") else 0.0)
    return abs(new.get("position", 0.0) - expected) > SEEK_JUMP


# Was ein Player kann, so wie Windows es meldet (playback_info.controls). Fehlt die Angabe, gilt „kann es nicht“.
CAPABILITIES = {"play": "is_play_pause_toggle_enabled", "next": "is_next_enabled", "previous": "is_previous_enabled",
                "shuffle": "is_shuffle_enabled", "repeat": "is_repeat_enabled", "seek": "is_playback_position_enabled"}
REPEAT_NONE, REPEAT_TRACK, REPEAT_LIST = 0, 1, 2  # MediaPlaybackAutoRepeatMode


def next_repeat(mode: int | None) -> int:
    """Wie bei Spotify: aus → alle wiederholen → diesen Song wiederholen → aus."""
    return {REPEAT_NONE: REPEAT_LIST, REPEAT_LIST: REPEAT_TRACK}.get(mode or REPEAT_NONE, REPEAT_NONE)


def capabilities(controls) -> dict[str, bool]:
    result = {}
    for name, attribute in CAPABILITIES.items():
        try:
            result[name] = bool(getattr(controls, attribute))
        except Exception:  # manche Player liefern gar keine Angaben
            result[name] = False
    return result


def song_position(position: float, duration: float, playing: bool, updated, now) -> float:
    """Windows liefert die Stelle vom Zeitpunkt der letzten Meldung des Players; bis jetzt ist sie weitergelaufen."""
    if playing and updated is not None and now is not None:
        try:
            position += max(0.0, (now - updated).total_seconds())
        except TypeError:  # eine Zeit ohne Zeitzone
            pass
    return max(0.0, min(position, duration)) if duration > 0 else 0.0


# Platzhalter wie assetMetadata.fullTitle.episodeOnly: drei Teile mit Punkten, mindestens einer in camelCase.
# So bleiben echte Titel mit Punkten („www.example.com“, „v1.2.3“) stehen.
PLACEHOLDER = re.compile(r"\b(?=[\w.]*[a-z][A-Z])[a-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*){2,}\b")


def clean_titles(title: str, artist: str) -> tuple[str, str]:
    """Manche Apps (Crunchyroll) melden statt des Titels einen Platzhalter wie „assetMetadata.fullTitle.episodeOnly“.
    Der fällt weg; bleibt vom Titel nichts übrig, rückt der Künstler (dort die Serie) an seine Stelle."""
    def strip(text: str) -> str:
        return re.sub(r"\s{2,}", " ", PLACEHOLDER.sub("", text or "")).strip(" -·|:•–—")
    title, artist = strip(title), strip(artist)
    if not title:
        title, artist = artist, ""
    return title, artist


def position_now(media: dict, now: float | None = None) -> float:
    """Stelle im Song jetzt. `position` gilt für den Zeitpunkt `read_at` (time.monotonic beim Lesen); wer einen älteren
    Stand erneut anzeigt, darf nicht von dort neu loszählen, sonst springt die Zeitleiste zurück."""
    position = float(media.get("position") or 0)
    duration = float(media.get("duration") or 0)
    if media.get("playing") and media.get("read_at") is not None:
        position += max(0.0, (time.monotonic() if now is None else now) - float(media["read_at"]))
    return max(0.0, min(position, duration)) if duration > 0 else 0.0


class MediaController(QThread):
    updated = Signal(object)  # dict oder None, wenn nichts läuft
    sessions_updated = Signal(object)  # Liste aller Player (dicts wie bei updated), der aktuelle zuerst

    def __init__(self, parent=None):
        super().__init__(parent)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._manager = None
        self._stop = False
        self._last_key = None
        self._thumbnail = b""
        self._last_state = object()
        self._sent_at = 0.0
        self._idle = 0
        self._thumbnails: dict[str, tuple[tuple, bytes]] = {}  # App -> (Titel, Künstler), Cover
        self._last_sessions: list = []
        self._sessions_sent = 0.0
        self.want_sessions = False  # alle Player nur lesen, solange der Taskbar-Player sie braucht
        self._noted: set[tuple[str, str, str]] = set()  # schon geloggte Lesefehler, damit das Log nicht volläuft

    def run(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._poll())
        finally:
            self._loop.close()

    def stop(self) -> None:
        self._stop = True
        self.wait(3000)

    async def _connect(self) -> None:
        from winsdk.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager as Manager)
        try:
            self._manager = await asyncio.wait_for(Manager.request_async(), READ_TIMEOUT)
        except Exception as exc:
            log.warning("Medien-Sitzungen nicht erreichbar: %r", exc)

    async def _poll(self) -> None:
        await self._connect()
        while not self._stop:
            state = await self._next_state()
            now = time.monotonic()
            if media_changed(self._last_state, state, now - self._sent_at):
                self._last_state = state
                self._sent_at = now
                self.updated.emit(state)
            if self.want_sessions:
                sessions = await self._all_sessions()
                if len(sessions) != len(self._last_sessions) or any(
                        media_changed(old, new, now - self._sessions_sent) for old, new in zip(self._last_sessions, sessions)):
                    self._last_sessions = sessions
                    self._sessions_sent = now
                    self.sessions_updated.emit(sessions)
            await asyncio.sleep(1)

    async def _all_sessions(self) -> list[dict]:
        """Alle Player, die Windows kennt; der aktuelle steht vorn. Ein hängender Player fällt nur selbst heraus."""
        if not self._manager:
            return []
        try:
            current = self._manager.get_current_session()
            current_id = current.source_app_user_model_id if current else ""
            sessions = list(self._manager.get_sessions())
        except Exception as exc:
            log.debug("Player-Liste: %s", exc)
            return []
        result = []
        for session in sessions:
            try:
                state = await asyncio.wait_for(self._describe(session), READ_TIMEOUT)
            except Exception as exc:
                log.debug("Player übersprungen: %s", exc)
                continue
            if state["title"]:
                result.append(state)
        result.sort(key=lambda state: state["app"] != current_id)
        return result

    async def _next_state(self) -> dict | None:
        """Ein hängender Player darf die Anzeige nicht für immer anhalten: Windows antwortet dann schlicht nie."""
        try:
            state = await asyncio.wait_for(self._read(), READ_TIMEOUT)
        except asyncio.TimeoutError:
            log.warning("Medienabfrage hängt, verbinde neu")
            await self._connect()
            state = None
        except Exception as exc:  # Player verschwinden jederzeit mitten in der Abfrage
            self._note("aktueller Player", "Medienabfrage", exc)
            state = None
        self._idle = self._idle + 1 if state is None else 0
        if self._idle >= RECONNECT_AFTER:  # eine alte Verbindung bekommt neue Player nicht immer mit
            self._idle = 0
            await self._connect()
        return state

    async def _read(self) -> dict | None:
        session = self._manager.get_current_session() if self._manager else None
        if session is None:
            return None
        return await self._describe(session)

    async def _describe(self, session) -> dict:
        """Titel, Künstler, Wiedergabe, Zeitleiste und Cover wie bisher; alles Weitere (Fähigkeiten, Zufall,
        Wiederholen) einzeln abgesichert. Kann ein Player etwas davon nicht liefern, bleibt er trotzdem sichtbar,
        nur die passenden Knöpfe sind dann ausgegraut. Vorher verschwand dann der ganze Player (Spotify)."""
        app = session.source_app_user_model_id or ""
        props = await session.try_get_media_properties_async()
        info = session.get_playback_info()
        playing = info.playback_status == _PLAYING
        position, duration = self._timeline(session, playing)
        key = (props.title, props.artist)
        cached = self._thumbnails.get(app)
        if cached is None or cached[0] != key:
            try:
                thumbnail = await asyncio.wait_for(self._read_thumbnail(props.thumbnail), READ_TIMEOUT / 2)
            except Exception as exc:  # ein hängendes Cover darf den Titel nicht kosten
                self._note(app, "Cover", exc)
                thumbnail = b""
            cached = self._thumbnails[app] = (key, thumbnail)
        shuffle = self._extra(app, "Zufall", lambda: bool(info.is_shuffle_active), False)
        repeat = self._extra(app, "Wiederholen", lambda: int(info.auto_repeat_mode)
                             if info.auto_repeat_mode is not None else REPEAT_NONE, REPEAT_NONE)
        caps = self._extra(app, "Fähigkeiten", lambda: capabilities(info.controls), {})
        title, artist = clean_titles(props.title or "", props.artist or "")
        return {
            "title": title,
            "artist": artist,
            "app": app,
            "playing": playing,
            "thumbnail": cached[1],
            "position": position,
            "read_at": time.monotonic(),  # zu diesem Zeitpunkt galt `position`
            "duration": duration,
            "shuffle": shuffle,
            "repeat": repeat,
            "caps": caps,
        }

    def _extra(self, app: str, what: str, read, fallback):
        try:
            return read()
        except Exception as exc:
            self._note(app, what, exc)
            return fallback

    def _note(self, app: str, what: str, exc: Exception) -> None:
        """Einmal je App, Angabe und Fehlerart ins Log: So steht auf der Diagnose-Seite, was ein Player nicht liefert."""
        key = (app, what, type(exc).__name__)
        if key not in self._noted:
            self._noted.add(key)
            log.warning("Medien: %s von %s nicht lesbar: %r", what, app or "unbekannter App", exc)

    @staticmethod
    def _timeline(session, playing: bool) -> tuple[float, float]:
        """Stelle und Länge in Sekunden; Player ohne Zeitleiste (manche Browser) liefern 0, 0."""
        try:
            timeline = session.get_timeline_properties()
            duration = (timeline.end_time - timeline.start_time).total_seconds()
            return song_position(timeline.position.total_seconds(), duration, playing,
                                 timeline.last_updated_time, datetime.now(timezone.utc)), duration
        except Exception as exc:
            log.debug("Zeitleiste nicht lesbar: %s", exc)
            return 0.0, 0.0

    @staticmethod
    async def _read_thumbnail(reference) -> bytes:
        if reference is None:
            return b""
        from winsdk.windows.storage.streams import Buffer, DataReader, InputStreamOptions
        try:
            stream = await reference.open_read_async()
            buffer = Buffer(stream.size)
            await stream.read_async(buffer, buffer.capacity, InputStreamOptions.READ_AHEAD)
            reader = DataReader.from_buffer(buffer)
            data = bytearray(buffer.length)
            reader.read_bytes(data)
            return bytes(data)
        except Exception as exc:
            log.debug("Thumbnail nicht lesbar: %s", exc)
            return b""

    @property
    def last_sessions(self) -> list:
        """Zuletzt gemeldete Player-Liste; leer, solange niemand sie angefordert hat."""
        return list(self._last_sessions)

    def _session(self, app: str = ""):
        """Der Player mit dieser App-Kennung, ohne Angabe der aktuelle."""
        if not self._manager:
            return None
        if app:
            for session in self._manager.get_sessions():
                if session.source_app_user_model_id == app:
                    return session
        return self._manager.get_current_session()

    def _command(self, name: str, *arguments, app: str = "") -> None:
        async def run():
            session = self._session(app)
            if session is not None:
                await getattr(session, name)(*arguments)
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(run(), self._loop)

    def play_pause(self, app: str = "") -> None:
        self._command("try_toggle_play_pause_async", app=app)

    def next(self, app: str = "") -> None:
        self._command("try_skip_next_async", app=app)

    def previous(self, app: str = "") -> None:
        self._command("try_skip_previous_async", app=app)

    def set_shuffle(self, active: bool, app: str = "") -> None:
        self._command("try_change_shuffle_active_async", bool(active), app=app)

    def set_repeat(self, mode: int, app: str = "") -> None:
        async def run():
            from winsdk.windows.media import MediaPlaybackAutoRepeatMode
            session = self._session(app)
            if session is not None:
                await session.try_change_auto_repeat_mode_async(MediaPlaybackAutoRepeatMode(mode))
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(run(), self._loop)

    def seek(self, seconds: float, app: str = "") -> None:
        """Springt an diese Stelle im Song. Windows rechnet in 100-Nanosekunden-Schritten ab dem Anfang der Zeitleiste."""
        async def run():
            session = self._session(app)
            if session is None:
                return
            start = session.get_timeline_properties().start_time.total_seconds()
            await session.try_change_playback_position_async(seek_ticks(start + max(0.0, seconds)))
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(run(), self._loop)


def seek_ticks(seconds: float) -> int:
    return int(round(seconds * 10_000_000))
