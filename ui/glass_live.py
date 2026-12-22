"""Hält das Liquid Glass lebendig: Bewegt sich der Hintergrund, bricht jede Glasplatte ihn live.

Ein eigener Faden holt den Hintergrund (core/desktop_capture.py), rechnet auf der Grafikkarte (core/glass_gl.py) und gibt
fertige Bilder an ui/glass.py. Steht der Hintergrund still, gibt es nichts zu tun. Wie oft neu gemalt wird, richtet sich
danach, wie lange das Malen auf diesem Rechner dauert: Das Glas darf die Oberfläche nie ausbremsen."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, replace

import numpy as np
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QImage, QOffscreenSurface, QSurfaceFormat
from PySide6.QtWidgets import QApplication

from core import win_api
from core.glass import readable
from core.glass_gl import GlassRenderer, Plate

log = logging.getLogger(__name__)
FRAME = 1 / 30
SLOWEST = 1 / 5
PAINT_SHARE = 0.2  # so viel der Zeit darf das Malen im Hauptfaden höchstens kosten
LOOK_EVERY = 0.5  # Vollbild und Fenster dahinter
ACK_LIMIT = 1.0  # so lange wartet eine Platte auf ihr Malen, bevor trotzdem das nächste Bild kommt
REST_AFTER = 10.0  # niemand zeigt mehr Glas: Aufnahme und Speicher der Grafikkarte freigeben
COARSE = 32
EASE = 0.12  # die Glasfarbe folgt der Helligkeit des Hintergrunds weich, sonst flackert sie bei schnellen Schnitten


@dataclass(frozen=True)
class Job:
    """Was für ein Fenster zu rechnen ist. `x`, `y`: Ecke des Ausschnitts auf dem Bildschirm, in echten Pixeln."""
    hwnd: int
    x: int
    y: int
    width: int
    height: int
    ratio: float
    plates: tuple[Plate, ...]
    keys: tuple  # wem die Platten gehören, für ui/glass.py
    adapts: tuple[bool, ...]  # welche Platten ihre Farbe an die Helligkeit anpassen
    limit: float
    most: float
    stays: bool  # Leiste oder Widget: Dahinter zählt nur der Hintergrund, nicht Programme, die darunter geschoben wurden

    @property
    def rect(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.x + self.width, self.y + self.height


@dataclass
class Still:
    """Die ruhende Aufnahme eines Fensters (RGB). Wo Programme dahinter liegen, kommt das Bild von hier."""
    image: np.ndarray
    x: int
    y: int


class _State:
    def __init__(self):
        self.job: Job | None = None
        self.still: Still | None = None
        self.fresh = True
        self.showing = False
        self.sent = 0.0  # Bild unterwegs seit, 0: gemalt
        self.looked = 0.0
        self.covers: list = []
        self.buried = False
        self.strengths: dict = {}  # je Platte: (Glasfarbe, gewünschte und gerade gezeigte Deckkraft)


def lay_over(scene: np.ndarray, corner: tuple[int, int], still: Still | None, covers: list) -> None:
    """Setzt in den bewegten Hintergrund (BGRA) die Stellen ein, die ein Programm verdeckt."""
    if still is None:
        return
    high, wide = still.image.shape[:2]
    for left, top, right, bottom in covers:
        left, top = max(left, still.x, corner[0]), max(top, still.y, corner[1])
        right = min(right, still.x + wide, corner[0] + scene.shape[1])
        bottom = min(bottom, still.y + high, corner[1] + scene.shape[0])
        if left < right and top < bottom:
            part = still.image[top - still.y:bottom - still.y, left - still.x:right - still.x]
            scene[top - corner[1]:bottom - corner[1], left - corner[0]:right - corner[0], :3] = part[..., ::-1]


def coarse(scene: np.ndarray) -> np.ndarray:
    """Der Hintergrund (BGRA) in groben Klötzen als RGB, nur um zu wissen, wie hell es wo ist."""
    few = scene[::4, ::4, 2::-1]
    block = COARSE // 4
    few = np.pad(few, ((0, -few.shape[0] % block), (0, -few.shape[1] % block), (0, 0)), mode="edge")
    return few.reshape(few.shape[0] // block, block, few.shape[1] // block, block, 3).mean((1, 3), dtype=np.float32)


def all_covered(rect: tuple[int, int, int, int], covers: list) -> bool:
    return any(c[0] <= rect[0] and c[1] <= rect[1] and c[2] >= rect[2] and c[3] >= rect[3] for c in covers)


class LiveGlass(QObject):
    ready = Signal(object, object, object, object)  # Ebene, Auftrag, Bild oder None, Plätze
    _instance: "LiveGlass | None" = None

    @classmethod
    def get(cls) -> "LiveGlass":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def __init__(self):
        super().__init__()
        self.broken = False
        self._wake = threading.Condition()
        self._states: dict[object, _State] = {}
        self._paint_ms: dict[object, float] = {}
        self._thread: threading.Thread | None = None
        self._stopping = False
        self._surface: QOffscreenSurface | None = None
        self.ready.connect(self._deliver, Qt.ConnectionType.QueuedConnection)
        QApplication.instance().aboutToQuit.connect(self.stop)

    # --- Hauptfaden --------------------------------------------------------------------------
    def post(self, layer, job: Job, still: Still | None) -> None:
        if self.broken or self._stopping:
            return
        if self._surface is None:  # muss im Hauptfaden entstehen
            wanted = QSurfaceFormat()
            wanted.setVersion(3, 3)
            wanted.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
            self._surface = QOffscreenSurface()
            self._surface.setFormat(wanted)
            self._surface.create()
        with self._wake:
            state = self._states.setdefault(layer, _State())
            if state.job != job:
                state.job, state.fresh = job, True
            if state.still is not still:
                state.still, state.fresh = still, True
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="glas", daemon=True)
                self._thread.start()
            self._wake.notify()

    def drop(self, layer) -> None:
        with self._wake:
            self._states.pop(layer, None)
            self._paint_ms.pop(layer, None)

    def painted(self, layer, milliseconds: float) -> None:
        """Das Bild ist auf dem Schirm; erst jetzt kommt das nächste."""
        with self._wake:
            state = self._states.get(layer)
            if state is not None:
                state.sent = 0.0
                self._paint_ms[layer] = 0.8 * self._paint_ms.get(layer, milliseconds) + 0.2 * milliseconds

    def _deliver(self, layer, job, image, spots) -> None:
        if layer in self._states:
            layer.take_live(job, image, spots)

    def stop(self) -> None:
        with self._wake:
            self._stopping = True
            self._wake.notify()
        if self._thread is not None:
            self._thread.join(2)

    # --- Glas-Faden --------------------------------------------------------------------------
    def pause(self) -> float:
        with self._wake:
            busy = sum(self._paint_ms.values()) / 1000
        return min(SLOWEST, max(FRAME, busy / PAINT_SHARE))

    def _run(self) -> None:
        capture = renderer = None
        try:
            from core.desktop_capture import DesktopCapture
            quiet_since, looked, playing = time.monotonic(), 0.0, True
            while not self._stopping:
                begun = time.monotonic()
                with self._wake:
                    if not self._states:
                        if begun - quiet_since > REST_AFTER:
                            self._thread = None  # der nächste Auftrag startet einen neuen Faden
                            return
                        self._wake.wait(1.0)
                        continue
                    states = list(self._states.items())
                quiet_since = begun
                if begun - looked > LOOK_EVERY:
                    looked, playing = begun, not win_api.foreground_is_fullscreen()
                if playing:
                    if capture is None:
                        hwnd, corner = win_api.desktop_backdrop()
                        capture, renderer = DesktopCapture(hwnd, corner), renderer or GlassRenderer(self._surface)
                    elif not win_api.is_window(capture.hwnd):  # der Explorer wurde neu gestartet
                        capture.close()
                        capture = None
                        time.sleep(1)
                        continue
                    moved = capture.advance()
                    if capture.ready:
                        for layer, state in states:
                            self._serve(capture, renderer, layer, state, moved)
                for purpose in set(capture.purposes if capture is not None else ()) - {str(id(layer)) for layer, _state in states}:
                    capture.forget(purpose)
                rest = (self.pause() if playing else LOOK_EVERY) - (time.monotonic() - begun)
                with self._wake:
                    if not self._stopping:
                        self._wake.wait(max(rest, 0.003))
        except Exception as exc:  # ohne Live-Bild bleibt das Glas wie bisher: neu beim Öffnen und Verschieben
            self.broken = True
            log.warning("Liquid Glass bleibt ruhig, live geht hier nicht: %s", exc, exc_info=not isinstance(exc, (OSError, RuntimeError)))
            for layer in list(self._states):
                self._send(layer, None, None, None)
        finally:
            if capture is not None:
                capture.close()
            if renderer is not None:
                renderer.close()

    def _send(self, *message) -> None:
        try:
            self.ready.emit(*message)
        except RuntimeError:  # Qt räumt beim Beenden schon auf
            self._stopping = True

    def _serve(self, capture, renderer, layer, state: _State, moved: bool) -> None:
        now = time.monotonic()
        job, still = state.job, state.still
        if state.sent and now - state.sent < ACK_LIMIT:
            state.fresh = state.fresh or moved  # verpasst: gleich nach dem Malen nachholen
            return
        if now - state.looked > LOOK_EVERY or state.fresh:
            state.looked = now
            covers = [] if job.stays else win_api.windows_behind(job.hwnd, job.rect)
            state.buried = job.stays and win_api.is_buried(job.hwnd, job.rect)
            if covers != state.covers:
                state.covers, state.fresh = covers, True
        if state.buried or not (moved or state.fresh):
            state.fresh = state.fresh or moved
            return
        state.fresh = False
        if all_covered(job.rect, state.covers):  # hinter dem Fenster bewegt sich nichts, was wir kennen
            if state.showing:
                state.showing = False
                self._send(layer, job, None, None)
            return
        scene = capture.read(job.x, job.y, job.width, job.height, str(id(layer)))
        lay_over(scene, (job.x, job.y), still, state.covers)
        image, spots = renderer.render(scene, self._adapt(job, scene, state), job.ratio)
        high, wide = image.shape[:2]
        picture = QImage(image.data, wide, high, wide * 4, QImage.Format.Format_ARGB32_Premultiplied).copy()
        state.sent, state.showing = time.monotonic(), True
        self._send(layer, job, picture, spots)

    @staticmethod
    def _adapt(job: Job, scene: np.ndarray, state: _State) -> list[Plate]:
        """Die Platten mit der Deckkraft, bei der ihre Schrift auf diesem Hintergrund lesbar bleibt."""
        rough, before, result = coarse(scene), state.strengths, []
        state.strengths = {}
        for plate, key, adapts in zip(job.plates, job.keys, job.adapts):
            if not adapts:
                result.append(plate)
                continue
            part = rough[plate.y // COARSE:(plate.y + plate.height - 1) // COARSE + 1,
                         plate.x // COARSE:(plate.x + plate.width - 1) // COARSE + 1]
            shown = readable(part, plate.strength, plate.ink, job.limit, job.most)
            ink, strength, last = before.get(key, (None, 0, 0))
            if (ink, strength) == (plate.ink, plate.strength):
                shown = last + (shown - last) * EASE
            state.strengths[key] = (plate.ink, plate.strength, shown)
            result.append(replace(plate, strength=shown))
        return result
