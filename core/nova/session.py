"""Die neue Nova in PopWin: verbindet die Agent-Schleife mit Gedächtnis, Verlauf, Werkzeugen und der Oberfläche.

`ctx.nova` ist eine Nova-Sitzung. Die Oberfläche (ui/nova/) hört nur auf ihre Signale und ruft ihre Methoden auf;
alles, was im Hintergrund-Thread passiert, kommt über Qt-Signale sicher im Hauptthread an.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime

from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QCursor

from core import ai_providers, nova_brain
from core.nova import permissions
from core.nova.agent import Agent
from core.nova.edits import EditJournal
from core.nova.history import (HISTORY_LIMITS, SUMMARY_PROMPT, TITLE_PROMPT, ChatLog, has_summary, history_entries,
                               strip_images, summary_plan, trim_history)
from core.nova.memory import Memory
from core.nova.providers import CostMeter, backend_for
from core.nova.tasks import TaskList
from core.nova.tools import Toolset
from core.nova_artifacts import ArtifactStore
from core.nova_watch import ArtifactWatcher

log = logging.getLogger(__name__)

NOVA_KEY = "nova_api_key"
MOUSE_TICK_MS = 150
MOUSE_SLACK = 1.2  # so lange nach Novas eigenem Klick zählt eine Mausbewegung nicht als die des Hosts
MOUSE_DISTANCE = 8  # Pixel, ab denen eine Bewegung zählt

AGENT_RULES = """
ARBEITSWEISE (wie ein Agent):
- Arbeite eine Aufgabe selbstständig Schritt für Schritt ab: denken, ein Werkzeug benutzen, das Ergebnis lesen, weitermachen,
  bis sie fertig ist. Frag nur nach, wenn der Auftrag wirklich unklar ist.
- Hat eine Aufgabe mehr als zwei Schritte, lege zuerst mit task_plan eine kurze Aufgabenliste an. Hake jeden Schritt mit
  task_update ab, sobald er fertig ist. Ändert sich dein Plan, schreib die Liste mit task_plan neu.
- Prüfe am Ende dein Ergebnis selbst (Datei noch einmal lesen, noch einmal hinsehen …) und schreib dann eine kurze
  Zusammenfassung: was du getan hast und was offen bleibt.
- Kurze Zwischensätze sind gut („Ich schaue in den Ordner.“), lange Erklärungen vor jedem Schritt nicht. Der Host sieht jeden
  Werkzeug-Aufruf ohnehin als Karte.
- Dateien änderst du mit edit_file (kleine Änderungen) oder write_file (neu oder ganz ersetzen), löschen mit delete_file. Der Host
  sieht jede Änderung als Diff und kann sie zurücknehmen. Dein Arbeitsordner ist: {folder}
- Fragt der Host, wo etwas ist, schau mit look_at_screen hin und zeig es ihm mit point_at.
- Wurde etwas abgelehnt oder hat der Host STOPP gedrückt, respektiere das und versuche es nicht auf anderem Weg.
""".strip()


class Summarizer(QThread):
    """Fasst im Hintergrund den älteren Teil eines Chats zusammen oder denkt sich einen Titel aus."""
    done = Signal(str, int, str)

    def __init__(self, key: str, models: list[str], prompt: str, chat_id: str, end: int, parent=None,
                 system: str = "", provider=None):
        super().__init__(parent)
        self.key, self.models, self.prompt, self.chat_id, self.end = key, models, prompt, chat_id, end
        self.system = system
        self.provider = provider

    def run(self) -> None:
        try:
            from core.gemini_client import generate
            text, _model = generate(self.key, self.models, self.prompt, self.system or SUMMARY_PROMPT, self.provider)
        except Exception as exc:  # ohne Zusammenfassung kürzt Nova wie bisher einfach von vorn
            log.info("Chat nicht zusammengefasst: %s", exc)
            text = ""
        self.done.emit(self.chat_id, self.end, text or "")


def is_key_error(message: str) -> bool:
    return "API-Key ist ungültig" in message


class AgentThread(QThread):
    """Lässt die Agent-Schleife laufen; jedes Ereignis kommt als Signal im Hauptthread an."""
    event = Signal(str, object)

    def __init__(self, parent, make_agent):
        super().__init__(parent)
        self.agent: Agent = make_agent(lambda kind, data: self.event.emit(kind, data))

    def run(self) -> None:
        self.agent.run()


class Nova(QObject):
    busy_changed = Signal(bool)
    user_message = Signal(str)
    text = Signal(str)  # ein Stück von Novas Antwort
    step = Signal(dict)  # Schritt-Karte (siehe core/nova/agent.py)
    approval = Signal(dict)
    change = Signal(dict)
    tasks_changed = Signal(dict)
    limit = Signal(dict)
    paused = Signal(str)
    resumed = Signal()
    cost_changed = Signal(float)  # Kosten heute in Euro
    finished = Signal(dict)  # {"stopped", "error", "answer"}
    failed = Signal(str)
    cleared = Signal()
    history_changed = Signal()
    summary_changed = Signal()
    artifacts_changed = Signal()
    notice = Signal(str, str, str)  # Titel, Meldung, Kennung des Artefakts
    connection_wanted = Signal(str)
    persona_changed = Signal()
    mode_changed = Signal(str)
    point = Signal(int, int, str)  # Hinzeigen: Bildschirm-Pixel und Label
    heard = Signal(str)  # Live-Gespräch: was Nova gerade hört
    live_turn = Signal()  # Live-Gespräch: ein Wechsel ist vorbei, die nächste Nachricht bekommt eine neue Blase
    stage = Signal(str)
    listening = Signal(bool)
    _main_call = Signal(object)

    def __init__(self, ctx):
        super().__init__()
        from core import nova_tools
        from core.dev import is_dev
        self.ctx = ctx
        data = nova_brain.NOVA_DATA
        self.memory = Memory(data / "memory.json")
        self.log = ChatLog(data / "chat.json")
        self.log.persona = self.persona()["id"]
        self.artifacts = ArtifactStore()
        self.journal = EditJournal(data / "sicherungen")
        self.meter = CostMeter(data / "kosten.json")
        self.tasks = TaskList()
        self.toolbox = nova_tools.Toolbox(ctx, self.memory, self._on_main, self.artifacts, self.artifacts_changed.emit)
        self.toolbox.on_connection = self.connection_wanted.emit
        self.toolset = Toolset(self.toolbox, nova_tools.TOOLS, self.journal, self.tasks, dangerous=nova_tools.is_dangerous,
                               dev=is_dev(), on_point=lambda x, y, label: self.point.emit(x, y, label))
        self.watcher = ArtifactWatcher(self)
        self.allowed_now: set[str] = set()  # gilt nur für diesen Chat
        self.contents: list | None = None
        self.worker: AgentThread | None = None
        self.live = None  # laufendes Live-Gespräch (core/nova/voice)
        self.waiting: list[str] = []
        self.task_id = ""  # letzte Aufgabe, für „Alles rückgängig“
        self._feed = None
        self._finished: dict = {}
        self._summarizer = None
        self._namer = None
        self._mouse = QTimer(self, interval=MOUSE_TICK_MS)
        self._mouse.timeout.connect(self._watch_mouse)
        self._mouse_at = None
        self._main_call.connect(self._run_on_main)
        from core.nova.voice import VoiceHub
        self.voice = VoiceHub(self)

    # --- Für Suche, Schnelleinstellungen und Leisten -----------------------------------
    @property
    def installed(self) -> bool:
        return True

    @property
    def running(self) -> bool:
        return self.ctx.nova_panel.isVisible()

    @property
    def busy(self) -> bool:
        return self.worker is not None or self.live is not None

    @property
    def agent(self) -> Agent | None:
        return self.worker.agent if self.worker is not None else None

    def toggle(self) -> None:
        self.ctx.nova_panel.toggle()

    # --- Anbieter und Keys ---------------------------------------------------------------
    def provider(self) -> ai_providers.Provider:
        return ai_providers.chosen(self.ctx.config, "nova")

    def gemini_key(self) -> str:
        """Ihr eigener Key oder der von PopWin. Stimme, Live-Gespräch und Schach brauchen ihn."""
        return self.ctx.config.api_key(NOVA_KEY) or self.ctx.config.api_key()

    def api_key(self) -> str:
        provider = self.provider()
        return self.gemini_key() if provider.api == "gemini" else ai_providers.key_for(self.ctx.config, provider)

    def save_key(self, key: str) -> bool:
        provider = self.provider()
        return self.ctx.config.set_api_key(key.strip(), NOVA_KEY if provider.api == "gemini" else provider.key_user)

    def models(self) -> list[str]:
        return ai_providers.models_for(self.ctx.config, self.provider(), "nova")

    def gemini_models(self) -> list[str]:
        return ai_providers.models_for(self.ctx.config, ai_providers.provider(ai_providers.GEMINI), "nova")

    def settings(self) -> dict:
        return self.ctx.config.get("nova")

    # --- Freigabe-Modus --------------------------------------------------------------------
    def mode(self) -> str:
        mode = self.ctx.config.get("nova.approval_mode", permissions.ASK)
        return mode if mode in permissions.MODES else permissions.ASK

    def set_mode(self, mode: str) -> None:
        if mode in permissions.MODES and mode != self.mode():
            self.ctx.config.set("nova.approval_mode", mode)
            self.mode_changed.emit(mode)

    def cost_today(self) -> float:
        return self.meter.today()

    # --- Hauptthread ---------------------------------------------------------------------
    def _on_main(self, function):
        holder: list = []
        done = threading.Event()
        self._main_call.emit(lambda: (holder.append(function()), done.set()))
        done.wait(10)
        return holder[0] if holder else "PopWin antwortet gerade nicht."

    @Slot(object)
    def _run_on_main(self, call) -> None:
        call()

    # --- Verlauf für die KI ----------------------------------------------------------------
    def history_limit(self) -> int:
        return HISTORY_LIMITS.get(self.ctx.config.get("nova.economy"), HISTORY_LIMITS["sparsam"])

    def _history(self) -> list:
        from google.genai import types
        if self.contents is None:  # nach einem Neustart oder Chatwechsel kennt Nova den sichtbaren Chat wieder
            chat = self.log.chat
            self.contents = [types.Content(role=role, parts=[types.Part(text=text)])
                             for role, text in history_entries(chat["messages"], chat.get("summary", ""),
                                                               chat.get("summarized", 0))]
        limit = self.history_limit()
        if has_summary(self.contents):
            self.contents = self.contents[:2] + trim_history(self.contents[2:], limit)
        else:
            self.contents = trim_history(self.contents, limit)
        return self.contents

    def system_prompt(self) -> str:
        settings = self.settings()
        prompt = nova_brain.system_prompt(self.memory.as_prompt() if settings["allow_memory"] else "", datetime.now(),
                                          self.artifacts.as_prompt(), nova_brain.active_persona(settings))
        return prompt + "\n\n" + AGENT_RULES.format(folder=permissions.work_folder(settings))

    # --- Eine Aufgabe ----------------------------------------------------------------------
    def ask(self, text: str) -> None:
        """Öffnet den Chat und schickt die Nachricht; läuft schon eine Aufgabe, kommt sie danach dran."""
        self.ctx.nova_panel.reveal()
        self.send(text)

    def send(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        if self.busy:
            self.waiting.append(text)
            return
        key = self.api_key()
        if not key:
            self.ctx.nova_panel.ask_for_key(text)
            return
        from google.genai import types
        contents = self._history()
        self.log.add("user", text)
        self.user_message.emit(text)
        contents.append(types.Content(role="user", parts=[types.Part(text=text)]))
        if self.voice_live_wanted():
            self.voice.start_live(contents, typed=text)
            return
        self._start(key, contents)

    def voice_live_wanted(self) -> bool:
        wanted = getattr(self.voice, "live_wanted", None)
        return bool(wanted and wanted())

    def _start(self, key: str, contents: list) -> None:
        if self.tasks.finished:  # eine fertige Liste gehört zur letzten Aufgabe
            self.tasks.clear()
            self.tasks_changed.emit(self.tasks.snapshot())
        settings = self.settings()
        backend = backend_for(self.provider(), key, contents, self.system_prompt(), self.toolset.declarations(settings),
                              self.models())
        self.toolset.steered = False

        def make(emit):
            return Agent(backend, self.toolset, self.settings, on_event=emit, allowed_now=self.allowed_now,
                         meter=self.meter, tasks=self.tasks)
        worker = self.worker = AgentThread(self, make)
        self.task_id = worker.agent.task_id
        worker.event.connect(self._on_event)
        worker.finished.connect(self._after)
        self._feed = self.voice.begin_answer()
        self.busy_changed.emit(True)
        self._mouse_at = QCursor.pos()
        self._mouse.start()
        worker.start()

    @Slot(str, object)
    def _on_event(self, kind: str, data) -> None:
        if self.sender() is not self.worker:
            return  # eine verworfene Aufgabe (Chat gewechselt) zeigt nichts mehr
        if kind == "text":
            self.text.emit(data["chunk"])
            if self._feed is not None:
                self._feed(data["chunk"])
        elif kind == "step":
            self.step.emit(data)
        elif kind == "approval":
            self.approval.emit(data)
        elif kind == "change":
            self.change.emit(data)
        elif kind == "tasks":
            self.tasks_changed.emit(data)
        elif kind == "limit":
            self.limit.emit(data)
        elif kind == "paused":
            self.paused.emit(data.get("reason", ""))
        elif kind == "resumed":
            self.resumed.emit()
        elif kind == "cost":
            self.cost_changed.emit(float(data["today"]))
        elif kind == "finished":
            self._finished = dict(data)

    @Slot()
    def _after(self) -> None:
        worker = self.sender()
        if worker is not self.worker:
            worker.deleteLater()
            return
        self.worker = None
        self._mouse.stop()
        agent = worker.agent
        strip_images(agent.backend.contents)
        answer = agent.answer.strip()
        if answer:
            self.log.add("nova", answer)
            self._summarize_later()
            self._name_later()
        result = {**(self._finished or {"stopped": agent.stopped, "error": agent.error}), "answer": answer}
        self._finished = {}
        if result.get("error"):
            self.failed.emit(result["error"])
        self.voice.finish_answer()
        self._feed = None
        worker.deleteLater()
        self.finished.emit(result)
        self.busy_changed.emit(False)
        if self.waiting:
            self.send(self.waiting.pop(0))

    def end_live(self, heard: str, answer: str, exchanges: list | None = None) -> None:
        """Das Live-Gespräch ist vorbei: Gesprochenes steht danach wie Getipptes im Chat, jeder Wechsel für sich."""
        from google.genai import types
        contents = self._history()
        if exchanges is None:
            exchanges = [(heard.strip(), answer.strip())]
        for said, reply in exchanges:
            if said:
                self.log.add("user", said)
                contents.append(types.Content(role="user", parts=[types.Part(text=said)]))
            if reply:
                self.log.add("nova", reply)
                contents.append(types.Content(role="model", parts=[types.Part(text=reply)]))
        if answer.strip():
            self._summarize_later()
            self._name_later()
        self.live = None
        self.finished.emit({"stopped": False, "error": "", "answer": answer.strip()})
        self.busy_changed.emit(False)
        if self.waiting:  # während des Gesprächs Getipptes kommt jetzt dran
            self.send(self.waiting.pop(0))

    # --- STOPP, Pause, Freigaben -----------------------------------------------------------
    def resolve(self, number: int, allowed: bool, for_chat: bool = False) -> None:
        if self.agent is not None:
            self.agent.resolve(number, allowed, for_chat)
        elif self.live is not None and hasattr(self.live, "resolve"):
            self.live.resolve(number, allowed, for_chat)

    def abort(self) -> None:
        """STOPP: bricht die Aufgabe sofort ab, auch eine Antwort, die gerade läuft, und das Vorlesen."""
        self.waiting.clear()
        self.voice.silence()
        if self.agent is not None:
            self.agent.stop()
        if self.live is not None:
            self.live.cancel()

    cancel = abort  # alter Name

    def pause(self, reason: str = "") -> None:
        if self.agent is not None:
            self.agent.pause(reason)

    def resume(self) -> None:
        if self.agent is not None:
            self.agent.resume()
            self._mouse_at = QCursor.pos()

    @property
    def is_paused(self) -> bool:
        return self.agent is not None and self.agent.paused

    def _watch_mouse(self) -> None:
        """Bewegt der Host die Maus, während Nova Maus und Tastatur steuert, pausiert sie. Ihre eigenen Bewegungen zählen nicht."""
        agent = self.agent
        now = QCursor.pos()
        before, self._mouse_at = self._mouse_at, now
        if agent is None or agent.paused or before is None or not self.toolset.steered:
            return
        if time.monotonic() - self.toolset.own_input_at < MOUSE_SLACK:
            return
        if (now - before).manhattanLength() < MOUSE_DISTANCE:
            return
        panel = getattr(self.ctx, "nova_panel", None)
        if panel is not None and panel.isVisible() and panel.frameGeometry().contains(now):
            return  # der Weg zum STOPP- oder Weiter-Knopf
        agent.pause("Du hast die Maus bewegt.")

    # --- Dateiänderungen -----------------------------------------------------------------
    def undo_change(self, change_id: str) -> bool:
        change = self.journal.get(change_id)
        return bool(change) and self.journal.undo(change)

    def undo_task(self, task_id: str = "") -> int:
        return self.journal.undo_task(task_id or self.task_id)

    # --- Langer Chat: älteren Teil zusammenfassen ---------------------------------------------
    def _summarize_later(self) -> None:
        if not self.ctx.config.get("nova.summarize", True) or self._summarizer is not None:
            return
        chat = self.log.chat
        plan = summary_plan(chat["messages"], chat.get("summarized", 0), self.history_limit())
        key = self.api_key()
        if plan is None or not key:
            return
        start, end = plan
        lines = [f"{'Host' if m['role'] == 'user' else 'Nova'}: {m['text']}" for m in chat["messages"][start:end]]
        before = chat.get("summary", "")
        prompt = (f"Bisherige Zusammenfassung:\n{before}\n\n" if before else "") + "Neue Nachrichten:\n" + "\n".join(lines)
        worker = self._summarizer = Summarizer(key, self.models(), prompt, chat["id"], end, self, provider=self.provider())
        worker.done.connect(self._summarized)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _name_later(self) -> None:
        chat = self.log.chat
        key = self.api_key()
        if not key or self._namer is not None or not self.log.needs_name(chat["id"]):
            return
        speaker = self.persona()["name"]
        lines = [f"{'Host' if m['role'] == 'user' else speaker}: {m['text'][:600]}" for m in chat["messages"][:4]]
        worker = self._namer = Summarizer(key, self.models(), "\n".join(lines), chat["id"], 0, self, TITLE_PROMPT,
                                          self.provider())
        worker.done.connect(self._named)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _named(self, chat_id: str, _end: int, text: str) -> None:
        self._namer = None
        if self.log.auto_name(chat_id, text):
            self.history_changed.emit()

    def _summarized(self, chat_id: str, end: int, text: str) -> None:
        self._summarizer = None
        if not text or chat_id != self.log.active_id:
            return
        self.log.set_summary(text.strip(), end)
        if not self.busy:
            self.contents = None
        self.summary_changed.emit()

    # --- Chats -----------------------------------------------------------------------------
    def _drop_turn(self) -> None:
        """Chat gewechselt: die laufende Aufgabe hört auf und zeigt nichts mehr."""
        self.abort()
        if self.worker is not None:
            self.worker = None  # _on_event und _after erkennen sie so als verworfen
            self._mouse.stop()
            self.busy_changed.emit(False)
        if self.live is not None:  # das Gespräch endet; was darin gesagt wurde, gehört nicht in den neuen Chat
            self.live = None
            self.busy_changed.emit(False)
        self.contents = None
        self.allowed_now.clear()
        self.tasks.clear()
        self.tasks_changed.emit(self.tasks.snapshot())

    def new_chat(self) -> None:
        self._drop_turn()
        self.log.new()
        self.cleared.emit()
        self.history_changed.emit()

    def open_chat(self, chat_id: str) -> None:
        if chat_id == self.log.active_id:
            return
        self._drop_turn()
        self.log.open(chat_id)
        self.cleared.emit()
        self.history_changed.emit()

    def rename_chat(self, chat_id: str, title: str) -> None:
        self.log.rename(chat_id, title)
        self.history_changed.emit()

    def pin_chat(self, chat_id: str, pinned: bool) -> None:
        self.log.pin(chat_id, pinned)
        self.history_changed.emit()

    def delete_chat(self, chat_id: str) -> None:
        if chat_id == self.log.active_id:
            self._drop_turn()
            self.log.delete(chat_id)
            self.cleared.emit()
        else:
            self.log.delete(chat_id)
        self.history_changed.emit()

    def forget_all_chats(self) -> None:
        self._drop_turn()
        self.log.delete_all()
        self.cleared.emit()
        self.history_changed.emit()

    # --- Personas ----------------------------------------------------------------------------
    def persona(self) -> dict:
        return nova_brain.active_persona(self.ctx.config.get("nova"))

    def personas(self) -> list[dict]:
        return nova_brain.all_personas(self.ctx.config.get("nova"))

    def switch_persona(self, persona_id: str) -> dict:
        """Andere Persona; gilt ab der nächsten Antwort. Gedächtnis und Verlauf bleiben gemeinsam."""
        if persona_id != self.persona()["id"]:
            for field, value in nova_brain.persona_switch(self.ctx.config.get("nova"), persona_id).items():
                self.ctx.config.set(f"nova.{field}", value)
        persona = self.persona()
        self.log.persona = persona["id"]
        self.persona_changed.emit()
        return persona

    # --- Rest ---------------------------------------------------------------------------------
    @property
    def connections(self):
        return self.toolbox.connections

    def start(self) -> None:
        """Beim Start von PopWin: optionale Erweiterungen, Überwachungen und die Sprache (Taste halten, Weckwort)."""
        from core.dev import is_dev
        if is_dev():
            import importlib
            try:  # über importlib, damit PyInstaller den privaten Ordner nie einpackt
                importlib.import_module("_private.devmenu.nova_seed").seed(self)
            except Exception as exc:
                log.warning("Optionale Nova-Beispiele nicht angelegt: %s", exc)
        self.watcher.start()
        self.voice.start()

    def use_artifacts(self, store: ArtifactStore) -> None:
        """Ein anderer Ordner für die Artefakte; die Tests arbeiten so nie mit den echten."""
        self.artifacts = self.toolbox.artifacts = store
        self.artifacts_changed.emit()

    def stop(self) -> None:
        """Beim Beenden von PopWin: Nichts soll danach noch laufen. (STOPP im Panel ist abort.)"""
        self.watcher.stop()
        self.voice.stop()
        self.abort()
        if self.worker is not None:
            self.worker.wait(1500)
