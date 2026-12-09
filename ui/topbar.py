"""Pop!_OS-Topbar: Module links, in der Mitte und rechts (frei verteilbar) und die Uhr."""
from __future__ import annotations

import getpass
import os
import subprocess
import time

from PySide6.QtCore import QDate, QDateTime, QEasingCurve, QEvent, QLocale, QPoint, QPropertyAnimation, Qt, QTimer
from PySide6.QtWidgets import (QAbstractButton, QApplication, QBoxLayout, QHBoxLayout, QLabel, QPushButton, QSlider,
                               QVBoxLayout, QWidget)
from shiboken6 import isValid

from core import hardware, system_status, weather, win_api
from core.i18n import translate
from core.net_stats import NameLoader
from core.monitor_manager import native_point, native_rect
from core.notifications import visible_notices
from core.quick_settings import format_remaining
from core.replacements import launch
from ui.account_panel import AccountPanel
from ui.animation import duration_of
from ui.audio_outputs import AudioDevices, AudioOutputs
from ui.base import BarWindow, G, IconButton, NovaButton, PopupPanel, set_prop, themed_menu
from ui.quick_panel import QuickPanel
from ui.window_panel import WindowPanel
from ui.calendar_panel import OpensCalendar


NOVA_ICON = 20


def _user_name() -> str:
    try:
        return os.getlogin()
    except OSError:
        return getpass.getuser()


def format_clock(now: QDateTime, seconds: bool = True) -> tuple[str, str]:
    return now.toString("HH:mm:ss" if seconds else "HH:mm"), now.toString("dd.MM.yyyy")


def format_center(now: QDateTime, seconds: bool, style: str = "both") -> str:
    time = "HH:mm:ss" if seconds else "HH:mm"
    return QLocale().toString(now, {"time": time, "date": "ddd, d. MMMM"}.get(style, "ddd, d. MMMM   " + time))


KEYBOARD_GLYPH = ""
SNIP_GLYPH = ""  # Schere
USER_GLYPH = "\uE77B"  # Kontakt
WORKSPACES_GLYPH = "\uE7C4"  # Aufgabenansicht
WEATHER_GLYPH = "\u2600"  # Sonne


def language_label(short: str, layouts: int) -> str:
    """Text der Sprachanzeige; leer, wenn es nichts umzuschalten gibt oder Windows keinen Namen liefert."""
    return short if short and layouts > 1 else ""


# Module der Topbar: Kennung -> (Einstellung fürs Anzeigen, Name, Zeichen)
TOP_ITEMS = {
    "tray": ("show_tray", "Versteckte Symbole", G.CHEVRON_UP),
    "cloud": ("show_cloud", "Cloud-Synchronisierung", G.CLOUD),
    "mic": ("show_mic", "Mikrofon", G.MIC),
    "lang": ("show_language", "Tastatur-Sprache", KEYBOARD_GLYPH),
    "network": ("show_network", "Netzwerk", G.ETHERNET),
    "bluetooth": ("show_bluetooth", "Bluetooth", G.BLUETOOTH),
    "battery": ("show_battery", "Akku", G.BATTERY),
    "volume": ("show_volume", "Lautstärke", G.VOLUME),
    "project": ("show_project", "Bildschirm projizieren", G.DISPLAY),
    "snip": ("show_snip", "Ausschneiden (Screenshot)", SNIP_GLYPH),
    "quick": ("show_quick", "Schnelleinstellungen", G.QUICK),
    "nova": ("show_nova", "Nova", G.NOVA),
    "bell": ("show_notifications", "Benachrichtigungen", G.BELL),
    # Ab 4.8 lassen sich auch diese frei auf die drei Bereiche verteilen; ab Werk stehen Benutzer und Arbeitsflächen links
    "user": ("show_user", "Benutzername", USER_GLYPH),
    "workspaces": ("show_workspaces", "Arbeitsflächen", WORKSPACES_GLYPH),
    "cpu": ("show_cpu", "CPU-Auslastung", G.CPU),
    "ram": ("show_ram", "RAM-Auslastung", G.MEMORY),
    "weather": ("show_weather", "Wetter", WEATHER_GLYPH),
    "text": ("show_top_text", "Eigener Text", G.NOTE),
}
ZONES = ("left", "center", "right")
MIDDLE = "middle"  # Platzhalter für Uhr oder Fenstertitel der Mitte; bleibt immer in der Mitte
MIDDLE_LABEL = ("Uhr oder Fenstertitel", G.CLOCK)


# Diese Symbole gibt es nur, wenn der PC das Passende hat
TOP_NEEDS = {"mic": "microphone", "bluetooth": "bluetooth", "battery": "battery", "volume": "speakers"}
LOW_BATTERY = 20
TRAY_WAIT_TICKS = 160   # 25 ms-Takte bis der Überlauf erscheint (erster UIA-Aufruf kann dauern)
TRAY_PLACE_TICKS = 48   # ab dem Erscheinen nachfassen, solange der Explorer animiert


def complete_order(order: list[str]) -> list[str]:
    """Gespeicherte Reihenfolge; Unbekanntes fällt weg, Neues kommt hinter seinen Vorgänger aus TOP_ITEMS."""
    known = [item for item in order if item in TOP_ITEMS]
    previous = None
    for item in TOP_ITEMS:
        if item not in known:
            known.insert(known.index(previous) + 1 if previous in known else len(known), item)
        previous = item
    return known


def _unique(keys) -> list[str]:
    seen: list[str] = []
    for key in keys:
        if key not in seen:
            seen.append(key)
    return seen


def top_zones(profile: dict) -> dict[str, list[str]]:
    """Welche Module links, in der Mitte und rechts stehen. Jedes Modul steht in genau einem Bereich; was weder in
    top_left noch in top_center steht, landet rechts in der Reihenfolge von top_order. Alte Profile ohne die beiden
    Listen behalten so ihre Symbole rechts in gleicher Reihenfolge."""
    left = _unique(key for key in profile.get("top_left", ["user", "workspaces"]) or [] if key in TOP_ITEMS)
    center = _unique(key for key in profile.get("top_center", [MIDDLE]) or []
                     if key == MIDDLE or (key in TOP_ITEMS and key not in left))
    if MIDDLE not in center:
        center.insert(0, MIDDLE)
    right = [key for key in complete_order(profile.get("top_order") or []) if key not in left and key not in center]
    return {"left": left, "center": center, "right": right}


def zone_fields(zones: dict[str, list[str]]) -> dict[str, list[str]]:
    """Die Profil-Felder zu einer Aufteilung (Umkehrung von top_zones)."""
    return {"top_left": list(zones["left"]), "top_center": list(zones["center"]), "top_order": list(zones["right"])}


def store_zones(config, key: str | None, zones: dict[str, list[str]]) -> bool:
    """Speichert eine Aufteilung ins Profil. Nur die letzte Änderung meldet sich: Die Leisten sollen keinen halben
    Zwischenstand einsortieren, in dem ein Modul kurz an einem alten Platz auftaucht."""
    current = zone_fields(top_zones(config.monitor(key)))
    changes = [(field, value) for field, value in zone_fields(zones).items() if value != current[field]]
    if not changes:
        return False
    blocked = config.blockSignals(True)
    try:
        for field, value in changes[:-1]:
            config.set_monitor(key, field, value)
    finally:
        config.blockSignals(blocked)
    config.set_monitor(key, *changes[-1])
    return True


def center_layout(total: int, left_end: int, right_start: int, widths: list[int], middle: int,
                  spacing: int = 4, margin: int = 8) -> tuple[list[int | None], int]:
    """Plätze (x) der Module in der Mitte und die Breite, die die Uhr bzw. der Titel (Index `middle`) bekommt.

    Die Uhr steht genau in der Bildschirmmitte, solange links und rechts Platz ist; sonst rückt die Gruppe zur Seite.
    Reicht der Platz zwischen den Bereichen links und rechts gar nicht, wird erst der Titel schmaler, dann fallen Module
    von außen weg (None). So überlappt nichts, auch nicht auf kleinen Bildschirmen."""
    room_left, room_right = left_end + margin, right_start - margin
    room = max(0, room_right - room_left)
    kept = [index for index, width in enumerate(widths) if width > 0 or index == middle]

    def span(indices) -> int:
        shown = [widths[index] for index in indices if widths[index] > 0]
        return sum(shown) + spacing * max(0, len(shown) - 1)

    mid_width = widths[middle]
    while span(kept) > room and any(index != middle for index in kept):
        modules = [index for index in kept if index != middle]
        # das Modul am weitesten von der Uhr weg zuerst, bei Gleichstand das rechte
        far = max(modules, key=lambda index: (abs(index - middle), index))
        kept.remove(far)
    if span(kept) > room:
        mid_width = room
    sizes = {index: (mid_width if index == middle else widths[index]) for index in kept}
    before = [index for index in kept if index < middle and sizes[index] > 0]
    after = [index for index in kept if index > middle and sizes[index] > 0]
    before_width = sum(sizes[index] + spacing for index in before)
    group = sum(sizes[index] for index in kept if sizes[index] > 0) + spacing * max(0, len([i for i in kept if sizes[i] > 0]) - 1)
    # ohne Uhr und Titel steht die ganze Gruppe mittig, sonst die Uhr selbst
    start = total // 2 - mid_width // 2 - before_width if mid_width > 0 else total // 2 - group // 2
    start = max(room_left, min(start, room_right - group))
    positions: list[int | None] = [None] * len(widths)
    x = start
    for index in kept:
        positions[index] = x
        if sizes[index] > 0:
            x += sizes[index] + spacing
    return positions, mid_width


OUTPUT_ROWS = 7
TOP_GLIDE_MS = 170
CENTER_CATCH = 24  # so weit neben der Mitte zählt ein gezogenes Modul noch zur Mitte
TEXT_MAX = 240  # breiter wird der eigene Text nicht, der Rest wird mit … gekürzt
# Rechtsklick öffnet bei diesen Symbolen dasselbe wie ein Linksklick (Bluetooth hat ein eigenes Rechtsklick-Ziel)
RIGHT_CLICK_OPENS = ("tray", "cloud", "mic", "network", "battery", "volume", "project", "quick", "nova", "bell", "weather")


class MicPopup(PopupPanel):
    """Wie das Lautstärke-Fenster, nur fürs Mikrofon: Pegel, stumm, Eingabegerät."""

    def __init__(self, ctx, theme_name: str):
        super().__init__(ctx, theme_name)
        self.setFixedWidth(280)
        head = QHBoxLayout()
        self.label = QLabel("Mikrofon", objectName="PanelTitle")
        head.addWidget(self.label, 1)
        self.mute = IconButton(G.MIC, "Stumm schalten")
        self.mute.setCheckable(True)
        self.mute.clicked.connect(self._toggle_mute)
        head.addWidget(self.mute)
        self.body.addLayout(head)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.valueChanged.connect(self._changed)
        self.body.addWidget(self.slider)
        self.users = QLabel(objectName="Muted")
        self.users.setWordWrap(True)
        self.body.addWidget(self.users)
        self.inputs_title = QLabel("Eingabegerät", objectName="Muted")
        self.inputs = AudioOutputs(OUTPUT_ROWS, "in", hide_single=False)
        self.inputs.switched.connect(self.load)
        self.inputs.failed.connect(self.inputs_title.setText)
        self.body.addWidget(self.inputs_title)
        self.body.addWidget(self.inputs)
        privacy = QPushButton("Mikrofon-Einstellungen", objectName="Secondary")
        privacy.clicked.connect(lambda: (self.dismiss(), win_api.shell_open("ms-settings:sound")))
        self.body.addWidget(privacy)

    def load(self, users: list | None = None) -> None:
        if users is not None:
            self.users.setText("Gerade aktiv: " + ", ".join(users) if users else "Keine App nutzt das Mikrofon.")
        state = system_status.read_mic_volume()
        self.slider.setEnabled(state is not None)
        self.mute.setEnabled(state is not None)
        if state is None:
            self.label.setText("Kein Mikrofon gefunden")
            return
        value, muted = state
        self.slider.blockSignals(True)
        self.slider.setValue(value)
        self.slider.blockSignals(False)
        self.mute.setChecked(muted)
        self._title(value, muted)

    def _title(self, value: int, muted: bool) -> None:
        self.label.setText("Mikrofon stumm" if muted else f"Mikrofon {value} %")
        self.mute.setText(G.MIC_OFF if muted else G.MIC)
        self.mute.setToolTip("Stummschaltung aufheben" if muted else "Stumm schalten")

    def show_at(self, anchor) -> None:
        self.inputs_title.setText("Eingabegerät")
        self.inputs.refresh()
        self.inputs_title.setVisible(self.inputs.count() > 0)
        super().show_at(anchor)

    def _changed(self, value: int) -> None:
        try:
            system_status.write_mic_volume(value)
        except Exception as exc:  # Gerät eben abgesteckt
            self.label.setText(f"Mikrofon nicht erreichbar: {exc}")
            return
        self._title(value, self.mute.isChecked())

    def _toggle_mute(self, muted: bool) -> None:
        try:
            system_status.set_mic_muted(muted)
        except Exception as exc:
            self.label.setText(f"Mikrofon nicht erreichbar: {exc}")
            return
        self._title(self.slider.value(), muted)


class VolumePopup(PopupPanel):
    def __init__(self, ctx, theme_name: str):
        super().__init__(ctx, theme_name)
        self.setFixedWidth(280)
        self.label = QLabel("Lautstärke", objectName="PanelTitle")
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.valueChanged.connect(self._changed)
        self.body.addWidget(self.label)
        self.body.addWidget(self.slider)
        self.outputs_title = QLabel("Audiogeräte", objectName="Muted")
        self.outputs = AudioDevices(OUTPUT_ROWS)
        self.outputs.switched.connect(self._switched)
        self.outputs.failed.connect(self.outputs_title.setText)
        self.body.addWidget(self.outputs_title)
        self.body.addWidget(self.outputs)
        mixer = QPushButton("Lautstärke der Apps", objectName="Secondary")
        mixer.clicked.connect(lambda: (self.dismiss(), ctx.open_settings_at("Audio")))
        self.body.addWidget(mixer)

    def show_at(self, anchor) -> None:
        self.outputs_title.setText("Audiogeräte")
        self.outputs.refresh()
        super().show_at(anchor)

    def _switched(self) -> None:
        volume = system_status.read_volume()  # jedes Gerät hat seine eigene Lautstärke
        if volume:
            self.set_value(volume[0])

    def set_value(self, value: int) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(value)
        self.slider.blockSignals(False)
        self.label.setText(f"Lautstärke {value} %")

    def _changed(self, value: int) -> None:
        system_status.write_volume(value)
        self.label.setText(f"Lautstärke {value} %")


class NetworkPopup(PopupPanel):
    def __init__(self, ctx, theme_name: str):
        super().__init__(ctx, theme_name)
        self.setFixedWidth(280)
        self.title = QLabel(objectName="PanelTitle")
        self.name = QLabel(objectName="MediaTitle")
        self.detail = QLabel(objectName="Muted")
        self.detail.setWordWrap(True)
        self.wifi = QPushButton(objectName="Secondary")
        self.wifi.clicked.connect(self._toggle_wifi)
        test = QPushButton("Speedtest und Statistik", objectName="Secondary")
        test.clicked.connect(lambda: (self.close(), ctx.open_settings_at("Netzwerk")))
        button = QPushButton("Netzwerkeinstellungen", objectName="Secondary")
        button.clicked.connect(lambda: (self.close(), win_api.shell_open("ms-settings:network")))
        for widget in (self.title, self.name, self.detail, self.wifi, test, button):
            self.body.addWidget(widget)
        self._names: NameLoader | None = None
        self._shown_name = ""

    def _toggle_wifi(self) -> None:
        self.ctx.status.set_wifi(not self.ctx.status.state["wifi"])

    def show_at(self, anchor, bar_gap: int = 0) -> None:
        if self._names is None:  # dauert eine Sekunde, das Fenster soll trotzdem sofort da sein
            self._names = NameLoader(self)
            self._names.loaded.connect(self._name_loaded)
            self._names.start()
        super().show_at(anchor, bar_gap)

    def _name_loaded(self, name: str) -> None:
        self._names = None
        self._shown_name = name
        self.name.setText(name)
        self.name.setVisible(bool(name))

    def refresh(self, state: dict) -> None:
        kind = state["net_kind"]
        self.title.setText({"wifi": "WLAN", "ethernet": "Ethernet"}.get(kind, "Nicht verbunden"))
        lines = [state["net_name"]] if state["net_name"] else []
        if kind == "wifi":
            lines.append(_wifi_ssid())
        wifi = state["wifi"]  # am Kabel braucht es keinen WLAN-Schalter
        self.wifi.setVisible(wifi is not None and kind != "ethernet" and self.ctx.has_feature("wifi"))
        self.wifi.setText("WLAN ausschalten" if wifi else "WLAN einschalten")
        if kind != "none":
            lines.append("Internet erreichbar" if state["online"] else "Kein Internetzugang")
        self.detail.setText("\n".join(line for line in lines if line))


def _wifi_ssid() -> str:
    try:
        out = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, timeout=3,
                             creationflags=subprocess.CREATE_NO_WINDOW).stdout.decode("cp850", "replace")
    except (OSError, subprocess.SubprocessError):
        return ""
    for line in out.splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "SSID":
            return value.strip()
    return ""


class WeatherPopup(PopupPanel):
    """Kleine Vorhersage für die nächsten Tage, aufgeklappt am Wetter-Modul der Topbar."""

    def __init__(self, ctx, theme_name: str):
        super().__init__(ctx, theme_name)
        self.setFixedWidth(280)
        self.title = QLabel(objectName="PanelTitle")
        self.now = QLabel(objectName="MediaTitle")
        self.detail = QLabel(objectName="Muted")
        self.detail.setWordWrap(True)
        self.days = QVBoxLayout()
        self.days.setSpacing(4)
        button = QPushButton("Ort ändern", objectName="Secondary")
        button.clicked.connect(lambda: (self.close(), ctx.open_settings_at("Topbar")))
        self.body.addWidget(self.title)
        self.body.addWidget(self.now)
        self.body.addWidget(self.detail)
        self.body.addLayout(self.days)
        self.body.addWidget(button)

    def refresh(self, state: dict) -> None:
        forecast = state.get("forecast")
        self.title.setText(state.get("place") or "Wetter")
        while self.days.count():
            row = self.days.takeAt(0)
            layout = row.layout()
            while layout is not None and layout.count():
                widget = layout.takeAt(0).widget()
                if widget is not None:
                    widget.deleteLater()
        if not forecast:
            self.now.setText("")
            self.now.setVisible(False)
            self.detail.setText({"off": "Lege in den Einstellungen einen Ort fest.", "loading": "Wetter wird geladen …",
                                 "missing": "Diesen Ort gibt es bei Open-Meteo nicht."}.get(state.get("status"),
                                                                                         "Das Wetter ist gerade nicht abrufbar."))
            return
        symbol, text = weather.describe(forecast["code"], forecast["day"])
        self.now.setVisible(True)
        self.now.setText(f"{symbol}  {weather.format_temp(forecast['temp'])}")
        stamp = QDateTime.fromSecsSinceEpoch(int(state.get("time") or 0)).toString("HH:mm")
        self.detail.setText(f"{text} · Stand {stamp}")
        for index, (date, code, high, low) in enumerate(forecast["days"]):
            row = QHBoxLayout()
            day = QDate.fromString(date, "yyyy-MM-dd")
            name = QLabel("Heute" if index == 0 else QLocale().toString(day, "dddd"), objectName="MenuRowLabel")
            icon = QLabel(weather.describe(code)[0])
            icon.setToolTip(weather.describe(code)[1])
            temps = QLabel(f"{weather.format_temp(high)} / {weather.format_temp(low)}", objectName="Muted")
            temps.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row.addWidget(name, 1)
            row.addWidget(icon)
            row.addWidget(temps)
            self.days.addLayout(row)


class VolumeButton(IconButton):
    """Mausrad regelt die Lautstärke direkt, ohne das Popup zu öffnen."""

    def __init__(self, on_wheel):
        super().__init__(G.VOLUME, "Lautstärke")
        self._on_wheel = on_wheel

    def wheelEvent(self, event) -> None:
        self._on_wheel(2 if event.angleDelta().y() > 0 else -2)
        event.accept()


class BluetoothButton(IconButton):
    def contextMenuEvent(self, event) -> None:
        win_api.shell_open("ms-settings:bluetooth")


class TopBar(BarWindow):
    SIZE_KEY = "bar"
    AUTO_HIDE_FIELD = "topbar_auto_hide"

    def __init__(self, ctx, screen, edge: str, theme_name: str = ""):
        super().__init__(ctx, screen, edge, theme_name)
        self._volume_popup: VolumePopup | None = None
        self._network_popup: NetworkPopup | None = None
        self._quick_popup: QuickPanel | None = None
        self._window_popup: WindowPanel | None = None
        self._account_popup: AccountPanel | None = None
        self._mic_popup: MicPopup | None = None
        self._top_press: tuple[str, QPoint] | None = None
        self._top_drag = ""
        self._top_grab = QPoint()
        self._top_glides: dict = {}
        self._state: dict = {}
        self._workspace_signature = None

        row = QHBoxLayout(self.root)
        row.setContentsMargins(6, 0, 6, 0)
        row.setSpacing(2)

        self.user = QPushButton(_user_name(), objectName="UserLabel")
        self.user.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.user.setToolTip("Benutzer")
        self.user.clicked.connect(self._user_clicked)
        self.workspace_box = QWidget(self.root)
        self.workspaces = QHBoxLayout(self.workspace_box)
        self.workspaces.setContentsMargins(0, 0, 0, 0)
        self.workspaces.setSpacing(2)
        self.left_row = QHBoxLayout()  # Bereich links; die Module darin stellt _arrange_items hinein
        self.left_row.setSpacing(2)
        row.addLayout(self.left_row)
        row.addStretch(1)

        # Liegt über der Leiste statt in der Zeile: Sonst schieben die Symbole rechts den Text aus der Mitte.
        self.center = QLabel(self.root, objectName="CenterLabel")
        self.center.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.center.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._center_full = ""  # ungekürzter Text der Mitte; _place_center kürzt, wenn der Platz nicht reicht
        self._center_span = (0, 0)
        OpensCalendar(ctx, self.center)  # steht die Uhr in der Mitte, öffnet ein Klick darauf den Kalender

        self.chevron = IconButton(G.CHEVRON_UP, "Versteckte Symbole")
        self._tray_was_open = False
        self._tray_open_on_enter = False
        self._tray_pressed_at = 0.0
        self._tray_place_timer = QTimer(self, interval=25)
        self._tray_place_timer.timeout.connect(self._place_tray_step)
        self._tray_place_ticks = 0
        self._tray_placed_once = False
        self.chevron.installEventFilter(self)
        self.chevron.pressed.connect(self._remember_tray)
        self.chevron.clicked.connect(self._toggle_tray)
        self.cloud = IconButton(G.CLOUD, "Cloud-Synchronisierung")
        self.cloud.clicked.connect(self._open_cloud)
        self.mic = IconButton(G.MIC, "Mikrofon wird nicht verwendet")
        self.mic.clicked.connect(self._show_mic)
        self.network = IconButton(G.ETHERNET, "Netzwerk")
        self.network.clicked.connect(self._show_network)
        self.bluetooth = BluetoothButton(G.BLUETOOTH, "Bluetooth")
        self.bluetooth.clicked.connect(self._toggle_bluetooth)
        self.battery = IconButton(G.BATTERY, "Akku")
        self.battery.clicked.connect(lambda: win_api.shell_open("ms-settings:batterysaver"))
        self.battery_level = QLabel(objectName="ClockDate")
        self.volume = VolumeButton(self._change_volume)
        self.volume.clicked.connect(self._show_volume)
        # Sprachanzeige wie „DEU“: zeigt die Tastatur des Fensters im Vordergrund, ein Klick schaltet weiter
        self.lang = QPushButton("", objectName="UserLabel")
        self.lang.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.lang.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lang.setToolTip("Tastatur-Sprache wechseln")
        self.lang.clicked.connect(self._next_language)
        self._lang_window = 0
        self.project = IconButton(G.DISPLAY, "Bildschirm projizieren")
        self.project.clicked.connect(win_api.open_projection)
        self.snip = IconButton(SNIP_GLYPH, "Ausschneiden (Screenshot)")
        self.snip.clicked.connect(win_api.open_snipping)

        self.focus_time = QLabel(objectName="ClockDate")
        self.focus_time.hide()
        self.quick = IconButton(G.QUICK, "Schnelleinstellungen")
        self.quick.clicked.connect(self._show_quick)
        self.nova = NovaButton(ctx, NOVA_ICON)
        self.nova.clicked.connect(ctx.nova.toggle)
        self.bell = IconButton(G.BELL, "Benachrichtigungen")
        self.bell.clicked.connect(lambda: ctx.notification_panel.open_on(self.bar_screen))
        self.bell_count = QLabel(objectName="ClockDate")
        # Module mit Text: CPU, RAM, Wetter und eigener Text
        self.cpu = self._module_button("CPU-Auslastung", lambda: win_api.shell_open("taskmgr.exe"))
        self.ram = self._module_button("RAM-Auslastung", lambda: win_api.shell_open("taskmgr.exe"))
        self.weather = self._module_button("Wetter", self._show_weather)
        self.custom_text = self._module_button("", None)
        self._weather_popup: WeatherPopup | None = None
        self._weather_service: weather.WeatherService | None = None
        self.status_row = QHBoxLayout()
        self.status_row.setSpacing(2)
        row.addLayout(self.status_row)
        self._items = {"tray": [self.chevron], "cloud": [self.cloud], "mic": [self.mic], "lang": [self.lang], "network": [self.network],
                       "bluetooth": [self.bluetooth], "battery": [self.battery, self.battery_level], "volume": [self.volume],
                       "project": [self.project], "snip": [self.snip],
                       "quick": [self.focus_time, self.quick], "nova": [self.nova], "bell": [self.bell, self.bell_count],
                       "user": [self.user], "workspaces": [self.workspace_box], "cpu": [self.cpu], "ram": [self.ram],
                       "weather": [self.weather], "text": [self.custom_text], MIDDLE: [self.center]}
        self._zones: dict[str, list[str]] = {}
        self._layout = (self.bar_size(), self.auto_hides())
        # Ohne Eltern wäre jedes Icon kurz ein eigenes kleines Fenster, sobald es vor dem Einsortieren sichtbar wird
        for widgets in self._items.values():
            for widget in widgets:
                if widget.parent() is None:
                    widget.setParent(self.root)
                    widget.hide()

        self.clock = QWidget()
        self.clock_box = QBoxLayout(QBoxLayout.Direction.TopToBottom, self.clock)
        self.clock_box.setContentsMargins(8, 0, 2, 0)
        self.clock_box.setSpacing(0)
        self.time_label = QLabel(objectName="ClockTime")
        self.date_label = QLabel(objectName="ClockDate")
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.date_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.clock_box.addWidget(self.time_label)
        self.clock_box.addWidget(self.date_label)
        row.addWidget(self.clock)
        OpensCalendar(ctx, self.clock)  # Klick auf die Uhr zeigt den Kalender

        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        ctx.status.updated.connect(self.update_status)
        ctx.focus.changed.connect(self._update_focus)
        ctx.config.changed.connect(self._on_config)
        ctx.notifications.updated.connect(self._update_bell)
        self._on_config("profile")
        self._update_focus()
        self.update_status(ctx.status.state)
        self._tick()

    def set_theme_name(self, name: str) -> None:
        self._volume_popup = self._network_popup = self._quick_popup = self._window_popup = None  # entstehen neu
        self._account_popup = self._mic_popup = self._weather_popup = None
        super().set_theme_name(name)

    def on_meta_changed(self, meta: dict) -> None:
        self._arrange_clock()
        self._show_cloud()

    def bar_size(self) -> int:
        return self.option("topbar_height") or super().bar_size()

    def contextMenuEvent(self, event) -> None:
        child = self.root.childAt(self.root.mapFromGlobal(event.globalPos()))
        key = self._item_key(child)
        if key in RIGHT_CLICK_OPENS and child.isEnabled():
            child.click()  # Rechtsklick auf ein Symbol öffnet sein Menü, nicht das der Leiste
            return
        menu = themed_menu(self.ctx, self, self.theme_name)
        action = menu.addAction("Automatisch ausblenden")
        action.setCheckable(True)
        action.setChecked(self.auto_hides())
        action.triggered.connect(lambda on: self.ctx.config.set_monitor(self.screen_id, "topbar_auto_hide", on))
        menu.addAction("Topbar-Einstellungen", lambda: self.ctx.open_settings_at("Topbar"))
        menu.popup(event.globalPos())
        win_api.force_foreground(int(menu.winId()))

    def _arrange_clock(self) -> None:
        one_line = self.meta()["compact"] == "1" or self.option("clock_lines") == "one"
        self.clock_box.setDirection(QBoxLayout.Direction.LeftToRight if one_line else QBoxLayout.Direction.TopToBottom)
        self.clock_box.setSpacing(6 if one_line else 0)
        self.clock.setVisible(self.option("clock_place") == "top_right")
        self.time_label.setVisible(self.option("clock_style") != "date")
        self.date_label.setVisible(self.option("clock_style") != "time")

    def _arrange_items(self, zones: dict[str, list[str]] | None = None, animate: bool = False) -> None:
        """Verteilt die Module auf links, Mitte und rechts. Links und rechts ordnen Layouts, die Mitte _place_center."""
        zones = zones if zones is not None else top_zones(self.ctx.config.monitor(self.screen_id))
        if zones == self._zones:
            return
        # was mangels Platz aus dem Bild geschoben war, soll nicht von dort hereinfliegen
        before = {widget: widget.pos() for widgets in self._items.values() for widget in widgets
                  if widget.isVisible() and widget.x() > -5000}
        self._zones = zones
        rows = {"left": self.left_row, "right": self.status_row}
        for zone in ZONES:
            for item in zones[zone]:
                for widget in self._items[item]:
                    # alle Module sind Kinder der Leiste: Umziehen in einen anderen Bereich hängt nichts um,
                    # so bleibt beim Ziehen die Maus am Modul
                    self.left_row.removeWidget(widget)
                    self.status_row.removeWidget(widget)
                    if zone in rows:
                        rows[zone].addWidget(widget)
                    if isinstance(widget, QAbstractButton) and widget.property("topDrag") is None:
                        widget.setProperty("topDrag", True)
                        widget.installEventFilter(self)  # mit der Maus verschiebbar, wie die Knöpfe der Taskbar
        self.root.layout().activate()
        self._place_center()
        if animate and duration_of(self.ctx.config):
            held = self._items[self._top_drag][0] if self._top_drag else None
            for widget, old in before.items():
                if widget is not held:
                    self._top_glide(widget, old)

    @property
    def _arranged(self) -> list[str]:
        """Die Symbole rechts in ihrer Reihenfolge (wie vor 4.8)."""
        return self._zones.get("right", [])

    # --- Module umstellen ---------------------------------------------------------------------------
    def _item_key(self, widget) -> str:
        if not isinstance(widget, QAbstractButton):
            return ""
        if widget.parentWidget() is self.workspace_box:
            return "workspaces"  # an jedem Arbeitsflächen-Knopf lässt sich die ganze Gruppe ziehen
        return next((key for key, widgets in self._items.items() if widget in widgets), "")

    def _mover(self, key: str, watched: QWidget) -> QWidget:
        return self.workspace_box if key == "workspaces" else watched

    def _top_glide(self, widget: QWidget, start: QPoint) -> None:
        end = widget.pos()
        if start == end:
            return
        animation = self._top_glides.get(widget)
        if animation is None:
            animation = self._top_glides[widget] = QPropertyAnimation(widget, b"pos", self)
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            animation.setDuration(TOP_GLIDE_MS)
        animation.stop()
        animation.setStartValue(start)
        animation.setEndValue(end)
        animation.start()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.chevron:
            # Tray-^-Fix (3.9): Zustand beim Hineinfahren merken, gegen das Light-Dismiss-Rennen.
            if event.type() == QEvent.Type.Enter:
                self._tray_open_on_enter = bool(win_api.tray_overflow_window())
            elif event.type() == QEvent.Type.Leave:
                self._tray_open_on_enter = False
        key = self._item_key(watched)
        if not key:
            return super().eventFilter(watched, event)
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self._top_press = (key, event.globalPosition().toPoint())
        elif kind == QEvent.Type.MouseMove and self._top_press and self._top_press[0] == key:
            point = event.globalPosition().toPoint()
            mover = self._mover(key, watched)
            if not self._top_drag and (point - self._top_press[1]).manhattanLength() >= QApplication.startDragDistance():
                self._top_drag = key
                self._top_grab = point - mover.mapToGlobal(QPoint(0, 0))
                mover.raise_()
                watched.setDown(False)
            if self._top_drag:
                self._drag_top(mover, point)
                return True
        elif kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            dragged = self._top_drag
            self._top_press = None
            if dragged:
                self._finish_top(self._mover(key, watched))
                return True  # kein Klick nach dem Ziehen
        return super().eventFilter(watched, event)

    def _zone_at(self, x: int) -> str:
        """Bereich unter der Maus (x global): nahe der Mitte die Mitte, sonst die nähere Hälfte."""
        local = self.root.mapFromGlobal(QPoint(x, 0)).x()
        left, right = self._center_span
        if left - CENTER_CATCH <= local <= right + CENTER_CATCH:
            return "center"
        return "left" if local < self.root.width() / 2 else "right"

    def _drag_top(self, widget: QWidget, point: QPoint) -> None:
        local = widget.parentWidget().mapFromGlobal(point - self._top_grab)
        widget.move(local.x(), widget.y())
        mine = widget.mapToGlobal(widget.rect().center()).x()
        zone = self._zone_at(mine)
        centers = []
        for key in self._zones.get(zone, []):
            if key == self._top_drag:
                continue
            shown = [w for w in self._items[key] if w.isVisible() and (key != MIDDLE or w.text())]
            if shown:
                centers.append((key, shown[0].mapToGlobal(shown[0].rect().center()).x()))
        place = sum(mine > x for _key, x in centers)
        anchor = centers[place - 1][0] if place > 0 else None
        zones = {name: [key for key in keys if key != self._top_drag] for name, keys in self._zones.items()}
        zones[zone].insert(zones[zone].index(anchor) + 1 if anchor else 0, self._top_drag)
        if zones != self._zones:
            held = widget.pos()
            self._arrange_items(zones, animate=True)
            widget.move(held)  # bleibt unter der Maus, die anderen machen Platz

    def _finish_top(self, widget: QWidget) -> None:
        start = widget.pos()
        self._top_drag = ""
        self.root.layout().activate()
        self._place_center()
        self._top_glide(widget, start)
        store_zones(self.ctx.config, self.screen_id, self._zones)

    def _module_button(self, tip: str, clicked) -> QPushButton:
        """Modul mit Text statt Symbol, im Stil der Sprachanzeige."""
        button = QPushButton("", self.root, objectName="UserLabel")
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        if tip:
            button.setToolTip(tip)
        if clicked:
            button.clicked.connect(clicked)
        button.hide()
        return button

    def _side_edges(self) -> tuple[int, int]:
        """Wo der Bereich links endet und der rechts (samt Uhr) beginnt."""
        width = self.root.width()
        if self.root.layout().geometry().width() != width:
            return 0, width  # noch nie ausgelegt (Leiste nicht sichtbar): dann zählt die ganze Breite
        held = self._items[self._top_drag][0] if self._top_drag else None
        left_end, right_start = 0, width
        for zone in ("left", "right"):
            for key in self._zones.get(zone, []):
                for widget in self._items[key]:
                    if widget.isHidden() or widget is held:
                        continue
                    if zone == "left":
                        left_end = max(left_end, widget.geometry().right())
                    else:
                        right_start = min(right_start, widget.x())
        if not self.clock.isHidden():
            right_start = min(right_start, self.clock.x())
        return left_end, right_start

    def _place_center(self) -> None:
        """Mitte: Uhr oder Titel genau in der Bildschirmmitte, die Module der Mitte davor und dahinter."""
        if self._center_full and self.center.text() != self._center_full:
            self.center.setText(self._center_full)
        held = self._items[self._top_drag][0] if self._top_drag else None
        widgets = [widget for key in self._zones.get("center", [MIDDLE]) for widget in self._items[key]]
        middle = widgets.index(self.center)
        widths = []
        for widget in widgets:
            if widget is self.center:
                widths.append(widget.sizeHint().width() if widget.text() else 0)
            else:
                widths.append(0 if widget.isHidden() or widget is held else widget.sizeHint().width())
        left_end, right_start = self._side_edges()
        positions, label_width = center_layout(self.root.width(), left_end, right_start, widths, middle)
        height = self.root.height()
        if label_width < widths[middle]:
            source = self._center_full or self.center.text()
            self.center.setText(self.center.fontMetrics().elidedText(source, Qt.TextElideMode.ElideRight, label_width))
        span = []
        for widget, x, width in zip(widgets, positions, widths):
            if widget is held:
                continue
            if widget is self.center:
                widget.setGeometry(x if x is not None else 0, 0, label_width, height)
            elif x is None:
                widget.move(-10000, widget.y())  # kein Platz: aus dem Bild, statt etwas zu überdecken
                continue
            elif width:
                size = widget.sizeHint()
                size_h = min(size.height(), height)
                widget.setGeometry(x, (height - size_h) // 2, width, size_h)
            if x is not None and (width or widget is self.center):
                span.append((x, x + (label_width if widget is self.center else width)))
        if span and any(right > left for left, right in span):
            self._center_span = (min(left for left, _ in span), max(right for _, right in span))
        else:
            self._center_span = (self.root.width() // 2 - 40, self.root.width() // 2 + 40)

    def shows_weather(self) -> bool:
        return bool(self.option("show_weather"))

    def _apply_modules(self) -> None:
        """Sichtbarkeit und Inhalt der Text-Module (CPU, RAM, Wetter, eigener Text)."""
        self.cpu.setVisible(self.option("show_cpu"))
        self.ram.setVisible(self.option("show_ram"))
        text = (self.option("top_text") or "").strip()
        self.custom_text.setVisible(self.option("show_top_text") and bool(text))
        shown = self.custom_text.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, TEXT_MAX)
        if self.custom_text.text() != shown:
            self.custom_text.setText(shown)
        self.custom_text.setToolTip(text if shown != text else "")
        self.weather.setVisible(self.shows_weather())
        if self.shows_weather():
            if self._weather_service is None:
                self._weather_service = weather.service(self.ctx)
                self._weather_service.changed.connect(self._update_weather)
            self._weather_service.start()
            self._update_weather(self._weather_service.state)
        self._update_load(self._state)

    def _update_load(self, state: dict) -> None:
        """CPU und RAM aus der Statusabfrage, die ohnehin jede Sekunde läuft; kein eigener Takt."""
        for button, value, name in ((self.cpu, state.get("cpu"), "CPU"), (self.ram, state.get("ram"), "RAM")):
            if button.isHidden() or value is None:
                continue
            text = f"{name} {round(value)}%"
            if button.text() != text:
                button.setText(text)
                # wächst nur: sonst wackeln die Nachbarn, wenn die Zahl mal ein-, mal zweistellig ist
                button.setMinimumWidth(max(button.minimumWidth(), button.sizeHint().width()))
        if not self.ram.isHidden() and state.get("ram_total"):
            used, total = state.get("ram_used", 0) / 2 ** 30, state["ram_total"] / 2 ** 30
            self.ram.setToolTip(f"Arbeitsspeicher: {used:.1f} von {total:.1f} GB belegt")
        if not self.cpu.isHidden() and state.get("cpu") is not None:
            self.cpu.setToolTip(f"Prozessor: {round(state['cpu'])} % ausgelastet")

    def _update_weather(self, state: dict) -> None:
        if not isValid(self):
            return
        forecast = state.get("forecast")
        status = state.get("status")
        if forecast:
            symbol, text = weather.describe(forecast["code"], forecast["day"])
            label = f"{symbol} {weather.format_temp(forecast['temp'])}"
            tip = f"{state.get('place') or translate('Wetter')}: {translate(text)}"  # Ortsname bleibt, wie er ist
        elif status == "off":
            label, tip = "Wetter", "Ort für das Wetter in den Einstellungen festlegen"
        elif status == "loading":
            label, tip = "…", "Wetter wird geladen"
        elif status == "missing":
            label, tip = "Ort?", "Ort nicht gefunden"
        else:
            label, tip = "–", "Das Wetter ist gerade nicht abrufbar."
        if self.weather.text() != label:
            self.weather.setText(label)
        self.weather.setToolTip(tip)
        if self._weather_popup is not None and self._weather_popup.isVisible():
            self._weather_popup.refresh(state)
        self._place_center()

    def _show_weather(self) -> None:
        service = self._weather_service
        if service is None or service.state.get("status") == "off":
            self.ctx.open_settings_at("Topbar")
            return
        if self._weather_popup is None:
            self._weather_popup = WeatherPopup(self.ctx, self.theme_name)
        self._weather_popup.toggle_at(self.weather, lambda: self._weather_popup.refresh(service.state))

    def _show_cloud(self) -> None:
        running = bool(self._state.get("cloud"))
        self.cloud.setVisible(running and self.option("show_cloud") and self.meta()["compact"] != "1")

    def item_on(self, item: str) -> bool:
        return self.option(TOP_ITEMS[item][0]) and (item not in TOP_NEEDS or self.ctx.has_feature(TOP_NEEDS[item]))

    def _apply_items(self) -> None:
        self.mic.setVisible(self.item_on("mic"))
        self.volume.setVisible(self.item_on("volume"))
        self.bluetooth.setVisible(self.item_on("bluetooth") and self._state.get("bluetooth") is not None)
        battery = self._state.get("battery")
        self.battery.setVisible(self.item_on("battery") and battery is not None)
        self.battery_level.setVisible(self.battery.isVisibleTo(self))
        if battery:
            percent, charging = battery
            self.battery.setText(hardware.battery_glyph(percent, charging))
            self.battery_level.setText(f"{percent}%")
            set_prop(self.battery, "alert", percent < LOW_BATTERY and not charging)
            self.battery.setToolTip(f"Akku {percent} %, lädt" if charging else f"Akku {percent} %")

    def _on_config(self, key: str) -> None:
        if key == "nova.enabled":
            key = "profile"
        if key == "hide_missing_hardware":
            self._apply_items()
        if key == "profile":
            self.user.setVisible(self.option("show_user"))
            self.quick.setVisible(self.option("show_quick"))
            self.nova.setVisible(self.option("show_nova") and self.ctx.nova_enabled())
            self.chevron.setVisible(self.option("show_tray"))
            self.network.setVisible(self.option("show_network"))
            self.project.setVisible(self.option("show_project"))
            self.snip.setVisible(self.option("show_snip"))
            self._update_language()
            self._apply_items()
            self._apply_modules()
            self._show_cloud()
            self._arrange_items()
            self._arrange_clock()
            layout = (self.bar_size(), self.auto_hides())
            if self._registered and layout != self._layout:
                self._layout = layout
                self.reposition()
                self._sync_auto_hide()
            self.user.setEnabled(self.option("show_windows"))
            self.user.setToolTip("Benutzer" if self.option("user_click") == "account" else "Aktive Fenster")
            self._workspace_signature = None
            self._tick()
            self._update_workspaces(self.ctx.status.state["desktops"])
        if key == "profile" or key.startswith("notifications."):
            self._update_bell()

    def _update_bell(self) -> None:
        shown = self.option("show_notifications")
        count = len(visible_notices(self.ctx.notifications.notices, self.ctx.config.get("notifications.hidden")))
        self.bell.setVisible(shown)
        self.bell.setToolTip(f"Benachrichtigungen: {count}")
        self.bell_count.setText(str(count))
        self.bell_count.setVisible(shown and count > 0 and self.ctx.config.get("notifications.show_count"))

    def _update_language(self) -> None:
        hwnd = win_api.foreign_foreground()
        if hwnd:
            self._lang_window = hwnd  # beim Klick auf die Topbar zählt das Fenster davor
        text = ""
        if self.option("show_language") and self._lang_window:
            short = win_api.language_short(win_api.keyboard_language(self._lang_window))
            text = language_label(short, win_api.keyboard_language_count())
        if self.lang.text() != text:
            self.lang.setText(text)
        self.lang.setVisible(bool(text))

    def _next_language(self) -> None:
        if win_api.next_keyboard_language(self._lang_window):
            QTimer.singleShot(300, self._update_language)

    def peek(self) -> None:
        super().peek()
        self._tick()

    def _tick(self) -> None:
        if self.behind_game():
            return  # im Spiel nicht jede Sekunde Uhr, Titel und Sprache abfragen
        self._update_language()
        now, date = format_clock(QDateTime.currentDateTime(), self.option("clock_seconds"))
        self.time_label.setText(now)
        self.date_label.setText(date)
        mode = self.option("center")
        clock_here = self.option("clock_place") == "top_center"
        # Nur die Uhr ist anklickbar; ein Fenstertitel in der Mitte bleibt durchlässig für Klicks auf die Leiste.
        if self.center.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents) == clock_here:
            self.center.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, not clock_here)
        if clock_here:
            text = format_center(QDateTime.currentDateTime(), self.option("clock_seconds"), self.option("clock_style"))
        elif mode == "title":
            # Nur dort, wo das Fenster liegt: Der Titel gehört nicht auf die anderen Bildschirme.
            here = win_api.foreground_on(native_rect(self.bar_screen))
            title = win_api.foreground_title() if here else ""
            text = self.center.fontMetrics().elidedText(title, Qt.TextElideMode.ElideMiddle, 520)
        else:
            text = ""
        self._center_full = text
        self.center.setText(text)
        self._place_center()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place_center()

    def update_status(self, state: dict) -> None:
        self._state = state
        self._update_load(state)
        users = state["mic"]
        set_prop(self.mic, "active", bool(users))
        set_prop(self.mic, "off", not users)
        self.mic.setToolTip("Mikrofon aktiv: " + ", ".join(users) if users else "Mikrofon wird nicht verwendet")

        cloud = state["cloud"]
        self._show_cloud()
        self.cloud.setToolTip("Läuft: " + ", ".join(cloud))

        kind = state["net_kind"]
        self.network.setText({"wifi": G.WIFI, "ethernet": G.ETHERNET}.get(kind, G.NO_NET))
        offline = kind == "none" or state["online"] is False
        set_prop(self.network, "alert", offline)
        self.network.setToolTip("Keine Internetverbindung" if offline else f"Verbunden: {state['net_name']}")

        bluetooth = state["bluetooth"]
        self._apply_items()
        set_prop(self.bluetooth, "off", not bluetooth)
        self.bluetooth.setToolTip("Bluetooth an" if bluetooth else "Bluetooth aus")

        volume = state["volume"]
        muted = state["muted"] or volume == 0
        self.volume.setText(hardware.volume_glyph(volume, muted))
        self.volume.setToolTip("Stumm" if state["muted"] else f"Lautstärke {volume} %")
        if self._volume_popup and self._volume_popup.isVisible() and not self._volume_popup.slider.isSliderDown():
            self._volume_popup.set_value(volume or 0)
        self._update_workspaces(state["desktops"])

    def _update_workspaces(self, desktops: tuple[int, int]) -> None:
        visible = self.option("show_workspaces")
        signature = (desktops, visible)
        if signature == self._workspace_signature:
            return
        self._workspace_signature = signature
        while self.workspaces.count():
            self.workspaces.takeAt(0).widget().deleteLater()
        count, current = desktops
        self._chips_ready(visible and count >= 2)
        if not visible or count < 2:  # bei nur einem Desktop gibt es nichts zu wechseln
            return
        for index in range(count):
            chip = QPushButton(str(index + 1), objectName="WorkspaceChip")
            chip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            chip.setProperty("current", index == current)
            chip.setToolTip(f"Arbeitsfläche {index + 1}")
            chip.clicked.connect(lambda _=False, i=index: win_api.switch_virtual_desktop(i - current))
            chip.installEventFilter(self)  # an den Knöpfen lässt sich die Gruppe verschieben
            self.workspaces.addWidget(chip)

    def _chips_ready(self, shown: bool) -> None:
        """Ohne Knöpfe nimmt die Gruppe keinen Platz ein; die Mitte rückt nach."""
        if self.workspace_box.isHidden() == shown:
            self.workspace_box.setVisible(shown)
            QTimer.singleShot(0, self._place_center)

    def _user_clicked(self) -> None:
        """Oben links: Benutzer-Bereich (Standard) oder wie früher gleich die offenen Fenster."""
        if self.option("user_click") == "windows":
            self._show_window_menu()
            return
        if self._account_popup is None:
            self._account_popup = AccountPanel(self.ctx, self.theme_name, self._show_window_menu)
        self._account_popup.open_at(self.user)

    def _show_window_menu(self) -> None:
        if self._window_popup is None:
            self._window_popup = WindowPanel(self.ctx, self.theme_name)
        self._window_popup.open_at(self.user)

    def _show_quick(self) -> None:
        if self._quick_popup is None:
            self._quick_popup = QuickPanel(self.ctx, self.theme_name)
        self._quick_popup.toggle_at(self.quick, self._quick_popup.refresh)

    def _update_focus(self) -> None:
        focus = self.ctx.focus
        set_prop(self.quick, "active", focus.active)
        self.focus_time.setVisible(focus.active)
        self.focus_time.setText(format_remaining(focus.remaining))
        self.quick.setToolTip(f"Fokus: noch {format_remaining(focus.remaining)}" if focus.active
                              else "Schnelleinstellungen")

    def _keeps_open(self) -> bool:
        return super()._keeps_open() or bool(win_api.tray_overflow_window())

    def undock(self) -> None:
        self.timer.stop()
        self._tray_place_timer.stop()
        super().undock()

    def _remember_tray(self) -> None:
        # Muss beim Drücken feststehen: Windows schließt das Fenster oft schon vor dem Loslassen.
        self._tray_pressed_at = time.monotonic()
        self._tray_was_open = bool(win_api.tray_overflow_window()) or self._tray_open_on_enter
        self._tray_open_on_enter = False

    def _toggle_tray(self) -> None:
        was_open = self._tray_was_open or (time.monotonic() - self._tray_pressed_at > 0.5 and bool(win_api.tray_overflow_window()))
        self._tray_was_open = False
        self._tray_open_on_enter = False
        if was_open:
            # Nie erneut öffnen: Enter würde sonst das markierte Tray-Symbol auslösen.
            self._tray_place_timer.stop()
            if win_api.tray_overflow_window():
                win_api.close_tray_overflow()
            return
        win_api.open_tray_overflow_async()
        self._tray_place_ticks = 0
        self._tray_placed_once = False
        self._tray_place_timer.start()
        self._place_tray_step()

    def _place_tray(self, tick: int = 0) -> None:
        self._tray_place_ticks = tick
        self._tray_placed_once = False
        self._tray_place_timer.start()
        self._place_tray_step()

    def _place_tray_step(self) -> None:
        """Windows öffnet den Überlauf an der ausgeblendeten Taskleiste - wir holen ihn unter den Pfeil.

        Mehrfach, weil Explorer die Position während der Einblend-Animation noch einmal setzt.
        """
        hwnd = win_api.tray_overflow_window()
        if hwnd:
            if not self._tray_placed_once:
                self._tray_placed_once = True
                self._tray_place_ticks = 0  # erst ab dem Erscheinen zählen
            win_api.move_window(hwnd, *self._tray_position(hwnd))
        elif self._tray_placed_once:
            self._tray_place_timer.stop()
            return
        self._tray_place_ticks += 1
        if self._tray_place_ticks >= (TRAY_PLACE_TICKS if self._tray_placed_once else TRAY_WAIT_TICKS):
            self._tray_place_timer.stop()

    def _tray_position(self, hwnd: int) -> tuple[int, int]:
        left, top, right, bottom = win_api.window_rect(hwnd)
        width, height = right - left, bottom - top
        corner = self.chevron.mapToGlobal(self.chevron.rect().bottomRight())
        screen = self.bar_screen
        anchor_x, anchor_y = native_point(screen, corner.x(), corner.y())
        monitor = native_rect(screen)
        x = max(monitor[0] + 4, min(anchor_x - width, monitor[2] - width - 4))
        if self.edge == "top":
            y = anchor_y - self.slide_offset + 8
        else:
            chevron_top = self.chevron.mapToGlobal(self.chevron.rect().topLeft())
            chevron_top_y = native_point(screen, chevron_top.x(), chevron_top.y())[1]
            y = chevron_top_y - self.slide_offset - height - 8
        top_limit = monitor[1] + 4
        bottom_limit = max(top_limit, monitor[3] - height - 4)
        y = max(top_limit, min(y, bottom_limit))
        return x, y

    def _open_cloud(self) -> None:
        folder = os.environ.get("OneDrive")
        if folder and os.path.isdir(folder):
            launch(self.ctx, folder)

    def _toggle_bluetooth(self) -> None:
        self.ctx.status.set_bluetooth(not self._state.get("bluetooth"))

    def _change_volume(self, delta: int) -> None:
        value = (self._state.get("volume") or 0) + delta
        value = max(0, min(100, value))
        self._state["volume"] = value
        system_status.write_volume(value)
        self.volume.setToolTip(f"Lautstärke {value} %")

    def _show_volume(self) -> None:
        if self._volume_popup is None:
            self._volume_popup = VolumePopup(self.ctx, self.theme_name)
        self._volume_popup.set_value(self._state.get("volume") or 0)
        self._volume_popup.toggle_at(self.volume)

    def _show_mic(self) -> None:
        if self._mic_popup is None:
            self._mic_popup = MicPopup(self.ctx, self.theme_name)
        self._mic_popup.load(list(self._state.get("mic") or []))
        self._mic_popup.toggle_at(self.mic)

    def _show_network(self) -> None:
        if self._network_popup is None:
            self._network_popup = NetworkPopup(self.ctx, self.theme_name)
        self._network_popup.refresh(self._state)
        self._network_popup.toggle_at(self.network)
