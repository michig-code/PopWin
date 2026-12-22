"""Zeichnet die Glasflächen des Themes „Liquid“ nach themes/liquid: drei flüssige Tropfen hinter gewölbtem Glas.

    python tools/make_liquid.py        # braucht numpy und Pillow, nur zum Neuzeichnen, nicht zum Benutzen

Die Formeln sind die der beiden Shader von Hydra AI (hintergrund.frag und glas.frag), hier einmal fertig gerechnet:
PopWin zeigt nur Bilder und braucht dafür im Betrieb keine Grafikkarte und keinen Zeitgeber. Im Stylesheet liegen sie als
border-image, der Rand (SLICE) behält also seine Breite, und nur die Mitte dehnt sich mit dem Fenster.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

OUT = Path(__file__).resolve().parents[1] / "themes" / "liquid"
CORAL, GREEN, BLUE = "#F0764A", "#4FCF9B", "#4C8DFF"
MODES = {"": {"ground": "#0C1719", "ink": "#0A1416"}, "_light": {"ground": "#E4EBE9", "ink": "#F8FBFA"}}
SHADE = {"#0C1719": (1.15, 0.45), "#E4EBE9": (1.04, 0.08)}  # Verlauf des Grunds von oben nach unten
# Tropfen als (x, y, Radius); x in Anteilen der Breite, y und Radius in Anteilen der Höhe
WINDOW = (((0.20, 0.42, 0.215), (0.40, 0.80, 0.085)),
          ((0.86, 0.24, 0.200), (0.64, 0.12, 0.080)),
          ((0.72, 0.88, 0.225), (0.95, 0.62, 0.090)))
STRIP = (((0.08, 0.80, 0.52), (0.24, 0.15, 0.24)),
         ((0.54, -0.10, 0.48), (0.42, 0.95, 0.20)),
         ((0.90, 0.62, 0.56), (0.74, 0.95, 0.28)))
STRIP_ASPECT = 6.0  # flacher gerechnet als die Leiste ist: Beim Strecken werden aus den Tropfen lange, ruhige Flecken


def rgb(color: str) -> np.ndarray:
    return np.array([int(color[i:i + 2], 16) for i in (1, 3, 5)], dtype=np.float32) / 255


def smooth(low: float, high: float, value: np.ndarray) -> np.ndarray:
    t = np.clip((value - low) / (high - low), 0, 1)
    return t * t * (3 - 2 * t)


def fields(x, y, aspect: float, drops) -> np.ndarray:
    return np.stack([sum(r * r / ((x - cx * aspect) ** 2 + (y - cy) ** 2 + 0.0004) for cx, cy, r in drop)
                     for drop in drops], axis=-1)


def scene(u, v, aspect: float, drops, ground: str, softness: float) -> np.ndarray:
    """hintergrund.frag: Metaballs mit Licht von links oben; softness 1 ist dieselbe Szene unscharf."""
    x, y = u * aspect, v
    f = fields(x, y, aspect, drops)
    s = f.sum(-1)
    g = f * f
    colors = np.stack([rgb(CORAL), rgb(GREEN), rgb(BLUE)])
    color = (g @ colors) / (g.sum(-1, keepdims=True) + 1e-4)
    e = 0.004
    slope = np.stack([fields(x + e, y, aspect, drops).sum(-1) - s, fields(x, y + e, aspect, drops).sum(-1) - s], -1) / e
    rim = np.clip(1 / np.maximum(s, 1), 0, 1)
    slope = slope / (np.linalg.norm(slope, axis=-1, keepdims=True) + 2.2)
    n = np.concatenate([-slope * (rim * rim)[..., None], np.sqrt(np.maximum(1 - rim ** 4, 0.02))[..., None]], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    light = np.array([-0.5, -0.7, 0.62])
    light /= np.linalg.norm(light)
    half = light + np.array([0, 0, 1.0])
    half /= np.linalg.norm(half)
    bright = 0.42 + 0.52 * np.maximum(n @ light, 0)
    gloss = np.maximum(n @ half, 0) ** 42 * 0.55 * (1 - softness)
    width = 0.012 + (0.55 - 0.012) * softness
    mask = smooth(1 - width, 1 + width, s)[..., None]
    top, fall = SHADE[ground]
    floor = rgb(ground) * (top - fall * v)[..., None] + color * 0.10 * smooth(0.15, 1.0, s)[..., None]
    return np.clip(floor * (1 - mask) + (color * bright[..., None] + gloss[..., None]) * mask, 0, 1)


def distance(x, y, half_w: float, half_h: float, radius: float):
    qx, qy = np.abs(x) - half_w + radius, np.abs(y) - half_h + radius
    return np.minimum(np.maximum(qx, qy), 0) + np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) - radius


def glass(width: int, height: int, radius: float, depth: float, ink_alpha: float, alpha: float, drops, mode: dict,
          edge: bool = True, aspect: float = 0, sharp: float = 1) -> Image.Image:
    """glas.frag: bricht die Szene am gewölbten Rand, mit Farbsaum und Lichtkante. edge=False: nur die ruhige Fläche."""
    ground, ink = mode["ground"], rgb(mode["ink"])
    aspect = aspect or width / height
    y, x = np.mgrid[0:height, 0:width].astype(np.float32) + 0.5
    x, y = x - width / 2, y - height / 2

    def look(px, py, clear):
        u, v = np.clip(px / width + 0.5, 0.001, 0.999), np.clip(py / height + 0.5, 0.001, 0.999)
        soft = scene(u, v, aspect, drops, ground, 1.0)
        return soft if clear is None else soft * (1 - clear) + scene(u, v, aspect, drops, ground, 0.0) * clear

    if not edge:
        color = look(x, y, None) * (1 - ink_alpha) + ink * ink_alpha
        return image(color, np.full(x.shape, alpha))
    hw, hh = width / 2, height / 2
    d = distance(x, y, hw, hh, radius)
    inside = 1 - smooth(-0.75, 0.75, d)
    t = np.clip(1 + d / depth, 0, 1)
    e = 0.75
    n = np.stack([distance(x + e, y, hw, hh, radius) - distance(x - e, y, hw, hh, radius),
                  distance(x, y + e, hw, hh, radius) - distance(x, y - e, hw, hh, radius)], -1)
    n /= np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-4)
    bulge = 1 - np.sqrt(np.maximum(1 - t * t, 0))
    shift = -n * (bulge * depth * 2.1)[..., None]
    clear = smooth(0.05, 0.7, t)[..., None] * sharp
    color = np.stack([look(x + shift[..., 0] * k, y + shift[..., 1] * k, clear)[..., i]
                      for i, k in enumerate((0.90, 1.0, 1.12))], -1)
    cover = (ink_alpha * (1 - 0.55 * bulge))[..., None]
    color = color * (1 - cover) + ink * cover
    towards = n @ (np.array([-0.55, -0.83]) / np.hypot(0.55, 0.83))
    shine = smooth(-2.4, -0.9, d) * (0.10 + 0.55 * np.maximum(towards, 0) ** 1.6 + 0.30 * np.maximum(-towards, 0) ** 3)
    shine += 0.10 * bulge * np.maximum(towards, 0) + 0.035 * (1 - smooth(0, 0.5, y / height + 0.5))
    # Die Lichtkante bleibt deckend, auch wo die Fläche selbst durchscheint.
    return image(color + shine[..., None], inside * np.maximum(alpha, np.clip(shine * 2.2, 0, 1)))


def image(color: np.ndarray, alpha: np.ndarray) -> Image.Image:
    data = np.concatenate([np.clip(color, 0, 1), np.clip(alpha, 0, 1)[..., None]], -1)
    return Image.fromarray((data * 255 + 0.5).astype(np.uint8), "RGBA")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for suffix, mode in MODES.items():
        light = suffix == "_light"
        glass(640, 480, 26, 22, 0.62 if light else 0.60, 0.98, WINDOW, mode).save(OUT / f"panel{suffix}.png", optimize=True)
        glass(1200, 60, 30, 16, 0.55, 0.98, STRIP, mode, aspect=STRIP_ASPECT, sharp=0.35).save(OUT / f"dock{suffix}.png", optimize=True)
        glass(1200, 36, 8, 8, 0.55, 0.80, STRIP, mode, aspect=STRIP_ASPECT, sharp=0.35).save(OUT / f"top{suffix}.png", optimize=True)
        glass(800, 560, 0, 1, 0.66 if light else 0.64, 1.0, WINDOW, mode, edge=False).save(OUT / f"window{suffix}.png", optimize=True)


if __name__ == "__main__":
    main()
