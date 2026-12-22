"""Ausschnitt eines Live-Bilds: nur ein Teil der App, etwa der Chat oder die Wartezeit.

Gemerkt wird er in Anteilen des Fensters (links, oben, rechts, unten von 0 bis 1). Ändert die App ihre Größe, wandert er
mit. Reine Rechnung, ohne Fenster und ohne Windows."""
from __future__ import annotations

Crop = tuple[float, float, float, float]
MIN_PIXELS = 24  # kleiner wird ein Ausschnitt im Original nie: Darunter ist nichts mehr zu erkennen


def valid(value) -> Crop | None:
    """Ein gemerkter Ausschnitt aus den Einstellungen; None, wenn er fehlt, kaputt ist oder alles zeigt."""
    try:
        left, top, right, bottom = (min(1.0, max(0.0, float(part))) for part in value)
    except (TypeError, ValueError):
        return None
    if right <= left or bottom <= top or (left, top, right, bottom) == (0.0, 0.0, 1.0, 1.0):
        return None
    return left, top, right, bottom


def from_selection(selection: tuple[int, int, int, int], view: tuple[int, int], source: tuple[int, int],
                   current: Crop | None = None) -> Crop | None:
    """Gezogener Rahmen (x, y, Breite, Höhe im Live-Bild) -> Ausschnitt. `current`: was das Bild dabei schon zeigt.
    None, wenn der Rahmen zu klein ist."""
    x, y, width, height = selection
    base = current or (0.0, 0.0, 1.0, 1.0)
    span_x, span_y = base[2] - base[0], base[3] - base[1]
    left = base[0] + span_x * x / max(1, view[0])
    top = base[1] + span_y * y / max(1, view[1])
    right = left + span_x * width / max(1, view[0])
    bottom = top + span_y * height / max(1, view[1])
    left, top, right, bottom = max(0.0, left), max(0.0, top), min(1.0, right), min(1.0, bottom)
    if (right - left) * source[0] < MIN_PIXELS or (bottom - top) * source[1] < MIN_PIXELS:
        return None
    return left, top, right, bottom


def pixels(crop: Crop | None, source: tuple[int, int]) -> tuple[int, int, int, int] | None:
    """Der Ausschnitt in Pixeln des Originals; None = das ganze Fenster."""
    if crop is None or source[0] <= 0 or source[1] <= 0:
        return None
    left, top = round(crop[0] * source[0]), round(crop[1] * source[1])
    return left, top, max(left + 1, round(crop[2] * source[0])), max(top + 1, round(crop[3] * source[1]))


def size(crop: Crop | None, source: tuple[int, int]) -> tuple[int, int]:
    """Größe dessen, was das Bild zeigt. Sie bestimmt sein Seitenverhältnis."""
    region = pixels(crop, source)
    return source if region is None else (region[2] - region[0], region[3] - region[1])


def to_source(crop: Crop | None, fx: float, fy: float) -> tuple[float, float]:
    """Punkt im Bild (Anteile) -> Punkt im ganzen Fenster, für weitergereichte Klicks."""
    if crop is None:
        return fx, fy
    return crop[0] + fx * (crop[2] - crop[0]), crop[1] + fy * (crop[3] - crop[1])
