"""Alle Stimmen aller Anbieter, unabhängig davon, wer gerade antwortet (etwa Gemini-Chat mit OpenAI-Stimme).

Eine Stimme heißt in der Config "anbieter:name", etwa "openai:coral". Alte Werte ohne Präfix ("Zephyr") sind Gemini.
Windows-Stimmen laufen offline und kosten nichts; ihre Namen enthalten selbst Doppelpunkte ("windows:sapi:…").
"""
from __future__ import annotations

import json
import sys
import urllib.request
from dataclasses import dataclass

GEMINI, OPENAI, XAI, WINDOWS = "gemini", "openai", "xai", "windows"
PROVIDERS = {GEMINI: "Gemini", OPENAI: "OpenAI", XAI: "Grok", WINDOWS: "Windows"}
KEY_USERS = {OPENAI: "openai_api_key", XAI: "xai_api_key"}  # Gemini: Novas eigener Key oder der von PopWin

# Dieselben Stimmen wie beim alten Nova, mit dem, wonach sie klingen.
GEMINI_VOICES = {
    "Zephyr": "Hell", "Puck": "Aufgeweckt", "Charon": "Sachlich", "Kore": "Bestimmt", "Fenrir": "Temperamentvoll",
    "Leda": "Jugendlich", "Orus": "Fest", "Aoede": "Luftig", "Callirrhoe": "Entspannt", "Autonoe": "Strahlend",
    "Enceladus": "Hauchig", "Iapetus": "Klar", "Umbriel": "Gelassen", "Algieba": "Geschmeidig", "Despina": "Sanft",
    "Erinome": "Deutlich", "Algenib": "Rau", "Rasalgethi": "Informativ", "Laomedeia": "Munter", "Achernar": "Weich",
    "Alnilam": "Kraftvoll", "Schedar": "Ausgeglichen", "Gacrux": "Reif", "Pulcherrima": "Direkt", "Achird": "Freundlich",
    "Zubenelgenubi": "Lässig", "Vindemiatrix": "Zart", "Sadachbia": "Lebhaft", "Sadaltager": "Kenntnisreich", "Sulafat": "Warm",
}
# platform.openai.com/docs/guides/text-to-speech (Dezember 2026); marin und cedar klingen am besten
OPENAI_VOICES = {
    "marin": "Natürlich", "cedar": "Natürlich und tief", "alloy": "Neutral", "ash": "Klar", "ballad": "Weich",
    "coral": "Warm", "echo": "Ruhig", "fable": "Erzählend", "nova": "Freundlich", "onyx": "Tief", "sage": "Besonnen",
    "shimmer": "Hell", "verse": "Lebendig",
}
OPENAI_LIVE_VOICES = ("marin", "cedar", "alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse")
# docs.x.ai: GET /v1/tts/voices; alle sprechen mit language "de" auch Deutsch
XAI_VOICES = {name: "" for name in (
    "eve", "ara", "leo", "rex", "sal", "carina", "zagan", "helix", "orion", "luna", "iris", "altair", "zenith", "perseus",
    "helios", "lux", "kepler", "rigel", "cosmo", "celeste", "ursa", "sirius", "lumen", "castor", "naksh", "atlas")}
# Was xAI live meldet (GET /v1/tts/voices und /v1/custom-voices): neue Stimmen und eigene, geklonte Stimmen.
# Id -> Anzeigename; gespeichert in nova.xai_voices, geladen beim Start.
XAI_EXTRA: dict[str, str] = {}
XAI_API = ("https://api.grok.com/v1", "https://api.x.ai/v1")
CUSTOM_TRAIT = "Eigene Stimme"

DEFAULTS = {GEMINI: "Zephyr", OPENAI: "marin", XAI: "eve", WINDOWS: "auto"}


@dataclass(frozen=True)
class Voice:
    provider: str
    name: str  # wie der Anbieter sie nennt
    label: str = ""  # wie sie im Raster heißt
    trait: str = ""  # wonach sie klingt

    @property
    def key(self) -> str:
        return voice_key(self.provider, self.name)

    @property
    def title(self) -> str:
        return self.label or self.name[:1].upper() + self.name[1:]


def voice_key(provider: str, name: str) -> str:
    return f"{provider}:{name}"


def parse_voice(value: str, provider: str = "") -> tuple[str, str]:
    """"openai:coral" -> ("openai", "coral"). Ohne Präfix zählt provider, alte Gemini-Namen bleiben Gemini."""
    value = str(value or "").strip()
    head, _sep, rest = value.partition(":")
    if rest and head in PROVIDERS:
        return head, rest
    if value in GEMINI_VOICES:
        return GEMINI, value
    if provider in (OPENAI, XAI) and value.lower() in catalog(provider):
        return provider, value.lower()
    if provider == WINDOWS and value:
        return WINDOWS, value
    if provider in PROVIDERS and not value:
        return provider, DEFAULTS[provider]
    return GEMINI, DEFAULTS[GEMINI]


def chosen(settings: dict) -> tuple[str, str]:
    """Die eingestellte Stimme: nova.voice (mit oder ohne Präfix) und nova.voice_provider."""
    return parse_voice(settings.get("voice", ""), settings.get("voice_provider", ""))


def catalog(provider: str) -> dict[str, str]:
    if provider == XAI:
        return {**XAI_VOICES, **{voice_id: CUSTOM_TRAIT for voice_id in XAI_EXTRA if voice_id not in XAI_VOICES}}
    return {GEMINI: GEMINI_VOICES, OPENAI: OPENAI_VOICES}.get(provider, {})


def _get_json(path: str, key: str, timeout: float) -> dict:
    error: Exception | None = None
    for base in XAI_API:  # api.grok.com ist neu, api.x.ai der Rückfall
        request = urllib.request.Request(f"{base}{path}", headers={"Authorization": f"Bearer {key}", "User-Agent": "PopWin"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            error = exc
    raise error or RuntimeError("xAI nicht erreichbar")


def fetch_xai_voices(key: str, timeout: float = 10.0) -> list[dict]:
    """Alle Grok-Stimmen, die der Key nutzen kann: die eingebauten und die eigenen des Teams."""
    found: list[dict] = []
    for path, custom in (("/tts/voices", False), ("/custom-voices?limit=1000", True)):
        try:
            data = _get_json(path, key, timeout)
        except Exception:
            continue
        for item in data.get("voices") or []:
            voice_id = str(item.get("voice_id") or "").strip().lower()
            if voice_id:
                found.append({"id": voice_id, "name": str(item.get("name") or voice_id), "custom": custom})
    return found


def remember_xai(items: list | None) -> None:
    """Merkt sich, was xAI über die feste Liste hinaus anbietet."""
    XAI_EXTRA.clear()
    for item in items or []:
        voice_id = str((item or {}).get("id") or "").strip().lower()
        if voice_id and voice_id not in XAI_VOICES:
            XAI_EXTRA[voice_id] = str(item.get("name") or voice_id)


def windows_voices() -> list[Voice]:
    """Die installierten Windows-Stimmen (OneCore und SAPI). Unter Linux und in Tests keine."""
    if sys.platform != "win32":
        return []
    try:
        from tts.audio import list_available_voices
        found = list_available_voices()
    except Exception:
        return []
    return [Voice(WINDOWS, voice_id, label.replace(" [SAPI5]", ""), "Offline, kostenlos")
            for voice_id, label in found if voice_id != "auto"]


def all_voices(windows: list[Voice] | None = None) -> list[Voice]:
    """Alle Stimmen aller Anbieter in fester Reihenfolge: Gemini, OpenAI, Grok, Windows."""
    voices = [Voice(provider, name, XAI_EXTRA.get(name, "") if provider == XAI else "", trait)
              for provider in (GEMINI, OPENAI, XAI) for name, trait in catalog(provider).items()]
    return voices + (windows_voices() if windows is None else windows)


def find(key: str, voices: list[Voice] | None = None) -> Voice | None:
    provider, name = parse_voice(key)
    return next((v for v in voices or all_voices() if v.provider == provider and v.name == name), None)


def key_for(nova, provider: str) -> str:
    """API-Key für die Stimmen eines Anbieters; Windows braucht keinen."""
    if provider == GEMINI:
        return nova.gemini_key()
    if provider in KEY_USERS:
        return nova.ctx.config.api_key(KEY_USERS[provider]) or ""
    return ""


def usable(nova, provider: str) -> bool:
    if provider == WINDOWS:
        return sys.platform == "win32"
    return bool(key_for(nova, provider))


def speaking_voice(nova) -> tuple[str, str] | None:
    """Wer vorliest: die gewählte Stimme; fehlt dafür der Key, Gemini, sonst Windows. None: niemand kann."""
    provider, name = chosen(nova.ctx.config.get("nova") or {})
    if usable(nova, provider):
        return provider, name
    for fallback in (GEMINI, WINDOWS):
        if usable(nova, fallback):
            return fallback, DEFAULTS[fallback]
    return None


def choices(windows: list[Voice] | None = None) -> dict[str, str]:
    """Für Auswahllisten: Wert -> Anzeige. Gemini-Stimmen ohne Präfix, wie sie schon immer gespeichert waren."""
    result = {}
    for voice in all_voices(windows):
        value = voice.name if voice.provider == GEMINI else voice.key
        result[value] = " · ".join(part for part in (PROVIDERS[voice.provider], voice.title, voice.trait) if part)
    return result
