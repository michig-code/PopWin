"""Hält das Liquid Glass lebendig: Bewegt sich der Hintergrund, bricht jede Glasplatte ihn live.

Ein eigener Faden holt den Hintergrund und die Programme davor (core/desktop_capture.py), rechnet auf der Grafikkarte (core/glass_gl.py) und gibt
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
LOOK_SOON = 0.1
GAME_LOOK = 0.05  # im Spiel nur ein Blick darauf, welches Fenster vorn ist
MOST_PROGRAMS = 4  # so viele Programme nimmt PopWin höchstens gleichzeitig auf
PROGRAM_REST = 3.0  # so lange nach dem letzten Glas davor läuft eine Aufnahme noch weiter
DESKTOP = 0
SLACK = 3  # randlose Spiele sind manchmal ein, zwei Pixel schmaler als der Bildschirm (Geometry Dash)
BLANK_LIMIT = 1.5
FIRST_PICTURE = 0.4  # kommt bis dahin kein Bild von einem Programm, geht es ohne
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
    stays: bool  # Leiste oder Widget
    widget: bool = False  # liegt auf dem Desktop, im Spiel also nie im Weg

    @property
    def rect(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.x + self.width, self.y + self.height


@dataclass
class Still:
    """Die ruhende Aufnahme hinter einem Fenster (RGB), für Programme dahinter, die sich nicht live aufnehmen lassen."""
    image: np.ndarray
    x: int
    y: int


class _State:
    def __init__(self):
        self.job: Job | None = None
        self.still: Still | None = None
        self.fresh = True
        self.looked_for: Job | None = None  # für diesen Auftrag steht in `covers`, was dahinter liegt
        self.blank = 0.0  # seit wann hinter dem Glas nur Leere ankommt
        self.showing = True  # bis zum ersten Mal unbekannt, dann: zeigt das Fenster ein Live-Bild?
        self.sent = 0.0  # Bild unterwegs seit, 0: gemalt
        self.covers: list = []  # was dahinter liegt, das vorderste zuerst
        self.buried = False
        self.strengths: dict = {}  # je Platte: (Glasfarbe, gewünschte und gerade gezeigte Deckkraft)


def lay_over(scene: np.ndarray, corner: tuple[int, int], still: Still, cover: tuple[int, int, int, int]) -> None:
    """Setzt in den Hintergrund (BGRA) die Stelle aus der ruhenden Aufnahme ein, die ein Programm verdeckt."""
    high, wide = still.image.shape[:2]
    left, top = max(cover[0], still.x, corner[0]), max(cover[1], still.y, corner[1])
    right = min(cover[2], still.x + wide, corner[0] + scene.shape[1])
    bottom = min(cover[3], still.y + high, corner[1] + scene.shape[0])
    if left < right and top < bottom:
        part = still.image[top - still.y:bottom - still.y, left - still.x:right - still.x]
        scene[top - corner[1]:bottom - corner[1], left - corner[0]:right - corner[0], :3] = part[..., ::-1]


def blend(under: np.ndarray, part: np.ndarray) -> None:
    """Legt ein Bild mit durchsichtigen Stellen (BGRA, vormultipliziert) auf ein anderes, an Ort und Stelle."""
    see_through = 255 - part[..., 3:].astype(np.uint16)
    under[..., :3] = np.minimum(part[..., :3] + (under[..., :3] * see_through + 127) // 255, 255)


def cut(rect: tuple[int, int, int, int], other: tuple[int, int, int, int]) -> tuple[int, int, int, int] | None:
    part = (max(rect[0], other[0]), max(rect[1], other[1]), min(rect[2], other[2]), min(rect[3], other[3]))
    return part if part[0] < part[2] and part[1] < part[3] else None


def fills(rect: tuple[int, int, int, int], cover) -> bool:
    left, top, right, bottom = cover.rect
    return left - SLACK <= rect[0] and top - SLACK <= rect[1] and right + SLACK >= rect[2] and bottom + SLACK >= rect[3]


def most_wanted(covers: list, most: int) -> set[int]:
    """Welche Programme werden aufgenommen, wenn nicht alle gehen? Die größten, ein Spiel im Vollbild also immer."""
    size = {window.hwnd: (window.rect[2] - window.rect[0]) * (window.rect[3] - window.rect[1]) for window in covers if not window.own}
    return set(sorted(size, key=lambda hwnd: -size[hwnd])[:most])


def solid(rect: tuple[int, int, int, int], window) -> bool:
    """Füllt das Fenster die Stelle aus, ohne dass etwas durchscheinen kann?"""
    return fills(rect, window) and not window.layered


def look_behind(windows: list, hwnd: int, rect: tuple[int, int, int, int]) -> tuple[bool, list]:
    """(ist das Fenster ganz verdeckt, welche Fenster liegen dahinter). `windows`: das vorderste zuerst.
    Hinter einem, das alles ausfüllt, ist nichts mehr zu sehen. Hilfsfenster anderer Programme zählen nicht: Das Overlay von
    NVIDIA liegt unsichtbar über dem ganzen Bildschirm, und im Glas wäre dann alles schwarz."""
    place = next((number for number, window in enumerate(windows) if window.hwnd == hwnd), None)
    if place is None:
        return False, []
    buried = any(window.app and not window.own and fills(rect, window) for window in windows[:place])
    behind = []
    for window in windows[place + 1:]:
        if (window.app or window.own) and cut(rect, window.rect):
            behind.append(window)
            if solid(rect, window):
                break
    return buried, behind


def coarse(scene: np.ndarray) -> np.ndarray:
    """Der Hintergrund (BGRA) in groben Klötzen als RGB, nur um zu wissen, wie hell es wo ist."""
    few = scene[::4, ::4, 2::-1]
    block = COARSE // 4
    few = np.pad(few, ((0, -few.shape[0] % block), (0, -few.shape[1] % block), (0, 0)), mode="edge")
    return few.reshape(few.shape[0] // block, block, few.shape[1] // block, block, 3).mean((1, 3), dtype=np.float32)


class Sources:
    """Die laufenden Aufnahmen: der Desktop und die Programme, die gerade hinter einem Glas zu sehen sind."""

    def __init__(self):
        from core.desktop_capture import Graphics, WindowCapture
        self._capture, self.graphics = WindowCapture, Graphics()
        self.desktop = None
        self._opened: dict[int, float] = {}
        self._wanted: set[int] = set()
        self._programs: dict = {}  # Fenster: (Aufnahme oder None, zuletzt gebraucht)

    def open_desktop(self) -> bool:
        """False: Der Explorer startet gerade neu."""
        if self.desktop is not None and win_api.is_window(self.desktop.hwnd):
            return True
        if self.desktop is not None:
            self.desktop.close()
            self.desktop = None
            return False
        self.desktop = self._capture(self.graphics, *win_api.desktop_backdrop())
        return True

    def program(self, window) -> object | None:
        """Die Aufnahme dieses Programms. None, wenn sie nicht geht oder größere den Vorrang haben."""
        now = time.monotonic()
        if window.hwnd in self._programs:
            capture = self._programs[window.hwnd][0]
        elif window.hwnd not in self._wanted:
            return None
        else:
            try:
                capture = self._capture(self.graphics, window.hwnd, window.rect[:2])
                log.info("Im Glas jetzt live: %s", win_api.class_name(window.hwnd))
            except OSError as exc:
                log.info("%s lässt sich nicht live aufnehmen: %s", win_api.class_name(window.hwnd), exc)
                capture = None
            self._opened[window.hwnd] = now
        if capture is not None and not capture.ready and now - self._opened[window.hwnd] > FIRST_PICTURE:
            log.info("%s liefert kein Bild und bleibt im Glas ein Standbild", win_api.class_name(window.hwnd))
            capture.close()
            capture = None
        self._programs[window.hwnd] = capture, now
        if capture is not None:
            capture.origin = window.rect[:2]
        return capture

    def choose(self, covers: list) -> None:
        wanted = most_wanted(covers, MOST_PROGRAMS)
        if wanted != self._wanted:
            self._wanted = wanted
            for hwnd in [known for known in self._programs if known not in wanted]:
                self._drop(hwnd)

    def advance(self) -> set[int]:
        """Holt überall das neueste Bild. -> die Fenster, in denen sich etwas bewegt hat"""
        now, moved = time.monotonic(), set()
        for hwnd, (capture, used) in list(self._programs.items()):
            if now - used > PROGRAM_REST or not win_api.is_window(hwnd):
                self._drop(hwnd)
                continue
            try:
                if capture is not None and capture.advance():
                    moved.add(hwnd)
            except OSError:  # das Fenster schließt gerade
                self._drop(hwnd)
        if self.desktop is not None and self.desktop.advance():
            moved.add(DESKTOP)
        return moved

    def _drop(self, hwnd: int) -> None:
        capture, _used = self._programs.pop(hwnd)
        self._opened.pop(hwnd, None)
        if capture is not None:
            capture.close()

    def pause(self) -> None:
        """Im Spiel nimmt PopWin nichts auf, auch das Spiel nicht."""
        for hwnd in list(self._programs):
            self._drop(hwnd)

    def forget_all_but(self, purposes: set[str]) -> None:
        for capture in (self.desktop, *(known for known, _used in self._programs.values())):
            for purpose in set(capture.purposes if capture is not None else ()) - purposes:
                capture.forget(purpose)

    def close(self) -> None:
        self.pause()
        if self.desktop is not None:
            self.desktop.close()
        self.graphics.close()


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
        self._look_now = False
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

    def look_now(self) -> None:
        """Eine Leiste kam über einem Spiel nach vorn: gleich nachsehen, was jetzt hinter ihr liegt."""
        with self._wake:
            self._look_now = True
            self._wake.notify()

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
        sources = renderer = None
        try:
            quiet_since, looked, front = time.monotonic(), 0.0, -1
            playing, last_game, windows = True, 0, []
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
                now_front = win_api.foreground_window()
                game = now_front if win_api.looks_fullscreen(now_front) else 0
                if game:  # im Spiel ruht alles, außer Leisten und Menüs, die gerade davor liegen
                    above, field = win_api.windows_above(game), win_api.window_rect(game)
                    states = [(layer, state) for layer, state in states
                              if state.job.hwnd in above and not state.job.widget and cut(state.job.rect, field)]
                if playing != bool(states) or game != last_game:
                    self._look_now = True
                playing, last_game = bool(states), game
                known = {window.hwnd for window in windows}
                unknown = playing and any(state.job.hwnd not in known for _layer, state in states)  # gerade aufgegangen
                if (now_front != front or self._look_now or begun - looked > LOOK_EVERY or unknown and begun - looked > LOOK_SOON):
                    self._look_now = False
                    front, looked = now_front, begun
                    windows = win_api.stacked_windows() if playing else []
                    if not playing and sources is not None:
                        sources.pause()
                    for _layer, state in states:
                        self._look(state, windows)
                    if sources is not None:
                        sources.choose([window for _layer, state in states if not state.buried for window in state.covers])
                if playing:
                    if sources is None:
                        sources = Sources()
                        sources.choose([window for _layer, state in states if not state.buried for window in state.covers])
                    renderer = renderer or GlassRenderer(self._surface)
                    if not sources.open_desktop():
                        time.sleep(1)
                        continue
                    moved = sources.advance()
                    for layer, state in states:
                        self._serve(sources, renderer, layer, state, moved, windows)
                    sources.forget_all_but({str(id(layer)) for layer, _state in states})
                rest = (self.pause() if playing else GAME_LOOK) - (time.monotonic() - begun)
                with self._wake:
                    if not self._stopping:
                        self._wake.wait(max(rest, 0.003))
        except Exception as exc:  # ohne Live-Bild bleibt das Glas wie bisher: neu beim Öffnen und Verschieben
            self.broken = True
            log.warning("Liquid Glass bleibt ruhig, live geht hier nicht: %s", exc, exc_info=not isinstance(exc, (OSError, RuntimeError)))
            for layer in list(self._states):
                self._send(layer, None, None, None)
        finally:
            if sources is not None:
                sources.close()
            if renderer is not None:
                renderer.close()

    def _send(self, *message) -> None:
        try:
            self.ready.emit(*message)
        except RuntimeError:  # Qt räumt beim Beenden schon auf
            self._stopping = True

    @staticmethod
    def _look(state: _State, windows: list) -> bool:
        """Was liegt hinter diesem Glas? True, wenn es etwas anderes ist als vorher."""
        job = state.looked_for = state.job
        state.buried, covers = look_behind(windows, job.hwnd, job.rect)
        if job.stays:  # andere Teile von PopWin gehören nicht ins Glas der Leisten
            covers = [window for window in covers if not window.own]
        changed = covers != state.covers
        if changed:
            state.covers, state.fresh = covers, True
        return changed

    def _serve(self, sources: Sources, renderer, layer, state: _State, moved: set[int], windows: list) -> None:
        job = state.job
        if state.job is not state.looked_for and self._look(state, windows):
            self._look_now = True  # verschoben: vielleicht liegt jetzt ein anderes Programm dahinter
        behind = [(window, sources.program(window)) for window in state.covers] if not state.buried else []
        full = bool(state.covers) and solid(job.rect, state.covers[-1])
        state.fresh = state.fresh or not full and DESKTOP in moved or any(window.hwnd in moved for window, _capture in behind)
        if state.buried or not state.fresh or state.sent and time.monotonic() - state.sent < ACK_LIMIT:
            return  # verpasste Bilder kommen gleich nach dem Malen nach
        if any(capture is not None and not capture.ready for _window, capture in behind):
            return  # das erste Bild eines Programms ist gleich da
        if full and all(capture is None for _window, capture in behind) and (state.still is not None or job.stays):
            state.fresh = False
            if state.showing:  # nichts davon lässt sich live zeigen
                state.showing = False
                self._send(layer, job, None, None)
            return
        if not (full and behind[-1][1] is not None) and not sources.desktop.ready:
            return
        state.fresh = False
        scene = self._scene(sources, job, state.still, behind, full, str(id(layer)))
        if not scene.any():  # noch nichts gemalt; ein schwarzes Glas wäre schlimmer als eines, das kurz wartet
            state.blank = state.blank or time.monotonic()
            if time.monotonic() - state.blank < BLANK_LIMIT:
                return
        else:
            state.blank = 0.0
        image, spots = renderer.render(scene, self._adapt(job, scene, state), job.ratio)
        high, wide = image.shape[:2]
        picture = QImage(image.data, wide, high, wide * 4, QImage.Format.Format_ARGB32_Premultiplied)
        picture.pixels = image  # Qt kopiert die Pixel nicht, sie müssen so lange leben wie das Bild
        state.sent, state.showing = time.monotonic(), True
        self._send(layer, job, picture, spots)

    @staticmethod
    def _scene(sources: Sources, job: Job, still: Still | None, behind: list, full: bool, purpose: str) -> np.ndarray:
        """Baut zusammen, was hinter dem Glas liegt: hinten der Desktop, davor die Programme."""
        scene = None if full and behind[-1][1] is not None else sources.desktop.read(job.x, job.y, job.width, job.height, purpose)
        for window, capture in reversed(behind):
            left, top, right, bottom = cut(job.rect, window.rect)
            if capture is not None and scene is None:  # füllt alles; am Rand darf ein Pixel fehlen
                scene = capture.read(job.x, job.y, job.width, job.height, purpose)
            elif capture is not None:
                part = capture.read(left, top, right - left, bottom - top, purpose)
                if window.layered:
                    blend(scene[top - job.y:bottom - job.y, left - job.x:right - job.x], part)
                else:
                    scene[top - job.y:bottom - job.y, left - job.x:right - job.x] = part
            elif still is not None:
                lay_over(scene, (job.x, job.y), still, window.rect)
        return scene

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
