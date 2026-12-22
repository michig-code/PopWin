"""Paket-Import: Reihenfolge, Warnung vor älteren Paketen und die Prüfung, ob PopWin danach noch zusammenpasst."""
from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nova_harness as harness  # noqa: E402  (stellt Windows-Teile als Attrappen bereit)

from core import package_check, package_import as pi  # noqa: E402

BASE = {"main.py": b"from core.tools import Clip\n", "core/tools.py": b"class Clip: pass\n"}
NEW = {"main.py": b"from core.clip import Clip\n", "core/tools.py": b"OTHER = 1\n", "core/clip.py": b"class Clip: pass\n"}
OLD = {"main.py": b"from core.tools import Clip  # Nova\n"}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def package(name: str, files: dict[str, bytes], known: dict[str, list[bytes]] | None = None) -> pi.Package:
    entries = [{"path": path, "sha256": digest(data), "size": len(data),
                "base_sha256": digest(BASE[path]) if path in BASE else None,
                "known_sha256": [digest(one) for one in (known or {}).get(path, [])]} for path, data in files.items()]
    return pi.Package(Path(f"{name}.popwinpkg"), {"version": 2, "name": name, "files": entries}, dict(files), signer="x")


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "popwin"
    for path, data in BASE.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_bytes(data)
    return folder


@pytest.fixture
def pair():
    return package("neu", NEW, {"main.py": [OLD["main.py"]]}), package("alt", OLD)


def test_newer_package_comes_last(pair):
    new, old = pair
    assert [p.name for p in pi.chain_order([new, old])] == ["alt", "neu"]
    assert [p.name for p in pi.chain_order([old, new])] == ["alt", "neu"]


def test_old_package_over_new_one_is_found(root, pair):
    new, old = pair
    pending = pi.after(pi.plan(new, root), set(), {})
    assert package_check.new_problems(root, pending) == []
    pending = pi.after(pi.plan(old, root, pending), set(), pending)
    assert package_check.new_problems(root, pending) == [("main.py", "Clip", "core.tools")]


def test_only_new_problems_count(root):
    (root / "core/broken.py").write_bytes(b"from core.missing import x\nfrom core.tools import Nope\n")
    assert package_check.new_problems(root, {"core/tools.py": b"class Clip: pass\nY = 1\n"}) == []


@pytest.mark.parametrize("pending, problem", [
    ({"main.py": b"def (:\n"}, ("main.py", "", "")),
    ({"core/tools.py": None}, ("main.py", "", "core.tools")),
    ({"core/user.py": b"from .tools import Gone\n"}, ("core/user.py", "Gone", "core.tools")),
])
def test_syntax_deleted_and_relative(root, pending, problem):
    assert package_check.new_problems(root, pending) == [problem]


@pytest.mark.parametrize("source", [
    b"try:\n    from json import Clip\nexcept ImportError:\n    Clip = None\n",
    b"def __getattr__(name): return 1\n",
    b"from os.path import *\n",
    b"def load():\n    global Clip\n    Clip = 1\n",
    b"Clip: int = 1\n", b"for Clip in (1,): pass\n",
])
def test_no_false_alarm(root, source):
    assert package_check.new_problems(root, {"core/tools.py": source}) == []


def test_inside_the_exe_the_rest_is_built_in(tmp_path):
    overlay = tmp_path / "overlay"
    overlay.mkdir()
    fine = {"ui/x.py": b"from core.paths import ROOT\nfrom core import i18n\n"}
    assert package_check.new_problems(overlay, fine, frozen=True) == []
    assert package_check.new_problems(overlay, {"ui/x.py": b"import core.gibtsnicht\n"}, frozen=True)


def test_older_package_is_recognised_after_the_import(root, tmp_path, pair):
    new, old = pair
    backups = tmp_path / "backups"
    assert pi.superseded_by(old, backups, root) == ""
    record = pi.apply(new, pi.plan(new, root), set(), root, backups)
    assert pi.superseded_by(old, backups, root) == "neu"
    assert pi.superseded_by(new, backups, root) == ""
    pi.undo(record)
    assert pi.superseded_by(old, backups, root) == ""


def test_dialog_stops_before_writing(root, tmp_path, pair, monkeypatch):
    harness.app()
    from ui import package_dialog
    new, old = pair
    monkeypatch.setattr(package_dialog, "PACKAGE_BACKUPS", tmp_path / "backups")
    monkeypatch.setattr(pi, "target_root", lambda: root)
    pi.apply(new, pi.plan(new, root), set(), root, tmp_path / "backups")
    dialog = package_dialog.PackageDialog(harness.FakeCtx(), old)
    assert any("„neu“" in label.text() for label in dialog.findChildren(package_dialog.QLabel))
    dialog.decisions[(str(old.source), "main.py")] = package_dialog.TAKE
    asked = []
    monkeypatch.setattr(package_dialog.QMessageBox, "exec", lambda box: asked.append(box.informativeText()))
    dialog._import(restart=False)
    assert "main.py: core.tools / Clip" in asked[0]
    assert (root / "main.py").read_bytes() == NEW["main.py"]


def test_popwin_itself_fits_together():
    """Jeder Import zwischen PopWin-Teilen im Repo muss aufgehen; so fällt eine vergessene Zeile sofort auf."""
    folder = Path(__file__).resolve().parent.parent
    state = package_check._State(folder, {}, {}, lambda _module: False)
    problems = package_check._problems(state, state.files())
    assert problems <= {("core/native.py", "popwin_native", "core")}  # der Rust-Kern ist wahlweise da


def test_lite_starts_its_parts():
    code = ("import sys; sys.path[:0] = ['tests', '.']; import nova_harness; nova_harness.app(); import popwin_lite as l; "
            "assert not l._Off(); assert l.LitePopWinApp")
    folder = Path(__file__).resolve().parent.parent
    result = subprocess.run([sys.executable, "-c", code], cwd=folder, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
