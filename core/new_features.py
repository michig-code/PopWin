"""Große neue Funktionen, nach denen PopWin nach einem Update fragt („Was ist neu“ → „Neue Funktionen“).
Jede steht hier einmal mit dem Einstellungs-Schalter, den sie an- oder ausmacht. Kleine Verbesserungen kommen nicht
hierher, die stehen nur im Changelog. Gefragt wird je Funktion genau einmal, auch wenn sie mit einem Paket kam."""
from __future__ import annotations

from dataclasses import dataclass

SEEN_KEY = "updates.features_seen"


@dataclass(frozen=True)
class Feature:
    id: str
    path: str      # Einstellungsschlüssel (bool), den der Schalter setzt
    title: str
    text: str


BIG_FEATURES: tuple[Feature, ...] = (
    Feature("4.8-equalizer", "equalizer.enabled", "Equalizer",
            "Klang für den ganzen PC einstellen, mit Presets. Braucht Equalizer APO, PopWin hilft beim Installieren."),
    Feature("4.8-fps-overlay", "fps_overlay.enabled", "FPS-Overlay in Spielen",
            "Zeigt FPS, CPU, GPU und RAM in einer Ecke, solange ein Spiel läuft."),
    Feature("4.8-games", "game_library.enabled", "Spiele-Bibliothek",
            "Alle Spiele von Steam, Epic und GOG in einem Fenster, Start über Home-Menü und Suche."),
    Feature("4.8-music-history", "music_history.enabled", "Musik-Verlauf",
            "Merkt sich, welche Songs du gehört hast, mit Statistik in der Player-Karte und als Widget."),
)


def pending(seen: list[str], features: tuple[Feature, ...] = BIG_FEATURES) -> list[Feature]:
    """Die Funktionen, nach denen noch nicht gefragt wurde."""
    known = set(seen or [])
    return [feature for feature in features if feature.id not in known]


def mark_seen(config, features: list[Feature]) -> None:
    seen = list(config.get(SEEN_KEY) or [])
    seen += [feature.id for feature in features if feature.id not in seen]
    config.set(SEEN_KEY, seen, notify=False)


def apply(config, choices: dict[str, bool]) -> None:
    """choices: Einstellungsschlüssel -> an/aus; nur was sich ändert, wird geschrieben."""
    for path, on in choices.items():
        if bool(config.get(path)) != on:
            config.set(path, on)
