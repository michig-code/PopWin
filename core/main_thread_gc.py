"""Pythons Speicherbereinigung nur im Hauptthread.

Python räumt Zyklen automatisch ab, sobald genug neue Objekte entstanden sind, und zwar in dem Thread, der gerade
Objekte anlegt. Ist das ein Hintergrund-Thread (Vorschaubilder, Status, Medien), zerstört er dabei Qt-Objekte aus
dem Hauptthread, etwa Timer und Fenster, während der Hauptthread gleichzeitig Ereignisse verarbeitet. Das endet mit
einer Zugriffsverletzung in Qt6Core.dll, scheinbar zufällig und weit weg von der eigentlichen Ursache.

Darum wird die automatische Bereinigung abgeschaltet und ein Timer im Hauptthread übernimmt sie mit denselben
Schwellen wie Python selbst."""
from __future__ import annotations

import gc

from PySide6.QtCore import QObject, QTimer

CHECK_MS = 500  # so oft schaut der Hauptthread nach, ob Python aufräumen würde


class MainThreadGC(QObject):
    def __init__(self, parent=None, interval: int = CHECK_MS):
        super().__init__(parent)
        self.threshold = gc.get_threshold()
        gc.disable()
        self.timer = QTimer(self, interval=interval)
        self.timer.timeout.connect(self.check)
        self.timer.start()

    def check(self) -> int:
        """Dieselbe Stufenfolge wie Pythons eigene Bereinigung: junge Objekte oft, alte selten."""
        young, middle, old = gc.get_count()
        collected = 0
        if young > self.threshold[0]:
            collected = gc.collect(0)
            if middle > self.threshold[1]:
                collected = gc.collect(1)
                if old > self.threshold[2]:
                    collected = gc.collect(2)
        return collected

    @staticmethod
    def settle() -> None:
        """Einmal nach dem Start: aufräumen und alles, was jetzt lebt (Module, Fenster, Einstellungen), aus der Suche
        nehmen. Jede große Bereinigung ging es sonst wieder durch und hielt die Oberfläche bis zu 160 ms an."""
        gc.collect()
        gc.freeze()

    def stop(self) -> None:
        self.timer.stop()
        gc.enable()
