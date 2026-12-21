"""Spielt das neue Nova-Panel ohne Netz durch und speichert Bildschirmfotos nach %TEMP%/nova-shots.

    python tests/nova_ui_check.py            # alle Looks
    python tests/nova_ui_check.py dark       # nur einer: dark, light, neon, sakura, ...

Die Signale von ctx.nova werden von Hand ausgelöst (Antwort, Aufgabenliste, Schritte, Diff, Freigabe, Grenze, Pause),
danach kommt jeder Bereich der Seitenleiste einmal dran. Läuft offscreen unter Linux (mit Attrappen) und unter Windows.
"""
from __future__ import annotations

import os
import sys
import tempfile
import types
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.nova_harness import make_ctx  # noqa: E402

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402

SHOTS = Path(tempfile.gettempdir()) / "nova-shots"
LOOKS = ("dark", "light", "neon", "sakura")
ANSWER = ("Klar! Ich räume den Ordner **Downloads** auf:\n\n- Bilder nach `Bilder`\n- PDFs nach `Dokumente`\n\n"
          "Das dauert nur einen Moment.")


def wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def use_look(ctx, look: str) -> None:
    """dark/light: PopWin-Theme, sonst ein Classic-Theme von Nova."""
    if look in ("dark", "light"):
        ctx.config.set("nova.look", "popwin")
        ctx.theme.mode = look
    else:
        ctx.config.set("nova.look", look)
        ctx.theme.mode = "dark"
    ctx.theme.changed.emit()
    wait(50)


def shoot(panel, name: str) -> Path:
    wait(450)
    target = SHOTS / f"panel-{name}.png"
    panel.grab().save(str(target))
    return target


def scenario(ctx, look: str) -> list[Path]:
    """Ein Durchlauf: Chat mit allen Karten, Pause, STOPP, Key-Karte und jeder Bereich der Seitenleiste."""
    nova, panel = ctx.nova, ctx.nova_panel
    shots = []
    nova.new_chat()
    use_look(ctx, look)
    panel.show_page("chat")
    wait(700)
    shots.append(shoot(panel, f"{look}-greeting"))

    work = Path(tempfile.mkdtemp(prefix="nova-ui-"))
    notes = work / "notizen.txt"
    notes.write_text("Einkaufen\nMilch\nBrot\nKäse\n", encoding="utf-8")

    nova.live = types.SimpleNamespace(level=0.0)  # nova.busy ist dann wahr, ohne dass etwas ans Netz geht
    nova.busy_changed.emit(True)
    nova.user_message.emit("Räum bitte meinen Downloads-Ordner auf und schreib Butter auf die Einkaufsliste.")
    wait(200)
    for start in range(0, len(ANSWER), 24):
        nova.text.emit(ANSWER[start:start + 24])
        wait(15)
    nova.tasks_changed.emit({"title": "Ordner aufräumen", "items": [
        {"text": "Ordner ansehen", "state": "erledigt", "note": ""},
        {"text": "Dateien sortieren", "state": "laeuft", "note": ""},
        {"text": "Ergebnis prüfen", "state": "offen", "note": ""}]})
    nova.step.emit({"id": "s1", "name": "list_dir", "icon": "📂", "card": "Liest C:\\Users\\Michi\\Downloads",
                    "detail": "", "state": "ok", "result": "42 Einträge", "args": {"path": "C:\\Users\\Michi\\Downloads"}})
    nova.step.emit({"id": "s2", "name": "move_file", "icon": "📦", "card": "Verschiebt 12 Bilder", "detail": "",
                    "state": "laeuft", "result": "", "args": {}})
    change = nova.journal.propose(str(notes), "Einkaufen\nMilch\nBrot\nButter\nKäse\n", "t1")
    nova.journal.apply(change)
    nova.change.emit({"step": "s3", "change": change.id, "asked": False})
    wait(300)
    shots.append(shoot(panel, f"{look}-work"))

    nova.step.emit({"id": "s2", "state": "ok", "result": "12 verschoben"})
    asked = nova.journal.propose(str(notes), "Einkaufen\nMilch\nBrot\nButter\nKäse\nÄpfel\n", "t1")
    nova.approval.emit({"number": 1, "step": "s4", "name": "edit_file", "icon": "✏", "card": "Bearbeitet",
                        "detail": str(notes), "dangerous": False, "for_chat": True, "change": asked.id})
    nova.limit.emit({"number": 2, "steps": 40, "cost": 0.12})
    nova.paused.emit("Du hast die Maus bewegt")
    wait(300)
    panel.chat.stick()
    shots.append(shoot(panel, f"{look}-ask"))

    nova.finished.emit({"stopped": True, "error": "", "answer": ""})
    nova.resumed.emit()
    nova.live = None
    nova.busy_changed.emit(False)
    nova.failed.emit("Der API-Key ist ungültig. Prüf ihn unter Einstellungen → KI & Modelle.")
    panel.chat.stick()
    shots.append(shoot(panel, f"{look}-stopped"))
    panel.key_card.hide()

    voice = getattr(nova, "voice", None)
    if voice is not None and hasattr(voice, "ptt_partial"):  # Taste halten: das Gesagte wächst im Eingabefeld
        voice.ptt_state.emit(True)
        voice.ptt_partial.emit("Wie wird das Wetter morgen in")
        shots.append(shoot(panel, f"{look}-listen"))
        voice.ptt_state.emit(False)
        panel.composer.clear()
    nova.point.emit(200, 200, "Hier")  # Hinzeigen: die kleine Kugel startet am großen Orb
    wait(300)
    if panel.pointer is not None:
        panel.pointer.cancel()

    ctx.config.set("nova.artifacts_tab", True)
    for key in ("history", "memory", "tools", "personas", "artifacts"):
        panel.show_page(key)
        shots.append(shoot(panel, f"{look}-{key}"))
    ctx.config.set("nova.artifacts_tab", False)
    panel.show_page("chat")
    return shots


def main() -> int:
    SHOTS.mkdir(parents=True, exist_ok=True)
    ctx = make_ctx(panel=True)
    ctx.config.set("nova.reserve_space", False)  # unter Windows nie Bildschirmplatz reservieren
    ctx.nova.log.add("user", "Hallo Nova!")
    ctx.nova.log.add("nova", "Hallo! Was kann ich für dich tun?")
    panel = ctx.nova_panel
    panel.reveal()
    wait(900)
    looks = [name for name in sys.argv[1:] if name] or list(LOOKS)
    for look in looks:
        for path in scenario(ctx, look):
            print(path)
    panel.hide()
    return 0


if __name__ == "__main__":
    sys.exit(main())
