"""Überlastung erkennen: Bleiben CPU oder Arbeitsspeicher länger am Anschlag, zeigt PopWin unten rechts einen Hinweis.
Die Prüfung danach listet die größten Verbraucher und lässt die KI (Key der Suche) einschätzen, was man tun kann."""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

log = logging.getLogger(__name__)

THRESHOLD = 90  # Prozent CPU oder RAM
HOLD_S = 30  # so lange am Stück darüber, bevor PopWin etwas sagt
COOLDOWN_S = 30 * 60  # danach höchstens einmal in 30 Minuten

# Teile von Windows, die man nie beenden oder bremsen sollte
PROTECTED = {
    "system", "system idle process", "idle", "registry", "memory compression", "memcompression", "smss.exe",
    "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe", "lsaiso.exe", "svchost.exe", "dwm.exe",
    "explorer.exe", "fontdrvhost.exe", "sihost.exe", "ctfmon.exe", "audiodg.exe", "spoolsv.exe", "msmpeng.exe",
    "securityhealthservice.exe", "taskmgr.exe", "conhost.exe", "runtimebroker.exe", "searchhost.exe",
    "startmenuexperiencehost.exe", "textinputhost.exe", "shellexperiencehost.exe", "wudfhost.exe",
}

SYSTEM_PROMPT = (
    "Du bist der Leistungs-Helfer von PopWin, einer Windows-Oberfläche. Du bekommst die aktuelle Auslastung und die "
    "Programme, die gerade am meisten CPU und Arbeitsspeicher brauchen. Erkläre kurz und freundlich, was los ist: "
    "welche Programme die Last verursachen, was sie vermutlich sind, ob das normal ist, und was man konkret tun kann "
    "(z. B. Tabs schließen, Programm neu starten, Autostart abschalten, Update abwarten). Warne davor, Teile von Windows "
    "zu beenden. Höchstens 8 kurze Stichpunkte, kein Markdown außer „- “ am Zeilenanfang. Antworte in dieser Sprache: {}.")


def own_names() -> set[str]:
    """Programmnamen, unter denen PopWin selbst läuft: Die darf die Prüfung nie beenden."""
    names = {Path(sys.executable).name.lower(), "popwin.exe", "python.exe", "pythonw.exe"}
    return names


def is_protected(name: str) -> bool:
    lowered = (name or "").lower()
    return not lowered or lowered in PROTECTED or lowered in own_names()


class OverloadWatch:
    """Bekommt jede Sekunde CPU und RAM und sagt, wann ein Hinweis fällig ist („cpu“ oder „ram“), sonst None."""

    def __init__(self, threshold: float = THRESHOLD, hold_s: float = HOLD_S, cooldown_s: float = COOLDOWN_S):
        self.threshold, self.hold_s, self.cooldown_s = threshold, hold_s, cooldown_s
        self._since: float | None = None
        self._kind = ""
        self._last: float | None = None

    def feed(self, now: float, cpu: float, ram: float, quiet: bool = False) -> str | None:
        kind = "cpu" if cpu >= self.threshold else "ram" if ram >= self.threshold else ""
        if quiet or not kind:
            self._since = None
            return None
        if self._since is None or kind != self._kind:  # anderer Engpass: Zeit läuft neu
            self._since, self._kind = now, kind
            return None
        if now - self._since < self.hold_s:
            return None
        if self._last is not None and now - self._last < self.cooldown_s:
            return None
        self._last, self._since = now, None
        return kind


def analysis_prompt(cpu: float, ram: float, consumers: list[tuple[str, float, float, str]]) -> str:
    """consumers: (Programm, CPU %, RAM %, Pfad) wie aus system_status.ProcessLoad."""
    lines = [f"CPU gesamt: {cpu:.0f} %", f"Arbeitsspeicher gesamt: {ram:.0f} %", "Größte Verbraucher:"]
    for name, cpu_share, ram_share, path in consumers:
        where = f" ({path})" if path else ""
        lines.append(f"- {name}{where}: CPU {cpu_share:.0f} %, RAM {ram_share:.1f} %"
                     + (" [Teil von Windows oder PopWin]" if is_protected(name) else ""))
    return "\n".join(lines)


def _processes(name: str):
    import psutil
    lowered = name.lower()
    own = os.getpid()
    for process in psutil.process_iter(["name"]):
        if (process.info.get("name") or "").lower() == lowered and process.pid != own:
            yield process


def terminate(name: str) -> int:
    """Beendet alle Prozesse dieses Programms; Windows und PopWin sind gesperrt. Gibt die Zahl beendeter zurück."""
    if is_protected(name):
        return 0
    import psutil
    count = 0
    for process in _processes(name):
        try:
            process.terminate()
            count += 1
        except psutil.Error as exc:
            log.info("Beenden von %s fehlgeschlagen: %s", name, exc)
    return count


def lower_priority(name: str) -> int:
    """Setzt das Programm auf „Niedriger als normal“, damit der Rest flüssig bleibt."""
    if is_protected(name):
        return 0
    import psutil
    below = getattr(psutil, "BELOW_NORMAL_PRIORITY_CLASS", 10)
    count = 0
    for process in _processes(name):
        try:
            process.nice(below)
            count += 1
        except psutil.Error as exc:
            log.info("Priorität von %s nicht änderbar: %s", name, exc)
    return count
