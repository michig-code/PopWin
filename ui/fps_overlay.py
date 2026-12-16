"""FPS- und Leistungs-Overlay: ein kleines Feld in einer Ecke über dem Spiel mit FPS, 1 % Low, Frametime, CPU, GPU und RAM.

Das Fenster nimmt nie den Fokus und lässt jeden Klick durch (wie die Markierung am Live-Bild), sonst fiele ein Spiel aus
dem Vollbild. Es liegt „immer oben“ und wird in seinem Takt erneut nach oben gelegt, falls ein Spiel sich vordrängt.
Der Vollbild-Wächter zählt PopWin-Fenster nicht mit, das Overlay ändert also nichts daran, ob ein Spiel als Vollbild gilt.

Gemessen wird nur, solange ein Spiel vorne ist (Vollbild-Fenster, siehe core/fullscreen.py), oder auf Wunsch immer die
App vorne. FPS liefert core/fps_monitor.py (PresentMon); CPU, GPU und RAM kommen aus dem Systemstatus, der ohnehin läuft.
Temperaturen zeigt das Overlay nicht: PopWin hat dafür keine Quelle."""
from __future__ import annotations

import logging
import threading

import shiboken6
from PySide6.QtCore import QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from core import fps_monitor, i18n, win_api
from core.monitor_manager import native_rect
from ui.base import ForegroundWatch

log = logging.getLogger(__name__)

VALUES = {"fps": "FPS", "low": "1 % Low", "frametime": "Frametime", "cpu": "CPU", "gpu": "GPU", "ram": "RAM"}
CORNERS = {"top_left": "Oben links", "top_right": "Oben rechts", "bottom_left": "Unten links",
           "bottom_right": "Unten rechts"}
WHEN = {"game": "Nur, solange ein Spiel vorne ist", "always": "Immer (misst die App vorne)"}
MARGIN = 12
REFRESH_MS = 500  # Werte neu zeichnen
FOLLOW_MS = 2000  # zur Sicherheit nachsehen, was vorne ist, und das Overlay wieder nach oben legen
PROBLEMS = {"missing": "FPS: PresentMon fehlt", "no_rights": "FPS: Freigabe fehlt", "error": "FPS: nicht messbar"}


def format_values(values: dict, wanted: dict) -> list[tuple[str, str]]:
    """(Name, Wert) je gewünschter Zeile. Fehlt ein Wert, steht „–“; FPS-Probleme stehen als eigene Zeile da."""
    rows: list[tuple[str, str]] = []
    state = values.get("state", "")
    fps_rows = [key for key in ("fps", "low", "frametime") if wanted.get(key, True)]
    if fps_rows and state in PROBLEMS:
        rows.append((i18n.translate(PROBLEMS[state]), ""))
        fps_rows = []
    for key in fps_rows:
        value = values.get(key)
        if value is None:
            text = "–"
        elif key == "frametime":
            text = f"{value:.1f} ms".replace(".", ",")
        else:
            text = f"{value:.0f}"
        rows.append((VALUES[key], text))
    for key in ("cpu", "gpu", "ram"):
        if wanted.get(key, True):
            value = values.get(key)
            rows.append((VALUES[key], "–" if value is None else f"{value:.0f} %"))
    return rows


class FpsOverlayWindow(QWidget):
    """Das Feld selbst: zeichnet nur, nimmt weder Fokus noch Klicks."""

    def __init__(self, ctx):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.NoDropShadowWindowHint | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.ctx = ctx
        self.rows: list[tuple[str, str]] = []
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setWindowTitle("PopWin FPS")

    def _font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(max(8, round(13 * int(self.ctx.config.get("fps_overlay.size", 100) or 100) / 100)))
        font.setBold(True)
        return font

    def set_rows(self, rows: list[tuple[str, str]]) -> None:
        if rows == self.rows:
            return
        self.rows = rows
        metrics = QFontMetrics(self._font())
        pad = metrics.height() // 2
        names = max((metrics.horizontalAdvance(name) for name, _value in rows), default=0)
        values = max((metrics.horizontalAdvance(value) for _name, value in rows), default=0)
        width = names + values + pad * (3 if values else 2)
        height = metrics.height() * max(1, len(rows)) + pad
        if (width, height) != (self.width(), self.height()):
            self.setFixedSize(width, height)
            self.place()
        self.update()

    def place(self, monitor: tuple | None = None) -> None:
        if monitor is not None:
            self._monitor = monitor
        screen = next((s for s in QGuiApplication.screens() if native_rect(s) == getattr(self, "_monitor", None)),
                      QGuiApplication.primaryScreen())
        if screen is None:
            return
        area = screen.geometry()  # ganzer Bildschirm: Das Spiel liegt über den Leisten
        corner = str(self.ctx.config.get("fps_overlay.corner", "top_left") or "top_left")
        x = area.right() - self.width() - MARGIN + 1 if corner.endswith("right") else area.left() + MARGIN
        y = area.bottom() - self.height() - MARGIN + 1 if corner.startswith("bottom") else area.top() + MARGIN
        if (x, y) != (self.x(), self.y()):
            self.move(x, y)

    def keep_on_top(self) -> None:
        """Stile jedes Mal prüfen: Qt nimmt sie beim Ein- und Ausblenden teils weg."""
        try:
            hwnd = int(self.winId())
            win_api.set_click_through(hwnd, True)
            win_api.set_no_activate(hwnd, True)
            win_api.set_zorder(hwnd, win_api.HWND_TOPMOST)
        except Exception as exc:  # noqa: BLE001 - nur Kosmetik
            log.debug("FPS-Overlay nicht nach oben gelegt: %s", exc)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        opacity = max(0, min(100, int(self.ctx.config.get("fps_overlay.opacity", 70) or 0)))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, round(255 * opacity / 100)))
        painter.drawRoundedRect(QRectF(self.rect()), 6, 6)
        font = self._font()
        painter.setFont(font)
        metrics = QFontMetrics(font)
        pad = metrics.height() // 2
        line = metrics.height()
        for index, (name, value) in enumerate(self.rows):
            row = QRectF(pad, pad / 2 + index * line, self.width() - 2 * pad, line)
            painter.setPen(QColor(200, 200, 200))
            painter.drawText(row, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
            painter.setPen(QColor(255, 255, 255))
            painter.drawText(row, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, value)
        painter.end()


class FpsOverlay(QObject):
    """Steuert Overlay und Messung: wann es erscheint, auf welchem Bildschirm, für welchen Prozess."""
    granted = Signal(object)  # Exit-Code von net.exe oder None, aus dem Freigabe-Thread
    downloaded = Signal(str)  # leer = geklappt, sonst der Fehler

    def __init__(self, ctx):
        super().__init__(ctx)
        self.ctx = ctx
        self.monitor = fps_monitor.FpsMonitor()
        self.window: FpsOverlayWindow | None = None
        self._target = 0
        self._status: dict = {}
        self._busy = False  # Laden oder Freigabe läuft
        self._refresh = QTimer(self, interval=REFRESH_MS)
        self._refresh.timeout.connect(self._paint)
        self._follow_timer = QTimer(self, interval=FOLLOW_MS)
        self._follow_timer.timeout.connect(self.follow)
        self.granted.connect(self._granted)
        self.downloaded.connect(self._downloaded)

    def start(self) -> None:
        self.ctx.config.changed.connect(self._on_config)
        self.ctx.status.updated.connect(self._on_status)
        ForegroundWatch.get().changed.connect(lambda _hwnd: self.follow())
        self.ctx.fullscreen.changed.connect(lambda _monitor, _on: self.follow())
        self.ctx.fullscreen.game_focused.connect(lambda _monitor: self.follow())
        self._sync()

    def enabled(self) -> bool:
        return bool(self.ctx.config.get("fps_overlay.enabled"))

    def toggle(self) -> None:
        self.ctx.config.set("fps_overlay.enabled", not self.enabled())

    def shutdown(self) -> None:
        self._refresh.stop()
        self._follow_timer.stop()
        self.monitor.stop(wait=1.0)  # kurz: das Beenden von PopWin darf nicht hängen
        if self.window is not None and shiboken6.isValid(self.window):
            self.window.close()

    # --- Was ist vorne --------------------------------------------------------------
    def _on_config(self, key: str) -> None:
        if key.startswith("fps_overlay"):
            if key in ("fps_overlay", "fps_overlay.enabled") and self.enabled():
                QTimer.singleShot(0, self._offer_setup)
            self._sync()

    def _sync(self) -> None:
        if self.enabled():
            self._follow_timer.start()
            if self.window is not None:
                self.window.rows = []  # neue Größe oder Ecke: neu ausmessen
            self.follow()
        else:
            self._follow_timer.stop()
            self._hide()

    def _wants_fps(self) -> bool:
        values = self.ctx.config.get("fps_overlay.values") or {}
        return any(values.get(key, True) for key in ("fps", "low", "frametime"))

    def _find_target(self) -> int:
        """Das Fenster, über dem das Overlay steht: das Spiel vorne, oder bei „immer“ jede App vorne."""
        front = win_api.foreground_window()
        if not front or win_api.own_window(front):
            # Ein PopWin-Menü liegt kurz über dem Spiel: dabei bleiben
            return self._target if self._target and win_api.is_window(self._target) else 0
        if win_api.is_desktop_window(front):
            return 0
        monitor = win_api.window_monitor(front)
        if (monitor and self.ctx.fullscreen.game(monitor) == front) or win_api.is_fullscreen_window(front):
            return front
        if self.ctx.config.get("fps_overlay.when") == "always" and win_api.foreground_is_app():
            return front
        return 0

    def follow(self) -> None:
        if not self.enabled():
            return
        try:
            target = self._find_target()
        except Exception:  # noqa: BLE001 - ein Fenster kann jederzeit verschwinden
            log.debug("FPS-Overlay: Fenster vorne nicht lesbar", exc_info=True)
            target = 0
        self._target = target
        always = self.ctx.config.get("fps_overlay.when") == "always"
        if not target and not always:
            self._hide()
            return
        if target and self._wants_fps():
            try:
                self.monitor.start(win_api._pid(target))
            except Exception:  # noqa: BLE001
                log.exception("FPS-Messung nicht startbar")
        else:
            self.monitor.stop()
        self._show(win_api.window_monitor(target) if target else None)

    # --- Anzeigen --------------------------------------------------------------------
    def _show(self, monitor: tuple | None) -> None:
        if self.window is None or not shiboken6.isValid(self.window):
            self.window = FpsOverlayWindow(self.ctx)
        self._paint()
        self.window.place(monitor)
        if not self.window.isVisible():
            self.window.show()
        self.window.keep_on_top()
        if not self._refresh.isActive():
            self._refresh.start()

    def _hide(self) -> None:
        self._target = 0
        self.monitor.stop()
        self._refresh.stop()
        if self.window is not None and shiboken6.isValid(self.window):
            self.window.hide()

    def _on_status(self, state: dict) -> None:
        self._status = {"cpu": state.get("cpu"), "gpu": state.get("gpu"), "ram": state.get("ram")}

    def _paint(self) -> None:
        if self.window is None or not shiboken6.isValid(self.window):
            return
        values = {**self.monitor.snapshot(), **self._status}
        if not self._target or not self._wants_fps():
            values["state"] = ""
        self.window.set_rows(format_values(values, self.ctx.config.get("fps_overlay.values") or {}))

    # --- Einrichten: PresentMon laden und einmal freigeben -------------------------------
    def _offer_setup(self) -> None:
        """Beim Einschalten einmal fragen, was fürs FPS-Messen fehlt. Nie über einem Spiel: Ein Dialog nähme ihm den Fokus."""
        if self.ctx.config.get("fps_overlay.asked") or not self._wants_fps() or self._busy:
            return
        front = win_api.foreground_window()
        if front and not win_api.own_window(front) and win_api.is_fullscreen_window(front):
            return  # später, wenn wieder in den Einstellungen eingeschaltet wird
        self.ctx.config.set("fps_overlay.asked", True)
        if fps_monitor.find_presentmon() is None:
            self.ask_download()
        elif not fps_monitor.has_rights() and not self.ctx.config.get("fps_overlay.granted"):
            self.ask_grant()

    def ask_download(self, parent: QWidget | None = None) -> None:
        if self._busy:
            return
        if not fps_monitor.PRESENTMON_SHA256:
            QMessageBox.warning(parent, "PopWin", i18n.translate("Für diese PresentMon-Version ist keine Prüfsumme "
                                                                 "hinterlegt. PopWin lädt sie deshalb nicht."))
            return
        answer = QMessageBox.question(parent, "PopWin", i18n.translate(
            "Für die FPS-Anzeige braucht PopWin Intels kostenloses PresentMon (MIT-Lizenz, etwa 1 MB). "
            "Es fehlt im Programmordner. Jetzt von GitHub laden?"))
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._busy = True

        def run() -> None:
            try:
                fps_monitor.download_presentmon()
                self.downloaded.emit("")
            except Exception as exc:  # noqa: BLE001 - Netz, Datei oder falsche Prüfsumme
                log.warning("PresentMon nicht geladen: %s", exc)
                self.downloaded.emit(str(exc) or type(exc).__name__)

        threading.Thread(target=run, name="PopWin-PresentMon-Laden", daemon=True).start()

    def _downloaded(self, error: str) -> None:
        self._busy = False
        if error:
            QMessageBox.warning(None, "PopWin", f"{i18n.translate('PresentMon ließ sich nicht laden')}: {error}")
            return
        self.monitor.stop()  # beim nächsten Blick neu starten, jetzt mit PresentMon
        self.follow()
        if not fps_monitor.has_rights() and not self.ctx.config.get("fps_overlay.granted"):
            self.ask_grant()

    def ask_grant(self, parent: QWidget | None = None) -> None:
        if self._busy:
            return
        answer = QMessageBox.question(parent, "PopWin", i18n.translate(
            "PresentMon darf die Bildrate nur messen, wenn dein Konto zur Windows-Gruppe „Leistungsprotokollbenutzer“ "
            "gehört. Einmal freigeben? Windows fragt dafür nach Administratorrechten. Wirksam wird es nach dem nächsten "
            "Abmelden und Anmelden. Ohne Freigabe zeigt das Overlay alle Werte außer den FPS."))
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._busy = True

        def run() -> None:
            try:
                self.granted.emit(fps_monitor.grant_rights())
            except Exception:  # noqa: BLE001
                log.exception("Freigabe für PresentMon fehlgeschlagen")
                self.granted.emit(None)

        threading.Thread(target=run, name="PopWin-PresentMon-Freigabe", daemon=True).start()

    def _granted(self, code) -> None:
        self._busy = False
        if code == 0:
            self.ctx.config.set("fps_overlay.granted", True)
            QMessageBox.information(None, "PopWin", i18n.translate(
                "Freigegeben. Melde dich einmal ab und wieder an, dann misst PopWin die FPS."))
        elif code is not None:
            QMessageBox.warning(None, "PopWin", i18n.translate(
                "Windows hat die Freigabe nicht übernommen (Fehler {}). Bist du schon Mitglied der Gruppe, genügt "
                "einmal Abmelden und Anmelden.").replace("{}", str(code)))

    def status_text(self) -> str:
        """Für die Einstellungsseite: Was fehlt noch fürs FPS-Messen?"""
        if fps_monitor.find_presentmon() is None:
            return i18n.translate("PresentMon fehlt. PopWin kann es von GitHub laden.")
        if fps_monitor.has_rights():
            return i18n.translate("Bereit: PresentMon ist da und darf messen.")
        if self.ctx.config.get("fps_overlay.granted"):
            return i18n.translate("Freigegeben. Wirksam nach dem nächsten Abmelden und Anmelden.")
        return i18n.translate("PresentMon ist da, braucht aber noch eine einmalige Freigabe.")


class PresentMonPanel(QWidget):
    """Zustand und Knöpfe für die Einstellungsseite."""

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self.state = QLabel(wordWrap=True)
        box.addWidget(self.state)
        row = QHBoxLayout()
        self.load = QPushButton("PresentMon laden …", objectName="Secondary")
        self.grant = QPushButton("Einmal freigeben …", objectName="Secondary")
        self.load.clicked.connect(lambda: self._overlay() and self._overlay().ask_download(self))
        self.grant.clicked.connect(lambda: self._overlay() and self._overlay().ask_grant(self))
        row.addWidget(self.load)
        row.addWidget(self.grant)
        row.addStretch(1)
        box.addLayout(row)
        overlay = self._overlay()
        if overlay is not None:
            overlay.downloaded.connect(lambda _error: self.refresh())
            overlay.granted.connect(lambda _code: self.refresh())
        self.refresh()

    def _overlay(self) -> FpsOverlay | None:
        return getattr(self.ctx, "fps_overlay", None)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    def refresh(self) -> None:
        overlay = self._overlay()
        try:
            missing = fps_monitor.find_presentmon() is None
            rights = fps_monitor.has_rights()
        except Exception:  # noqa: BLE001
            missing, rights = True, False
        self.state.setText(overlay.status_text() if overlay is not None else "")
        self.load.setVisible(missing)
        self.grant.setVisible(not missing and not rights)
