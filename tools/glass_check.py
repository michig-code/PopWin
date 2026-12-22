"""Prüft unter Windows, ob das Liquid Glass bewegte Hintergründe live brechen kann und was es kostet.

    python tools/glass_check.py [Sekunden]

Zeigt für ein paar Sekunden eigene Leisten und ein Fenster aus Glas auf jedem Bildschirm und schreibt danach Zahlen.
PopWin selbst und seine Einstellungen bleiben unberührt."""
from __future__ import annotations

import collections
import logging
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402
from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget  # noqa: E402

from core import desktop_capture, glass_gl, win_api  # noqa: E402
from ui import glass, glass_live  # noqa: E402

times: dict[str, list[float]] = collections.defaultdict(list)


def timed(owner, name: str) -> None:
    original = getattr(owner, name)

    def wrapper(*arguments, **options):
        begun = time.perf_counter()
        try:
            return original(*arguments, **options)
        finally:
            times[f"{owner.__name__}.{name}"].append((time.perf_counter() - begun) * 1000)
    setattr(owner, name, wrapper)


def window(ctx, screen, kind: str, rect) -> QWidget:
    flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus
    outer = QWidget(None, flags | Qt.WindowType.NoDropShadowWindowHint)
    outer.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    outer.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    surface = QWidget(outer, objectName=kind)
    box = QVBoxLayout(outer)
    box.setContentsMargins(0, 0, 0, 0)
    box.addWidget(surface)
    row = QHBoxLayout(surface) if kind == "Bar" else QVBoxLayout(surface)
    for number in range(10 if kind == "Bar" else 6):
        button = QPushButton(f"Knopf {number}", objectName="Secondary")
        button.setStyleSheet("background: transparent; border: none; color: white; padding: 10px;")
        row.addWidget(button)
        row.addWidget(QLabel("Text", styleSheet="color: white;"))
    outer.setGeometry(rect)
    outer.show()
    outer.glass = glass.GlassLayer(ctx, outer, surface)
    return outer


def compare(capture) -> str:
    """Stimmt der ausgelesene Hintergrund mit dem überein, was auf einem Bildschirm zu sehen ist?"""
    results = []
    for screen in QGuiApplication.screens():
        geo = screen.geometry()
        shot = screen.grabWindow(0).toImage().convertToFormat(QImage.Format.Format_RGB32)
        seen = np.frombuffer(shot.constBits(), np.uint8).reshape(shot.height(), shot.width(), 4)[::4, ::4, :3].astype(int)
        capture.advance()
        read = capture.read(geo.x(), geo.y(), shot.width(), shot.height(), "vergleich")[::4, ::4, :3].astype(int)
        near = (np.abs(seen - read).max(2) < 24).mean()
        results.append(f"{shot.width()}x{shot.height()}: {near:.0%} gleich, schwarz {(read.max(2) == 0).mean():.0%}")
    return "; ".join(results)


def fast_like_qt(window: QWidget) -> str:
    """Zeigt der schnelle Weg dasselbe wie ein ganz normales Neuzeichnen? Verglichen wird, was wirklich im Fenster steht."""
    def pixels():
        image = window.backingStore().paintDevice().copy().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        return np.frombuffer(image.constBits(), np.uint8).astype(int)
    layer = window.glass
    if layer.live is None:
        return "nicht live"
    if not layer._show_fast():
        return "schneller Weg nicht möglich"
    fast = pixels()
    window.repaint()
    off = np.abs(fast - pixels())
    return f"Abweichung im Mittel {off.mean():.3f}, höchstens {off.max()}, leer {(fast == 0).mean():.0%}"


def program_behind(app) -> str:
    """Stellt ein Programm nach, das wie ein Spiel einen Bildschirm füllt und die Farbe wechselt, und liest es aus.
    Dunkle Farben und nur alle 1,5 Sekunden ein Wechsel: Schnelles Blinken über den ganzen Bildschirm kann Anfälle auslösen."""
    code = ("import sys,time\nfrom PySide6.QtWidgets import QApplication,QWidget\nfrom PySide6.QtCore import QTimer\n"
            "a=QApplication([]); s=a.screens()[-1]; w=QWidget(); w.setWindowTitle('glass_check'); w.setGeometry(s.geometry()); n=[0]\n"
            "def f(): n[0]+=1; w.setStyleSheet('background:'+('#6a1c1c' if n[0]%2 else '#1c1c6a'))\n"
            "t=QTimer(); t.timeout.connect(f); t.start(1500); w.showFullScreen(); QTimer.singleShot(9000,a.quit); a.exec()")
    process = subprocess.Popen([sys.executable, "-c", code])
    config = SimpleNamespace(get=lambda key: {"performance.level": "balanced"}.get(key))
    screen = QGuiApplication.screens()[-1]
    geo, bar, colors = screen.geometry(), None, []
    began = time.perf_counter()
    first = None
    while time.perf_counter() - began < 8:
        app.processEvents()
        time.sleep(0.02)
        passed = time.perf_counter() - began
        if bar is None and passed > 2.5:
            bar = window(SimpleNamespace(theme=SimpleNamespace(mode="dark"), config=config), screen, "Bar", geo.adjusted(6, geo.height() - 160, -6, -90))
            bar.raise_()
            shown = time.perf_counter()
        if bar is not None and bar.glass.live is not None:
            color = bar.glass.live.image.pixelColor(bar.glass.live.spots[None].center().x() // 2 * 2, 40)
            strong = "rot" if color.red() > color.blue() + 15 else "blau" if color.blue() > color.red() + 15 else "Desktop"
            if strong != "Desktop" and first is None:
                first = (time.perf_counter() - shown) * 1000
            if not colors or colors[-1] != strong:
                colors.append(strong)
    if bar is not None:
        bar.glass.remove()
        bar.close()
    process.terminate()
    return f"Farben im Glas nacheinander: {colors}; Spiel zu sehen nach {first and round(first)} ms"


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 8
    app = QApplication(sys.argv[:1])
    hwnd, corner = win_api.desktop_backdrop()
    print("Desktop-Fenster", win_api.class_name(hwnd), corner, flush=True)
    graphics = desktop_capture.Graphics()
    capture = desktop_capture.WindowCapture(graphics, hwnd, corner)
    end, got = time.perf_counter() + 2, 0
    while time.perf_counter() < end:
        got += capture.advance()
        time.sleep(0.005)
    print(f"Aufnahme läuft, {got / 2:.0f} neue Bilder/s, Größe {capture.size.width}x{capture.size.height}", flush=True)
    print("Vergleich mit dem Bildschirm (Fenster darüber zählen als ungleich):", compare(capture), flush=True)
    capture.close()
    graphics.close()
    behind = program_behind(app)
    print("Programm hinter dem Glas:", behind, flush=True)
    for owner, name in ((desktop_capture.WindowCapture, "advance"), (desktop_capture.WindowCapture, "read"),
                        (glass_gl.GlassRenderer, "render"), (glass_live.LiveGlass, "_serve"), (glass_live.LiveGlass, "_deliver"),
                        (win_api, "stacked_windows"), (win_api, "foreground_is_fullscreen")):
        timed(owner, name)
    config = SimpleNamespace(get=lambda key: {"performance.level": "balanced"}.get(key))
    ctx, shown = SimpleNamespace(theme=SimpleNamespace(mode="dark"), config=config), []
    for screen in QGuiApplication.screens():
        geo = screen.geometry()
        shown.append(window(ctx, screen, "Bar", geo.adjusted(6, geo.height() - 160, -6, -90)))
        shown.append(window(ctx, screen, "Panel", geo.adjusted(300, 200, 700 - geo.width(), 700 - geo.height())))
    live, counted = glass_live.LiveGlass.get(), collections.Counter()
    original = live.painted

    def painted(layer, milliseconds):
        counted[layer] += 1
        times["malen " + layer.surface.objectName()].append(milliseconds)
        original(layer, milliseconds)
    live.painted = painted
    marks = {}

    def start():
        times.clear()
        counted.clear()
        marks.update(cpu=time.process_time(), main=time.thread_time(), wall=time.perf_counter())

    def finish():
        passed = time.perf_counter() - marks["wall"]
        print(f"kaputt: {live.broken}; {len(shown)} Fenster, je {[round(n / passed, 1) for n in counted.values()]} Bilder/s; "
              f"Abstand {live.pause() * 1000:.0f} ms; CPU {100 * (time.process_time() - marks['cpu']) / passed:.0f} % eines Kerns, "
              f"davon Hauptfaden {100 * (time.thread_time() - marks['main']) / passed:.0f} %")
        print("schnell gegen Qt:", "; ".join(fast_like_qt(each) for each in shown))
        print("verdeckt:", [(state.buried, [window.rect for window in state.covers]) for state in live._states.values()])
        for name, values in sorted(times.items()):
            print(f"  {name}: {len(values)}x, Mittel {np.mean(values):.2f} ms, 95 % unter {np.percentile(values, 95):.2f} ms, max {max(values):.2f} ms")
        app.quit()
    QTimer.singleShot(2000, start)
    QTimer.singleShot(int(2000 + seconds * 1000), finish)
    app.exec()
    live.stop()
    print("sauber beendet", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
