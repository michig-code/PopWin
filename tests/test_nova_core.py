"""Logik-Tests für den Kern der neuen Nova (core/nova). Laufen ohne Windows, ohne Fenster und ohne Netz:

    python -m unittest tests.test_nova_core
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.nova import permissions as perm  # noqa: E402
from core.nova.agent import Agent, NUDGE  # noqa: E402
from core.nova.edits import APPLIED, REJECTED, UNDONE, EditJournal, counts, diff_lines, replace_once  # noqa: E402
from core.nova.memory import Memory  # noqa: E402
from core.nova.providers import Call, CostMeter, Step, cost, euro  # noqa: E402
from core.nova.tasks import DONE, PENDING, RUNNING, TaskList  # noqa: E402
from core.nova.tools import Toolset, grid_to_pixel  # noqa: E402


class FakeTool:
    def __init__(self, name, risk="fragen", needs=""):
        self.name, self.risk, self.label, self.description = name, risk, name, f"Werkzeug {name}"
        self.parameters, self.required, self.needs = {"path": ("STRING", "Pfad")}, ("path",), needs


class FakeToolbox:
    def __init__(self):
        self.calls = []
        self.monitor = {"left": 0, "top": 0, "width": 1001, "height": 1001}

    def run(self, name, arguments):
        self.calls.append((name, arguments))
        return {"ok": True, "result": f"{name} erledigt"}

    def take_image(self):
        return None

    def preview(self, name, arguments):
        return None

    def preapproved(self, name, arguments):
        return False


class FakeBackend:
    """Spielt vorbereitete Antworten ab und merkt sich, was zurückkam."""

    def __init__(self, steps):
        self.steps = list(steps)
        self.results = []
        self.notes = []

    def step(self, on_text, stopped):
        if not self.steps:
            return Step("Fertig.")
        step = self.steps.pop(0)
        if callable(step):
            step = step(stopped)
        if step.text:
            on_text(step.text)
        return step

    def add_results(self, results, image):
        self.results.append(results)

    def add_user(self, text):
        self.notes.append(text)


BASE = [FakeTool("read_file"), FakeTool("list_windows", "frei"), FakeTool("run_command", "immer fragen"),
        FakeTool("click", needs="allow_input"), FakeTool("open_target")]


class Base(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.work = self.root / "arbeit"
        self.work.mkdir()
        self.settings = {"approval_mode": perm.ASK, "tool_rules": {}, "work_folder": str(self.work), "allow_input": True,
                         "allow_screen": True}
        self.box = FakeToolbox()
        self.journal = EditJournal(self.root / "sicherung")
        self.tasks = TaskList()
        self.points = []
        self.tools = Toolset(self.box, BASE, self.journal, self.tasks, on_point=lambda *a: self.points.append(a))
        self.events = []

    def tearDown(self):
        self.folder.cleanup()

    def agent(self, steps, answer=None, **kwargs):
        backend = FakeBackend(steps)

        def on_event(kind, data):
            self.events.append((kind, data))
            if answer is not None and kind in ("approval", "limit"):
                agent.resolve(data["number"], *answer(kind, data))
        agent = Agent(backend, self.tools, lambda: self.settings, on_event=on_event, **kwargs)
        return agent, backend

    def kinds(self, kind):
        return [data for event, data in self.events if event == kind]


class PermissionTest(Base):
    def test_free_never_asks(self):
        self.assertTrue(perm.decide("list_windows", perm.FREE, {}, self.settings).allowed)

    def test_ask_mode_asks_for_reading(self):
        self.assertEqual(perm.decide("read_file", perm.READ, {"path": "x"}, self.settings).action, perm.QUESTION)

    def test_edits_mode_reads_and_writes(self):
        self.settings["approval_mode"] = perm.EDITS
        self.assertTrue(perm.decide("read_file", perm.READ, {"path": "x"}, self.settings).allowed)
        self.assertTrue(perm.decide("write_file", perm.WRITE, {"path": str(self.root / "neu.txt")}, self.settings).allowed)
        self.assertEqual(perm.decide("click", perm.INPUT, {}, self.settings).action, perm.QUESTION)

    def test_overwrite_outside_work_folder_asks(self):
        outside = self.root / "alt.txt"
        outside.write_text("alt")
        for mode in (perm.EDITS, perm.AUTO):
            self.settings["approval_mode"] = mode
            verdict = perm.decide("write_file", perm.WRITE, {"path": str(outside)}, self.settings)
            self.assertEqual(verdict.action, perm.QUESTION)
            self.assertTrue(verdict.dangerous)
        inside = self.work / "alt.txt"
        inside.write_text("alt")
        self.assertTrue(perm.decide("write_file", perm.WRITE, {"path": str(inside)}, self.settings).allowed)

    def test_auto_keeps_powershell_and_delete(self):
        self.settings["approval_mode"] = perm.AUTO
        self.assertTrue(perm.decide("click", perm.INPUT, {}, self.settings).allowed)
        self.assertEqual(perm.decide("run_command", perm.COMMAND, {}, self.settings).action, perm.QUESTION)
        self.assertEqual(perm.decide("delete_file", perm.DELETE, {"path": "x"}, self.settings).action, perm.QUESTION)

    def test_rules_override_mode(self):
        self.settings["tool_rules"] = {"read_file": perm.RULE_ALLOW, "click": perm.RULE_OFF, "open_target": perm.RULE_ASK}
        self.settings["approval_mode"] = perm.AUTO
        self.assertTrue(perm.decide("read_file", perm.READ, {}, self.settings).allowed)
        self.assertEqual(perm.decide("click", perm.INPUT, {}, self.settings).action, perm.DENY)
        verdict = perm.decide("open_target", perm.OPEN, {}, self.settings)
        self.assertEqual(verdict.action, perm.QUESTION)
        self.assertFalse(verdict.for_chat)

    def test_allowed_for_chat_but_never_commands(self):
        self.assertTrue(perm.decide("read_file", perm.READ, {}, self.settings, allowed_now={"read_file"}).allowed)
        verdict = perm.decide("run_command", perm.COMMAND, {}, self.settings, allowed_now={"run_command"})
        self.assertEqual(verdict.action, perm.QUESTION)
        self.assertFalse(verdict.for_chat)

    def test_risky_code_asks_even_in_auto(self):
        self.settings["approval_mode"] = perm.AUTO
        self.assertEqual(perm.decide("ovh", perm.CHANGE, {}, self.settings, dangerous=True).action, perm.QUESTION)

    def test_inside(self):
        self.assertTrue(perm.inside(self.work / "a" / "b.txt", self.work))
        self.assertFalse(perm.inside(str(self.work) + "-anders/b.txt", self.work))


class TaskListTest(unittest.TestCase):
    def test_plan_and_tick(self):
        tasks = TaskList()
        tasks.plan("Ordner aufräumen", ["Ordner ansehen", "Dateien sortieren", "Ergebnis prüfen"])
        self.assertEqual([i.state for i in tasks.items], [RUNNING, PENDING, PENDING])
        self.assertTrue(tasks.update(1, "erledigt"))
        self.assertEqual([i.state for i in tasks.items], [DONE, RUNNING, PENDING])
        self.assertTrue(tasks.update("sortieren", "done"))
        self.assertFalse(tasks.update(9, "erledigt"))
        self.assertFalse(tasks.update(1, "quatsch"))

    def test_replan_keeps_done(self):
        tasks = TaskList()
        tasks.plan("", ["A", "B"])
        tasks.update("A", "erledigt")
        tasks.plan("", ["A", "C", "B"])
        self.assertEqual([(i.text, i.state) for i in tasks.items], [("A", DONE), ("C", PENDING), ("B", RUNNING)])
        self.assertIn("✔ 1. A", tasks.as_text())

    def test_finished(self):
        tasks = TaskList()
        tasks.plan("", ["A"])
        self.assertFalse(tasks.finished)
        tasks.update(1, "erledigt")
        self.assertTrue(tasks.finished)


class EditsTest(Base):
    def test_diff_apply_undo(self):
        path = self.work / "notizen.txt"
        path.write_text("eins\nzwei\ndrei\n", encoding="utf-8")
        change = self.journal.propose(str(path), "eins\nZWEI\ndrei\nvier\n", "t1")
        self.assertEqual(counts(change), (2, 1))
        self.assertIn("+ZWEI", diff_lines(change))
        self.assertEqual(path.read_text(encoding="utf-8"), "eins\nzwei\ndrei\n")  # vorgeschlagen ist noch nichts geschrieben
        self.journal.apply(change)
        self.assertEqual(change.state, APPLIED)
        self.assertIn("vier", path.read_text(encoding="utf-8"))
        self.assertTrue(self.journal.undo(change))
        self.assertEqual(change.state, UNDONE)
        self.assertEqual(path.read_text(encoding="utf-8"), "eins\nzwei\ndrei\n")

    def test_new_file_undo_removes_it(self):
        path = self.work / "neu.txt"
        change = self.journal.propose(str(path), "hallo", "t1")
        self.assertEqual(change.action, "legt an")
        self.journal.apply(change)
        self.assertTrue(path.exists())
        self.journal.undo(change)
        self.assertFalse(path.exists())

    def test_delete_goes_to_backup(self):
        path = self.work / "weg.txt"
        path.write_text("bleib", encoding="utf-8")
        change = self.journal.propose(str(path), None, "t1")
        self.journal.apply(change)
        self.assertFalse(path.exists())
        self.journal.undo(change)
        self.assertEqual(path.read_text(encoding="utf-8"), "bleib")

    def test_undo_task_newest_first(self):
        path = self.work / "a.txt"
        path.write_text("0", encoding="utf-8")
        for text in ("1", "2", "3"):
            self.journal.apply(self.journal.propose(str(path), text, "t9"))
            time.sleep(0.01)
        self.assertEqual(self.journal.undo_task("t9"), 3)
        self.assertEqual(path.read_text(encoding="utf-8"), "0")

    def test_undo_survives_restart(self):
        path = self.work / "b.txt"
        path.write_text("alt", encoding="utf-8")
        change = self.journal.propose(str(path), "neu", "t2")
        self.journal.apply(change)
        again = EditJournal(self.root / "sicherung")
        self.assertTrue(again.undo(again.get(change.id)))
        self.assertEqual(path.read_text(encoding="utf-8"), "alt")

    def test_reject_pending(self):
        path = self.work / "c.txt"
        change = self.journal.propose(str(path), "x", "t3")
        self.journal.reject(change)
        self.assertEqual(change.state, REJECTED)
        self.assertFalse(path.exists())

    def test_replace_once(self):
        self.assertEqual(replace_once("a b a", "b", "c"), "a c a")
        with self.assertRaises(ValueError):
            replace_once("a b a", "a", "c")
        self.assertEqual(replace_once("a b a", "a", "c", True), "c b c")
        with self.assertRaises(ValueError):
            replace_once("abc", "x", "y")


class ToolsetTest(Base):
    def test_declarations_follow_settings(self):
        names = [d["name"] for d in self.tools.declarations(self.settings)[0]["function_declarations"]]
        self.assertIn("task_plan", names)
        self.assertIn("edit_file", names)
        self.assertIn("click", names)
        self.settings["allow_input"] = False
        self.settings["tool_rules"] = {"open_target": perm.RULE_OFF}
        names = [d["name"] for d in self.tools.declarations(self.settings)[0]["function_declarations"]]
        self.assertNotIn("click", names)
        self.assertNotIn("open_target", names)

    def test_kinds(self):
        self.assertEqual(self.tools.kind("read_file"), perm.READ)
        self.assertEqual(self.tools.kind("run_command"), perm.COMMAND)
        self.assertEqual(self.tools.kind("write_file"), perm.WRITE)
        self.assertEqual(self.tools.specs["read_file"].icon, "📄")

    def test_point_at(self):
        result = self.tools.run("point_at", {"x": 500, "y": 250, "label": "Hier"})
        self.assertTrue(result["ok"])
        self.assertEqual(self.points, [(500, 250, "Hier")])
        self.assertEqual(grid_to_pixel(2000, -5, {"left": 10, "top": 20, "width": 101, "height": 51}), (110, 20))


class AgentTest(Base):
    def test_simple_answer(self):
        agent, _ = self.agent([Step("Hallo!")])
        agent.run()
        self.assertEqual(agent.answer, "Hallo!")
        self.assertEqual(self.kinds("finished"), [{"stopped": False, "error": ""}])

    def test_tool_loop_with_approval(self):
        agent, backend = self.agent([Step("Ich schaue.", [Call("1", "read_file", {"path": "x"})]), Step("Steht drin.")],
                                    answer=lambda kind, data: (True, False))
        agent.run()
        self.assertEqual(self.box.calls, [("read_file", {"path": "x"})])
        self.assertEqual(len(self.kinds("approval")), 1)
        states = [data["state"] for data in self.kinds("step")]
        self.assertEqual(states, ["wartet", "laeuft", "ok"])
        self.assertEqual(backend.results[0][0][1]["ok"], True)

    def test_denied(self):
        agent, backend = self.agent([Step("", [Call("1", "read_file", {"path": "x"})]), Step("Schade.")],
                                    answer=lambda kind, data: (False, False))
        agent.run()
        self.assertEqual(self.box.calls, [])
        self.assertIn("ABGELEHNT", backend.results[0][0][1]["result"])

    def test_allow_for_chat_remembers(self):
        allowed = set()
        agent, _ = self.agent([Step("", [Call("1", "read_file", {"path": "x"})]), Step("", [Call("2", "read_file", {"path": "y"})])],
                              answer=lambda kind, data: (True, True), allowed_now=allowed)
        agent.run()
        self.assertEqual(len(self.kinds("approval")), 1)
        self.assertEqual(allowed, {"read_file"})
        self.assertEqual(len(self.box.calls), 2)

    def test_write_shows_diff_and_applies(self):
        path = self.work / "notizen.txt"
        path.write_text("alt\n", encoding="utf-8")
        agent, _ = self.agent([Step("", [Call("1", "edit_file", {"path": str(path), "old_text": "alt", "new_text": "neu"})])],
                              answer=lambda kind, data: (True, False))
        agent.run()
        approval = self.kinds("approval")[0]
        change = self.journal.get(approval["change"])
        self.assertIn("+neu", diff_lines(change))
        self.assertEqual(path.read_text(encoding="utf-8"), "neu\n")
        self.assertEqual(self.kinds("change"), [{"step": approval["step"], "change": change.id, "asked": True}])

    def test_rejected_write_leaves_file(self):
        path = self.work / "notizen.txt"
        path.write_text("alt\n", encoding="utf-8")
        agent, _ = self.agent([Step("", [Call("1", "write_file", {"path": str(path), "content": "neu"})])],
                              answer=lambda kind, data: (False, False))
        agent.run()
        self.assertEqual(path.read_text(encoding="utf-8"), "alt\n")

    def test_edits_mode_writes_without_asking(self):
        self.settings["approval_mode"] = perm.EDITS
        path = self.work / "neu.txt"
        agent, _ = self.agent([Step("", [Call("1", "write_file", {"path": str(path), "content": "hallo"})])])
        agent.run()
        self.assertEqual(self.kinds("approval"), [])
        self.assertEqual(path.read_text(encoding="utf-8"), "hallo")
        self.assertFalse(self.kinds("change")[0]["asked"])

    def test_bad_edit_goes_back_to_ai(self):
        path = self.work / "x.txt"
        path.write_text("abc", encoding="utf-8")
        agent, backend = self.agent([Step("", [Call("1", "edit_file", {"path": str(path), "old_text": "zzz", "new_text": "y"})])])
        agent.run()
        self.assertFalse(backend.results[0][0][1]["ok"])
        self.assertEqual(self.kinds("approval"), [])

    def test_task_list_and_nudge(self):
        agent, backend = self.agent([
            Step("", [Call("1", "task_plan", {"title": "Aufräumen", "steps": "Ansehen\nSortieren"})]),
            Step("", [Call("2", "task_update", {"step": "1", "state": "erledigt"})]),
            Step("Fertig, glaube ich."),
            Step("", [Call("3", "task_update", {"step": "2", "state": "erledigt"})]),
            Step("Alles erledigt und geprüft.")])
        agent.run()
        self.assertEqual(backend.notes, [NUDGE])
        self.assertTrue(self.tasks.finished)
        last = self.kinds("tasks")[-1]
        self.assertEqual([item["state"] for item in last["items"]], [DONE, DONE])

    def test_stop_while_streaming(self):
        started = threading.Event()

        def slow(stopped):
            started.set()
            while not stopped():
                time.sleep(0.01)
            return Step("abgebrochen")
        agent, _ = self.agent([slow, Step("nie")])
        thread = threading.Thread(target=agent.run)
        thread.start()
        started.wait(2)
        agent.stop()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertTrue(self.kinds("finished")[0]["stopped"])

    def test_stop_while_waiting_for_approval(self):
        agent, backend = self.agent([Step("", [Call("1", "read_file", {"path": "x"})]), Step("nie")])
        thread = threading.Thread(target=agent.run)
        thread.start()
        for _ in range(200):
            if self.kinds("approval"):
                break
            time.sleep(0.01)
        agent.stop()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(self.box.calls, [])

    def test_pause_and_resume(self):
        self.settings["approval_mode"] = perm.AUTO
        agent, _ = self.agent([Step("", [Call("1", "open_target", {"target": "x"})])])
        agent.pause("Maus")
        thread = threading.Thread(target=agent.run)
        thread.start()
        time.sleep(0.3)
        self.assertEqual(self.box.calls, [])
        agent.resume()
        thread.join(2)
        self.assertEqual(len(self.box.calls), 1)
        self.assertEqual([k for k, _ in self.events if k in ("paused", "resumed")], ["paused", "resumed"])

    def test_step_limit_asks(self):
        self.settings.update(approval_mode=perm.AUTO, max_steps=2)
        calls = [Step("", [Call(str(n), "open_target", {"target": "x"})]) for n in range(5)]
        agent, _ = self.agent(calls, answer=lambda kind, data: (kind == "approval", False))
        agent.run()
        self.assertEqual(len(self.kinds("limit")), 1)
        self.assertEqual(len(self.box.calls), 2)
        self.assertTrue(self.kinds("finished")[0]["stopped"])

    def test_step_limit_go_on(self):
        self.settings.update(approval_mode=perm.AUTO, max_steps=2)
        calls = [Step("", [Call(str(n), "open_target", {"target": "x"})]) for n in range(3)]
        agent, backend = self.agent(calls, answer=lambda kind, data: (True, False))
        agent.run()
        self.assertEqual(len(self.box.calls), 3)
        self.assertFalse(self.kinds("finished")[0]["stopped"])

    def test_cost_counted(self):
        with tempfile.TemporaryDirectory() as folder:
            meter = CostMeter(Path(folder) / "kosten.json")
            agent, _ = self.agent([Step("Hi", tokens_in=1_000_000, tokens_out=0, model="gemini-3.5-flash")], meter=meter)
            agent.run()
            self.assertAlmostEqual(meter.today(), 0.28)
            self.assertAlmostEqual(CostMeter(Path(folder) / "kosten.json").today(), 0.28)

    def test_unavailable_tool(self):
        self.settings["allow_input"] = False
        agent, backend = self.agent([Step("", [Call("1", "click", {"x": 1, "y": 1})])])
        agent.run()
        self.assertEqual(backend.results[0][0][1]["result"], "Dieses Werkzeug ist nicht erlaubt.")


class SmallThingsTest(unittest.TestCase):
    def test_euro(self):
        self.assertEqual(euro(0.031), "0,03 €")
        self.assertEqual(euro(0.0042), "0,004 €")
        self.assertEqual(euro(0), "0,00 €")

    def test_cost(self):
        self.assertAlmostEqual(cost("claude-opus-5-5", 1_000_000, 1_000_000), 27.6)
        self.assertAlmostEqual(cost("unbekannt", 0, 0), 0)

    def test_meter_days(self):
        with tempfile.TemporaryDirectory() as folder:
            meter = CostMeter(Path(folder) / "k.json")
            meter.add(0.1, date(2026, 12, 20))
            meter.add(0.2, date(2026, 12, 21))
            self.assertAlmostEqual(meter.today(date(2026, 12, 21)), 0.2)

    def test_memory_edit(self):
        with tempfile.TemporaryDirectory() as folder:
            memory = Memory(Path(folder) / "m.json")
            number = memory.add("Mag Pizza")
            self.assertTrue(memory.edit(number, "Mag Pasta"))
            self.assertEqual(Memory(Path(folder) / "m.json").facts[0]["text"], "Mag Pasta")
            memory.edit(number, "")
            self.assertEqual(memory.facts, [])


if __name__ == "__main__":
    os.environ.setdefault("APPDATA", tempfile.gettempdir())
    unittest.main()
