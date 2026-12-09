"""Systemweiter Equalizer über Equalizer APO (https://sourceforge.net/projects/equalizerapo/).
PopWin schreibt nur eine eigene Datei (popwin.txt) in den config-Ordner von Equalizer APO und hängt einmal
`Include: popwin.txt` an dessen config.txt an; der Rest der Nutzerdatei bleibt unverändert. Den Ton selbst
verarbeitet Equalizer APO als Audiotreiber (APO), PopWin rechnet nichts im Ton."""
from __future__ import annotations

import hashlib
import logging
import os
import platform
import re
import socket
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

log = logging.getLogger(__name__)

REGISTRY_KEY = r"SOFTWARE\EqualizerAPO"   # HKLM; Werte InstallPath und ConfigPath
INCLUDE_NAME = "popwin.txt"
INCLUDE_LINE = f"Include: {INCLUDE_NAME}"
BANDS = (32, 64, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)  # Hz
GAIN_LIMIT = 12.0  # dB je Band nach oben und unten
FLAT = "Flach"
WRITE_DELAY_MS = 350  # Schieberegler ziehen: erst schreiben, wenn kurz Ruhe ist

# Offizieller Installer von SourceForge (Projekt „equalizerapo“). Feste Version, Größe und SHA-256 stammen aus der
# Dateiliste von SourceForge und wurden mit einem eigenen Download gegengeprüft (Stand 2026-12). Beim Wechsel auf eine
# neue Version alle drei Werte zusammen ersetzen.
INSTALLER_VERSION = "1.4.2"
INSTALLER_URL = "https://downloads.sourceforge.net/project/equalizerapo/1.4.2/EqualizerAPO-x64-1.4.2.exe"
INSTALLER_SIZE = 11980366
INSTALLER_SHA256 = "7403be7427bbe1936a40dded082829b6e217fc4f5990fee5cba501f0ae055afa"
PROJECT_PAGE = "https://sourceforge.net/projects/equalizerapo/"
DOWNLOAD_TIMEOUT = 20

PRESETS: dict[str, list[float]] = {
    FLAT: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    "Bass": [6, 5, 4, 2, 0, 0, 0, 0, 0, 0],
    "Mehr Höhen": [0, 0, 0, 0, 0, 1, 2, 4, 5, 6],
    "Stimme": [-3, -2, -1, 1, 3, 4, 3, 1, 0, -1],
    "Film": [4, 3, 1, 0, -1, 0, 2, 3, 3, 2],
    "Gaming/Schritte": [-3, -2, -1, 0, 0, 2, 4, 5, 3, 1],
    "Loudness": [6, 4, 1, 0, -1, -1, 0, 2, 4, 5],
}


def clean_gains(values) -> list[float]:
    """Genau 10 Werte, jeder auf ±12 dB begrenzt und auf 0,5 dB gerundet; Müll wird zu 0."""
    result = []
    for index in range(len(BANDS)):
        try:
            value = float(values[index])
        except (TypeError, ValueError, IndexError, KeyError):
            value = 0.0
        if value != value:  # NaN
            value = 0.0
        result.append(round(max(-GAIN_LIMIT, min(GAIN_LIMIT, value)) * 2) / 2)
    return result


def auto_preamp(gains) -> float:
    """Gegen Übersteuern: um den höchsten Anhebungswert nach unten, nie nach oben."""
    top = max(0.0, max(clean_gains(gains)))
    return -top if top else 0.0


def _number(value: float) -> str:
    text = f"{value:.1f}"
    return text[:-2] if text.endswith(".0") else text


def render(gains, enabled: bool = True) -> str:
    """Inhalt von popwin.txt. Aus = flach (Equalizer APO bekommt keine Änderung am Ton)."""
    values = clean_gains(gains) if enabled else [0.0] * len(BANDS)
    lines = ["# Von PopWin erzeugt, nicht von Hand ändern (PopWin überschreibt diese Datei)."]
    lines.append(f"Preamp: {_number(auto_preamp(values))} dB")
    lines.append("GraphicEQ: " + "; ".join(f"{band} {_number(gain)}" for band, gain in zip(BANDS, values)))
    return "\n".join(lines) + "\r\n"


_INCLUDE = re.compile(rb"^\s*Include\s*:\s*" + re.escape(INCLUDE_NAME.encode()) + rb"\s*$", re.IGNORECASE | re.MULTILINE)


def with_include(data: bytes) -> bytes | None:
    """config.txt mit unserer Include-Zeile am Ende; None, wenn sie schon drin steht (dann nichts ändern).
    Gearbeitet wird auf Bytes, damit Kodierung und Rest der Datei unberührt bleiben."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):  # UTF-16 mit BOM, kommt bei Texteditoren vor
        encoding = "utf-16"
        text = data.decode(encoding, errors="replace")
        if re.search(rf"^\s*Include\s*:\s*{re.escape(INCLUDE_NAME)}\s*$", text, re.IGNORECASE | re.MULTILINE):
            return None
        gap = "" if not text or text.endswith("\n") else "\r\n"
        return (text + gap + INCLUDE_LINE + "\r\n").encode(encoding)
    if _INCLUDE.search(data):
        return None
    gap = b"" if not data or data.endswith(b"\n") else b"\r\n"
    return data + gap + INCLUDE_LINE.encode() + b"\r\n"


def _atomic_write(path: Path, data: bytes) -> None:
    temp = path.with_name(path.name + ".tmp")
    temp.write_bytes(data)
    os.replace(temp, path)


def apply_files(config_dir: Path, gains, enabled: bool) -> None:
    """Schreibt popwin.txt und sorgt einmal für die Include-Zeile. Wirft OSError, wenn der Ordner nicht beschreibbar ist."""
    _atomic_write(config_dir / INCLUDE_NAME, render(gains, enabled).encode("utf-8"))
    main = config_dir / "config.txt"
    try:
        data = main.read_bytes()
    except FileNotFoundError:
        data = b""
    changed = with_include(data)
    if changed is not None:
        _atomic_write(main, changed)


def config_dir() -> Path | None:
    """Config-Ordner von Equalizer APO laut Registry; None, wenn nicht installiert."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, REGISTRY_KEY) as key:
            try:
                path = winreg.QueryValueEx(key, "ConfigPath")[0]
            except FileNotFoundError:
                path = str(Path(winreg.QueryValueEx(key, "InstallPath")[0]) / "config")
    except (ImportError, OSError):
        return None
    folder = Path(str(path))
    return folder if folder.is_dir() else None


def verify_installer(path: Path) -> bool:
    """Größe und SHA-256 der heruntergeladenen Datei gegen die festen Werte oben."""
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 16):
            digest.update(chunk)
            size += len(chunk)
    return size == INSTALLER_SIZE and digest.hexdigest() == INSTALLER_SHA256


def download_installer(progress=None, url: str = INSTALLER_URL) -> Path:
    """Lädt den Installer in einen eigenen Temp-Ordner und prüft ihn; bei Abweichung wird er gelöscht. Wirft OSError."""
    folder = Path(tempfile.mkdtemp(prefix="popwin_eqapo_"))
    target = folder / f"EqualizerAPO-x64-{INSTALLER_VERSION}.exe"
    request = urllib.request.Request(url, headers={"User-Agent": "PopWin"})
    done = 0
    try:
        with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT) as answer, target.open("wb") as out:
            while chunk := answer.read(1 << 16):
                out.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, INSTALLER_SIZE)
                if done > INSTALLER_SIZE * 2:
                    raise OSError("Die Prüfsumme des Downloads stimmt nicht. Die Datei wurde verworfen und nicht gestartet.")
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
        target.unlink(missing_ok=True)
        log.info("Equalizer-Download: %s", exc)
        raise OSError("Keine Verbindung zum Download.") from exc
    except OSError:
        target.unlink(missing_ok=True)
        raise
    if not verify_installer(target):
        target.unlink(missing_ok=True)
        raise OSError("Die Prüfsumme des Downloads stimmt nicht. Die Datei wurde verworfen und nicht gestartet.")
    return target


def native_installer_available() -> bool:
    """Der feste Installer ist die 64-Bit-Version für x64; auf ARM wird nur die Projektseite geöffnet."""
    return platform.machine().lower() in ("amd64", "x86_64")


class EqualizerController(QObject):
    """Hält popwin.txt passend zur Einstellung `equalizer.*`. Datei-Arbeit läuft im Hintergrund, nie im UI-Thread."""
    status_changed = Signal()          # installiert oder nicht, Fehlerzustand
    download_progress = Signal(int)    # Prozent
    install_finished = Signal(bool, str)

    def __init__(self, ctx):
        super().__init__(ctx)
        self.ctx = ctx
        self.installed = config_dir() is not None
        self.error = ""
        self.installing = False
        self._pending = False
        self._busy = threading.Lock()
        self._timer = QTimer(self, singleShot=True, interval=WRITE_DELAY_MS)
        self._timer.timeout.connect(self._write)
        self._watch = QTimer(self, interval=3000)
        self._watch.timeout.connect(self._poll_installed)
        self._tries = 0
        ctx.config.changed.connect(self._on_config)
        self._last = -1
        self._wrote.connect(self._written)
        self._percent.connect(self.download_progress)
        self._launched.connect(self._after_download)

    _wrote = Signal(str)

    # --- Einstellung lesen ---------------------------------------------------------------
    def settings(self) -> dict:
        return self.ctx.config.get("equalizer") or {}

    def enabled(self) -> bool:
        return bool(self.settings().get("enabled"))

    def gains(self) -> list[float]:
        return clean_gains(self.settings().get("gains"))

    def presets(self) -> dict[str, list[float]]:
        """Eingebaute zuerst, dann die eigenen (eigene dürfen eingebaute nicht überschreiben)."""
        result = {name: list(values) for name, values in PRESETS.items()}
        for name, values in (self.settings().get("custom") or {}).items():
            if isinstance(name, str) and name and name not in result:
                result[name] = clean_gains(values)
        return result

    def apply_preset(self, name: str) -> None:
        values = self.presets().get(name)
        if values is None:
            return
        self.ctx.config.set("equalizer.gains", list(values))
        self.ctx.config.set("equalizer.preset", name)

    def set_band(self, index: int, value: float) -> None:
        gains = self.gains()
        gains[index] = value
        self.ctx.config.set("equalizer.gains", clean_gains(gains))
        self.ctx.config.set("equalizer.preset", self._name_for(gains))

    def _name_for(self, gains) -> str:
        """Passt die Einstellung zu einem Preset, gilt dessen Name; sonst leer (= eigene Einstellung)."""
        for name, values in self.presets().items():
            if clean_gains(values) == clean_gains(gains):
                return name
        return ""

    def save_custom(self, name: str) -> str:
        """Speichert die aktuellen Regler als eigenes Preset. Liefert den Namen, leer bei ungültigem Namen."""
        name = name.strip()
        if not name or name in PRESETS:
            return ""
        custom = dict(self.settings().get("custom") or {})
        custom[name] = self.gains()
        self.ctx.config.set("equalizer.custom", custom)
        self.ctx.config.set("equalizer.preset", name)
        return name

    def delete_custom(self, name: str) -> None:
        custom = dict(self.settings().get("custom") or {})
        if custom.pop(name, None) is not None:
            self.ctx.config.set("equalizer.custom", custom)
            if self.settings().get("preset") == name:
                self.ctx.config.set("equalizer.preset", self._name_for(self.gains()))

    # --- Datei schreiben (entprellt, im Hintergrund) ----------------------------------------
    def start(self) -> None:
        """Beim Start einmal abgleichen, damit popwin.txt zur Einstellung passt (nur wenn Equalizer APO da ist)."""
        if self.installed:
            self._timer.start()

    def _on_config(self, key: str) -> None:
        if key.startswith("equalizer.") and key not in ("equalizer.preset", "equalizer.custom") and self.installed:
            self._timer.start()  # jede Änderung schiebt den Schreibzeitpunkt nach hinten

    def _write(self) -> None:
        if not self.installed:
            return
        if not self._busy.acquire(blocking=False):
            self._timer.start()  # läuft noch: danach nochmal mit dem neuesten Stand
            return
        gains, enabled = self.gains(), self.enabled()

        def job() -> None:
            message = ""
            try:
                folder = config_dir()
                if folder is None:
                    message = "Equalizer APO wurde nicht mehr gefunden."
                elif enabled or (folder / INCLUDE_NAME).exists():
                    # Nie eingeschaltet: Equalizer APOs Dateien bleiben unberührt
                    apply_files(folder, gains, enabled)
            except PermissionError:
                message = ("PopWin darf nicht in den Ordner von Equalizer APO schreiben. Starte den Installer von "
                           "Equalizer APO erneut oder gib dem Ordner „config“ Schreibrechte für deinen Benutzer.")
            except OSError as exc:
                log.warning("Equalizer schreiben: %s", exc)
                message = "Die Equalizer-Datei konnte nicht geschrieben werden."
            except Exception:  # darf nie die Leisten stören
                log.exception("Equalizer schreiben")
                message = "Die Equalizer-Datei konnte nicht geschrieben werden."
            finally:
                self._busy.release()
            self._wrote.emit(message)

        threading.Thread(target=job, daemon=True, name="PopWin-Equalizer").start()

    def _written(self, message: str) -> None:
        if message != self.error:
            self.error = message
            self.status_changed.emit()

    # --- Installation ------------------------------------------------------------------------
    def refresh(self) -> None:
        now = config_dir() is not None
        if now != self.installed:
            self.installed = now
            self.status_changed.emit()
            if now:
                self._timer.start()

    def _poll_installed(self) -> None:
        self._tries += 1
        self.refresh()
        if self.installed or self._tries > 300:  # etwa 15 Minuten
            self._watch.stop()

    def install(self) -> None:
        """Lädt den Installer im Hintergrund und startet ihn danach sichtbar mit Admin-Rechten; nie still."""
        if self.installing or self.installed:
            return
        if not native_installer_available():
            from core import win_api
            win_api.shell_open(PROJECT_PAGE)
            self.install_finished.emit(False, "Für diesen PC gibt es keinen festen Installer. Die Projektseite von "
                                              "Equalizer APO wurde geöffnet.")
            return
        self.installing = True
        self._last = -1

        def progress(done: int, total: int) -> None:
            percent = min(100, done * 100 // max(1, total))
            if percent != self._last:
                self._last = percent
                self._percent.emit(percent)

        def job() -> None:
            try:
                path = download_installer(progress)
            except OSError as exc:
                self._launched.emit("", str(exc))
                return
            except Exception:
                log.exception("Equalizer-Download")
                self._launched.emit("", "Der Download ist fehlgeschlagen.")
                return
            self._launched.emit(str(path), "")

        threading.Thread(target=job, daemon=True, name="PopWin-EqualizerDownload").start()

    _percent = Signal(int)
    _launched = Signal(str, str)

    def _after_download(self, path: str, error: str) -> None:
        self.installing = False
        if error:
            self.install_finished.emit(False, error)
            return
        from core import win_api
        if not win_api.run_elevated(path, ""):
            self.install_finished.emit(False, "Der Installer wurde nicht gestartet (Admin-Abfrage abgelehnt?). "
                                              "Du kannst es jederzeit erneut versuchen.")
            return
        self._tries = 0
        self._watch.start()
        self.install_finished.emit(True, "Der Installer von Equalizer APO läuft. Wähle dort deine Audiogeräte aus "
                                         "und starte den PC neu, wenn er danach fragt.")

