"""Liquid Glass: Glasplatten mit gewölbtem Rand, die brechen, was hinter ihnen liegt.

Dieselbe Rechnung wie glas.frag in Hydra AI, nur mit numpy statt auf der Grafikkarte: In der Fläche liegt der Hintergrund
unscharf unter der Glasfarbe, am Rand wird er scharf, gestaucht und mit Farbsaum gebrochen, dazu Lichtkante links oben und
Schatten. Gerechnet wird nur, wenn sich Größe oder Hintergrund ändern. Danach ist eine Platte ein fertiges Bild.

Alle Längen sind logische Pixel wie in Qt, `ratio` ist die Skalierung des Bildschirms."""
from __future__ import annotations

from functools import lru_cache

import numpy as np

SHADOW_ROOM = 26  # so weit reicht der Schatten über die Platte hinaus (ueberstand im Shader)
BLUR_STEP = 8


def _smooth(low: float, high: float, value):
    t = np.clip((value - low) / (high - low), 0, 1)
    return t * t * (3 - 2 * t)


def _distance(x, y, half_w: float, half_h: float, radius: float):
    qx, qy = np.abs(x) - half_w + radius, np.abs(y) - half_h + radius
    return np.minimum(np.maximum(qx, qy), 0) + np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) - radius


@lru_cache(maxsize=64)
def _shape(width: int, height: int, radius: float, depth: float, ratio: float, room: int) -> dict:
    """Alles, was nur von der Form abhängt. width, height und room in echten Pixeln."""
    hw, hh = width / ratio / 2, height / ratio / 2
    radius, depth = min(radius, hw, hh), min(depth, hw, hh)
    y, x = np.mgrid[-room:height + room, -room:width + room].astype(np.float32)
    x, y = (x + 0.5) / ratio - hw, (y + 0.5) / ratio - hh
    d = _distance(x, y, hw, hh, radius)
    inside = 1 - _smooth(-0.75, 0.75, d)
    alpha = inside
    if room:
        shade = 0.34 * (1 - _smooth(-8, SHADOW_ROOM - 7, _distance(x, y - 7, hw, hh, radius))) ** 2
        alpha = inside + (1 - inside) * shade
    rows, cols = np.nonzero((d > -depth) & (d < 0.75))
    rx, ry, rd = x[rows, cols], y[rows, cols], d[rows, cols]
    e = 0.75
    nx = _distance(rx + e, ry, hw, hh, radius) - _distance(rx - e, ry, hw, hh, radius)
    ny = _distance(rx, ry + e, hw, hh, radius) - _distance(rx, ry - e, hw, hh, radius)
    length = np.maximum(np.hypot(nx, ny), 1e-4)
    nx, ny = nx / length, ny / length
    t = np.clip(1 + rd / depth, 0, 1)
    bulge = 1 - np.sqrt(np.maximum(1 - t * t, 0))
    push = bulge * depth * 2.1
    toward = nx * -0.5524 + ny * -0.8336  # Licht von links oben: normalize(-0.55, -0.83)
    lit, back = np.maximum(toward, 0), np.maximum(-toward, 0)
    shine = _smooth(-2.4, -0.9, rd) * (0.10 + 0.55 * lit ** 1.6 + 0.30 * back ** 3) + 0.10 * bulge * lit
    return {"inside": inside[..., None], "alpha": alpha, "rows": rows, "cols": cols,
            "px": (rx + hw) * ratio - 0.5, "py": (ry + hh) * ratio - 0.5, "dx": -nx * push * ratio, "dy": -ny * push * ratio,
            "bulge": bulge[:, None], "clear": _smooth(0.05, 0.7, t), "shine": shine[:, None],
            "sheen": (0.035 * (1 - _smooth(0, 0.5, y[:, :1] / (2 * hh) + 0.5)))[..., None]}


def _sample(image: np.ndarray, x: np.ndarray, y: np.ndarray, channel: int) -> np.ndarray:
    """Ein Farbkanal an krummen Stellen, zwischen den Pixeln gemittelt."""
    height, width = image.shape[:2]
    x, y = np.clip(x, 0, width - 1.001), np.clip(y, 0, height - 1.001)
    x0, y0 = x.astype(np.int32), y.astype(np.int32)
    fx, fy = x - x0, y - y0
    x1, y1 = np.minimum(x0 + 1, width - 1), np.minimum(y0 + 1, height - 1)
    top = image[y0, x0, channel] * (1 - fx) + image[y0, x1, channel] * fx
    return top * (1 - fy) + (image[y1, x0, channel] * (1 - fx) + image[y1, x1, channel] * fx) * fy


def soften(image: np.ndarray, ratio: float = 1.0, sigma: float = 20) -> np.ndarray:
    """Die weiche Fassung des Hintergrunds: grob verkleinert, geglättet und wieder groß gerechnet."""
    height, width = image.shape[:2]
    step = max(1, round(BLUR_STEP * ratio))
    padded = np.pad(image, ((0, -height % step), (0, -width % step), (0, 0)), mode="edge").astype(np.float32)
    small = padded.reshape(padded.shape[0] // step, step, padded.shape[1] // step, step, 3).mean((1, 3))
    spread = sigma * ratio / step
    reach = max(1, round(spread * 2.5))
    kernel = np.exp(-0.5 * (np.arange(-reach, reach + 1) / spread) ** 2).astype(np.float32)
    kernel /= kernel.sum()
    for axis in (0, 1):
        room = [(0, 0)] * 3
        room[axis] = (reach, reach)
        wide = np.pad(small, room, mode="edge")
        size = small.shape[axis]
        small = sum(weight * wide.take(range(i, i + size), axis=axis) for i, weight in enumerate(kernel))
    for axis, size in ((0, height), (1, width)):  # wieder groß, erst Zeilen, dann Spalten
        at = np.clip((np.arange(size, dtype=np.float32) + 0.5) / step - 0.5, 0, small.shape[axis] - 1)
        low = at.astype(np.int32)
        high = np.minimum(low + 1, small.shape[axis] - 1)
        part = (at - low).reshape((-1, 1, 1) if axis == 0 else (1, -1, 1))
        small = small.take(low, axis=axis) * (1 - part) + small.take(high, axis=axis) * part
    return small


def readable(part: np.ndarray, strength: float, ink: tuple[int, int, int], limit: float, most: float) -> float:
    """Über sehr hellem Grund (bei heller Glasfarbe: sehr dunklem) mehr Glasfarbe, sonst verschwindet die Schrift.
    `part` ist der weiche Hintergrund (RGB) unter der Platte, `limit` die Helligkeit, die er höchstens (mindestens) haben darf."""
    if not part.size:
        return strength
    level = part.reshape(-1, 3) @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    own = sum(ink) / 3
    dark = own < 128
    worst = float(np.percentile(level, 95 if dark else 5))
    if worst <= limit if dark else worst >= limit:
        return strength
    return min(most, max(strength, (worst - limit) / (worst - own)))


def plate(sharp: np.ndarray, soft: np.ndarray, x: int, y: int, width: int, height: int, radius: float, depth: float,
          ink: tuple[int, int, int], strength: float, ratio: float = 1.0, shadow: bool = False) -> np.ndarray:
    """Eine Glasplatte bei (x, y) im Hintergrundbild `sharp` (RGB, 0–255) als RGBA, Farben mit Alpha vormultipliziert.
    `soft` ist soften(sharp). Mit `shadow` ist das Bild ringsum um SHADOW_ROOM größer."""
    room = round(SHADOW_ROOM * ratio) if shadow else 0
    form = _shape(width, height, float(radius), float(depth), float(ratio), room)
    tint = np.array(ink, dtype=np.float32)
    rows = np.clip(np.arange(y - room, y + height + room), 0, soft.shape[0] - 1)
    cols = np.clip(np.arange(x - room, x + width + room), 0, soft.shape[1] - 1)
    color = soft[rows[:, None], cols] * (1 - strength) + tint * strength
    # Am Rand: gebrochen, jede Farbe ein wenig anders, und dort ist das Glas auch klarer
    clear = form["clear"]
    bent = np.empty((len(clear), 3), dtype=np.float32)
    for channel, spread in enumerate((0.90, 1.0, 1.12)):
        # wie im Shader bleibt der Blick innerhalb der Platte
        px = x + np.clip(form["px"] + form["dx"] * spread, 0, width - 1)
        py = y + np.clip(form["py"] + form["dy"] * spread, 0, height - 1)
        bent[:, channel] = _sample(soft, px, py, channel) * (1 - clear) + _sample(sharp, px, py, channel) * clear
    cover = strength * (1 - 0.55 * form["bulge"])
    color[form["rows"], form["cols"]] = bent * (1 - cover) + tint * cover + form["shine"] * 255
    color += form["sheen"] * 255
    out = np.empty((*color.shape[:2], 4), dtype=np.uint8)
    out[..., :3] = np.clip(color, 0, 255) * form["inside"] + 0.5
    out[..., 3] = np.clip(form["alpha"], 0, 1) * 255 + 0.5
    np.minimum(out[..., :3], out[..., 3:], out=out[..., :3])
    return out


class Spring:
    """Feder wie SpringAnimation in Qt Quick: gleiche Werte, gleicher Schwung."""

    def __init__(self, value: float, spring: float, damping: float, epsilon: float = 0.002):
        self.value = self.target = value
        self.spring, self.damping, self.epsilon, self.speed = spring, damping, epsilon, 0.0

    def step(self, elapsed_ms: int) -> bool:
        """Rechnet in 16-ms-Schritten weiter; False, sobald die Feder ruht."""
        for _ in range(max(1, min(6, round(elapsed_ms / 16)))):
            self.speed += self.spring * (self.target - self.value) - self.damping * self.speed
            self.value += self.speed * 0.016
            if abs(self.speed) < self.epsilon and abs(self.target - self.value) < self.epsilon:
                self.value, self.speed = self.target, 0.0
                return False
        return True
