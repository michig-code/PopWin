"""Weckwort „Nova“ ohne Tastendruck (angepasst aus CopilotPlus wake.py).

Die Erkennung läuft komplett offline (Vosk, kleines deutsches Modell): Solange Nova schläft, verlässt kein Ton den PC
und es kostet keine Tokens. Erst nach dem Weckwort geht Audio an die KI.

Vosk ist optional: Fehlt das Python-Paket, bleibt das Weckwort aus. Das Modell (etwa 45 MB) lädt PopWin erst nach
Zustimmung nach nova/data/vosk.

Bluetooth: Ein dauernd offenes Headset-Mikrofon zwingt den Kopfhörer in den Telefon-Modus (Musik klingt dünn). Deshalb hört
Nova auf ein Mikrofon, das kein Bluetooth ist (etwa das im Laptop); gibt es keins, bleibt das Weckwort aus.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import shutil
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from core.nova.voice import audio

log = logging.getLogger(__name__)

MODEL_NAME = "vosk-model-small-de-0.15"
MODEL_URL = f"https://alphacephei.com/vosk/models/{MODEL_NAME}.zip"
MODEL_MB = 45
MODEL_SHA256 = ""  # bekannt? Dann prüft PopWin den Download damit
RATE = audio.RATE_IN
COOLDOWN = 2.5  # nach dem Wecken so lange nicht noch einmal
WAKE_PHRASE = "nova"


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\wäöüß ]", " ", (text or "").lower())).strip()


def contains_phrase(text: str, phrase: str) -> bool:
    """Steht das Weckwort als ganze Wörter im erkannten Text? „Nova“ ja, „Novalis“ nein."""
    words, wanted = norm(text).split(), norm(phrase).split()
    if not wanted or len(words) < len(wanted):
        return False
    return any(words[i:i + len(wanted)] == wanted for i in range(len(words) - len(wanted) + 1))


def has_vosk() -> bool:
    import importlib.util
    try:
        return importlib.util.find_spec("vosk") is not None
    except (ImportError, ValueError):
        return False


def model_folder(data: Path | None = None) -> Path:
    if data is None:
        from core import nova_brain
        data = nova_brain.NOVA_DATA
    return Path(data) / "vosk" / MODEL_NAME


def model_ready(data: Path | None = None) -> bool:
    folder = model_folder(data)
    return (folder / "am").is_dir() or (folder / "conf").is_dir()


def safe_extract(archive: zipfile.ZipFile, target: Path) -> None:
    """Entpackt nur innerhalb von target (kein ../ im Archiv)."""
    root = target.resolve()
    for member in archive.infolist():
        path = (root / member.filename).resolve()
        if root not in path.parents and path != root:
            raise ValueError(f"Ungültiger Pfad im Archiv: {member.filename}")
    archive.extractall(root)


def download_model(data: Path | None = None, timeout: float = 120.0, progress=None) -> Path:
    """Lädt und entpackt das Vosk-Modell. Fehler kommen als OSError/ValueError zurück."""
    import hashlib
    folder = model_folder(data)
    if model_ready(data):
        return folder
    folder.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(prefix=MODEL_NAME + ".", suffix=".part", dir=folder.parent)
    try:
        digest = hashlib.sha256()
        request = urllib.request.Request(MODEL_URL, headers={"User-Agent": "PopWin"})
        with os.fdopen(handle, "wb") as out, urllib.request.urlopen(request, timeout=timeout) as response:
            total = int(response.headers.get("Content-Length") or 0)
            loaded = 0
            for block in iter(lambda: response.read(1 << 16), b""):
                digest.update(block)
                out.write(block)
                loaded += len(block)
                if progress is not None and total:
                    progress(loaded, total)
        if MODEL_SHA256 and digest.hexdigest() != MODEL_SHA256:
            raise ValueError("Prüfsumme des Sprachmodells stimmt nicht")
        unpack = Path(tempfile.mkdtemp(prefix="vosk-", dir=folder.parent))
        try:
            with zipfile.ZipFile(temp) as archive:
                safe_extract(archive, unpack)
            inner = unpack / MODEL_NAME if (unpack / MODEL_NAME).is_dir() else unpack
            if folder.exists():
                shutil.rmtree(folder)
            shutil.move(str(inner), str(folder))
        finally:
            shutil.rmtree(unpack, ignore_errors=True)
    finally:
        if os.path.exists(temp):
            os.remove(temp)
    if not model_ready(data):
        raise ValueError("Das Sprachmodell ist unvollständig")
    return folder


def problem(data: Path | None = None) -> str:
    """Warum das Weckwort nicht geht, oder ''. 'model' heißt: Modell fehlt, PopWin kann es laden."""
    if audio.sounddevice() is None:
        return "Das Weckwort braucht ein Mikrofon (sounddevice fehlt)."
    if not has_vosk():
        return "Das Weckwort braucht die Spracherkennung Vosk; sie fehlt in dieser Installation."
    if not model_ready(data):
        return "model"
    return ""


class WakeListener(QObject):
    """Hört offline auf das Weckwort. paused() sagt, wann das Mikro zu sein soll (Nova spricht, hört schon zu …)."""
    woke = Signal()
    failed = Signal(str)
    active_changed = Signal(bool)

    def __init__(self, parent=None, paused=None):
        super().__init__(parent)
        self.paused = paused or (lambda: False)
        self.phrase = WAKE_PHRASE
        self.device = ""
        self.active = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, phrase: str = WAKE_PHRASE, device: str = "") -> None:
        self.stop()
        self.phrase, self.device = phrase or WAKE_PHRASE, device
        reason = problem()
        if reason:
            if reason != "model":
                self.failed.emit(reason)
            return
        names, default = audio.list_inputs()
        chosen, shown = audio.wake_mic(names, default, device)
        if chosen is None:
            self.failed.emit(f"Das Weckwort bleibt aus: Dein einziges Mikrofon „{shown}“ ist Bluetooth. Ein dauernd offenes "
                             "Headset-Mikrofon würde deinen Klang verschlechtern. Wähle ein anderes Mikrofon.")
            return
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(chosen, self._stop), daemon=True, name="nova-weckwort")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(1.5)

    def _set_active(self, active: bool) -> None:
        if active != self.active:
            self.active = active
            self.active_changed.emit(active)

    def _run(self, device: str, stop: threading.Event) -> None:
        from vosk import KaldiRecognizer, Model, SetLogLevel
        SetLogLevel(-1)
        try:
            model = Model(str(model_folder()))
        except Exception as exc:
            self.failed.emit(f"Weckwort: Das Sprachmodell ließ sich nicht laden ({exc}).")
            return
        recognizer = KaldiRecognizer(model, RATE)
        blocks: queue.Queue = queue.Queue(maxsize=60)

        def on_chunk(chunk: bytes) -> None:
            try:
                blocks.put_nowait(chunk)
            except queue.Full:
                pass
        microphone = audio.Microphone(on_chunk, RATE, device)
        cool_until = 0.0
        try:
            while not stop.is_set():
                if self.paused():
                    if microphone.is_open:  # Bluetooth und Lautsprecher schonen, Novas eigene Stimme nicht hören
                        microphone.close()
                        recognizer.Reset()
                        self._set_active(False)
                    stop.wait(0.2)
                    continue
                if not microphone.is_open:
                    try:
                        microphone.open()
                    except Exception as exc:
                        self.failed.emit(f"Weckwort: Das Mikrofon lässt sich nicht öffnen ({exc}).")
                        return
                    self._set_active(True)
                try:
                    block = blocks.get(timeout=0.3)
                except queue.Empty:
                    continue
                if time.monotonic() < cool_until:
                    recognizer.Reset()
                    continue
                if recognizer.AcceptWaveform(block):
                    text = json.loads(recognizer.Result()).get("text", "")
                else:
                    text = json.loads(recognizer.PartialResult()).get("partial", "")
                if contains_phrase(text, self.phrase):
                    recognizer.Reset()
                    cool_until = time.monotonic() + COOLDOWN
                    self.woke.emit()
        finally:
            microphone.close()
            self._set_active(False)
