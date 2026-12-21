"""Gemeinsame Farben und Formen der neuen Nova, im Stil des CopilotPlus-Fensters: Glas, runde Ecken, Akzent-Verlauf.

`palette(ctx)` liefert für alle Teile des Panels dieselben Farben, egal ob Nova dem PopWin-Theme folgt, eine eigene
Persona-Farbe hat oder ein Classic-Theme (nacht, ozean, neon, amber, sakura, hell) trägt.
"""
from __future__ import annotations

from PySide6.QtGui import QColor

from core.theme_manager import NOVA_CLASSICS

RADIUS = 18  # große Flächen (Blasen, Karten)
RADIUS_SMALL = 12
GOOD = {"dark": "#3ddc97", "light": "#12905f"}
WARN = {"dark": "#ffb020", "light": "#b86f00"}
BAD = {"dark": "#ff4d6d", "light": "#d8344a"}


def look(ctx) -> str:
    """Name des Classic-Themes oder leer: Nova folgt dem PopWin-Theme."""
    chosen = ctx.config.get("nova.look")
    return chosen if chosen in NOVA_CLASSICS else ""


def is_light(color: str) -> bool:
    return QColor(color).lightnessF() > 0.6


def rgba(color: str, alpha: float) -> str:
    c = QColor(color)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha:.3f})"


def persona_orb(ctx) -> dict:
    """Orb und Zeige-Kugel tragen die Farbe der aktiven Persona (bei der Erstellung gewählt), in jedem Look.
    Ohne eigene Farbe: leer, dann gelten die Farben des Themes."""
    nova = getattr(ctx, "nova", None)
    own = (nova.persona() if nova is not None else {}).get("color")
    if not own or not QColor(own).isValid():
        return {}
    base = QColor(own)
    hue, sat, val, _ = base.getHsvF()
    neighbour = QColor.fromHsvF((hue + 0.04) % 1.0, max(0.35, sat * 0.85), min(1.0, val * 1.15 + 0.05))
    return {"accent": base.name(), "b1": base.name(), "b2": neighbour.name(), "b3": base.darker(140).name()}


def palette(ctx) -> dict:
    """Schlüssel: accent, b1, b2, b3, orb (b1–b3 der Persona), fg, muted, field, line, solid, good, warn, bad, on (Text auf Akzent), light."""
    classic = look(ctx)
    if classic:
        colors = dict(NOVA_CLASSICS[classic])
        light = is_light(colors["bg"])
    else:
        light = getattr(ctx.theme, "mode", "dark") == "light"
        meta = ctx.theme.meta()
        suffix = "_light" if light else ""
        accent = meta.get(f"ind{suffix}") or meta.get("ind") or "#8b6cff"
        persona = ctx.nova.persona() if getattr(ctx, "nova", None) is not None else {}
        own = persona.get("color")
        if own and QColor(own).isValid():
            accent = QColor(own).name()
        second = meta.get(f"ind_active{suffix}") or QColor(accent).lighter(130).name()
        colors = {"accent": accent, "b1": accent, "b2": second, "b3": QColor(accent).darker(115).name(),
                  "fg": "#1c2030" if light else "#eceef7", "muted": "#69708a" if light else "#8d93ab",
                  "field": "rgba(60, 70, 120, 0.06)" if light else "rgba(255, 255, 255, 0.06)",
                  "line": "rgba(60, 70, 120, 0.14)" if light else "rgba(255, 255, 255, 0.10)",
                  "solid": "#ffffff" if light else "#171a28", "bg": "#eef0f8" if light else "#0b0d14"}
    colors["orb"] = persona_orb(ctx)
    mode = "light" if light else "dark"
    colors.update(good=GOOD[mode], warn=WARN[mode], bad=BAD[mode], light=light,
                  on="#ffffff" if not is_light(colors["accent"]) else "#10121a")
    return colors


def orb_colors(colors: dict) -> dict:
    """Farben für Orb und Zeige-Kugel: die der aktiven Persona, sonst die des Themes."""
    return {**colors, **(colors.get("orb") or {})}
