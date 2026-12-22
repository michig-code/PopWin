"""„Look an Freunde schicken“: Vorschaubild zeichnen, Datei speichern, fremde Datei ansehen und übernehmen."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor, QGuiApplication, QImage, QImageReader, QLinearGradient, QPainter, QPixmap,
)
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from core import i18n, look, win_api
from core.monitor_manager import screen_key
from ui.window_frame import NativeWindow

SCENE = (960, 540)
SHOWN = 560
GLYPHS = {"start": "\uE80F", "search": "\uE721", "media": "\uE8D6", "nova": "\uECCB", "trash": "\uE74D", "desktop": "\uE7F4"}
SHOW_FIELDS = {"start": "show_start", "search": "show_search", "media": "show_media", "nova": "show_nova_button",
               "trash": "show_recycle", "desktop": "show_desktop"}
UNDO_MS = 30000


def primary_area() -> tuple[int, int, int, int]:
    area = QGuiApplication.primaryScreen().geometry()
    return area.x(), area.y(), area.width(), area.height()


def draw_preview(ctx, data: dict, widget_titles: dict[str, str]) -> QPixmap:
    """Nachgebaut aus echten Bausteinen im echten Stil statt abfotografiert: So ist nie ein Fenster oder Name zu sehen."""
    width, height = SCENE
    bars, theme = data[look.BARS], data[look.BARS].get("theme") or data[look.DESIGN].get("theme", "")
    dark = ctx.theme.mode != "light"
    meta = ctx.theme.meta(theme)
    scene = QWidget()
    scene.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    scene.setFixedSize(width, height)
    scene.setStyleSheet(ctx.theme.stylesheet(theme))
    wall = QLabel(scene)
    wall.setGeometry(0, 0, width, height)
    wall.setPixmap(_wallpaper(width, height, str(meta.get("ind") or "#6C7BFF"), str(meta.get("ind_active") or "#35C4FF"), dark))
    floating = bool(bars.get("dock_floating"))
    top = QFrame(scene, objectName="Bar")
    top.setProperty("side", "top")
    row = QHBoxLayout(top)
    row.setContentsMargins(12, 0, 12, 0)
    row.addWidget(QLabel("PopWin", objectName="UserLabel"))
    row.addStretch(1)
    row.addWidget(QLabel("12:34", objectName="ClockTime"))
    top_edge = bars.get("topbar_position", "top")
    top.setVisible(top_edge in ("top", "bottom"))
    top.setGeometry(0, 0 if top_edge == "top" else height - 34, width, 34)
    dock = QFrame(scene, objectName="Bar")
    edge = bars.get("taskbar_position", "bottom")
    upright = edge in ("left", "right")
    line = QVBoxLayout(dock) if upright else QHBoxLayout(dock)
    line.setContentsMargins(10, 6, 10, 6)
    line.setSpacing(8)
    line.addStretch(1)
    colors = ("#4F8CFF", "#FF6B6B", "#2EC4A6", "#FFB347", "#B088FF")
    for name in bars.get("dock_order") or ["start", "search", "apps", "nova", "trash"]:
        if name == "apps":
            for color in colors:
                icon = QLabel()
                icon.setFixedSize(30, 30)
                icon.setStyleSheet(f"background: {color}; border-radius: 8px;")
                line.addWidget(icon)
        elif name in GLYPHS and bars.get(SHOW_FIELDS[name], name != "desktop"):
            glyph = QLabel(GLYPHS[name])
            glyph.setStyleSheet('font-family: "Segoe Fluent Icons", "Segoe MDL2 Assets"; font-size: 18px; background: transparent;')
            line.addWidget(glyph)
    line.addStretch(1)
    long_side = 420 if floating or bars.get("dock_style") != "full" else (height if upright else width)
    gap = 12 if floating else 0
    across = 50
    if upright:
        dock.setGeometry(gap if edge == "left" else width - across - gap, (height - long_side) // 2, across, long_side)
    else:
        dock.setGeometry((width - long_side) // 2, gap if edge == "top" else height - across - gap, long_side, across)
    for item in data[look.WIDGETS]:
        card = QFrame(scene, objectName="Desklet")
        box = QVBoxLayout(card)
        box.addWidget(QLabel(i18n.translate(widget_titles.get(item["type"], item["type"])), objectName="PanelTitle"))
        size = card.sizeHint().expandedTo(QRect(0, 0, 120, 64).size())
        card.setGeometry(QRect(min(round(item["x"] * width), width - size.width()),
                               min(round(item["y"] * height), height - size.height()), size.width(), size.height()))
    scene.ensurePolished()
    for part in scene.findChildren(QFrame):
        if part.layout() is not None:
            part.layout().activate()
    picture = scene.grab()
    scene.deleteLater()
    return picture


def _wallpaper(width: int, height: int, first: str, second: str, dark: bool) -> QPixmap:
    picture = QPixmap(width, height)
    base = QColor("#10131C" if dark else "#E9EEF8")
    picture.fill(base)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    fade = QLinearGradient(QPointF(0, height), QPointF(width, 0))
    for stop, color, alpha in ((0.0, first, 150), (0.55, second, 70), (1.0, first, 20)):
        tone = QColor(color) if QColor(color).isValid() else QColor("#6C7BFF")
        tone.setAlpha(alpha)
        fade.setColorAt(stop, tone)
    painter.fillRect(QRectF(0, 0, width, height), fade)
    painter.end()
    return picture


def png_bytes(picture: QPixmap) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    picture.save(buffer, "PNG")
    return bytes(data)


def safe_picture(data: bytes) -> QImage:
    """Bild aus einer fremden Datei: nur PNG und nur in vernünftiger Größe."""
    raw = QByteArray(data)
    buffer = QBuffer(raw)
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer, b"png")
    size = reader.size()
    if not size.isValid() or size.width() > 4000 or size.height() > 4000:
        return QImage()
    return reader.read()


class LookWindow(NativeWindow):
    """Ein Fenster für beide Richtungen: `share()` zeigt den eigenen Look, `open_file()` einen fremden."""

    def __init__(self, ctx):
        super().__init__(ctx, i18n.translate("Look teilen"))
        self.data: dict = {}
        self.picture = QPixmap()
        box = QVBoxLayout(self.content)
        box.setContentsMargins(20, 12, 20, 16)
        box.setSpacing(10)
        self.title = QLabel(objectName="PanelTitle", textFormat=Qt.TextFormat.PlainText)
        box.addWidget(self.title)
        self.shown = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.shown)
        self.name = QLineEdit(maxLength=60)
        self.name.setPlaceholderText(i18n.translate("Wie heißt dein Look?"))
        box.addWidget(self.name)
        self.checks: dict[str, QCheckBox] = {}
        row = QHBoxLayout()
        for part, label in ((look.DESIGN, "Design"), (look.BARS, "Leisten"), (look.WIDGETS, "Widgets")):
            check = QCheckBox(i18n.translate(label))
            check.setChecked(True)
            self.checks[part] = check
            row.addWidget(check)
        row.addStretch(1)
        box.addLayout(row)
        self.note = QLabel(objectName="Muted", wordWrap=True)
        box.addWidget(self.note)
        buttons = QHBoxLayout()
        self.save = QPushButton(i18n.translate("Als Datei speichern"), objectName="Primary")
        self.save.clicked.connect(self._save)
        self.copy = QPushButton(i18n.translate("Bild kopieren"), objectName="Secondary")
        self.copy.clicked.connect(lambda: QGuiApplication.clipboard().setPixmap(self.picture))
        self.take = QPushButton(i18n.translate("Übernehmen"), objectName="Primary")
        self.take.clicked.connect(self._take)
        for button in (self.save, self.copy, self.take):
            buttons.addWidget(button)
        buttons.addStretch(1)
        box.addLayout(buttons)

    def _bar_key(self) -> str:
        return screen_key(QGuiApplication.primaryScreen())

    def _titles(self) -> dict[str, str]:
        from ui.widgets import WIDGET_LABELS
        return WIDGET_LABELS

    def _show(self, sharing: bool) -> None:
        for widget in (self.name, self.save, self.copy):
            widget.setVisible(sharing)
        self.take.setVisible(not sharing)
        ratio = self.devicePixelRatioF()
        if self.picture.isNull():
            self.shown.setText(i18n.translate("Kein Vorschaubild"))
        else:
            small = self.picture.scaledToWidth(round(SHOWN * ratio), Qt.TransformationMode.SmoothTransformation)
            small.setDevicePixelRatio(ratio)
            self.shown.setPixmap(small)
        self.adjustSize()
        self.show()
        self.raise_()
        self.activateWindow()

    def share(self) -> None:
        self.data = look.collect(self.ctx.config, self._bar_key(), primary_area())
        self.picture = draw_preview(self.ctx, self.data, self._titles())
        self.title.setText(i18n.translate("Dein Look"))
        self.note.setText(i18n.translate("In der Datei stehen nur Design, Leisten und Widgets. Deine Notizen, Apps, Pfade und "
                                         "Schlüssel sind nicht dabei. Dein Freund öffnet sie in PopWin unter Einstellungen › "
                                         "Teilen & Sicherungen."))
        self._show(True)

    def _save(self) -> None:
        name = self.name.text().strip() or "Mein Look"
        file = "".join(sign for sign in name if sign not in '<>:"/\\|?*').strip(" .") or "Mein Look"
        target, _ = QFileDialog.getSaveFileName(self, i18n.translate("Look speichern"), str(Path.home() / (file + look.SUFFIX)),
                                                f"PopWin-Look (*{look.SUFFIX})")
        if not target:
            return
        chosen = {part for part, check in self.checks.items() if check.isChecked()}
        empty = {look.DESIGN: {}, look.BARS: {}, look.WIDGETS: []}
        data = {**self.data, **{part: value for part, value in empty.items() if part not in chosen}}
        try:
            look.write(Path(target), data, name, png_bytes(self.picture))
        except OSError as exc:
            QMessageBox.warning(self, "PopWin", str(exc))
            return
        win_api.shell_open(str(Path(target).parent))

    def open_file(self, path: Path) -> bool:
        try:
            self.data, picture = look.read(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self.window(), "PopWin", i18n.translate(str(exc)))
            return False
        self.picture = QPixmap.fromImage(safe_picture(picture))
        self.title.setText(self.data["name"] or path.stem)
        for part, check in self.checks.items():
            check.setChecked(bool(self.data[part]))
            check.setEnabled(bool(self.data[part]))
        self.note.setText(i18n.translate("Deine Widgets mit eigenem Inhalt wie Notizen bleiben stehen. "
                                         "Nach dem Übernehmen kannst du alles wieder zurücknehmen."))
        self._show(False)
        return True

    def _take(self) -> None:
        from ui.widgets import WIDGET_TYPES
        parts = {part for part, check in self.checks.items() if check.isChecked()}
        if not parts:
            return
        before = look.apply(self.ctx.config, self.data, parts, primary_area(), set(self.ctx.theme.all_themes()),
                            set(WIDGET_TYPES))
        self.close()
        self._refresh()
        from ui.hint import Hint
        Hint(self.ctx, i18n.translate("Look übernommen"), i18n.translate("Gefällt er dir nicht, nimm ihn wieder zurück."),
             [(i18n.translate("Rückgängig"), lambda: self._undo(before), False)], show_ms=UNDO_MS).present()

    def _undo(self, before: dict) -> None:
        look.restore(self.ctx.config, before)
        self._refresh()

    def _refresh(self) -> None:
        self.ctx.theme.changed.emit()
        self.ctx.config.changed.emit("monitors")
        QTimer.singleShot(0, self.ctx.widgets.reload)
