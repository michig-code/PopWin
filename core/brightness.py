"""Helligkeit pro Monitor: der eingebaute Laptop-Bildschirm über WMI, externe Monitore über DDC/CI.

DDC/CI ist langsam (jede Abfrage dauert gut 50 ms und manche Monitore brauchen länger), deshalb läuft alles in einem
eigenen Thread. Beim Ziehen am Regler zählt nur der letzte Wert; Zwischenwerte werden übersprungen.
Monitore, die DDC/CI nicht können oder bei denen es im Menü abgeschaltet ist, tauchen einfach nicht auf."""
from __future__ import annotations

import atexit
import ctypes
import logging
import queue
import threading
from dataclasses import dataclass

from PySide6.QtCore import QThread, Signal

log = logging.getLogger(__name__)
INTERNAL = "internal"


@dataclass(frozen=True)
class Display:
    key: str  # INTERNAL oder "ddc:<Monitor-Rechteck>:<Nummer>"
    name: str
    value: int  # 0 bis 100
    monitor: tuple[int, int, int, int] | None = None  # Rechteck in echten Pixeln, für die Monitornummer


def to_percent(current: int, low: int, high: int) -> int:
    """DDC/CI-Werte reichen von `low` bis `high` (meist 0 bis 100, manche Monitore anders)."""
    if high <= low:
        return max(0, min(100, current))
    return round((current - low) * 100 / (high - low))


def from_percent(percent: int, low: int, high: int) -> int:
    percent = max(0, min(100, percent))
    if high <= low:
        return percent
    return low + round(percent * (high - low) / 100)


def latest_only(requests: list[tuple[str, int]]) -> list[tuple[str, int]]:
    """Von vielen Reglerschritten pro Bildschirm nur den letzten, in der Reihenfolge ihres letzten Auftretens."""
    last: dict[str, int] = {}
    for key, value in requests:
        last.pop(key, None)
        last[key] = value
    return list(last.items())


# --- Windows -----------------------------------------------------------------------
class PHYSICAL_MONITOR(ctypes.Structure):
    _fields_ = [("handle", ctypes.c_void_p), ("description", ctypes.c_wchar * 128)]


def _internal() -> list[Display]:
    try:
        import win32com.client
        service = win32com.client.GetObject("winmgmts:\\\\.\\root\\WMI")
        for item in service.ExecQuery("SELECT CurrentBrightness FROM WmiMonitorBrightness"):
            return [Display(INTERNAL, "Eingebauter Bildschirm", int(item.CurrentBrightness))]
    except Exception as exc:  # kein Laptop-Bildschirm oder WMI nicht erreichbar
        log.debug("Keine eingebaute Helligkeit: %s", exc)
    return []


def _set_internal(percent: int) -> None:
    import win32com.client
    service = win32com.client.GetObject("winmgmts:\\\\.\\root\\WMI")
    for method in service.ExecQuery("SELECT * FROM WmiMonitorBrightnessMethods"):
        method.WmiSetBrightness(0, max(0, min(100, percent)))


def _with_physical(callback) -> None:
    """Ruft `callback(Monitor-Rechteck, Nummer, physischer Monitor)` für jeden Monitor mit DDC/CI-Handle."""
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    dxva2 = ctypes.windll.dxva2
    monitors: list[tuple[int, tuple[int, int, int, int]]] = []
    proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                   wintypes.LPARAM)

    def collect(handle, _hdc, rect, _lparam):
        r = rect.contents
        monitors.append((handle, (r.left, r.top, r.right, r.bottom)))
        return True

    user32.EnumDisplayMonitors(None, None, proc_type(collect), 0)
    for handle, rect in monitors:
        count = wintypes.DWORD()
        if not dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(wintypes.HMONITOR(handle), ctypes.byref(count)) or not count.value:
            continue
        physical = (PHYSICAL_MONITOR * count.value)()
        if not dxva2.GetPhysicalMonitorsFromHMONITOR(wintypes.HMONITOR(handle), count.value, physical):
            continue
        try:
            for index in range(count.value):
                callback(rect, index, physical[index])
        finally:
            dxva2.DestroyPhysicalMonitors(count.value, physical)


def _external() -> list[Display]:
    from ctypes import wintypes
    found: list[Display] = []
    ranges: dict[str, tuple[int, int]] = {}

    def read(rect, index, monitor) -> None:
        low, current, high = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
        if ctypes.windll.dxva2.GetMonitorBrightness(ctypes.c_void_p(monitor.handle), ctypes.byref(low),
                                                     ctypes.byref(current), ctypes.byref(high)):
            key = f"ddc:{rect}:{index}"
            ranges[key] = (low.value, high.value)
            found.append(Display(key, monitor.description or "Monitor", to_percent(current.value, low.value, high.value),
                                 rect))

    try:
        _with_physical(read)
    except Exception as exc:  # dxva2 fehlt oder ein Treiber spielt nicht mit
        log.debug("DDC/CI nicht lesbar: %s", exc)
    _RANGES.update(ranges)
    return found


_RANGES: dict[str, tuple[int, int]] = {}


def _set_external(key: str, percent: int) -> None:
    low, high = _RANGES.get(key, (0, 100))

    def write(rect, index, monitor) -> None:
        if f"ddc:{rect}:{index}" == key:
            ctypes.windll.dxva2.SetMonitorBrightness(ctypes.c_void_p(monitor.handle), from_percent(percent, low, high))

    _with_physical(write)


_RUNNING: set = set()  # laufende Worker; so löscht sie niemand, solange ihr Thread noch arbeitet


def _finish_running() -> None:
    """Beim Beenden: Ein Worker, der noch Bildschirme abfragt, darf erst fertig werden, sonst bricht Qt hart ab."""
    for worker in list(_RUNNING):
        worker.wait(3000)


atexit.register(_finish_running)


class BrightnessWorker(QThread):
    """Liest alle Bildschirme (`read()`) und setzt Werte (`set_value`) im Hintergrund."""
    displays = Signal(object)  # Liste von Display

    def __init__(self, parent=None):
        # Ohne Qt-Eltern: Schließt das Fenster, während der Thread noch Bildschirme abfragt, löschte Qt ihn mitten im
        # Lauf, und das beendet den ganzen Prozess ohne Fehlermeldung. `_RUNNING` hält ihn, bis er von selbst fertig ist.
        super().__init__(None)
        self.finished.connect(lambda: _RUNNING.discard(self))
        self._jobs: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._alive = False  # unter der Sperre: Ein Auftrag geht nie verloren, während der Thread gerade endet

    def read(self) -> None:
        self._jobs.put(("read", None))
        self._ensure()

    def set_value(self, key: str, percent: int) -> None:
        self._jobs.put(("set", (key, int(percent))))
        self._ensure()

    def _ensure(self) -> None:
        with self._lock:
            if not self._alive:
                self._alive = True
                _RUNNING.add(self)
                self.wait()  # ein gerade endender Lauf muss ganz fertig sein, bevor der nächste startet
                self.start()

    def run(self) -> None:
        while True:
            try:
                job, data = self._jobs.get(timeout=2.0)  # nach zwei ruhigen Sekunden endet der Thread
            except queue.Empty:
                with self._lock:
                    if self._jobs.empty():
                        self._alive = False
                        return
                continue
            batch = [(job, data)]
            while not self._jobs.empty():
                batch.append(self._jobs.get_nowait())
            sets = latest_only([data for kind, data in batch if kind == "set"])
            for key, percent in sets:
                try:
                    _set_internal(percent) if key == INTERNAL else _set_external(key, percent)
                except Exception as exc:
                    log.debug("Helligkeit nicht gesetzt: %s", exc)
            if any(kind == "read" for kind, _data in batch):
                self.displays.emit(_internal() + _external())
