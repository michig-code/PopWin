"""Ordner in der Taskbar: mehrere Apps unter einem Chip oder Ordner-Icon, zuklappbar. Die Apps laufen weiter.

Ein Ordner ist ein Eintrag in `taskbar.folders`:
    {"id", "name", "label": "name"|"symbol"|"count"|"none", "symbol", "color", "look": "chip"|"icon",
     "members": [Taskbar-Schlüssel], "collapsed": bool, "screen": Monitor (nur bei Ordnern je Monitor)}
Hier steht nur die reine Logik; Knöpfe und Menüs sitzen in ui/taskbar.py."""
from __future__ import annotations

import uuid

FOLDER_PREFIX = "folder:"
LABELS = ("name", "symbol", "count", "none")
LOOKS = ("chip", "icon")
COLORS = ("#5B8DEF", "#E5484D", "#30A46C", "#F5A524", "#8E4EC6", "#12A594", "#E54666", "#6E6E73")
SYMBOLS = ("★", "♥", "♪", "⚡", "☕", "✎", "⚙", "☁", "✉", "♟", "⌂", "●")


def folder_key(folder: dict) -> str:
    return FOLDER_PREFIX + str(folder.get("id", ""))


def new_folder(members: list[str], name: str = "", screen: str = "", existing: list[dict] | None = None) -> dict:
    """Neuer Ordner; Farbe der Reihe nach, damit nebeneinander liegende Ordner unterscheidbar bleiben."""
    used = len(existing or [])
    return {"id": uuid.uuid4().hex[:8], "name": name or "Ordner", "label": "name", "symbol": "★",
            "color": COLORS[used % len(COLORS)], "look": "chip", "members": list(dict.fromkeys(members)),
            "collapsed": True, "screen": screen}


def visible_folders(folders: list[dict], screen: str, per_monitor: bool) -> list[dict]:
    """Ordner dieser Taskbar: alle, oder bei Ordnern je Monitor nur die hier angelegten."""
    if not per_monitor:
        return list(folders)
    return [folder for folder in folders if folder.get("screen", "") in ("", screen)]


def folder_of(key: str, folders: list[dict]) -> dict | None:
    return next((folder for folder in folders if key in folder.get("members", [])), None)


def fold(keys: list[str], folders: list[dict]) -> list[str]:
    """Reihenfolge mit Ordnern: Jeder Ordner steht an der Stelle seines ersten vorhandenen Mitglieds, seine übrigen
    Mitglieder rücken direkt dahinter. Ordner ohne vorhandenes Mitglied fehlen."""
    present = set(keys)
    result: list[str] = []
    placed: set[str] = set()
    for key in keys:
        if key in placed:
            continue
        folder = folder_of(key, folders)
        if folder is None:
            result.append(key)
            placed.add(key)
            continue
        result.append(folder_key(folder))
        members = [k for k in keys if k in folder["members"] and k in present]  # in der Taskbar-Reihenfolge
        result += members
        placed.update(members)
    return result


def add_members(folders: list[dict], folder_id: str, keys: list[str]) -> list[dict]:
    """Apps in einen Ordner; vorher stecken sie in keinem anderen (eine App gehört zu höchstens einem Ordner)."""
    others = [f for f in folders if f["id"] != folder_id]
    cleaned = {f["id"]: f for f in remove_members(others, keys)}
    result = []
    for folder in folders:
        if folder["id"] == folder_id:
            result.append(dict(folder, members=list(dict.fromkeys(folder["members"] + list(keys)))))
        elif folder["id"] in cleaned:
            result.append(cleaned[folder["id"]])
    return result


def remove_members(folders: list[dict], keys: list[str]) -> list[dict]:
    """Apps aus ihren Ordnern nehmen; ein Ordner mit weniger als einer App verschwindet."""
    result = []
    for folder in folders:
        folder = dict(folder, members=[k for k in folder.get("members", []) if k not in keys])
        if folder["members"]:
            result.append(folder)
    return result


def group(folders: list[dict], keys: list[str], screen: str = "") -> tuple[list[dict], str]:
    """Mehrere Apps (oder App auf App gezogen) zu einem Ordner: Steckt eine schon in einem Ordner, kommen die
    anderen dazu, sonst entsteht ein neuer. Liefert (Ordner, Kennung des Zielordners)."""
    target = next((folder_of(key, folders) for key in keys if folder_of(key, folders)), None)
    if target is not None:
        return add_members(folders, target["id"], keys), target["id"]
    cleaned = remove_members(folders, keys)
    folder = new_folder(keys, screen=screen, existing=cleaned)
    return cleaned + [folder], folder["id"]


def update(folders: list[dict], folder_id: str, **changes) -> list[dict]:
    return [dict(folder, **changes) if folder["id"] == folder_id else folder for folder in folders]


def dissolve(folders: list[dict], folder_id: str) -> list[dict]:
    return [folder for folder in folders if folder["id"] != folder_id]


def caption(folder: dict, present: int) -> str:
    """Was auf dem Ordner steht: Name, Symbol, die Zahl der Apps darin oder nichts."""
    label = folder.get("label", "name")
    if label == "symbol":
        return folder.get("symbol") or "★"
    if label == "count":
        return str(present)
    if label == "none":
        return ""
    return folder.get("name", "")


def badge_sum(counts: list[int]) -> int:
    return sum(max(0, count) for count in counts)
