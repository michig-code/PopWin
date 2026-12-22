"""Neue Funktionen in 4.8, zweiter Teil: Selbstschutz, Winter und Silvester, Ablage, Look teilen, Nova-Rezepte.

    QT_QPA_PLATFORM=offscreen python -m pytest tests/test_extras_48b.py     # läuft auch ohne Windows
"""
import functools
import json
import logging
import operator
import random
import sys
import types
import zipfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import nova_harness as harness  # noqa: E402  (ersetzt Windows-Teile, muss zuerst kommen)

import pytest  # noqa: E402
from PySide6.QtCore import QMimeData, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QImage, QPixmap  # noqa: E402

from core import feature_guard, look, season, theme_maker, win_api  # noqa: E402
from core.shelf import FILE, TEXT, Shelf  # noqa: E402


class Config(harness.FakeConfig):
    """Wie der echte: mit Profil pro Bildschirm und save()."""

    def monitor(self, _key=None):
        from config.config_manager import MONITOR_DEFAULTS
        return {**MONITOR_DEFAULTS, **self.data["monitor_shared"]}

    def save(self):
        pass


@pytest.fixture
def ctx(tmp_path):
    harness.app()
    made = harness.FakeCtx()
    made.config = made.theme.config = Config()
    return made


# --- Selbstschutz -------------------------------------------------------------------------
@pytest.fixture
def guard(ctx, tmp_path):
    clock = [0.0]
    made = feature_guard.FeatureGuard(ctx.config, str(harness.ROOT), "4.8.0", tmp_path, clock=lambda: clock[0])
    made.now = clock
    made.found = []
    made.paused.connect(lambda feature, kind, count: made.found.append((feature.path, kind, count)))
    yield made
    made.stop()


def test_blame_goes_to_the_innermost_spot():
    files = feature_guard.spot_files("core/win_api.py:3 a ‹ ui/fps_overlay.py:9 b ‹ main.py:4 c")
    assert feature_guard.owner(files).path == "fps_overlay.enabled"
    # Die Taskbar baut sich nur wegen einer Einstellung aus dem Overlay neu auf: nicht dessen Schuld
    assert feature_guard.owner(feature_guard.spot_files("ui/taskbar.py:3 a ‹ ui/fps_overlay.py:9 b")) is None
    assert feature_guard.owner([]) is None


def test_every_guarded_switch_and_file_exists():
    from config.config_manager import DEFAULTS
    for feature in feature_guard.FEATURES:
        section, key = feature.path.split(".")
        assert isinstance(DEFAULTS[section][key], bool), feature.path
        assert all((harness.ROOT / file).is_file() for file in feature.files), feature.files


def test_freezes_pause_only_when_close_together(ctx, guard):
    app = harness.app()
    spot = "core/lyrics.py:10 follow ‹ main.py:1 x"
    for now in (0, 200, 400, 600):
        guard.now[0] = now
        guard.on_freeze(spot, 900, "Hauptthread rechnet selbst")
        app.processEvents()
    guard.on_freeze(spot, 200, "Hauptthread rechnet selbst")  # zu kurz
    guard.on_freeze(spot, 900, "wartet auf Bilder (Python-Lock)")  # ein anderer war schuld
    app.processEvents()
    assert guard.found == [] and ctx.config.get("lyrics.enabled")
    guard.now[0] = 610
    guard.on_freeze(spot, 900, "")
    app.processEvents()
    assert guard.found == [("lyrics.enabled", "freeze", 3)] and ctx.config.get("lyrics.enabled") is False
    assert [feature.path for feature in guard.paused_features()] == ["lyrics.enabled"]
    guard.resume("lyrics.enabled")
    assert ctx.config.get("lyrics.enabled") and not guard.paused_features()


def test_errors_are_read_from_the_log(ctx, guard, monkeypatch):
    from core import music_history
    log = logging.getLogger("test_guard")
    log.addHandler(guard.handler)
    history = music_history.MusicHistory(functools.partial(operator.truediv, 1, 0))
    for _ in range(feature_guard.LIMITS["error"]):
        try:
            history.follow({"title": "a", "artist": "b", "playing": True})
        except ZeroDivisionError as exc:
            log.error("kaputt", exc_info=exc)
    harness.app().processEvents()
    log.removeHandler(guard.handler)
    assert guard.found == [("music_history.enabled", "error", 5)]


def test_guard_switched_off_or_new_version(ctx, guard):
    ctx.config.set("diagnostics.guard", False)
    guard.pause("lyrics.enabled", "freeze", 3)
    assert ctx.config.get("lyrics.enabled")
    ctx.config.set("diagnostics.guard", True)
    guard.pause("lyrics.enabled", "freeze", 3)
    assert not guard.retry_after_update()
    guard.version = "4.9.0"
    assert [feature.path for feature in guard.retry_after_update()] == ["lyrics.enabled"] and ctx.config.get("lyrics.enabled")


DUMP = """Windows fatal exception: access violation

Current thread 0x00001234 (most recent call first):
  File "{root}/core/win_api.py", line 10 in thumbnail
  File "{root}/ui/task_preview.py", line 20 in show
  File "{root}/main.py", line 30 in main
"""


def test_two_crashes_pause(ctx, tmp_path):
    dump = DUMP.format(root=harness.ROOT)
    found = []
    for run in range(4):
        guard = feature_guard.FeatureGuard(ctx.config, str(harness.ROOT), "4.8.0", tmp_path)
        guard.paused.connect(lambda feature, kind, count: found.append((feature.path, kind, count)))
        guard.start()
        if run == 1:  # ordentlich beendet: zählt nicht, auch wenn etwas in der Datei steht
            guard._dump.write(dump)
            guard.stop()
        elif run < 3:
            guard._dump.write(dump)
            feature_guard.faulthandler.disable()
            guard._dump.close()
        else:
            guard.stop()
    assert found == [("taskbar.preview", "crash", 2)] and ctx.config.get("taskbar.preview") is False
    assert not (tmp_path / ".laeuft").exists()
    harmless = dump.replace("access violation", "code 0x8001010d")
    assert feature_guard.dump_files(harmless, str(harness.ROOT)) == []


# --- Winter und Silvester -------------------------------------------------------------------
@pytest.mark.parametrize("now, expected", [
    (datetime(2026, 12, 22, 12), "s"), (datetime(2026, 12, 31, 23, 57), "s"), (datetime(2026, 12, 31, 23, 58), "sf"),
    (datetime(2027, 1, 1, 0, 2, 59), "sf"), (datetime(2027, 1, 1, 0, 3), "s"), (datetime(2027, 3, 1), ""),
])
def test_season_calendar(now, expected):
    assert season.wanted(now, {"enabled": True, "snow": True, "fireworks": True}) == expected
    assert season.wanted(now, {"enabled": False}) == ""


def test_fireworks_start_exactly_at_midnight():
    assert not season.fireworks_running(datetime(2026, 12, 31, 23, 59, 59))
    assert season.fireworks_running(datetime(2027, 1, 1, 0, 0, 0))


def test_season_player_starts_changes_and_gives_up(ctx, monkeypatch):
    started = []

    class Process:
        def __init__(self, command, **_kwargs):
            started.append(command)
            self.code = None

        def poll(self):
            return self.code

        def terminate(self):
            self.code = 1
    monkeypatch.setattr(season.subprocess, "Popen", Process)
    now = [datetime(2026, 12, 31, 20)]
    player = season.SeasonPlayer(ctx, clock=lambda: now[0])
    player.start()
    assert not started
    ctx.config.set("season.enabled", True)
    player.sync()
    assert len(started) == 1 and started[0][-4:-2] == ["--winter", "s"]
    now[0] = datetime(2026, 12, 31, 23, 59)
    player.sync()
    assert len(started) == 2 and started[1][-3] == "sf"
    for _ in range(6):  # stürzt immer wieder ab: nicht ewig neu starten
        if player.process is not None:
            player.process.code = 1
        player.sync()
    assert len(started) == 2 + season.MAX_FAILURES - 1
    ctx.config.set("season.enabled", False)
    assert player.running == "" and not player._timer.isActive()


def test_snow_stays_on_screen_and_fireworks_end():
    from wallpaper import winter
    snow = winter.Snow(800, 600, rng=random.Random(1))
    for _ in range(3000):
        snow.step(0.033)
    assert all(-20 <= flake.x <= 820 and flake.y <= 620 for flake in snow.flakes)
    show = winter.Fireworks(800, 600, random.Random(1))
    bursts = 0
    for _ in range(300):
        show.step(0.033)
        bursts = max(bursts, len(show.bursts))
    assert bursts >= 2
    show.launching = False
    for _ in range(300):
        show.step(0.033)
    assert show.over


# --- Ablage ---------------------------------------------------------------------------------
def files_mime(*paths):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
    return mime


def test_shelf_keeps_files_texts_and_pictures(tmp_path):
    first, second = tmp_path / "a.txt", tmp_path / "b.txt"
    first.write_text("a"), second.write_text("b")
    shelf = Shelf(tmp_path / "ablage")
    assert shelf.add_mime(files_mime(first, second)) == 2 and shelf.add_mime(files_mime(first)) == 0
    text = QMimeData()
    text.setText("Hallo")
    assert shelf.add_mime(text) == 1
    browser = QMimeData()  # Bild aus dem Browser: Bilddaten und eine Webadresse
    image = QImage(4, 4, QImage.Format.Format_RGB32)
    image.fill(255)
    browser.setImageData(image)
    browser.setUrls([QUrl("https://example.com/x.png")])
    assert shelf.add_mime(browser) == 1
    assert [entry.kind for entry in shelf.entries] == [FILE, FILE, TEXT, FILE]
    assert [entry.value for entry in Shelf(tmp_path / "ablage").entries] == [entry.value for entry in shelf.entries]
    out = shelf.mime(shelf.present())
    paths = [Path(url.toLocalFile()) for url in out.urls()]
    assert len(paths) == 4 and any(path.suffix == ".txt" and path.read_text() == "Hallo" for path in paths)
    assert shelf.mime([shelf.entries[2]]).text() == "Hallo"
    first.unlink()
    assert len(shelf.present()) == 3
    shelf.clear()
    assert second.exists() and not Shelf(tmp_path / "ablage").entries


def test_shelf_cleans_only_its_own_old_files(tmp_path):
    import os
    folder = tmp_path / "ablage"
    folder.mkdir()
    old, other = folder / "Ablage 2020.png", folder / "Fremdes.png"
    for path in (old, other):
        path.write_text("x")
        os.utime(path, (0, 0))
    Shelf(folder).clean_up()
    assert not old.exists() and other.exists()


def test_broken_shelf_file_is_no_problem(tmp_path):
    (tmp_path / "ablage.json").write_text('[{"kind": 3}, 5]')
    assert Shelf(tmp_path).entries == []


def test_shelf_panel_drag_removes_only_after_a_drop(ctx, tmp_path, monkeypatch):
    from ui import shelf as ui
    ctx.shelf = Shelf(tmp_path / "ablage")
    file = tmp_path / "a.txt"
    file.write_text("a")
    ctx.shelf.add_mime(files_mime(file))
    result = [Qt.DropAction.IgnoreAction]

    class Drag:
        def __init__(self, _source): pass
        def setMimeData(self, _mime): pass
        def setPixmap(self, _picture): pass
        def target(self): return None
        def exec(self, actions):
            assert actions == Qt.DropAction.CopyAction  # nie verschieben: das Original bleibt
            return result[0]
    monkeypatch.setattr(ui, "QDrag", Drag)
    panel = ui.ShelfPanel(ctx)
    panel.rebuild()
    assert panel.empty.isHidden() and panel.all.isHidden()
    panel.drag(list(ctx.shelf.entries))
    assert len(ctx.shelf.entries) == 1
    result[0] = Qt.DropAction.CopyAction
    panel.drag(list(ctx.shelf.entries))
    assert not ctx.shelf.entries and file.exists()
    button = ui.ShelfButton(ctx)
    button.resize(40, 40)
    button.grab()


# --- Look -----------------------------------------------------------------------------------
def filled(ctx, folder):
    name = theme_maker.save_spec({**theme_maker.DEFAULT_SPEC, "name": "Meins"}, folder=folder)
    ctx.config.data.update(theme=name, monitor_shared={"dock_floating": True, "top_text": "Geheim", "icon_size": 32},
                           widgets=[{"id": "1", "type": "notes", "x": 960, "y": 540, "data": {"text": "PIN 1234"},
                                     "options": {"font": 20, "pfad": "C:\\geheim"}},
                                    {"id": "2", "type": "clock", "x": 0, "y": 0, "data": {}, "options": {"size": 50}}])
    return name


def test_look_carries_nothing_private(ctx, tmp_path):
    filled(ctx, tmp_path)
    data = look.collect(ctx.config, None, (0, 0, 1920, 1080), tmp_path)
    look.write(tmp_path / "x.popwin-look", data, "Toll", b"png")
    text = zipfile.ZipFile(tmp_path / "x.popwin-look").read("look.json").decode()
    assert not any(word in text for word in ("Geheim", "1234", "geheim"))
    read, picture = look.read(tmp_path / "x.popwin-look")
    assert picture == b"png" and read["name"] == "Toll" and read["bars"]["icon_size"] == 32
    assert read["widgets"][0]["x"] == 0.5


def test_look_apply_keeps_notes_and_undoes(ctx, tmp_path):
    mine, theirs = tmp_path / "mine", tmp_path / "theirs"
    old = filled(ctx, mine)
    data = look.collect(ctx.config, None, (0, 0, 1920, 1080), mine)
    look.write(tmp_path / "x.popwin-look", data, "Toll", b"")
    read, _ = look.read(tmp_path / "x.popwin-look")
    friend = Config()
    friend.data["widgets"] = [{"id": "n", "type": "notes", "x": 1, "y": 1, "data": {"text": "bleibt"}, "options": {}},
                              {"id": "c", "type": "clock", "x": 1, "y": 1, "data": {}, "options": {}}]
    theme_maker.save_spec({**theme_maker.DEFAULT_SPEC, "name": "Meins", "accent": "#000000"}, folder=theirs)
    before = look.apply(friend, read, set(look.PARTS), (100, 0, 1000, 1000), {"aurora"}, {"clock", "notes"}, theirs)
    assert friend.data["theme"] == old + "_2" and theme_maker.load_spec(old, theirs)["accent"] == "#000000"
    assert friend.data["widgets"][0]["data"]["text"] == "bleibt" and len(friend.data["widgets"]) == 3
    assert friend.data["widgets"][1]["x"] == 600 and friend.data["monitor_shared"]["dock_floating"] is True
    look.restore(friend, before)
    assert friend.data["theme"] == "aurora" and len(friend.data["widgets"]) == 2


@pytest.mark.parametrize("bars", [{"icon_size": "groß"}, {"icon_size": -5}, {"icon_size": 10 ** 9}, {"unbekannt": 1},
                                  {"dock_order": [1, 2]}, {"top_text": "hi"}, {"dock_style": "<b>"}, {"show_media": 1}])
def test_look_rejects_bad_values(bars):
    assert look.clean_bars(bars) == {}


def test_look_rejects_other_files(tmp_path):
    for number, content in enumerate((b"kein zip", None, {"format": "anderes"}, {"format": look.FORMAT, "version": 99})):
        path = tmp_path / f"{number}.popwin-look"
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            with zipfile.ZipFile(path, "w") as archive:
                if content is not None:
                    archive.writestr("look.json", json.dumps(content))
        with pytest.raises(ValueError):
            look.read(path)


def test_look_unknown_theme_is_skipped(ctx):
    data = {"design": {"theme": "gibtsnicht", "tile_shape": "theme"}, "bars": {"theme": "auchnicht"}, "widgets": [], "themes": {}}
    look.apply(ctx.config, data, {"design", "bars"}, (0, 0, 1, 1), {"aurora"}, set())
    assert ctx.config.data["theme"] == "aurora" and "theme" not in ctx.config.data["monitor_shared"]


# --- Nova-Rezepte ----------------------------------------------------------------------------
def test_recipe_book(tmp_path):
    from core.nova.recipes import RecipeBook, steps_of
    snapshot = {"items": [{"text": "suchen", "state": "erledigt"}, {"text": "raten", "state": "fehlgeschlagen"}]}
    book = RecipeBook(tmp_path / "rezepte.json")
    first = book.add("Räum meine Downloads auf", steps_of(snapshot))
    second = book.add("Räum meine Downloads auf", [])
    assert first.steps == ["suchen"] and second.name.endswith("(2)")
    assert "1. suchen" in first.prompt() and second.prompt() == "Räum meine Downloads auf"
    book.edit(first, name="Aufräumen", keys="ctrl+alt+r")
    again = RecipeBook(tmp_path / "rezepte.json")
    assert again.shortcuts() == [("ctrl+alt+r", first.id)] and again.search("aufr")[0].id == first.id
    again.remove(again.get(first.id))
    assert len(RecipeBook(tmp_path / "rezepte.json").recipes) == 1


def test_recipe_offer_and_page(tmp_path):
    from core.nova.recipes import RecipeBook
    ctx = harness.make_ctx(panel=True)
    ctx.recipes = RecipeBook(tmp_path / "rezepte.json")
    ran = []
    ctx.run_recipe = ran.append
    panel, nova = ctx.nova_panel, ctx.nova

    def offers():
        from PySide6.QtWidgets import QPushButton
        return [button for button in panel.chat.findChildren(QPushButton) if "Rezept merken" in button.text()]
    nova.user_message.emit("Wie spät ist es?")
    nova.finished.emit({"stopped": False, "error": "", "answer": "9"})
    assert not offers()  # eine bloße Frage ist kein Rezept
    nova.user_message.emit("Räum auf")
    nova.step.emit({"id": "1", "tool": "list_files", "title": "Dateien ansehen", "state": "fertig"})
    nova.finished.emit({"stopped": True})
    assert not offers()
    nova.finished.emit({"stopped": False, "error": "", "answer": "ok"})
    assert len(offers()) == 1
    offers()[0].click()
    assert ctx.recipes.recipes[0].task == "Räum auf"
    panel.show_page("recipes")
    page = panel.pages["recipes"].page
    assert len(page.cards) == 1
    page.cards[0].run_button.click()
    assert ran == [ctx.recipes.recipes[0].id] and panel.current_page() == "chat"
    ctx.config.set("shortcuts.bindings", {"search": "ctrl+alt+s"})
    ctx.reserved_hotkeys = lambda: {"ctrl+alt+n": "Nova"}
    assert page.key_problem(ctx.recipes.recipes[0], "ctrl+alt+s") and page.key_problem(ctx.recipes.recipes[0], "ctrl+alt+n")
    assert not page.key_problem(ctx.recipes.recipes[0], "ctrl+alt+r")


def test_search_finds_recipes(ctx, tmp_path):
    from core.nova.recipes import RecipeBook
    from ui.search_actions import typed_actions
    ctx.recipes = RecipeBook(tmp_path / "rezepte.json")
    recipe = ctx.recipes.add("Räum meine Downloads auf", [])
    ctx.status = types.SimpleNamespace(state={})
    ctx.nova = types.SimpleNamespace(toggle=None)
    ctx.nova_enabled = lambda: True
    ran = []
    ctx.run_recipe = ran.append
    found = typed_actions(ctx, "downloads")
    assert found[0].label == recipe.name
    found[0].action()
    assert ran == [recipe.id]
    ctx.nova_enabled = lambda: False
    assert all(item.label != recipe.name for item in typed_actions(ctx, "downloads"))
