"""Hängerwache: Sie darf nie echte Frames festhalten, sonst überlebt ein QPainter das Zeichnen und Qt stürzt ab."""
from __future__ import annotations

import sys
import tempfile
import threading
import time
import weakref
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nova_harness as harness  # noqa: E402

from core import diagnostics  # noqa: E402

DUMP = '''Thread 0x00001a2c (most recent call first):
  File "C:\\Users\\J\\xf6rg\\popwin\\ui\\taskbar.py", line 2010 in _refresh
  File "C:\\Users\\J\\xf6rg\\popwin\\main.py", line 640 in <module>

Current thread 0x00000b10 [PopWin-H\\xe4ngerwache] (most recent call first):
  File "x.py", line ??? in f
  File "y.py", line 7 in g
  <no Python frame>
'''


def test_dump_becomes_frames():
    stacks = diagnostics.parse_stacks(DUMP)
    assert set(stacks) == {0x1a2c, 0xb10}
    top = stacks[0x1a2c]
    assert (top.f_code.co_filename, top.f_code.co_name, top.f_lineno) == (
        "C:\\Users\\Jörg\\popwin\\ui\\taskbar.py", "_refresh", 2010)
    assert (top.f_back.f_code.co_name, top.f_back.f_back) == ("<module>", None)
    assert stacks[0xb10].f_code.co_name == "g"  # eine Zeile ohne Nummer wird übersprungen
    assert diagnostics.freeze_spot(top, "C:\\Users\\Jörg\\popwin") == "ui/taskbar.py:2010 _refresh ‹ main.py:640 <module>"


class Painter:
    """Steht für den QPainter: Er muss weg sein, sobald die Funktion endet, und zwar im eigenen Thread."""


def test_nothing_keeps_a_painter_alive():
    ready, go, seen = threading.Event(), threading.Event(), {}

    def paint():
        painter = Painter()
        seen["ref"] = weakref.ref(painter)
        ready.set()
        go.wait(5)

    thread = threading.Thread(target=paint)
    thread.start()
    ready.wait(5)
    with tempfile.TemporaryFile() as dump:
        stacks = diagnostics.read_stacks(dump)
        assert any(code_name == "paint" for code_name in names(stacks[thread.ident]))
        again = diagnostics.read_stacks(dump)  # dieselbe Datei wird neu beschrieben, nicht verlängert
        assert set(again) == set(stacks)
        go.set()
        thread.join(5)
        assert seen["ref"]() is None


def names(frame):
    while frame is not None:
        yield frame.f_code.co_name
        frame = frame.f_back


def test_watch_still_finds_the_spot():
    app = harness.app()
    watch = diagnostics.FreezeWatch(Path(__file__).resolve().parent.parent)
    left: list[bool] = []

    def slow_paint():
        painter = Painter()
        ref = weakref.ref(painter)
        end = time.monotonic() + 0.4
        while time.monotonic() < end:
            sum(range(100))
        return ref

    try:
        for _ in range(5):
            app.processEvents()
            time.sleep(0.03)
        for _ in range(3):
            left.append(slow_paint()() is not None)
            end = time.monotonic() + 0.3
            while time.monotonic() < end:
                app.processEvents()
                time.sleep(0.01)
    finally:
        watch.stop()
    assert left == [False] * 3
    assert any("slow_paint" in line for line in watch.report()), watch.report()
