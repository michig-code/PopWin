"""Ablage: ein Zwischenlager für Dateien, Bilder und Texte, die man später zusammen woanders ablegt.

Dateien bleiben, wo sie sind; gemerkt wird nur ihr Pfad. Bilder ohne Datei (etwa aus dem Browser) und Texte, die mit
Dateien zusammen abgelegt werden, bekommen eine eigene Datei im Ordner der Ablage. Hinaus geht immer eine Kopie: So
verschwindet beim Ablegen nie ein Original."""
from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QMimeData, QObject, QUrl, Signal
from PySide6.QtGui import QImage

log = logging.getLogger(__name__)
FILE, TEXT = "file", "text"
MAX_ITEMS = 60
MAX_TEXT = 200_000
KEEP_DAYS = 7  # so lange bleiben eigene Dateien nach dem Hinausziehen liegen: Das Ziel liest sie manchmal erst später


@dataclass(eq=False)
class Entry:
    kind: str
    value: str  # Pfad oder Text

    @property
    def title(self) -> str:
        if self.kind == FILE:
            return os.path.basename(self.value.rstrip("/\\")) or self.value
        return " ".join(self.value.split())[:80]


class Shelf(QObject):
    changed = Signal()

    def __init__(self, folder: Path, parent=None):
        super().__init__(parent)
        self.folder = folder
        self.entries: list[Entry] = []
        self._load()

    # --- Merken ------------------------------------------------------------------------
    @property
    def _store(self) -> Path:
        return self.folder / "ablage.json"

    def _load(self) -> None:
        try:
            data = json.loads(self._store.read_text(encoding="utf-8"))
            self.entries = [Entry(item["kind"], item["value"]) for item in data
                            if item.get("kind") in (FILE, TEXT) and isinstance(item.get("value"), str)][:MAX_ITEMS]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, AttributeError, TypeError) as exc:
            log.warning("Ablage nicht lesbar: %s", exc)

    def _changed(self) -> None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            temporary = self._store.with_suffix(".tmp")
            temporary.write_text(json.dumps([asdict(entry) for entry in self.entries], ensure_ascii=False), encoding="utf-8")
            temporary.replace(self._store)
        except OSError as exc:
            log.warning("Ablage nicht gespeichert: %s", exc)
        self.changed.emit()

    def clean_up(self) -> None:
        """Eigene Dateien löschen, die niemand mehr braucht. Nie etwas außerhalb des Ablage-Ordners."""
        used = {os.path.normcase(entry.value) for entry in self.entries if entry.kind == FILE}
        for path in self.folder.glob("Ablage *"):
            try:
                if os.path.normcase(str(path)) not in used and time.time() - path.stat().st_mtime > KEEP_DAYS * 86400:
                    path.unlink()
            except OSError:
                continue

    # --- Hinein ------------------------------------------------------------------------
    @staticmethod
    def accepts(mime: QMimeData) -> bool:
        return mime.hasUrls() or mime.hasImage() or mime.hasText()

    def add_mime(self, mime: QMimeData) -> int:
        """Wie viele Einträge neu sind. Echte Dateien gehen vor Bilddaten, Bilddaten vor Text."""
        files = [url.toLocalFile() for url in mime.urls() if url.isLocalFile()] if mime.hasUrls() else []
        new: list[Entry] = []
        if files:
            known = {os.path.normcase(entry.value) for entry in self.entries if entry.kind == FILE}
            new = [Entry(FILE, path) for path in files if os.path.normcase(path) not in known]
        elif mime.hasImage():
            path = self._save_image(QImage(mime.imageData()))
            new = [Entry(FILE, path)] if path else []
        elif mime.hasText() and mime.text().strip():
            new = [Entry(TEXT, mime.text()[:MAX_TEXT])]
        new = new[:max(0, MAX_ITEMS - len(self.entries))]
        if new:
            self.entries += new
            self._changed()
        return len(new)

    def _own_file(self, suffix: str) -> Path:
        self.folder.mkdir(parents=True, exist_ok=True)
        stem = f"Ablage {datetime.now():%Y-%m-%d %H-%M-%S}"
        path, number = self.folder / f"{stem}{suffix}", 2
        while path.exists():
            path, number = self.folder / f"{stem} ({number}){suffix}", number + 1
        return path

    def _save_image(self, image: QImage) -> str:
        if image.isNull():
            return ""
        try:
            path = self._own_file(".png")
        except OSError as exc:
            log.warning("Bild nicht abgelegt: %s", exc)
            return ""
        return str(path) if image.save(str(path), "PNG") else ""

    # --- Hinaus ------------------------------------------------------------------------
    def present(self) -> list[Entry]:
        """Ohne Dateien, die es nicht mehr gibt."""
        return [entry for entry in self.entries if entry.kind == TEXT or os.path.exists(entry.value)]

    def mime(self, entries: list[Entry]) -> QMimeData:
        data = QMimeData()
        texts = [entry.value for entry in entries if entry.kind == TEXT]
        files = [entry.value for entry in entries if entry.kind == FILE]
        if files:
            for text in texts:
                path = self._own_file(".txt")
                path.write_text(text, encoding="utf-8")
                files.append(str(path))
            data.setUrls([QUrl.fromLocalFile(path) for path in files])
        elif texts:
            data.setText("\n\n".join(texts))
        return data

    def remove(self, entries: list[Entry]) -> None:
        kept = [entry for entry in self.entries if entry not in entries]
        if len(kept) != len(self.entries):
            self.entries = kept
            self._changed()

    def clear(self) -> None:
        self.remove(list(self.entries))
