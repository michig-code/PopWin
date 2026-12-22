"""Ungelesene Nachrichten aus dem Fenstertitel und Fortschritt aus der Windows-Taskleiste für die Task-Icons.

Fortschritt melden Apps nur an die echte Taskleiste (ITaskbarList3::SetProgressValue/State), eine Schnittstelle zum
Auslesen gibt es nicht. Unter Windows 11 steckt in jedem Taskleisten-Knopf aber ein WinUI-ProgressBar, den UI Automation
zeigt: mit RangeValue (Wert) und einem Namen, dem WinUI „Angehalten“, „Fehler“ oder „Beschäftigt“ voranstellt.
Die alte Taskleiste von Windows 10 malt den Fortschritt selbst und verrät ihn nicht; dort findet PopWin einfach nichts.
"""
from __future__ import annotations

import logging
import re
import sys
import time
from dataclasses import dataclass

from PySide6.QtCore import QThread, Signal

from core.notifications import notice_belongs

log = logging.getLogger(__name__)

# --- Zahl aus dem Fenstertitel ----------------------------------------------------------
# Bewusst eng: Nur eine Zahl ganz vorne („(3) Discord“, „(12) WhatsApp“, „(99+) Chat | Teams“) oder hinter einem
# Postfach-Wort („Inbox (5) - Gmail“). Eine Zahl in Klammern mitten im Titel ist fast immer ein Dateiname wie
# „Datei (1).txt“ oder „Neuer Ordner (2)“.
_LEADING = re.compile(r"^\((\d{1,4})\+?\)\s+(\S.*)$")
_INBOX = re.compile(r"^(?:Inbox|Posteingang)\s+\((\d{1,4})\+?\)(?:\s|$)", re.IGNORECASE)
_FILE = re.compile(r"\.[A-Za-z0-9]{1,5}$")  # „(1) Bericht.pdf - Editor“: ein Dateiname, keine Nachrichten
_SEPARATORS = re.compile(r"\s+[-–—|·•]\s+")


def title_badge(title: str) -> int:
    """Ungelesene Nachrichten, die eine App in ihren Fenstertitel schreibt; 0, wenn der Titel keine klar erkennbare Zahl hat."""
    title = (title or "").strip()
    match = _LEADING.match(title)
    if match:
        head = _SEPARATORS.split(match.group(2), maxsplit=1)[0].strip()
        return 0 if _FILE.search(head) else int(match.group(1))
    match = _INBOX.match(title)
    return int(match.group(1)) if match else 0


def titles_badge(titles: list[str]) -> int:
    """Größte Zahl über alle Fenster einer App: Zwei Fenster zeigen oft dieselben ungelesenen Nachrichten."""
    return max((title_badge(t) for t in titles), default=0)


# --- Fortschritt aus der Windows-Taskleiste ---------------------------------------------
NORMAL, PAUSED, ERROR, BUSY = "normal", "paused", "error", "busy"  # busy = unbestimmt, laufendes Band
_RANK = {BUSY: 0, NORMAL: 1, PAUSED: 2, ERROR: 3}  # mehrere Treffer: das Auffälligste zählt
# Präfixe aus WinUI (ProgressBarPausedStatus/ErrorStatus/IndeterminateStatus); weitere Sprachen zeigen sich als normal.
_PREFIXES = {
    PAUSED: ("Paused", "Angehalten", "En pause", "Pausado", "In pausa", "Onderbroken", "Wstrzymano", "Duraklatıldı"),
    ERROR: ("Error", "Fehler", "Erreur", "Errore", "Fout", "Błąd", "Erro", "Hata"),
    BUSY: ("Busy", "Beschäftigt", "Occupé", "Ocupado", "Occupato", "Bezig", "Zajęty", "Meşgul"),
}


@dataclass(frozen=True)
class TaskbarProgress:
    """Ein Fortschritt auf einem Knopf der Windows-Taskleiste."""
    name: str  # App-Name aus dem Knopf, ohne „- 1 ausgeführtes Fenster“
    app_id: str  # AppUserModelID oder Programmpfad aus der AutomationId, kann leer sein
    state: str
    value: float  # 0..1, bei BUSY egal


def button_name(name: str) -> str:
    """„Microsoft Edge - 2 running windows“ -> „Microsoft Edge“: Der Zusatz mit der Fensterzahl fällt weg."""
    name = (name or "").strip()
    parts = _SEPARATORS.split(name)
    if len(parts) > 1 and re.search(r"\d", parts[-1]):
        return name[:name.rfind(parts[-1])].rstrip(" -–—|·•").strip()
    return name


def button_app_id(automation_id: str) -> str:
    """Windows 11 setzt „Appid: <Kennung>“ als AutomationId der Taskleisten-Knöpfe."""
    automation_id = (automation_id or "").strip()
    return automation_id.split(":", 1)[1].strip() if automation_id.lower().startswith("appid:") else ""


def progress_state(bar_name: str, has_value: bool) -> str:
    """Zustand aus dem Namen des ProgressBar (WinUI stellt den Zustand voran); ohne Wert ist er unbestimmt."""
    bar_name = (bar_name or "").strip().lower()
    for state in (ERROR, PAUSED, BUSY):
        if any(bar_name.startswith(word.lower()) for word in _PREFIXES[state]):
            return state
    return NORMAL if has_value else BUSY


def progress_for(entries: list[TaskbarProgress], key: str, target: str, name: str) -> TaskbarProgress | None:
    """Der Fortschritt, der zu einem PopWin-Task-Icon gehört (gleiche Zuordnung wie bei den Benachrichtigungen)."""
    found = [e for e in entries if notice_belongs(e.app_id, key, target, name, e.name.lower())]
    return max(found, key=lambda e: _RANK[e.state], default=None)


def _read_value(element, uia) -> float | None:
    """Wert 0..1 aus dem RangeValue-Muster; None, wenn es keins gibt (unbestimmt)."""
    try:
        pattern = element.GetCurrentPattern(uia.UIA_RangeValuePatternId)
        if not pattern:
            return None
        pattern = pattern.QueryInterface(uia.IUIAutomationRangeValuePattern)
        low, high, value = pattern.CurrentMinimum, pattern.CurrentMaximum, pattern.CurrentValue
        return max(0.0, min(1.0, (value - low) / (high - low))) if high > low else None
    except Exception:
        return None



def windows_11() -> bool:
    try:
        return sys.platform == "win32" and sys.getwindowsversion().build >= 22000
    except Exception:
        return False

class TaskProgressWatcher(QThread):
    """Liest im Hintergrund die Fortschrittsbalken der Windows-Taskleiste, nur solange eine Taskbar danach fragt."""
    updated = Signal()
    INTERVAL_MS = 1500
    WANTED_S = 5.0  # so lange nach der letzten Anfrage (Dock.refresh) wird noch gelesen
    RETRY_S = 30.0  # UI Automation kaputt: so lange Pause bis zum nächsten Versuch
    IDLE_AFTER, IDLE_S = 20, 6.0  # nach 20 leeren Durchläufen (30 s) nur noch alle 6 s nachsehen
    BAR_TYPE = 50012  # UIA_ProgressBarControlTypeId
    BUTTON_TYPES = (50000, 50007)  # Button, ListItem
    PARENT_STEPS = 8

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entries: list[TaskbarProgress] = []
        self.readable = False  # hat der letzte Durchlauf geklappt? Sonst heißt „kein Balken“ nichts
        self._requested = 0.0
        self._stop = False
        self._uia = None
        self._module = None
        self._bar_condition = None

    def request(self) -> None:
        """Aus dem UI-Thread: Es gibt Fenster und die Anzeige ist an. Startet den Thread beim ersten Mal.
        Nur Windows 11 zeigt den Fortschritt per UI Automation; unter Windows 10 wird gar nicht erst gelesen."""
        self._requested = time.monotonic()
        if not self.isRunning() and not self._stop and windows_11():
            self.start()

    def run(self) -> None:
        pause_until = 0.0
        empty = 0  # Durchläufe ohne Fund hintereinander: dann seltener nachsehen
        try:
            while not self._stop:
                wanted = time.monotonic() - self._requested < self.WANTED_S
                if wanted and time.monotonic() >= pause_until:
                    failed = False
                    try:
                        entries = self._read()
                    except Exception as exc:  # Explorer neu gestartet, COM weg: später neu aufbauen
                        log.info("Fortschritt der Windows-Taskleiste nicht lesbar: %s", exc)
                        entries, failed = [], True
                        del exc  # der Traceback hielte sonst COM-Zeiger bis nach CoUninitialize fest
                    if failed:
                        self._release()  # erst nach dem except-Block: alle COM-Zeiger der Frames sind dann weg
                        pause_until = time.monotonic() + self.RETRY_S
                    self.readable = not failed
                    empty = 0 if entries else empty + 1
                    if empty >= self.IDLE_AFTER:
                        pause_until = max(pause_until, time.monotonic() + self.IDLE_S)
                elif not wanted:
                    entries = []
                else:
                    entries = self.entries
                if entries != self.entries:
                    self.entries = entries
                    self.updated.emit()
                for _ in range(self.INTERVAL_MS // 100):
                    if self._stop:
                        return
                    self.msleep(100)
        finally:
            self._release()

    def _init(self) -> None:
        import comtypes
        import comtypes.client
        comtypes.CoInitialize()
        try:
            comtypes.client.GetModule("UIAutomationCore.dll")
            from comtypes.gen import UIAutomationClient as uia
            self._uia = comtypes.client.CreateObject(uia.CUIAutomation, interface=uia.IUIAutomation)
        except Exception:
            comtypes.CoUninitialize()
            raise
        self._module = uia
        self._bar_condition = self._uia.CreatePropertyCondition(uia.UIA_ControlTypePropertyId, self.BAR_TYPE)

    def _release(self) -> None:
        if self._uia is None:
            return
        # Kein gc.collect(), siehe win_api._invoke_win11_tray_chevron.
        self._uia = self._bar_condition = self._module = None
        try:
            import comtypes
            comtypes.CoUninitialize()
        except Exception:
            pass

    def _read(self) -> list[TaskbarProgress]:
        from core import win_api
        trays = [h for h in self._taskbars(win_api) if h]
        if not trays:
            return []
        if self._uia is None:
            self._init()
        uia = self._module
        entries = []
        for tray in trays:
            root = self._uia.ElementFromHandle(tray)
            if not root:
                continue
            bars = root.FindAll(uia.TreeScope_Descendants, self._bar_condition)
            for index in range(bars.Length if bars else 0):
                entry = self._entry(bars.GetElement(index), uia)
                if entry is not None:
                    entries.append(entry)
        return entries

    @staticmethod
    def _taskbars(win_api) -> list[int]:
        found = [win_api.user32.FindWindowW("Shell_TrayWnd", None)]
        secondary = 0
        for _ in range(8):
            secondary = win_api.user32.FindWindowExW(None, secondary, "Shell_SecondaryTrayWnd", None)
            if not secondary:
                break
            found.append(secondary)
        return found

    def _entry(self, bar, uia) -> TaskbarProgress | None:
        rect = bar.CurrentBoundingRectangle
        if rect.right - rect.left <= 0 or rect.bottom - rect.top <= 0:
            return None  # zugeklappt: dieser Knopf zeigt gerade keinen Fortschritt
        value = _read_value(bar, uia)
        state = progress_state(bar.CurrentName or "", value is not None)
        if state == NORMAL and not value:
            return None  # 0 %: Die echte Taskleiste zeigt dann auch nichts
        button = self._button_of(bar)
        if button is None:
            return None
        return TaskbarProgress(button_name(button.CurrentName or ""), button_app_id(button.CurrentAutomationId or ""),
                               state, value or 0.0)

    def _button_of(self, element):
        walker = self._uia.RawViewWalker
        for _ in range(self.PARENT_STEPS):
            element = walker.GetParentElement(element)
            if not element:
                return None
            if element.CurrentControlType in self.BUTTON_TYPES and (element.CurrentName or "").strip():
                return element
        return None

    def stop(self) -> None:
        self._stop = True
        self.wait(5000)
