"""Startprüfung nach einem Paket-Import, mit echten Prozessen: ein kleines PopWin in einem Ordner, ein Import, ein Start."""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nova_harness as harness  # noqa: E402  (stellt Windows-Teile als Attrappen bereit)

from core import package_import as pi, start_guard as guard  # noqa: E402
from test_package_check import digest  # noqa: E402

MAIN = b"""import sys, time
from pathlib import Path
from core import start_guard
start_guard.begin()
from core import part
start_guard.started()
with open(Path(__file__).with_name("starts.txt"), "a") as log: log.write(part.NAME + "\\n")
"""
GOOD, NEWER = b"NAME = 'alt'\n", b"NAME = 'neu'\n"
RAISES = b"raise RuntimeError('kaputtes Paket')\n"
CRASHES = b"import os; os._exit(5)\n"  # wie ein Absturz in Qt: kein Python-Fehler, kein Aufräumen


def package(files: dict[str, bytes], base: dict[str, bytes], name: str = "Paket", version: int = 2) -> pi.Package:
    entries = [{"path": path, "sha256": digest(data), "size": len(data),
                "base_sha256": digest(base[path]) if path in base else None} for path, data in files.items()]
    return pi.Package(Path(f"{name}.popwinpkg"), {"version": version, "name": name, "files": entries}, dict(files))


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "popwin"
    (folder / "core").mkdir(parents=True)
    (folder / "main.py").write_bytes(MAIN)
    (folder / "core/part.py").write_bytes(GOOD)
    (folder / "core/start_guard.py").write_bytes(Path(guard.__file__).read_bytes())
    return folder


def backups(root: Path) -> Path:
    return root / "config" / "package-backups"


def put(root: Path, files: dict[str, bytes], name: str = "Paket") -> pi.Record:
    base = {path: (root / path).read_bytes() for path in files if (root / path).is_file()}
    pack = package(files, base, name)
    return pi.apply(pack, pi.plan(pack, root), set(), root, backups(root))


def start(root: Path) -> int:
    """Start ohne Helfer, wie per Autostart."""
    return subprocess.run([sys.executable, str(root / "main.py")], cwd=root, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, timeout=30).returncode


def restart(root: Path) -> None:
    """Neustart nach dem Import, mit dem Helfer; kehrt zurück, wenn er fertig ist."""
    old = subprocess.Popen([sys.executable, "-c", "pass"])
    old.wait()
    subprocess.run([sys.executable, str(backups(root) / guard.HELPER_FILE), str(root), str(backups(root)), str(old.pid),
                    "watch"], check=True, timeout=30)


def starts(root: Path, count: int) -> list[str]:
    """Welche Stände hochkamen; wartet auf PopWin, das der Helfer gerade erst startet."""
    end = time.monotonic() + 15
    while time.monotonic() < end:
        lines = (root / "starts.txt").read_text().split() if (root / "starts.txt").exists() else []
        if len(lines) >= count:
            return lines
        time.sleep(0.05)
    raise AssertionError("PopWin ist nicht hochgekommen")


@pytest.mark.parametrize("launch", [start, restart])
def test_good_package_stays(root, launch):
    put(root, {"core/part.py": NEWER})
    launch(root)
    assert starts(root, 1) == ["neu"]
    assert guard.probe(backups(root)) == {} and guard.take_notice(backups(root)) == {}


@pytest.mark.parametrize("files, reason", [
    ({"core/part.py": RAISES}, "kaputtes Paket"),
    ({"core/part.py": CRASHES}, "0x5"),
    ({"main.py": b"def (:\n"}, "abgestürzt"),  # main.py kommt gar nicht bis zur Startprüfung
    ({"core/start_guard.py": b"1/0\n"}, "abgestürzt"),  # nicht einmal die Startprüfung selbst ist heil
])
def test_restart_takes_a_broken_package_back(root, files, reason):
    put(root, {**files, "core/fresh.py": b""})
    restart(root)
    assert starts(root, 1) == ["alt"]
    assert not (root / "core/fresh.py").exists()
    notice = guard.take_notice(backups(root))
    assert notice["names"] == ["Paket"] and reason in notice["error"]
    assert guard.take_notice(backups(root)) == {}  # nur einmal zeigen
    path, data = next(iter(files.items()))
    assert (Path(notice["saved"]) / path).read_bytes() == data
    assert pi.last_record(backups(root)) is None


def test_error_without_helper_heals_itself(root):
    put(root, {"core/part.py": RAISES})
    assert start(root) != 0
    assert starts(root, 1) == ["alt"]
    assert "kaputtes Paket" in guard.take_notice(backups(root))["error"]


def test_crash_without_helper_is_noticed_at_the_next_start(root):
    put(root, {"core/part.py": CRASHES})
    assert start(root) == 5
    assert not (root / "starts.txt").exists()
    start(root)
    assert starts(root, 1) == ["alt"]


def test_all_packages_since_the_last_good_start_go_back(root):
    put(root, {"core/part.py": NEWER}, "eins")
    helper = (backups(root) / guard.HELPER_FILE).read_bytes()
    put(root, {"core/start_guard.py": b"1/0\n"}, "zwei")
    put(root, {"core/part.py": RAISES}, "drei")
    assert (backups(root) / guard.HELPER_FILE).read_bytes() == helper
    restart(root)
    assert starts(root, 1) == ["alt"]
    assert guard.take_notice(backups(root))["names"] == ["eins", "zwei", "drei"]


def test_undone_by_hand_is_not_undone_again(root):
    pi.undo(put(root, {"core/part.py": RAISES}))
    (root / "core/part.py").write_bytes(CRASHES)  # jetzt liegt es an etwas anderem als dem Import
    assert guard.reset(backups(root)) == []
    assert (root / "core/part.py").read_bytes() == CRASHES


def test_interrupted_import_goes_back(root, monkeypatch):
    """Strom weg mitten im Schreiben: Das Protokoll liegt schon, der nächste Fehlstart nimmt alles zurück."""
    real = guard.write_atomic

    def dies(target, data):
        if target == root / "main.py":
            raise KeyboardInterrupt
        real(target, data)
    monkeypatch.setattr(guard, "write_atomic", dies)
    with pytest.raises(KeyboardInterrupt):
        put(root, {"core/part.py": RAISES, "main.py": MAIN + b"#"})
    monkeypatch.undo()
    assert (root / "core/part.py").read_bytes() == RAISES
    assert guard.reset(backups(root)) == ["Paket"]
    assert (root / "core/part.py").read_bytes() == GOOD


class Process:
    def __init__(self, code=None):
        self.code, self.killed = code, False

    def poll(self):
        return self.code

    def kill(self):
        self.killed = True

    def wait(self):
        pass


def test_hanging_start_is_ended_but_old_versions_are_left_alone(tmp_path):
    guard.arm(tmp_path, "x")
    unaware = Process()
    assert guard.watch(unaware, tmp_path, polls=2, pause=0) == ""  # Stand ohne Startprüfung: läuft einfach
    assert not unaware.killed and guard.probe(tmp_path) == {}
    guard.arm(tmp_path, "x")
    guard._save_probe(tmp_path, {**guard.probe(tmp_path), "attempts": 1})
    hanging = Process()
    assert guard.watch(hanging, tmp_path, polls=2, pause=0) and hanging.killed


def test_import_during_the_probe_waits_for_its_own_start(tmp_path, monkeypatch):
    monkeypatch.setattr(guard.atexit, "register", lambda _call: None)
    guard.arm(tmp_path, "eins")
    guard.begin(tmp_path)
    guard.arm(tmp_path, "zwei")
    guard.started()
    assert guard.probe(tmp_path) == {"records": ["zwei"], "attempts": 0, "error": ""}


def test_second_start_does_not_count(tmp_path, monkeypatch):
    monkeypatch.setattr(guard, "_already_starting", lambda: True)
    guard.arm(tmp_path, "x")
    guard.begin(tmp_path)
    assert guard.probe(tmp_path)["attempts"] == 0


def test_backups_on_probe_are_kept(root):
    for number in range(4):
        put(root, {"core/part.py": b"NAME = %d\n" % number}, f"p{number}")
    pi.clear_backups(backups(root), keep=1)
    assert len(pi.records(backups(root))) == 4
    (backups(root) / guard.PROBE_FILE).unlink()
    pi.clear_backups(backups(root), keep=1)
    assert len(pi.records(backups(root))) == 1


def test_names_match_popwin():
    """start_guard benutzt absichtlich nichts aus PopWin; die Kopien der Namen müssen trotzdem stimmen."""
    from core.paths import PACKAGE_BACKUPS
    source = (Path(guard.__file__).resolve().parent.parent / "main.py").read_text(encoding="utf-8")
    assert guard.BACKUPS == PACKAGE_BACKUPS
    assert f'_MUTEX_NAME = "{guard.APP_MUTEX}"' in source
    assert source.index("start_guard.begin()") < source.index("from core.dev")


# --- Ältere Dateien ------------------------------------------------------------------------
def test_older_files_are_marked(root):
    put(root, {"core/part.py": NEWER}, "neu")
    states = pi.older_states(backups(root), root)
    old = package({"core/part.py": GOOD, "main.py": MAIN + b"# neu\n"}, {"main.py": MAIN}, "alt")
    changes = {change.path: (change.kind, change.older) for change in pi.plan(old, root, older=states)}
    assert changes == {"core/part.py": ("local", True), "main.py": ("update", False)}
    first = package({"core/part.py": GOOD}, {}, "alt", version=1)
    assert [(c.kind, c.older) for c in pi.plan(first, root, older=states)] == [("local", True)]
    on_purpose = package({"core/part.py": GOOD}, {"core/part.py": NEWER}, "zurück")
    assert [(c.kind, c.older) for c in pi.plan(on_purpose, root, older=states)] == [("update", False)]


def test_own_change_is_not_older(root):
    put(root, {"core/part.py": NEWER})
    (root / "core/part.py").write_bytes(b"NAME = 'meins'\n")
    pack = package({"core/part.py": b"NAME = 'ganz neu'\n"}, {"core/part.py": NEWER})
    assert [(c.kind, c.older) for c in pi.plan(pack, root, older=pi.older_states(backups(root), root))] == [("local", False)]


def test_undone_import_leaves_nothing_older(root):
    pi.undo(put(root, {"core/part.py": NEWER}))
    assert pi.older_states(backups(root), root) == {}


def test_older_within_the_queue():
    newer = package({"core/part.py": NEWER}, {"core/part.py": GOOD})
    assert pi.older_after({}, newer, set()) == {"core/part.py": {digest(GOOD)}}
    assert pi.older_after({}, newer, {"core/part.py"}) == {}


def test_dialog_and_hint(root, monkeypatch):
    app = harness.app()
    from ui import package_dialog
    monkeypatch.setattr(package_dialog, "PACKAGE_BACKUPS", backups(root))
    monkeypatch.setattr(pi, "target_root", lambda: root)
    put(root, {"core/part.py": NEWER}, "neu")
    ctx = harness.FakeCtx()
    dialog = package_dialog.PackageDialog(ctx, package({"core/part.py": GOOD, "core/x.py": b""}, {}, "alt"))
    texts = [label.text() for label in dialog.findChildren(package_dialog.QLabel)]
    assert "älter als deine Datei" in texts and any(text.startswith("1 Dateien in diesem Paket") for text in texts)
    assert not dialog.go.isEnabled()  # erst entscheiden
    package_dialog.show_reset_hint(ctx, {"names": ["alt"], "error": "RuntimeError: x", "saved": str(root)})
    app.processEvents()
    assert ctx._reset_hint.isVisible() and "alt" in ctx._reset_hint.detail.text()
    ctx._reset_hint.hide()
