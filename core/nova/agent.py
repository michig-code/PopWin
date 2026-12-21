"""Die Agent-Schleife: Nova denkt, ruft ein Werkzeug auf, liest das Ergebnis und macht weiter, bis die Aufgabe fertig ist.

Läuft in einem eigenen Thread und kennt weder Qt noch Windows. Alles, was die Oberfläche zeigen soll, geht als Ereignis
an `on_event(art, daten)`:

- text: ein Stück von Novas Antwort ({"chunk"})
- step: eine Schritt-Karte erscheint oder ändert sich ({"id", "name", "icon", "card", "detail", "state", "result", "args"})
- approval: Freigabe nötig ({"number", "step", "name", "card", "detail", "dangerous", "for_chat", "change"})
- change: eine Dateiänderung wurde angewendet ({"step", "change", "asked"}), die Karte bietet danach „Rückgängig“
- tasks: die Aufgabenliste hat sich geändert ({"title", "items"})
- limit: Schritt- oder Kostengrenze erreicht, weitermachen? ({"number", "steps", "cost"})
- paused / resumed: Nova wartet, weil der Host die Maus bewegt hat ({"reason"})
- cost: geschätzte Kosten dieser Aufgabe ({"task", "today"})
- finished: fertig ({"stopped", "error"})

STOPP (`stop`) bricht sofort ab, auch eine Antwort, die gerade läuft. `pause` hält vor dem nächsten Werkzeug an,
`resume` macht dort weiter.
"""
from __future__ import annotations

import logging
import threading
import uuid

from core.nova import permissions
from core.nova.providers import Call, cost
from core.nova.tasks import TaskList

log = logging.getLogger(__name__)

STEP_LIMIT = 40  # Werkzeug-Schritte pro Aufgabe, danach fragt Nova
COST_LIMIT = 0.50  # Euro pro Aufgabe, danach fragt Nova
RESULT_PREVIEW = 1200  # so viel vom Ergebnis zeigt die aufgeklappte Karte
NUDGE = ("[PopWin] Auf deiner Aufgabenliste sind noch offene Schritte. Erledige sie, oder hake sie mit task_update ab "
         "(uebersprungen oder fehlgeschlagen, mit kurzem Grund). Prüfe danach dein Ergebnis und schreib eine kurze "
         "Zusammenfassung.")
GOON = "[PopWin] Der Host hat erlaubt weiterzumachen. Mach dort weiter, wo du warst."
NO_ANSWER = "Darauf kam keine Antwort. Versuch es bitte noch einmal."

# Zustände einer Schritt-Karte
WAITING, RUNNING, OK, FAILED, DENIED = "wartet", "laeuft", "ok", "fehler", "abgelehnt"


class Agent:
    def __init__(self, backend, toolset, settings, *, on_event, allowed_now: set[str] | None = None, meter=None,
                 tasks: TaskList | None = None, task_id: str = ""):
        """settings: Funktion, die den aktuellen Bereich config["nova"] liefert (Modus, Regeln, Grenzen)."""
        self.backend = backend
        self.toolset = toolset
        self.settings = settings
        self.emit = on_event
        self.allowed_now = allowed_now if allowed_now is not None else set()
        self.meter = meter
        self.tasks = tasks if tasks is not None else toolset.tasks
        self.task_id = task_id or uuid.uuid4().hex[:10]
        toolset.task_id = self.task_id
        toolset.on_tasks = lambda: self.emit("tasks", self.tasks.snapshot())
        self.answer = ""  # alles, was Nova in dieser Aufgabe geschrieben hat
        self.steps = 0
        self.cost = 0.0
        self.error = ""
        self._stopped = threading.Event()
        self._running = threading.Event()
        self._running.set()
        self._waiting: dict[int, tuple[threading.Event, list]] = {}
        self._counter = 0
        self._lock = threading.Lock()

    # --- Steuerung von außen (Hauptthread) ------------------------------------------
    @property
    def stopped(self) -> bool:
        return self._stopped.is_set()

    @property
    def paused(self) -> bool:
        return not self._running.is_set()

    def stop(self) -> None:
        self._stopped.set()
        self._running.set()
        for event, _reply in list(self._waiting.values()):
            event.set()

    def pause(self, reason: str = "") -> None:
        if self._running.is_set() and not self.stopped:
            self._running.clear()
            self.emit("paused", {"reason": reason})

    def resume(self) -> None:
        if not self._running.is_set():
            self._running.set()
            self.emit("resumed", {})

    def resolve(self, number: int, allowed: bool, for_chat: bool = False) -> None:
        """Antwort auf eine Freigabe-Karte oder auf die Frage nach der Grenze."""
        if number in self._waiting:
            event, reply = self._waiting[number]
            reply[:] = [allowed, for_chat]
            event.set()

    # --- Die Schleife ---------------------------------------------------------------
    def run(self) -> None:
        try:
            self._loop()
        except Exception as exc:  # Netz, Key, Anbieter: Die Oberfläche sagt es freundlich
            if not self.stopped:
                log.warning("Nova: %s", str(exc)[:200])
                self.error = self._friendly(exc)
        finally:
            if self.stopped or self.error:
                self.tasks.stop_running()
                self.emit("tasks", self.tasks.snapshot())
            self.emit("finished", {"stopped": self.stopped, "error": self.error})

    @staticmethod
    def _friendly(exc: Exception) -> str:
        try:
            from core.gemini_client import friendly_error
            return friendly_error(exc)
        except Exception:
            return str(exc)[:300]

    def _limits(self) -> tuple[int, float]:
        settings = self.settings()
        steps = int(settings.get("max_steps") or STEP_LIMIT)
        money = float(settings.get("max_cost") or COST_LIMIT)
        return max(1, steps), max(0.01, money)

    def _loop(self) -> None:
        step_limit, cost_limit = self._limits()
        nudged = False
        while not self.stopped:
            self._wait_if_paused()
            if self.stopped:
                return
            step = self.backend.step(self._text, lambda: self.stopped)
            self._count(step)
            if self.stopped:
                return
            if not step.text and not step.calls:
                self.error = NO_ANSWER
                return
            if not step.calls:
                if self.tasks.open_items and not nudged:  # fertig, aber Punkte offen: einmal erinnern
                    nudged = True
                    self.backend.add_user(NUDGE)
                    continue
                return
            if self.answer and not self.answer.endswith("\n\n"):
                self.answer += "\n\n"
            results = [(call, self._use(call)) for call in step.calls]
            self.backend.add_results(results, self.toolset.take_image())
            if self.stopped:
                return
            if self.steps >= step_limit or self.cost >= cost_limit:
                if not self._ask_limit():
                    self.stop()
                    return
                more_steps, more_cost = self._limits()
                step_limit, cost_limit = self.steps + more_steps, self.cost + more_cost
                self.backend.add_user(GOON)

    def _text(self, chunk: str) -> None:
        if chunk and not self.stopped:
            self.answer += chunk
            self.emit("text", {"chunk": chunk})

    def _count(self, step) -> None:
        if not (step.tokens_in or step.tokens_out):
            return
        amount = cost(step.model, step.tokens_in, step.tokens_out)
        self.cost += amount
        today = self.meter.add(amount) if self.meter is not None else self.cost
        self.emit("cost", {"task": self.cost, "today": today})

    def _wait_if_paused(self) -> None:
        while not self._running.wait(0.2):
            if self.stopped:
                return

    def _ask(self, kind: str, data: dict) -> tuple[bool, bool]:
        with self._lock:
            self._counter += 1
            number = self._counter
        event, reply = threading.Event(), [False, False]
        self._waiting[number] = (event, reply)
        self.emit(kind, {**data, "number": number})
        event.wait()
        del self._waiting[number]
        return bool(reply[0]) and not self.stopped, bool(reply[1])

    def _ask_limit(self) -> bool:
        allowed, _ = self._ask("limit", {"steps": self.steps, "cost": self.cost})
        return allowed

    # --- Ein Werkzeug ---------------------------------------------------------------
    def _card(self, step_id: str, call: Call, state: str, result: str = "") -> None:
        spec = self.toolset.specs.get(call.name)
        self.emit("step", {"id": step_id, "name": call.name, "icon": spec.icon if spec else "•",
                           "card": spec.card if spec else call.name, "detail": self.toolset.detail(call.name, call.args),
                           "state": state, "result": result[:RESULT_PREVIEW], "args": call.args})

    def _use(self, call: Call) -> dict:
        name, arguments = call.name, dict(call.args or {})
        if "_invalid" in arguments:  # die Angaben kamen kaputt an: nichts ausführen, Nova soll es neu versuchen
            return {"ok": False, "result": arguments["_invalid"]}
        if self.stopped:
            return {"ok": False, "result": "Abgebrochen: Der Host hat STOPP gedrückt."}
        settings = self.settings()
        if not self.toolset.is_available(name, settings):
            return {"ok": False, "result": "Dieses Werkzeug ist nicht erlaubt."}
        self._wait_if_paused()
        if self.stopped:
            return {"ok": False, "result": "Abgebrochen: Der Host hat STOPP gedrückt."}
        self.steps += 1
        step_id = f"{self.task_id}-{self.steps}"
        kind = self.toolset.kind(name)
        try:
            preview = self.toolset.preview(name, arguments)
        except Exception as exc:  # etwa ein old_text, den es nicht gibt: Nova soll es besser machen
            message = str(exc)[:400]
            self._card(step_id, call, FAILED, message)
            return {"ok": False, "result": message}
        dangerous = preview.dangerous if kind not in (permissions.WRITE, permissions.DELETE) else False
        verdict = permissions.decide(name, kind, arguments, settings, allowed_now=self.allowed_now,
                                     preapproved=self.toolset.preapproved(name, arguments), dangerous=dangerous)
        change = preview.change
        if verdict.action == permissions.DENY:
            self._card(step_id, call, DENIED, verdict.reason)
            return {"ok": False, "result": verdict.reason or "Dieses Werkzeug ist nicht erlaubt."}
        asked = verdict.action == permissions.QUESTION
        if asked:
            self._card(step_id, call, WAITING)
            spec = self.toolset.specs[name]
            allowed, for_chat = self._ask("approval", {
                "step": step_id, "name": name, "icon": spec.icon, "card": spec.card, "detail": preview.detail,
                "dangerous": verdict.dangerous or preview.dangerous, "for_chat": verdict.for_chat,
                "change": change.id if change else ""})
            if not allowed:
                if change is not None:
                    self.toolset.journal.reject(change)
                self._card(step_id, call, DENIED, "Abgelehnt")
                if self.stopped:
                    return {"ok": False, "result": "Abgebrochen: Der Host hat STOPP gedrückt."}
                return {"ok": False, "result": "ABGELEHNT: Der Host hat das nicht erlaubt."}
            if for_chat and verdict.for_chat:
                self.allowed_now.add(name)
        self._card(step_id, call, RUNNING)
        result = self.toolset.run(name, arguments, preview)
        text = str(result.get("result", ""))
        self._card(step_id, call, OK if result.get("ok") else FAILED, text)
        if change is not None and result.get("ok"):
            self.emit("change", {"step": step_id, "change": change.id, "asked": asked})
        return result

    def use_tool(self, call: Call) -> dict:
        """Ein einzelnes Werkzeug mit Freigabe und Schritt-Karte, etwa für das Live-Gespräch (eigene Schleife)."""
        return self._use(call)
