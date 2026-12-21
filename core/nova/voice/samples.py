"""Hörproben: einmal von jeder Stimme jedes Anbieters mit Key ein kurzer Satz, lokal gespeichert.

Danach kostet das Ausprobieren im Stimmen-Raster nichts mehr: Ein Klick spielt die gespeicherte Probe.
Aufgenommen wird im Hintergrund, eine Stimme nach der anderen, abbrechbar. Was fehlt oder scheiterte, holt Nova
beim nächsten Start nach (eine Stimme, die zweimal scheiterte, nur noch auf Knopfdruck „Probe holen“).
Ablage: nova/data/hoerproben/<anbieter>/<stimme>.wav
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from core.nova.voice import voices
from core.nova.voice.audio import RATE_OUT, WavPlayer, wav_bytes

log = logging.getLogger(__name__)

SAMPLE_TEXT = "Hallo, ich bin Nova. So klinge ich."
MAX_TRIES = 2
MIN_BYTES = 2 * RATE_OUT // 4  # unter einer Viertelsekunde ist es keine Probe


def file_name(name: str) -> str:
    """Windows-Stimmen heißen etwa 'sapi:HKEY_LOCAL_MACHINE\\…': als Dateiname lesbar und eindeutig."""
    plain = re.sub(r"[^\w.-]+", "_", name).strip("._")[:60] or "stimme"
    if plain == name:
        return name + ".wav"
    return f"{plain}_{hashlib.sha1(name.encode('utf-8')).hexdigest()[:8]}.wav"


def missing(store: "SampleStore", catalog: list[voices.Voice], providers: set[str], include_failed: bool = False) -> list[voices.Voice]:
    """Welche Proben noch fehlen: nur Anbieter mit Key, ohne die, die schon zu oft scheiterten."""
    return [voice for voice in catalog if voice.provider in providers and not store.has(voice)
            and (include_failed or store.tries(voice) < MAX_TRIES)]


class SampleStore:
    """Die Dateien und wie oft eine Probe schon scheiterte."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self._tries_file = self.folder / "versuche.json"
        try:
            self._tries: dict[str, int] = json.loads(self._tries_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._tries = {}

    def path(self, voice: voices.Voice) -> Path:
        return self.folder / voice.provider / file_name(voice.name)

    def has(self, voice: voices.Voice) -> bool:
        path = self.path(voice)
        return path.is_file() and path.stat().st_size > 44

    def tries(self, voice: voices.Voice) -> int:
        return int(self._tries.get(voice.key, 0))

    def save(self, voice: voices.Voice, pcm: bytes, rate: int = RATE_OUT) -> Path:
        path = self.path(voice)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".part")
        temp.write_bytes(wav_bytes(pcm, rate))
        temp.replace(path)
        self._tries.pop(voice.key, None)
        self._write_tries()
        return path

    def failed(self, voice: voices.Voice) -> None:
        self._tries[voice.key] = self.tries(voice) + 1
        self._write_tries()

    def _write_tries(self) -> None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            self._tries_file.write_text(json.dumps(self._tries), encoding="utf-8")
        except OSError:
            pass


class Samples(QObject):
    """Hörproben-Verwaltung für Panel und Stimmen-Raster (VoiceHub.samples)."""
    changed = Signal(str)  # Schlüssel der Stimme, deren Probe jetzt da ist oder fehlschlug
    progress = Signal(int, int)  # erledigt, insgesamt
    recording = Signal(str)  # Schlüssel der Stimme, die gerade aufgenommen wird ('' = keine)
    playing = Signal(str)  # Schlüssel der Stimme, die gerade spielt ('' = keine)
    _done = Signal(str, bool)
    _stopped_playing = Signal(object)

    def __init__(self, nova, folder: Path, synthesize=None):
        super().__init__(nova)
        self.nova = nova
        self.store = SampleStore(folder)
        self.synthesize = synthesize  # zum Testen ersetzbar: (anbieter, key, stimme, text, stopped) -> PCM
        self.current = ""
        self.now_playing = ""
        self._queue: list[voices.Voice] = []
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self._player: WavPlayer | None = None
        self._total = 0
        self._catalog: list[voices.Voice] | None = None
        self._done.connect(self._finished_one)
        self._stopped_playing.connect(self._player_done)

    # --- Was es gibt -------------------------------------------------------------------
    def voices(self) -> list[voices.Voice]:
        if self._catalog is None:
            self._catalog = voices.all_voices()
        return self._catalog

    def providers_ready(self) -> set[str]:
        return {provider for provider in voices.PROVIDERS if voices.usable(self.nova, provider)}

    def path(self, voice: voices.Voice) -> Path | None:
        return self.store.path(voice) if self.store.has(voice) else None

    def has(self, voice: voices.Voice) -> bool:
        return self.store.has(voice)

    def missing(self) -> list[voices.Voice]:
        return missing(self.store, self.voices(), self.providers_ready())

    @property
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def queued(self, voice: voices.Voice) -> bool:
        return voice.key == self.current or any(v.key == voice.key for v in self._queue)

    # --- Aufnehmen ---------------------------------------------------------------------
    def start(self) -> None:
        """Nimmt alle fehlenden Proben auf, sobald ein Key da ist. Nur wenn die Einstellung es erlaubt."""
        if not self.nova.ctx.config.get("nova.voice_samples", True):
            return
        self._enqueue(self.missing())

    def fetch(self, voice: voices.Voice) -> None:
        """„Probe holen“: diese eine Stimme, auch wenn sie schon scheiterte."""
        if voices.usable(self.nova, voice.provider) and not self.queued(voice):
            self._enqueue([voice], front=True)

    def cancel(self) -> None:
        self._queue.clear()
        self._cancel.set()

    def _enqueue(self, wanted: list[voices.Voice], front: bool = False) -> None:
        fresh = [voice for voice in wanted if not self.queued(voice)]
        if not fresh:
            return
        self._queue = fresh + self._queue if front else self._queue + fresh
        self._total += len(fresh)
        if not self.busy:
            self._cancel = threading.Event()
            self._thread = threading.Thread(target=self._work, daemon=True, name="nova-hoerproben")
            self._thread.start()

    def _work(self) -> None:
        done = 0
        while self._queue and not self._cancel.is_set():
            voice = self._queue.pop(0)
            self.current = voice.key
            self.recording.emit(voice.key)
            ok = False
            try:
                key = voices.key_for(self.nova, voice.provider)
                synthesize = self.synthesize
                if synthesize is None:
                    from core.nova.voice.speech import synthesize_text as synthesize
                pcm = synthesize(voice.provider, key, voice.name, SAMPLE_TEXT, "", self._cancel)
                if len(pcm) >= MIN_BYTES and not self._cancel.is_set():
                    self.store.save(voice, pcm)
                    ok = True
            except Exception as exc:
                log.info("Hörprobe %s nicht aufgenommen: %s", voice.key, str(exc)[:160])
            if not ok and not self._cancel.is_set():
                self.store.failed(voice)
            done += 1
            self.current = ""
            self._done.emit(voice.key, ok)
            self.progress.emit(done, max(done, self._total))
        self.current = ""
        self._total = 0
        self.recording.emit("")

    def _finished_one(self, key: str, _ok: bool) -> None:
        self.changed.emit(key)

    def wait(self, seconds: float = 5.0) -> None:
        thread = self._thread
        if thread is not None:
            thread.join(seconds)

    # --- Abspielen -----------------------------------------------------------------------
    def play(self, voice: voices.Voice) -> bool:
        """Spielt die gespeicherte Probe; ein zweiter Klick auf dieselbe hält an. Falsch: es gibt keine."""
        was = self.now_playing
        self.stop_playing()
        if was == voice.key:
            return True
        path = self.path(voice)
        if path is None:
            return False
        player = self._player = WavPlayer(path, self._stopped_playing.emit)
        self.now_playing = voice.key
        self.playing.emit(voice.key)
        player.start()
        return True

    def stop_playing(self) -> None:
        player, self._player = self._player, None
        if player is not None:
            player.stop()
        if self.now_playing:
            self.now_playing = ""
            self.playing.emit("")

    def _player_done(self, player) -> None:
        if player is self._player:
            self._player = None
            self.now_playing = ""
            self.playing.emit("")

    def level(self) -> float:
        player = self._player
        return player.level if player is not None else 0.0
