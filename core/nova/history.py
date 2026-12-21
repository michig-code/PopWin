"""Der Chat-Verlauf: jeder Chat eine eigene Datei. Im Bereich 🕘 lassen sich Chats weiterführen, umbenennen, anheften
und löschen."""
from __future__ import annotations

import json
import logging
import os
import shutil
from datetime import datetime
from pathlib import Path

from core.nova.memory import _read_list

log = logging.getLogger(__name__)

HISTORY_LIMITS = {"sparsam": 24, "qualitaet": 60}
IMAGE_NOTE = "[Bildschirmfoto, inzwischen entfernt]"

MAX_CHAT_MESSAGES = 5000  # Schutz gegen riesige Dateien; Nova kennt lange Chats über ihre Zusammenfassung
TITLE_LENGTH = 60


def chat_title(text: str) -> str:
    """Titel eines Chats aus der ersten Frage: eine Zeile, gekürzt."""
    line = " ".join(text.split())
    return line if len(line) <= TITLE_LENGTH else line[:TITLE_LENGTH - 1].rstrip() + "…"


def clean_title(text: str) -> str:
    """Titel, den die KI vorschlägt: erste Zeile, ohne Anführungszeichen, Markdown und Schlusspunkt."""
    line = next((part for part in (text or "").splitlines() if part.strip()), "")
    line = line.strip().strip("#*_`").strip()
    for prefix in ("Titel:", "Title:"):
        if line.lower().startswith(prefix.lower()):
            line = line[len(prefix):].strip()
    line = line.strip("\"'„“”‚‘’«»").rstrip(".!").strip()
    return chat_title(line) if line else ""


def _new_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-") + os.urandom(2).hex()


class ChatLog:
    """Alle Chats mit Nova, je einer pro Datei unter `chats/`, und welcher gerade offen ist. Das Plus legt einen neuen
    Chat an, der alte bleibt im Verlauf. Die Bedienung am PC und Bilder bleiben nur im Arbeitsspeicher.

    `path` ist das frühere `chat.json`: Gibt es das noch, wird es einmal zum ersten Chat im Verlauf."""

    def __init__(self, path: Path):
        self.path = path
        self.folder = path.parent / "chats"
        self._chat: dict | None = None
        self.persona = ""  # Kennung der Persönlichkeit, die neue Chats führt (leer: Nova)

    # --- Offener Chat ------------------------------------------------------------------
    @property
    def chat(self) -> dict:
        if self._chat is None:
            self._chat = self._load_active()
        return self._chat

    @property
    def messages(self) -> list[dict]:
        return self.chat["messages"]

    @property
    def active_id(self) -> str:
        return self.chat["id"]

    def _file(self, chat_id: str) -> Path:
        return self.folder / f"{chat_id}.json"

    def _read(self, chat_id: str) -> dict | None:
        try:
            data = json.loads(self._file(chat_id).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        data["messages"] = [m for m in data.get("messages") or []
                            if isinstance(m, dict) and m.get("role") in ("user", "nova") and m.get("text")]
        data.setdefault("id", chat_id)
        data.setdefault("title", "")
        data.setdefault("pinned", False)
        data.setdefault("summary", "")
        data.setdefault("summarized", 0)
        data.setdefault("persona", "")
        return data

    def _blank(self) -> dict:
        now = datetime.now().isoformat(timespec="seconds")
        return {"id": _new_id(), "title": "", "created": now, "updated": now, "pinned": False, "messages": [],
                "summary": "", "summarized": 0, "persona": self.persona}

    def _load_active(self) -> dict:
        try:
            chat_id = (self.folder / "active.txt").read_text(encoding="utf-8").strip()
        except OSError:
            chat_id = ""
        chat = self._read(chat_id) if chat_id else None
        if chat is None:
            chat = self._adopt_legacy() or self._blank()
            self._set_active(chat["id"])
        return chat

    def _adopt_legacy(self) -> dict | None:
        """Das frühere chat.json wird einmal zum ersten Chat im Verlauf."""
        old = [m for m in _read_list(self.path) or []
               if isinstance(m, dict) and m.get("role") in ("user", "nova") and m.get("text")]
        if not old:
            return None
        chat = self._blank()
        chat["messages"] = old
        chat["title"] = chat_title(next((m["text"] for m in old if m["role"] == "user"), old[0]["text"]))
        self._save(chat)
        self.path.unlink(missing_ok=True)
        return chat

    def _set_active(self, chat_id: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "active.txt").write_text(chat_id, encoding="utf-8")

    def _save(self, chat: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        target = self._file(chat["id"])
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(chat, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, target)

    def add(self, role: str, text: str) -> None:
        chat = self.chat
        chat["messages"].append({"role": role, "text": text})
        if len(chat["messages"]) > MAX_CHAT_MESSAGES:
            cut = len(chat["messages"]) - MAX_CHAT_MESSAGES
            del chat["messages"][:cut]
            chat["summarized"] = max(0, chat.get("summarized", 0) - cut)
        if not chat["messages"][:-1]:  # erste Nachricht: mit wem dieser Chat geführt wird
            chat["persona"] = self.persona
        if not chat["title"] and role == "user":
            chat["title"] = chat_title(text)
        chat["updated"] = datetime.now().isoformat(timespec="seconds")
        self._save(chat)

    def set_summary(self, text: str, summarized: int) -> None:
        """Zusammenfassung der ersten `summarized` Nachrichten; die Nachrichten selbst bleiben lesbar."""
        self.chat["summary"] = text
        self.chat["summarized"] = summarized
        self._save(self.chat)

    # --- Verlauf ------------------------------------------------------------------------
    def new(self) -> None:
        """Neuer Chat. Der bisherige bleibt im Verlauf; ein leerer wird einfach weiterbenutzt."""
        if not self.messages:
            return
        self._chat = self._blank()
        self._set_active(self._chat["id"])

    def clear(self) -> None:
        """Früher: Chat löschen. Heute heißt das Plus „neuer Chat“, der alte bleibt im Verlauf."""
        self.new()

    def open(self, chat_id: str) -> bool:
        chat = self._read(chat_id)
        if chat is None:
            return False
        self._chat = chat
        self._set_active(chat_id)
        return True

    def chats(self) -> list[dict]:
        """Alle Chats mit Inhalt, angeheftete zuerst, dann die zuletzt benutzten."""
        found = []
        if self.folder.is_dir():
            for file in self.folder.glob("*.json"):
                chat = self.chat if file.stem == self.active_id else self._read(file.stem)
                if chat is not None and chat["messages"]:
                    found.append(chat)
        found.sort(key=lambda chat: chat.get("updated", ""), reverse=True)
        found.sort(key=lambda chat: not chat["pinned"])  # stabil: innerhalb der Gruppen bleibt „neueste zuerst“
        return found

    def rename(self, chat_id: str, title: str) -> None:
        self._change(chat_id, title=chat_title(title), named=True)  # von Hand benannt: die KI benennt nicht mehr um

    def needs_name(self, chat_id: str) -> bool:
        """Soll die KI diesem Chat einen Namen geben? Einmal, nach der ersten Antwort, solange niemand ihn benannt hat."""
        chat = self.chat if chat_id == self.active_id else self._read(chat_id)
        return bool(chat and not chat.get("named") and any(m["role"] == "nova" for m in chat["messages"]))

    def auto_name(self, chat_id: str, title: str) -> bool:
        cleaned = clean_title(title)
        chat = self.chat if chat_id == self.active_id else self._read(chat_id)
        if not cleaned or chat is None or chat.get("named"):
            return False
        self._change(chat_id, title=cleaned, named=True)
        return True

    def pin(self, chat_id: str, pinned: bool) -> None:
        self._change(chat_id, pinned=bool(pinned))

    def _change(self, chat_id: str, **fields) -> None:
        chat = self.chat if chat_id == self.active_id else self._read(chat_id)
        if chat is None:
            return
        chat.update(fields)
        self._save(chat)

    def delete(self, chat_id: str) -> None:
        self._file(chat_id).unlink(missing_ok=True)
        if chat_id == self.active_id:
            self._chat = self._blank()
            self._set_active(self._chat["id"])

    def delete_all(self) -> None:
        if self.folder.is_dir():
            shutil.rmtree(self.folder, ignore_errors=True)
        self.path.unlink(missing_ok=True)
        self._chat = self._blank()
        self._set_active(self._chat["id"])


# --- Was die KI vom Chat sieht -------------------------------------------------------------------------
SUMMARY_SLACK = 10  # so viele Nachrichten über der Grenze, bevor Nova zusammenfasst
SUMMARY_MARK = "[Zusammenfassung des bisherigen Chats]"
SUMMARY_PROMPT = (
    "Fasse das folgende Gespräch zwischen dem Host und dir (Nova) knapp auf Deutsch zusammen, höchstens 200 Wörter. "
    "Behalte Fakten über den Host, Entscheidungen, Ergebnisse und offene Aufgaben; lass Höflichkeiten weg. "
    "Schreibe nur die Zusammenfassung.")
TITLE_PROMPT = (
    "Gib diesem Chat einen kurzen, treffenden und gern etwas besonderen Namen für die Verlaufsliste: 2 bis 5 Wörter, "
    "in der Sprache des Gesprächs, gern mit einem passenden Emoji vorn. Schreibe nur den Namen, ohne Anführungszeichen.")


def summary_plan(messages: list[dict], summarized: int, limit: int) -> tuple[int, int] | None:
    """Welche Nachrichten (von, bis) jetzt in die Zusammenfassung wandern, oder None. Die neuere Hälfte der Grenze
    bleibt wörtlich; das Ende liegt vor einer Nachricht des Hosts, damit Nova danach mit seiner Frage weitermacht."""
    if len(messages) - summarized <= limit + SUMMARY_SLACK:
        return None
    end = len(messages) - limit // 2
    while end > summarized and messages[end]["role"] != "user":
        end -= 1
    return (summarized, end) if end > summarized else None


def history_entries(messages: list[dict], summary: str, summarized: int) -> list[tuple[str, str]]:
    """(Rolle, Text) für die KI: erst die Zusammenfassung des älteren Teils, dann die neueren Nachrichten wörtlich."""
    entries = []
    if summary:
        entries += [("user", f"{SUMMARY_MARK}\n{summary}"), ("model", "Verstanden, ich kenne den bisherigen Verlauf.")]
        messages = messages[summarized:]
    entries += [("user" if message["role"] == "user" else "model", message["text"]) for message in messages]
    return entries


def has_summary(contents: list) -> bool:
    return bool(contents) and any((part.text or "").startswith(SUMMARY_MARK) for part in contents[0].parts)


def trim_history(contents: list, limit: int) -> list:
    """Kürzt von vorn und beginnt immer bei einer Nachricht des Hosts, nie mitten in einem Werkzeug-Aufruf."""
    if len(contents) <= limit:
        return contents
    for index in range(len(contents) - limit, len(contents)):
        content = contents[index]
        if content.role == "user" and not any(part.function_response for part in content.parts):
            return contents[index:]
    return []


def strip_images(contents: list) -> None:
    """Ein Bild ginge sonst mit jeder weiteren Nachricht erneut an die KI und kostete jedes Mal."""
    from google.genai import types
    for content in contents:
        content.parts = [types.Part(text=IMAGE_NOTE) if part.inline_data else part for part in content.parts]
