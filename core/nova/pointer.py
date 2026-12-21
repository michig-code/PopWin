"""Hinzeigen mit der leuchtenden Mini-Kugel: Zeitplan, Flugbahn, Label-Platz und Pixel-Umrechnung.

Reine Logik ohne Qt-Widgets. Alle Koordinaten sind (x, y)-Paare; Rechtecke sind (x, y, Breite, Höhe).
Der Ablauf: abheben -> fliegen -> umkreisen -> zurückfliegen -> eintauchen.
"""
from __future__ import annotations

import math

LIFT_S = 0.28  # Kugel löst sich aus dem Orb
ORBIT_S = 4.0  # so lange kreist sie um das Ziel
DIVE_S = 0.3  # eintauchen in den Orb
FLY_MIN_S = 0.75
FLY_MAX_S = 1.8
FLY_SPEED = 1500.0  # Pixel pro Sekunde, nur für die Dauer
FAST_BACK_S = 0.45  # Rückflug nach STOPP
FAST_DIVE_S = 0.2
ORBIT_RADIUS = 26.0
ORBIT_PERIOD = 1.5  # Sekunden pro Umlauf
WOBBLE = 3.5  # leichtes Wackeln des Radius in Pixeln
ARC = 0.22  # Ausbuchtung des Flugbogens im Verhältnis zur Strecke
RING_PERIOD = 1.1  # Sekunden pro Puls des Rings
LABEL_GAP = 34.0  # Abstand des Labels zum Ziel (zusätzlich zum Umlaufradius)
SCREEN_MARGIN = 10.0


def smooth(s: float) -> float:
    """Weiches Anfahren und Abbremsen."""
    s = max(0.0, min(1.0, s))
    return s * s * (3 - 2 * s)


def fly_duration(distance: float) -> float:
    return min(FLY_MAX_S, max(FLY_MIN_S, distance / FLY_SPEED + 0.6))


def bezier(p0, c, p1, e: float):
    """Quadratischer Bezier-Bogen von p0 über c nach p1."""
    u = 1 - e
    return (u * u * p0[0] + 2 * u * e * c[0] + e * e * p1[0], u * u * p0[1] + 2 * u * e * c[1] + e * e * p1[1])


def arc_control(p0, p1, side: int = 1, bend: float = ARC):
    """Kontrollpunkt seitlich der Strecke: gibt die geschwungene Flugbahn."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return p0
    return ((p0[0] + p1[0]) / 2 - dy / length * bend * length * side, (p0[1] + p1[1]) / 2 + dx / length * bend * length * side)


def orbit_point(target, angle: float, t: float = 0.0, radius: float = ORBIT_RADIUS):
    """Punkt auf der Umlaufbahn; t blendet das Wackeln sanft ein (t = Sekunden seit Beginn des Umkreisens)."""
    wobble = WOBBLE * math.sin(t * 5.3) * min(1.0, t / 0.6)
    r = radius + wobble
    return (target[0] + math.cos(angle) * r, target[1] + math.sin(angle) * r)


class Plan:
    """Zeitplan eines Hinweis-Flugs. `t` ist immer die Zeit in Sekunden seit dem Start des Plans.

    start: wo die Kugel jetzt ist; home: wohin sie zurückfliegt (Orb im Panel); target None = nur zurückfliegen.
    animated=False: kein Flug, die Kugel erscheint direkt am Ziel und taucht dort wieder weg.
    """

    def __init__(self, start, target, home, *, lift: float = LIFT_S, orbit: float = ORBIT_S, animated: bool = True,
                 side: int = 1, fast: bool = False):
        self.target = target
        self.home = home
        self.animated = animated
        self.side = side
        self.orbit_s = orbit
        self.angle0 = 0.0
        self.p_orbit = None
        phases = []
        if target is None:
            self.start = start
            self.p_orbit = start
            phases = [("back", FAST_BACK_S if fast else fly_duration(math.dist(start, home))), ("dive", FAST_DIVE_S if fast else DIVE_S)]
        else:
            self.angle0 = math.atan2(start[1] - target[1], start[0] - target[0]) if math.dist(start, target) > 1 else -math.pi / 2
            self.p_orbit = orbit_point(target, self.angle0)
            if not animated:
                start = home = self.p_orbit
                self.home = home
            self.start = start
            fly = fly_duration(math.dist(start, self.p_orbit)) if animated else 0.0
            back = fly_duration(math.dist(self._orbit_end(orbit), home)) if animated else 0.0
            phases = [("lift", lift), ("fly", fly), ("orbit", orbit), ("back", back), ("dive", DIVE_S)]
        self.phases = [(name, dur) for name, dur in phases if dur > 0]
        self.total = sum(dur for _name, dur in self.phases)
        self._fly_ctrl = arc_control(self.start, self.p_orbit, side) if target is not None else None
        self._back_from = self._orbit_end(orbit) if target is not None else self.start
        self._back_ctrl = arc_control(self._back_from, home, -side, 0.18)

    def _orbit_end(self, orbit: float):
        return orbit_point(self.target, self.angle0 + self._spin(orbit), orbit) if self.target is not None else self.start

    @staticmethod
    def _spin(t: float) -> float:
        return 2 * math.pi * t / ORBIT_PERIOD

    def phase_at(self, t: float):
        """(Name, Fortschritt 0..1) der Phase zur Zeit t; nach dem Ende ("done", 1.0)."""
        left = max(0.0, t)
        for name, dur in self.phases:
            if left < dur:
                return name, left / dur
            left -= dur
        return "done", 1.0

    def phase_start(self, name: str) -> float:
        elapsed = 0.0
        for phase, dur in self.phases:
            if phase == name:
                return elapsed
            elapsed += dur
        return self.total

    def is_done(self, t: float) -> bool:
        return t >= self.total

    def position(self, t: float):
        name, p = self.phase_at(t)
        if name == "fly":
            return bezier(self.start, self._fly_ctrl, self.p_orbit, smooth(p))
        if name == "orbit":
            seconds = p * self.orbit_s
            return orbit_point(self.target, self.angle0 + self._spin(seconds), seconds)
        if name == "back":
            return bezier(self._back_from, self._back_ctrl, self.home, smooth(p))
        if name == "dive":
            return self.home
        return self.start if name == "lift" else self.home

    def scale(self, t: float) -> float:
        """Größe der Kugel: 0 = unsichtbar (im Orb), 1 = voll."""
        name, p = self.phase_at(t)
        if name == "lift":
            return smooth(p)
        if name == "dive":
            return 1.0 - smooth(p)
        return 0.0 if name == "done" else 1.0

    def ring_strength(self, t: float) -> float:
        """Sichtbarkeit von Ring und Label am Ziel (0..1): blendet beim Ankommen ein, beim Wegfliegen aus."""
        if self.target is None:
            return 0.0
        name, p = self.phase_at(t)
        if name == "fly":
            return smooth((p - 0.6) / 0.4)
        if name == "orbit":
            return 1.0 if p < 0.92 else smooth((1 - p) / 0.08)
        return 0.0

    def orbit_time(self, t: float) -> float:
        """Sekunden seit dem Beginn des Umkreisens (für den Ring-Puls); davor 0."""
        return max(0.0, t - self.phase_start("orbit"))


def ring_pulses(t: float, rings: int = 2):
    """Auslaufende Ringe um das Ziel: Liste (Radius, Deckkraft); am Anfang eines Pulses klein und stark, am Ende groß und blass."""
    out = []
    for i in range(rings):
        p = (t / RING_PERIOD + i / rings) % 1.0
        out.append((ORBIT_RADIUS * 0.55 + ORBIT_RADIUS * 1.5 * smooth(p), (1 - p) ** 1.5))
    return out


def label_placement(target, size, screen, gap: float = LABEL_GAP, margin: float = SCREEN_MARGIN):
    """Wo das Label steht: (x, y, Seite). Seite: "oben", "unten", "links", "rechts" vom Ziel aus gesehen.

    Bevorzugt wird die Seite zur Bildschirmmitte hin (dort ist Platz); passt keine, wird der Bildschirmrand eingehalten.
    """
    tx, ty = target
    w, h = size
    sx, sy, sw, sh = screen
    reach = ORBIT_RADIUS + gap
    in_lower = ty > sy + sh / 2
    in_right = tx > sx + sw / 2
    sides = ["oben", "unten"] if in_lower else ["unten", "oben"]
    sides += ["links", "rechts"] if in_right else ["rechts", "links"]
    spots = {"oben": (tx - w / 2, ty - reach - h), "unten": (tx - w / 2, ty + reach),
             "links": (tx - reach - w, ty - h / 2), "rechts": (tx + reach, ty - h / 2)}
    for side in sides:
        x, y = spots[side]
        if x >= sx + margin and y >= sy + margin and x + w <= sx + sw - margin and y + h <= sy + sh - margin:
            return x, y, side
    x, y = spots[sides[0]]
    x = max(sx + margin, min(x, sx + sw - margin - w))
    y = max(sy + margin, min(y, sy + sh - margin - h))
    return x, y, sides[0]


def _distance_to_rect(point, rect) -> float:
    x, y, w, h = rect
    dx = max(x - point[0], 0.0, point[0] - (x + w - 1))
    dy = max(y - point[1], 0.0, point[1] - (y + h - 1))
    return math.hypot(dx, dy)


def monitor_at(point, monitors):
    """Der Monitor (physisches Rechteck, logisches Rechteck, Faktor), auf dem der physische Punkt liegt, sonst der nächste."""
    return min(monitors, key=lambda m: _distance_to_rect(point, m[0]))


def physical_to_logical(x: float, y: float, monitors):
    """Physische Pixel (wie mss/Windows) -> Qt-logische Koordinaten. monitors: Liste (physisch, logisch, Faktor)."""
    if not monitors:
        return float(x), float(y)
    physical, logical, factor = monitor_at((x, y), monitors)
    factor = factor or 1.0
    px = min(max(x, physical[0]), physical[0] + physical[2] - 1)
    py = min(max(y, physical[1]), physical[1] + physical[3] - 1)
    return logical[0] + (px - physical[0]) / factor, logical[1] + (py - physical[1]) / factor
