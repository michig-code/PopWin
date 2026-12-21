"""Mikrofon und Lautsprecher für Nova (angepasst aus CopilotPlus audio.py und der alten core/nova_voice.py).

Das Mikrofon ist nur offen, solange es gebraucht wird. Ein offenes Headset-Mikrofon zwingt Bluetooth-Kopfhörer vom
Musik-Profil (A2DP) in den Telefon-Modus (HFP); dann klingt alles, was man gerade hört, plötzlich dünn. Ist das
Standard-Mikro ein Bluetooth-Headset, nimmt Nova deshalb lieber ein anderes (etwa das im Laptop).
"""
from __future__ import annotations

import io
import logging
import queue
import re
import threading
import time
import wave

log = logging.getLogger(__name__)

RATE_IN = 16000
RATE_OUT = 24000
BLOCK = 1600  # 100 ms bei 16 kHz
METER_SECONDS = 0.1  # in Stücken von 100 ms abspielen, damit der Orb mit der Stimme geht
LOUD = 32768.0 / 6  # ab diesem RMS schlägt der Orb ganz aus

_BT = re.compile(r"bluetooth|\bbt\d*\b|hands[- ]?free|airpods|\bbuds\b|\bwh-\d|\bwf-\d|\bpoly\b|jabra|plantronics|\bhfp\b|"
                 r"\bhsp\b|freisprech", re.I)
_VIRTUAL = re.compile(r"steam|virtual|stereo ?mix|stereomix|cable|voicemeeter|oculus|nvidia|broadcast|obs|loopback|remote", re.I)
_MAPPER = re.compile(r"sound ?mapper|soundzuordnung|primärer", re.I)


_MISSING: list = []  # einmal gescheitert: nicht bei jedem Aufruf neu suchen (PortAudio fehlt)


def sounddevice():
    """sounddevice oder None (fehlt, kein Audiodienst)."""
    if _MISSING:
        return None
    try:
        import sounddevice as sd
        return sd
    except Exception:
        _MISSING.append(True)
        return None


def looks_bluetooth(name: str) -> bool:
    return bool(_BT.search(name or ""))


def real_mic(name: str) -> bool:
    """Echtes Mikrofon: weder Bluetooth noch ein virtuelles Gerät (Steam, Kabel, Stereomix …)."""
    return bool(name) and not looks_bluetooth(name) and not _VIRTUAL.search(name)


def loudness(data: bytes) -> float:
    """RMS eines Stücks 16-Bit-Ton."""
    import numpy
    samples = numpy.frombuffer(data[:len(data) - len(data) % 2], dtype=numpy.int16).astype(numpy.float32)
    return float(numpy.sqrt(numpy.mean(samples * samples))) if samples.size else 0.0


def level_of(rms: float) -> float:
    """RMS -> 0..1 für den Orb."""
    return max(0.0, min(1.0, rms / LOUD))


def chime(kind: str, rate: int = RATE_OUT) -> bytes:
    """Kurzer, leiser Ton für das Live-Gespräch: "start" steigt (zwei Töne nach oben), "end" fällt."""
    import numpy
    notes = (660.0, 880.0) if kind == "start" else (880.0, 587.0)
    pieces = []
    for frequency in notes:
        length = int(rate * 0.11)
        t = numpy.arange(length, dtype=numpy.float32) / rate
        envelope = numpy.minimum(1.0, t / 0.008) * numpy.exp(-t * 18.0)  # weicher Anschlag, klingt schnell aus
        tone = numpy.sin(2 * numpy.pi * frequency * t) + 0.25 * numpy.sin(4 * numpy.pi * frequency * t)
        pieces.append(tone * envelope)
    wave_ = numpy.concatenate(pieces) * 0.22 * 32767
    return wave_.astype(numpy.int16).tobytes()


def list_inputs() -> tuple[list[str], str]:
    """(Mikrofone der Standard-Schnittstelle, Standard-Mikro)."""
    sd = sounddevice()
    if sd is None:
        return [], ""
    try:
        devices = sd.query_devices()
        default = sd.default.device[0]
        default = int(default) if default is not None and int(default) >= 0 else None
        api = devices[default]["hostapi"] if default is not None else 0
        names = []
        for device in devices:
            name = device["name"]
            if device["max_input_channels"] > 0 and device["hostapi"] == api and not _MAPPER.search(name) and name not in names:
                names.append(name)
        return names, devices[default]["name"] if default is not None else ""
    except Exception:
        return [], ""


def choose_mic(names: list[str], default: str, wanted: str = "") -> str:
    """Welches Mikro: das gewählte; sonst das Standard-Mikro, außer es ist Bluetooth und es gibt ein echtes. '' = Standard."""
    if wanted and wanted in names:
        return wanted
    if not looks_bluetooth(default):
        return ""
    return next((name for name in names if real_mic(name)), "")


def wake_mic(names: list[str], default: str, wanted: str = "") -> tuple[str | None, str]:
    """Mikro fürs Weckwort, das dauernd offen ist: nie ein Bluetooth-Headset, außer ausdrücklich gewählt.
    (Gerätename oder '' für Standard, Anzeigename) oder (None, Name des Bluetooth-Mikros)."""
    if wanted and wanted in names:
        return wanted, wanted
    if real_mic(default):
        return "", default
    for name in names:
        if real_mic(name):
            return name, name
    return None, default


def device_index(name: str, kind: str = "in"):
    """Index des Geräts mit diesem Namen oder None (= Windows-Standard)."""
    sd = sounddevice()
    if not name or sd is None:
        return None
    channels = "max_input_channels" if kind == "in" else "max_output_channels"
    try:
        for index, device in enumerate(sd.query_devices()):
            if device[channels] > 0 and (device["name"] == name or device["name"][:28] == name[:28]):
                return index
    except Exception:
        pass
    return None


def mic_name(wanted: str = "") -> str:
    names, default = list_inputs()
    return choose_mic(names, default, wanted) or default


def wav_bytes(pcm: bytes, rate: int = RATE_OUT) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(pcm)
    return buffer.getvalue()


def read_wav(path) -> tuple[bytes, int]:
    with wave.open(str(path), "rb") as wav:
        return wav.readframes(wav.getnframes()), wav.getframerate()


class Speaker:
    """Spielt Ton ab, während er noch ankommt. flush() verwirft den Rest (Nova wurde unterbrochen)."""

    def __init__(self, rate: int = RATE_OUT):
        self.rate = rate
        self.sound: queue.Queue = queue.Queue()
        self.playing = threading.Event()
        self.level = 0.0
        self._rest = b""
        self._generation = 0
        self._thread = threading.Thread(target=self._run, daemon=True, name="nova-speaker")
        self._thread.start()

    def play(self, data: bytes) -> None:
        if data:
            self.playing.set()
            self.sound.put((self._generation, data))

    def flush(self) -> None:
        self._generation += 1
        while not self.sound.empty():
            try:
                self.sound.get_nowait()
            except queue.Empty:
                break
        self.playing.clear()
        self.level = 0.0

    def close(self) -> None:
        self.flush()
        self.sound.put(None)

    def idle(self) -> bool:
        return self.sound.empty() and not self.playing.is_set()

    def _run(self) -> None:
        output = None
        piece_bytes = int(2 * self.rate * METER_SECONDS)
        try:
            while True:
                try:
                    item = self.sound.get(timeout=0.25)
                except queue.Empty:
                    self.playing.clear()
                    self.level = 0.0
                    continue
                if item is None:
                    break
                generation, data = item
                data = self._rest + data
                usable = len(data) - len(data) % 2  # Ton kommt in Blöcken, die mitten im 16-Bit-Wert enden können
                self._rest = data[usable:]
                if output is None:
                    sd = sounddevice()
                    if sd is None:
                        raise RuntimeError("sounddevice fehlt")
                    output = sd.RawOutputStream(samplerate=self.rate, channels=1, dtype="int16")
                    output.start()
                for start in range(0, usable, piece_bytes):
                    if generation != self._generation:
                        break  # unterbrochen
                    piece = data[start:min(usable, start + piece_bytes)]
                    self.level = level_of(loudness(piece))
                    output.write(piece)
                if self.sound.empty():
                    self.playing.clear()
                    self.level = 0.0
        except Exception as exc:  # kein Lautsprecher: Der Text steht ja im Chat
            log.info("Ton nicht abspielbar: %s", str(exc)[:120])
        finally:
            self.playing.clear()
            self.level = 0.0
            if output is not None:
                output.abort()
                output.close()


class Microphone:
    """Offen nur zwischen open() und close(). Jedes Stück geht an on_chunk (aus dem Audio-Thread)."""

    def __init__(self, on_chunk, rate: int = RATE_IN, device: str = ""):
        self.on_chunk = on_chunk
        self.rate = rate
        self.device = device
        self.stream = None
        self.opened_at = 0.0
        self.level = 0.0
        self.name = ""

    def open(self) -> None:
        if self.stream is not None:
            return
        sd = sounddevice()
        if sd is None:
            raise RuntimeError("Kein Audio-Modul (sounddevice)")
        names, default = list_inputs()
        chosen = choose_mic(names, default, self.device)
        self.name = chosen or default
        self.stream = sd.RawInputStream(samplerate=self.rate, channels=1, dtype="int16", blocksize=self.rate // 10,
                                        device=device_index(chosen, "in"), callback=self._on_audio)
        self.stream.start()
        self.opened_at = time.monotonic()

    def _on_audio(self, data, _frames, _time, _status) -> None:
        chunk = bytes(data)
        self.level = level_of(loudness(chunk))
        self.on_chunk(chunk)

    def close(self) -> None:
        stream, self.stream = self.stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        self.level = 0.0

    @property
    def is_open(self) -> bool:
        return self.stream is not None

    @property
    def bluetooth(self) -> bool:
        return looks_bluetooth(self.name)


class WavPlayer:
    """Spielt eine gespeicherte Hörprobe ab, mit Pegel für den Orb. stop() bricht sofort ab."""

    def __init__(self, path, on_done=None):
        self.path = path
        self.on_done = on_done
        self.level = 0.0
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True, name="nova-probe")

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.stopped.set()

    @property
    def playing(self) -> bool:
        return self.thread.is_alive() and not self.stopped.is_set()

    def _run(self) -> None:
        output = None
        try:
            pcm, rate = read_wav(self.path)
            sd = sounddevice()
            if sd is None:
                return
            output = sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16")
            output.start()
            piece = int(2 * rate * METER_SECONDS)
            for start in range(0, len(pcm), piece):
                if self.stopped.is_set():
                    break
                chunk = pcm[start:start + piece]
                self.level = level_of(loudness(chunk))
                output.write(chunk)
        except Exception as exc:
            log.info("Hörprobe nicht abspielbar: %s", str(exc)[:120])
        finally:
            self.level = 0.0
            if output is not None:
                (output.abort if self.stopped.is_set() else output.stop)()
                output.close()
            if self.on_done is not None:
                self.on_done(self)
