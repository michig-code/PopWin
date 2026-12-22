"""Neue Funktionen in 4.8: Live-Ausschnitt, „Sag Bescheid“, Zwischenablage, Beim Streamen unsichtbar, Problem melden.

    QT_QPA_PLATFORM=offscreen python -m pytest tests/test_extras_48.py     # läuft auch ohne Windows
"""
import sys
import types
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import nova_harness as harness  # noqa: E402  (ersetzt Windows-Teile, muss zuerst kommen)

import pytest  # noqa: E402
from PySide6.QtCore import QMimeData, QPoint, QRect, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from core import clip_history, finish_watch, live_crop, problem_report, win_api  # noqa: E402
from core.task_progress import BUSY, ERROR, NORMAL, TaskbarProgress  # noqa: E402


@pytest.fixture
def ctx():
    harness.app()
    made = harness.FakeCtx()
    made.clips = clip_history.ClipHistory()
    return made


# --- Ausschnitt ---------------------------------------------------------------------------
def test_crop_from_frame_and_back():
    crop = live_crop.from_selection((100, 50, 200, 100), (400, 200), (1600, 800))
    assert crop == (0.25, 0.25, 0.75, 0.75)
    assert live_crop.pixels(crop, (1600, 800)) == (400, 200, 1200, 600)
    assert live_crop.size(crop, (1600, 800)) == (800, 400)
    assert live_crop.to_source(crop, 0.5, 0.0) == (0.5, 0.25)  # ein Klick landet an der gezeigten Stelle


def test_crop_follows_app_size_and_rejects_nonsense():
    assert live_crop.pixels((0.5, 0, 1, 1), (1000, 500)) == (500, 0, 1000, 500)
    assert live_crop.pixels((0.5, 0, 1, 1), (2000, 500)) == (1000, 0, 2000, 500)
    assert live_crop.from_selection((0, 0, 2, 2), (400, 200), (1600, 800)) is None
    for broken in (None, [1, 2], ["a", 0, 1, 1], [0.6, 0, 0.5, 1], [0, 0, 1, 1]):
        assert live_crop.valid(broken) is None


def test_live_view_crop_whole_way(ctx, monkeypatch):
    from ui import live_view
    calls = []
    fakes = dict(is_window=lambda h: True, is_minimized=lambda h: False, thumbnail_register=lambda a, b: 7,
                 thumbnail_source_size=lambda h: (1600, 800), window_exe=lambda h: "C:/chat.exe", set_corners=lambda *a: True,
                 foreground_window=lambda: 0, window_rect=lambda h: (0, 0, 1600, 800), own_window=lambda h: False,
                 thumbnail_fill=lambda handle, rect, source=None: calls.append(source) or (1, 1))
    for name, fake in fakes.items():
        monkeypatch.setattr(win_api, name, fake, raising=False)
    views = live_view.LiveViews(ctx)
    assert views.show(5)
    view = views.views[5]
    before = view.geometry()
    view.toggle_crop()
    assert view._picker.isVisible() and view.width() > before.width()
    half = QRect(view.width() // 2, 0, view.width() // 2, view.height())
    QTest.mousePress(view._picker, Qt.MouseButton.LeftButton, pos=half.topLeft())
    QTest.mouseMove(view._picker, half.bottomRight())
    QTest.mouseRelease(view._picker, Qt.MouseButton.LeftButton, pos=half.bottomRight())
    assert view.crop is not None and view._picker is None
    assert view.width() == before.width() and abs(view.height() - view.width()) <= 3  # Ausschnitt ist quadratisch
    assert calls[-1][0] == pytest.approx(800, abs=3)
    views.close(5)
    saved = ctx.config.get("live_view.places")["c:/chat.exe"]["crop"]
    assert saved[0] == pytest.approx(0.5, abs=0.01)
    assert views.show(5) and views.views[5].crop is not None  # beim nächsten Mal wieder da
    views.views[5].toggle_crop()
    assert views.views[5].crop is None and calls[-1] is None
    views.views[5].toggle_crop()
    QTest.keyClick(views.views[5]._picker, Qt.Key.Key_Escape)
    assert views.views[5].crop is None and views.views[5]._before_crop is None
    views.close(5)


# --- Sag Bescheid -------------------------------------------------------------------------
def test_watch_waits_for_a_real_end():
    watch = finish_watch.Watch("k", "", "Download")
    assert watch.feed((NORMAL, 0.5), 0) == "" and watch.feed(None, 1) == ""
    assert watch.feed((NORMAL, 0.97), 3) == ""  # nur eine Lücke zwischen zwei Dateien
    assert watch.feed(None, 4) == "" and watch.feed(None, 4 + finish_watch.GONE_S) == finish_watch.DONE


@pytest.mark.parametrize("state, value, result", [(NORMAL, 0.4, finish_watch.UNSURE), (ERROR, 0.95, finish_watch.FAILED),
                                                 (BUSY, 0.0, finish_watch.UNSURE)])
def test_watch_is_honest_about_doubt(state, value, result):
    watch = finish_watch.Watch("k", "", "Download")
    watch.feed((state, value), 0)
    watch.feed(None, 1)
    assert watch.feed(None, 1 + finish_watch.GONE_S) == result


def test_watcher_ignores_unreadable_taskbar(ctx, monkeypatch):
    source = types.SimpleNamespace(entries=[], readable=False, request=lambda: None)
    clock = [0.0]
    watcher = finish_watch.FinishWatcher(source, lambda: clock[0])
    found = []
    watcher.finished.connect(lambda watch, result: found.append(result))
    watcher.add(finish_watch.Watch("k", "", "x", value=0.99, state=NORMAL))
    for clock[0] in (0, 10, 20):
        watcher.tick()
    assert not found
    source.readable = True
    monkeypatch.setattr(finish_watch, "progress_for", lambda *a: TaskbarProgress("x", "x", NORMAL, 0.99) if source.entries else None)
    for clock[0] in (21, 30):
        watcher.tick()
    assert found == [finish_watch.DONE] and not watcher.watches and not watcher._timer.isActive()


# --- Zwischenablage -----------------------------------------------------------------------
def test_secret_marks():
    plain = QMimeData()
    plain.setText("hallo")
    assert not clip_history.is_secret(plain)
    for name in ("ExcludeClipboardContentFromMonitorProcessing", "Clipboard Viewer Ignore"):
        secret = QMimeData()
        secret.setText("geheim")
        secret.setData(clip_history.QT_WINDOWS.format(name), b"")
        assert clip_history.is_secret(secret)
    for value, expected in ((b"\0\0\0\0", True), (b"\1\0\0\0", False)):
        flagged = QMimeData()
        flagged.setData(clip_history.QT_WINDOWS.format("CanIncludeInClipboardHistory"), value)
        assert clip_history.is_secret(flagged) is expected


def picture(color: int, size: int = 40) -> QImage:
    image = QImage(size, size, QImage.Format.Format_RGB32)
    image.fill(color)
    return image


def test_history_limits_pins_and_pictures():
    history = clip_history.ClipHistory(limit=2, images=1)
    for text in ("a", "b"):
        history.add(text)
    history.clips[-1].pinned = True
    for text in ("c", "d", "c"):
        history.add(text)
    assert history.items == ["c", "d", "a"]
    assert history.shown()[0].text == "a"
    history.add_image(picture(0xFF0000))
    history.add_image(picture(0xFF0000))
    assert sum(clip.image is not None for clip in history.clips) == 1
    history.add_image(picture(0x00FF00))
    assert [clip.image.pixelColor(0, 0).green() for clip in history.clips if clip.image is not None] == [255]
    assert history.items == ["c", "d", "a"] and history.search("D") == ["d"]


def test_clip_panel(ctx, monkeypatch):
    from ui.clip_panel import ClipPanel, ClipRow
    sent = []
    monkeypatch.setattr(win_api, "foreground_window", lambda: 99, raising=False)
    monkeypatch.setattr(win_api, "own_window", lambda h: False, raising=False)
    monkeypatch.setattr(win_api, "is_window", lambda h: True, raising=False)
    monkeypatch.setattr(win_api, "modifiers_down", lambda: False, raising=False)
    monkeypatch.setattr(win_api, "send_internal_keys", lambda *keys: sent.append(keys), raising=False)
    panel = ClipPanel(ctx)
    panel.toggle()
    assert panel.enable.isVisibleTo(panel) and not panel.findChildren(ClipRow)
    panel.enable.click()
    ctx.clips.add("<b>erster</b>")
    ctx.clips.add_image(picture(0xFF0000))
    panel.rebuild()
    assert len(panel.area.widget().findChildren(ClipRow)) == 2
    panel.search.setText("erster")
    QTest.keyClick(panel.search, Qt.Key.Key_Return)
    assert QGuiApplication.clipboard().text() == "<b>erster</b>"
    QTest.qWait(250)
    assert sent == [(0x11, ord("V"))]


# --- Beim Streamen unsichtbar -------------------------------------------------------------
def test_private_windows(ctx, monkeypatch):
    from core.private_windows import CONFIG_KEY, PrivateWindows
    from ui.hint import Hint
    marks = {}
    monkeypatch.setattr(win_api, "can_hide_from_capture", lambda: True, raising=False)
    monkeypatch.setattr(win_api, "set_hidden_from_capture", lambda hwnd, on: marks.__setitem__(hwnd, on) or True, raising=False)
    guard = PrivateWindows(ctx)
    hint = Hint(ctx, "Titel", "Text").present()
    guard.sync()
    assert not marks
    ctx.config.set(CONFIG_KEY, True)
    assert marks[int(hint.winId())] is True and guard._timer.isActive()
    ctx.config.set(CONFIG_KEY, False)
    assert marks[int(hint.winId())] is False and not guard._timer.isActive()
    hint.dismiss()


# --- Problem melden -----------------------------------------------------------------------
def test_report_is_clean_and_fits(monkeypatch):
    from core import diagnostics
    monkeypatch.setattr(diagnostics, "_user", lambda: "Testname")
    problems = [{"level": "ERROR", "name": "ui", "message": "Datei von Testname, api_key=abc123 fehlt\nTraceback"}] * 3
    technical = problem_report.facts({"PopWin": "4.8.0"}, problems, ["ui/taskbar.py: 3x, 400 ms"])
    assert "Testname" not in technical and "abc123" not in technical and "(×3)" in technical and "Traceback" not in technical
    text = problem_report.body("Ging nicht, Testname", "", technical) + "ä" * 20000
    url = problem_report.issue_url("a/b", problem_report.title("Ging nicht & mehr\nzweite Zeile"), text)
    assert len(url) <= problem_report.MAX_URL
    query = parse_qs(urlsplit(url).query)
    assert query["title"] == ["Ging nicht & mehr"] and query["body"][0].endswith("(gekürzt)")


def test_report_window_keeps_own_edits(ctx, monkeypatch):
    from ui.report_window import ReportWindow
    ctx.diagnostics = ctx.freeze_watch = None
    ctx.settings = types.SimpleNamespace(_diagnostic_info=lambda: {"PopWin": "4.8.0"})
    window = ReportWindow(ctx)
    window.present()
    window.description.setPlainText("Taskbar hing")
    assert "Taskbar hing" in window.report.toPlainText()
    window._summarized("Kurz gesagt.")
    assert "Kurz gesagt." in window.report.toPlainText()
    window.report.setPlainText("mein Text")
    window.description.setPlainText("anders")
    assert window.report.toPlainText() == "mein Text"
    window.close()
