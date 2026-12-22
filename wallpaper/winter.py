"""Zeichnet Schnee und Feuerwerk (Start über wallpaper/app.py mit --winter, wann: core/season.py).

Aufruf: wallpaper --winter MODI PID-von-PopWin [wenig|normal|viel]

Schnee liegt ganz unten, direkt über dem Desktop und unter allen Fenstern. Das Feuerwerk liegt darüber, ist nur kurz da
und lässt jeden Klick durch. Hinter Vollbild und maximierten Fenstern und im Akkubetrieb ruht alles."""
from __future__ import annotations

import math
import random
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QPixmap, QRadialGradient, QRegion
from PySide6.QtWidgets import QApplication, QWidget

from core import season, win_api
from core.monitor_manager import native_rect
from core.wallpapers import PAUSE_BATTERY, PAUSE_COVERED, should_play

FRAME_MS = 33
CHECK_MS = 1000
BATTERY_EVERY = 10
PREVIEW_S = 14.0
AMOUNTS = {"wenig": 0.5, "normal": 1.0, "viel": 1.8}
PIXELS_PER_FLAKE = 26000
FLAKE_SIZES = (3, 5, 7, 10)
COLORS = ("#ffd166", "#ff6b6b", "#7bdff2", "#b088ff", "#8ce99a", "#ff9ff3")
GRAVITY = 90.0


# --- Schnee ----------------------------------------------------------------------------
@dataclass
class Flake:
    x: float
    y: float
    kind: int  # Index in FLAKE_SIZES; große fallen schneller und wirken näher
    phase: float


class Snow:
    def __init__(self, width: int, height: int, amount: float = 1.0, rng: random.Random | None = None):
        self.width, self.height, self.rng, self.age = width, height, rng or random.Random(), 0.0
        count = max(12, round(width * height / PIXELS_PER_FLAKE * amount))
        self.flakes = [Flake(self.rng.uniform(0, width), self.rng.uniform(-height, 0), self.rng.choice((0, 0, 1, 1, 2, 3)),
                             self.rng.uniform(0, math.tau)) for _ in range(count)]

    def step(self, seconds: float) -> None:
        self.age += seconds
        for flake in self.flakes:
            size = FLAKE_SIZES[flake.kind]
            flake.y += (18 + size * 6) * seconds
            flake.x += math.sin(self.age * 0.7 + flake.phase) * (6 + size) * seconds
            if flake.y > self.height + size:
                flake.x, flake.y = self.rng.uniform(0, self.width), -size
            elif flake.x < -size:
                flake.x = self.width + size
            elif flake.x > self.width + size:
                flake.x = -size


# --- Feuerwerk ---------------------------------------------------------------------------
@dataclass
class Rocket:
    x: float
    y: float
    target: float
    speed: float
    color: str


@dataclass
class Burst:
    color: str
    sparks: list[list[float]]  # x, y, vx, vy
    life: float
    age: float = 0.0


@dataclass
class Fireworks:
    width: int
    height: int
    rng: random.Random = field(default_factory=random.Random)
    rockets: list[Rocket] = field(default_factory=list)
    bursts: list[Burst] = field(default_factory=list)
    wait: float = 0.0
    launching: bool = True

    @property
    def over(self) -> bool:
        return not (self.launching or self.rockets or self.bursts)

    def step(self, seconds: float) -> None:
        self.wait -= seconds
        if self.launching and self.wait <= 0:
            self.wait = self.rng.uniform(0.35, 1.0)
            self.rockets.append(Rocket(self.rng.uniform(0.1, 0.9) * self.width, self.height,
                                       self.rng.uniform(0.15, 0.5) * self.height, self.height * self.rng.uniform(0.55, 0.75),
                                       self.rng.choice(COLORS)))
        for rocket in list(self.rockets):
            rocket.y -= rocket.speed * seconds
            if rocket.y <= rocket.target:
                self.rockets.remove(rocket)
                self.bursts.append(self._burst(rocket))
        for burst in list(self.bursts):
            burst.age += seconds
            drag = 0.35 ** seconds
            for spark in burst.sparks:
                spark[0] += spark[2] * seconds
                spark[1] += spark[3] * seconds
                spark[2] *= drag
                spark[3] = spark[3] * drag + GRAVITY * seconds
            if burst.age >= burst.life:
                self.bursts.remove(burst)

    def _burst(self, rocket: Rocket) -> Burst:
        count, power = self.rng.randint(46, 74), self.height * self.rng.uniform(0.16, 0.26)
        sparks = []
        for index in range(count):
            angle, speed = math.tau * index / count, power * self.rng.uniform(0.35, 1.0)
            sparks.append([rocket.x, rocket.y, math.cos(angle) * speed, math.sin(angle) * speed])
        return Burst(rocket.color, sparks, self.rng.uniform(1.5, 2.2))


# --- Fenster -----------------------------------------------------------------------------
def soft_dot(size: int, color: QColor, ratio: float) -> QPixmap:
    """Weicher Punkt, einmal gezeichnet und danach nur noch gestempelt."""
    side = size * 2
    picture = QPixmap(round(side * ratio), round(side * ratio))
    picture.setDevicePixelRatio(ratio)
    picture.fill(Qt.GlobalColor.transparent)
    glow = QRadialGradient(size, size, size)
    clear = QColor(color)
    clear.setAlpha(0)
    glow.setColorAt(0, color)
    glow.setColorAt(0.45, color)
    glow.setColorAt(1, clear)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(glow)
    painter.drawEllipse(0, 0, side, side)
    painter.end()
    return picture


class Sky(QWidget):
    """Durchsichtiges Fenster über einem Bildschirm. Nimmt weder Klicks noch Fokus."""

    def __init__(self, screen, on_top: bool):
        order = Qt.WindowType.WindowStaysOnTopHint if on_top else Qt.WindowType.WindowStaysOnBottomHint
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | order
                         | Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.screen_ref = screen
        self.setGeometry(screen.geometry())

    def tick(self, seconds: float) -> None:
        raise NotImplementedError


class SnowSky(Sky):
    def __init__(self, screen, amount: float):
        super().__init__(screen, on_top=False)
        self.snow = Snow(self.width(), self.height(), amount)
        ratio = screen.devicePixelRatio()
        self.dots = [soft_dot(size, QColor(255, 255, 255, 130 + index * 28), ratio) for index, size in enumerate(FLAKE_SIZES)]
        self._raised = False

    def place(self) -> None:
        """Wie die Widgets: gehört dem Desktop und übersteht so „Desktop anzeigen“ (Win+D)."""
        hwnd = int(self.winId())
        win_api.own_by_desktop(hwnd)
        win_api.set_zorder(hwnd, win_api.HWND_BOTTOM)

    def follow_desktop(self) -> None:
        raised = bool(win_api.desktop_raised())
        if raised != self._raised:
            self._raised = raised
            win_api.set_zorder(int(self.winId()), win_api.HWND_TOP if raised else win_api.HWND_BOTTOM)

    def _region(self) -> QRegion:
        region = QRegion()
        for flake in self.snow.flakes:
            size = FLAKE_SIZES[flake.kind]
            region += QRegion(int(flake.x) - size - 1, int(flake.y) - size - 1, size * 2 + 3, size * 2 + 3)
        return region

    def tick(self, seconds: float) -> None:
        before = self._region()
        self.snow.step(seconds)
        self.update(before + self._region())  # nur wo eine Flocke war oder ist

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        for flake in self.snow.flakes:
            size = FLAKE_SIZES[flake.kind]
            painter.drawPixmap(QPointF(flake.x - size, flake.y - size), self.dots[flake.kind])


class FireSky(Sky):
    def __init__(self, screen):
        super().__init__(screen, on_top=True)
        self.show_ = Fireworks(self.width(), self.height())
        self.dots = {color: soft_dot(5, QColor(color), screen.devicePixelRatio()) for color in COLORS}

    def tick(self, seconds: float) -> None:
        self.show_.step(seconds)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for rocket in self.show_.rockets:
            tail = QColor(rocket.color)
            tail.setAlpha(150)
            painter.setPen(QPen(tail, 2.5))
            painter.drawLine(QPointF(rocket.x, rocket.y), QPointF(rocket.x, rocket.y + 26))
            painter.drawPixmap(QPointF(rocket.x - 5, rocket.y - 5), self.dots[rocket.color])
        for burst in self.show_.bursts:
            fade = max(0.0, 1.0 - burst.age / burst.life)
            painter.setOpacity(min(1.0, fade * 1.6))
            trail = QColor(burst.color)
            trail.setAlpha(110)
            painter.setPen(QPen(trail, 1.6))
            for x, y, vx, vy in burst.sparks:
                painter.drawLine(QPointF(x, y), QPointF(x - vx * 0.09, y - vy * 0.09))
                painter.drawPixmap(QRectF(x - 4, y - 4, 8, 8), self.dots[burst.color],
                                   QRectF(self.dots[burst.color].rect()))


class Winter:
    def __init__(self, modes: str, parent: int, amount: float, app):
        from wallpaper.app import on_battery, parent_alive
        import psutil
        self.modes, self.parent, self.app = modes, parent, app
        self.on_battery, self.parent_alive = on_battery, parent_alive
        self.started = psutil.Process().create_time()
        self.begin = self.last = time.monotonic()
        self.preview = season.PREVIEW in modes
        self.battery, self.checks, self.pausing = False, 0, False
        screens = QGuiApplication.screens()
        self.snow = [SnowSky(screen, amount) for screen in screens] if self.preview or season.SNOW in modes else []
        self.fire: list[FireSky] = []
        for sky in self.snow:
            sky.show()
            sky.place()
        self.frames = QTimer(interval=FRAME_MS)
        self.frames.timeout.connect(self.frame)
        self.checker = QTimer(interval=CHECK_MS)
        self.checker.timeout.connect(self.check)
        self.checker.start()
        self.check()

    def fire_wanted(self) -> bool:
        if self.preview:
            return time.monotonic() - self.begin < PREVIEW_S - 3
        return season.FIREWORKS in self.modes and season.fireworks_running(datetime.now())

    def check(self) -> None:
        if not self.parent_alive(self.parent, self.started) or (self.preview and time.monotonic() - self.begin > PREVIEW_S):
            self.app.quit()
            return
        if self.checks % BATTERY_EVERY == 0:
            self.battery = self.on_battery()
        self.checks += 1
        fullscreen = win_api.foreground_is_fullscreen()  # im Spiel und Film auch kein Feuerwerk
        fire = self.fire_wanted() and not fullscreen
        if fire and not self.fire:
            self.fire = [FireSky(screen) for screen in QGuiApplication.screens()]
            for sky in self.fire:
                sky.show()
        elif self.fire and fullscreen:
            self._clear_fire()
        elif self.fire and not fire:
            for sky in self.fire:
                sky.show_.launching = False
            if all(sky.show_.over for sky in self.fire):
                self._clear_fire()
        covered = [win_api.desktop_covered(native_rect(sky.screen_ref)) for sky in self.snow]
        snowing = bool(self.snow) and should_play(fullscreen, covered, self.battery, PAUSE_COVERED + PAUSE_BATTERY)
        for sky in self.snow:
            sky.follow_desktop()
        self.pausing = not snowing
        if snowing or self.fire:
            if not self.frames.isActive():
                self.last = time.monotonic()
                self.frames.start()
        else:
            self.frames.stop()

    def _clear_fire(self) -> None:
        for sky in self.fire:
            sky.close()
            sky.deleteLater()
        self.fire = []

    def frame(self) -> None:
        now = time.monotonic()
        seconds, self.last = min(0.1, now - self.last), now
        for sky in ([] if self.pausing else self.snow) + self.fire:
            sky.tick(seconds)


def main(arguments: list[str]) -> int:
    modes, parent = arguments[0], int(arguments[1])
    amount = AMOUNTS.get(arguments[2] if len(arguments) > 2 else "normal", 1.0)
    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    win_api.set_low_priority()
    app.screenAdded.connect(lambda _screen: app.quit())  # PopWin startet ihn passend neu
    app.screenRemoved.connect(lambda _screen: app.quit())
    winter = Winter(modes, parent, amount, app)
    code = app.exec()
    winter.frames.stop()
    return code
