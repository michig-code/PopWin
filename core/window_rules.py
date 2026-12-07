"""Wo neue Fenster hinkommen: feste Regeln pro Programm, der zuletzt gemerkte Platz und „nicht unter die Leisten“.
Reine Rechnung mit Rechtecken (links, oben, rechts, unten in echten Pixeln), ohne Windows-Aufrufe."""
from __future__ import annotations

import os

from core.window_tiles import MAXIMIZE, TILES, tile_rect

Rect = tuple[int, int, int, int]
REMEMBERED = "rect"  # Platz-Kennung für ein frei gemerktes Rechteck
MIN_SIZE = 120  # kleiner wird ein Fenster beim Einpassen nie


def exe_key(exe: str) -> str:
    return os.path.basename((exe or "").replace("\\", "/")).lower()


def find_rule(exe: str, title: str, rules: list[dict]) -> dict | None:
    """Die erste passende Regel. „Titel enthält“ grenzt weiter ein; Regeln mit Titel gehen vor solchen ohne."""
    key = exe_key(exe)
    lowered = (title or "").lower()
    candidates = [rule for rule in rules if rule.get("exe", "").lower() == key and rule.get("enabled", True)]
    with_title = [rule for rule in candidates if rule.get("title") and rule["title"].lower() in lowered]
    without = [rule for rule in candidates if not rule.get("title")]
    return (with_title or without or [None])[0]


def placement_mode(resizable: bool, maximizable: bool, dialog: bool) -> str:
    """„full“: Platz und Größe dürfen gesetzt werden. „move“: nur verschieben, die Größe bleibt, nie maximieren.
    Dialoge und Fenster ohne Größenrahmen (Ordneroptionen, Eigenschaften, Ausführen) haben eine feste Größe."""
    return "move" if dialog or not resizable else "full"


def moved_only(rect: Rect, frame: Rect, area: Rect) -> Rect:
    """Ziel `rect` nur als Lage: das Fenster behält die Größe von `frame` und bleibt ganz im Arbeitsbereich."""
    width, height = frame[2] - frame[0], frame[3] - frame[1]
    left = min(max(rect[0], area[0]), max(area[0], area[2] - width))
    top = min(max(rect[1], area[1]), max(area[1], area[3] - height))
    return left, top, left + width, top + height


def to_fraction(rect: Rect, area: Rect) -> list[float]:
    """Rechteck als Anteile des Arbeitsbereichs: übersteht andere Auflösungen und Skalierungen."""
    width, height = max(1, area[2] - area[0]), max(1, area[3] - area[1])
    return [round((rect[0] - area[0]) / width, 4), round((rect[1] - area[1]) / height, 4),
            round((rect[2] - rect[0]) / width, 4), round((rect[3] - rect[1]) / height, 4)]


def from_fraction(fraction: list[float], area: Rect) -> Rect:
    width, height = area[2] - area[0], area[3] - area[1]
    left = area[0] + round(fraction[0] * width)
    top = area[1] + round(fraction[1] * height)
    return left, top, left + max(MIN_SIZE, round(fraction[2] * width)), top + max(MIN_SIZE, round(fraction[3] * height))


def placement_for(exe: str, title: str, rules: list[dict], last: dict, remember: bool) -> dict | None:
    """Wohin dieses Fenster soll: {"monitor", "place", "rect"} oder None. Eine feste Regel gewinnt vor „zuletzt“."""
    rule = find_rule(exe, title, rules)
    if rule is not None:
        return {"monitor": rule.get("monitor", ""), "place": rule.get("place", MAXIMIZE), "rect": rule.get("rect")}
    if remember:
        spot = last.get(exe_key(exe))
        if spot:
            return {"monitor": spot.get("monitor", ""), "place": MAXIMIZE if spot.get("maximized") else REMEMBERED,
                    "rect": spot.get("rect")}
    return None


def target_rect(placement: dict, area: Rect) -> Rect | None:
    """Das Rechteck im Arbeitsbereich `area`; None heißt maximieren."""
    place = placement.get("place")
    if place == MAXIMIZE:
        return None
    if place in TILES:
        x, y, width, height = tile_rect(area, place)
        return x, y, x + width, y + height
    if placement.get("rect"):
        return keep_inside(from_fraction(placement["rect"], area), area)
    return None


def keep_inside(rect: Rect, area: Rect) -> Rect:
    """Schiebt ein Rechteck ganz in den Bereich; ist es zu groß, wird es so groß wie der Bereich."""
    width = min(rect[2] - rect[0], area[2] - area[0])
    height = min(rect[3] - rect[1], area[3] - area[1])
    left = min(max(rect[0], area[0]), area[2] - width)
    top = min(max(rect[1], area[1]), area[3] - height)
    return left, top, left + width, top + height


def out_of_bars(frame: Rect, work: Rect, monitor: Rect) -> Rect | None:
    """Ragt das sichtbare Fenster in einen Rand, den eine Leiste reserviert (Arbeitsbereich kleiner als der Monitor),
    liefert das den Platz direkt daneben; sonst None. Nur Ränder mit Leiste zählen, ein Fenster halb außerhalb des
    Bildschirms an einer freien Seite bleibt, wie es ist. Ist das Fenster zu hoch oder zu breit, wird es kleiner."""
    left, top, right, bottom = frame
    if top < work[1] and work[1] > monitor[1] and bottom > monitor[1]:
        shift = work[1] - top
        top, bottom = top + shift, bottom + shift
    if bottom > work[3] and work[3] < monitor[3] and top < monitor[3]:
        shift = bottom - work[3]
        top, bottom = max(work[1], top - shift), work[3]
    if left < work[0] and work[0] > monitor[0] and right > monitor[0]:
        shift = work[0] - left
        left, right = left + shift, right + shift
    if right > work[2] and work[2] < monitor[2] and left < monitor[2]:
        shift = right - work[2]
        left, right = max(work[0], left - shift), work[2]
    moved = (left, top, right, bottom)
    if moved == tuple(frame):
        return None
    if bottom - top < MIN_SIZE or right - left < MIN_SIZE:
        return None  # passt nicht vernünftig hinein: lieber nichts anfassen
    return moved


def outer_from_frame(frame: Rect, wanted_frame: Rect, outer: Rect) -> Rect:
    """Windows platziert mit dem äußeren Rechteck samt unsichtbarem Rand; gerechnet wird mit dem sichtbaren.
    Liefert das äußere Rechteck, dessen sichtbarer Teil `wanted_frame` ist."""
    return (wanted_frame[0] - (frame[0] - outer[0]), wanted_frame[1] - (frame[1] - outer[1]),
            wanted_frame[2] + (outer[2] - frame[2]), wanted_frame[3] + (outer[3] - frame[3]))


def remember_entry(monitor: str, frame: Rect, area: Rect, maximized: bool) -> dict:
    return {"monitor": monitor, "rect": to_fraction(frame, area), "maximized": bool(maximized)}
