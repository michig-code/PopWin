"""Verlauf der Zwischenablage: Texte und Bilder, nur im Arbeitsspeicher und nur, wenn er unter Datenschutz an ist.

Was ein Programm als geheim markiert, kommt nie hinein. Passwort-Manager legen dafür eigene Formate ab
(learn.microsoft.com/windows/win32/dataxchg/clipboard-formats), nach denen sich auch der Verlauf von Windows richtet."""
from __future__ import annotations

from dataclasses import dataclass, field

MAX_TEXTS = 25
MAX_IMAGES = 10
MAX_PIXELS = 40_000_000  # alle Bilder zusammen, rund 160 MB; das älteste geht zuerst
MAX_TEXT_LENGTH = 10000
QT_WINDOWS = 'application/x-qt-windows-mime;value="{}"'  # so nennt Qt Formate, die nur Windows kennt
SECRET_MARKS = ("ExcludeClipboardContentFromMonitorProcessing", "Clipboard Viewer Ignore")
HISTORY_FLAG = "CanIncludeInClipboardHistory"  # DWORD: 0 heißt nein


def is_secret(mime) -> bool:
    """Hat das kopierende Programm gesagt, dass der Inhalt in keinen Verlauf gehört?"""
    if mime is None:
        return False
    formats = set(mime.formats())
    if any(name in formats or QT_WINDOWS.format(name) in formats for name in SECRET_MARKS):
        return True
    for name in (HISTORY_FLAG, QT_WINDOWS.format(HISTORY_FLAG)):
        if name in formats:
            value = bytes(mime.data(name))
            return bool(value) and not any(value)
    return False


@dataclass(eq=False)
class Clip:
    text: str = ""
    image: object = None  # QImage
    pinned: bool = False
    key: int = field(default=0, repr=False)  # erkennt dasselbe Bild wieder

    @property
    def pixels(self) -> int:
        return self.image.width() * self.image.height() if self.image is not None else 0


class ClipHistory:
    """Neuestes zuerst. Angeheftetes zählt bei den Grenzen nicht mit und bleibt, bis PopWin beendet wird."""

    def __init__(self, limit: int = MAX_TEXTS, images: int = MAX_IMAGES):
        self.limit, self.image_limit = limit, images
        self.clips: list[Clip] = []

    @property
    def items(self) -> list[str]:
        """Nur die Texte, für die Suche („v …“)."""
        return [clip.text for clip in self.clips if clip.image is None]

    def add(self, text: str) -> None:
        if not text or not text.strip() or len(text) > MAX_TEXT_LENGTH:
            return
        known = next((clip for clip in self.clips if clip.image is None and clip.text == text), None)
        self._front(known or Clip(text))

    def add_image(self, image) -> None:
        if image is None or image.isNull() or image.width() * image.height() > MAX_PIXELS:
            return
        key = hash((image.width(), image.height(), bytes(image.constBits()[:4096]), bytes(image.constBits()[-4096:])))
        known = next((clip for clip in self.clips if clip.image is not None and clip.key == key
                      and clip.image == image), None)
        self._front(known or Clip(image=image, key=key))

    def _front(self, clip: Clip) -> None:
        if clip in self.clips:
            self.clips.remove(clip)
        self.clips.insert(0, clip)
        texts = images = pixels = 0
        kept = []
        for entry in self.clips:
            if not entry.pinned and entry.image is None:
                texts += 1
                if texts > self.limit:
                    continue
            elif not entry.pinned:
                images, pixels = images + 1, pixels + entry.pixels
                if images > self.image_limit or pixels > MAX_PIXELS:
                    continue
            kept.append(entry)
        self.clips = kept

    def remove(self, clip: Clip) -> None:
        if clip in self.clips:
            self.clips.remove(clip)

    def clear(self) -> None:
        self.clips.clear()

    def shown(self, query: str = "") -> list[Clip]:
        """Für das Fenster: Angeheftetes oben. Mit Suchtext nur passende Texte."""
        needle = query.strip().lower()
        found = [clip for clip in self.clips if not needle or (clip.image is None and needle in clip.text.lower())]
        return sorted(found, key=lambda clip: not clip.pinned)

    def search(self, query: str) -> list[str]:
        needle = query.strip().lower()
        return [item for item in self.items if needle in item.lower()]
