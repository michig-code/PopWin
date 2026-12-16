"""Vorschau beim Draufbleiben auf einem Task: Name, Schließen, Task beenden, Live-Bild des Fensters."""
from __future__ import annotations

import shiboken6
from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QPoint, QRect, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtWidgets import (QBoxLayout, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from core import win_api
from ui.animation import WindowAnimator, duration_of
from ui.base import G, IconButton, ThemedWindow, icon_for_target
from ui.drag_switch import DragHover

CARD_WIDTH, THUMB_HEIGHT = 220, 130
MAX_CARDS = 4
HEADER_RESERVE = 110  # Platz für „Task beenden“ neben dem Namen


def blend_rect(start: QRect, end: QRect, value: float) -> QRect:
    """Zwischenstand von `start` nach `end`, value 0..1."""
    def mix(a: int, b: int) -> int:
        return round(a + (b - a) * value)
    return QRect(mix(start.x(), end.x()), mix(start.y(), end.y()), mix(start.width(), end.width()),
                 mix(start.height(), end.height()))


class WindowCard(QWidget):
    """Eine Karte pro Fenster; das Bild zeichnet DWM selbst in das reservierte Feld."""

    def __init__(self, preview: "TaskPreview", window: win_api.WindowInfo):
        super().__init__(objectName="PreviewCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.preview = preview
        self.window = window
        self.setFixedWidth(CARD_WIDTH)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        box = QVBoxLayout(self)
        box.setContentsMargins(6, 4, 4, 6)
        box.setSpacing(4)
        head = QHBoxLayout()
        title = QLabel(objectName="MediaTitle")
        title.setText(title.fontMetrics().elidedText(window.title, Qt.TextElideMode.ElideRight, CARD_WIDTH - 44))
        close = IconButton(G.CLOSE, "Fenster schließen")
        close.clicked.connect(lambda: (win_api.close_window(window.hwnd), preview.dismiss()))
        head.addWidget(title, 1)
        head.addWidget(close)
        box.addLayout(head)
        self.thumb = QWidget()
        self.thumb.setFixedHeight(THUMB_HEIGHT)
        box.addWidget(self.thumb)
        # Browser-Oberflächen wie die von Steam zeichnen minimiert nichts mehr, DWM zeigt dann eine weiße Fläche.
        self.blank = window.from_helper and win_api.is_minimized(window.hwnd)
        if self.blank:
            icon = QLabel(self.thumb, alignment=Qt.AlignmentFlag.AlignCenter)
            icon.setPixmap(icon_for_target(window.exe).pixmap(QSize(64, 64)))
            QVBoxLayout(self.thumb).addWidget(icon)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.MiddleButton:  # Mittelklick schließt das Fenster, wie bei Browser-Tabs
            win_api.close_window(self.window.hwnd)
        else:
            win_api.activate_window(self.window.hwnd)
        self.preview.dismiss()


class TaskPreview(ThemedWindow):
    """Undurchsichtig, weil DWM in transparente Fenster keine Live-Bilder zeichnen kann."""
    DELAY_SHOW, DELAY_HIDE = 350, 250

    def __init__(self, ctx):
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                 | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.NoDropShadowWindowHint)
        super().__init__(ctx, flags, translucent=False)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setObjectName("Panel")
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.animator = WindowAnimator(ctx, self, scale=0.7, max_reduced=70)
        self.button = None
        self._thumbnails: list[int] = []
        self._cards: list[WindowCard] = []
        self.placed: list[tuple[int, int, int, int]] = []
        # Der Inhalt steht in eigener, fester Größe mittig im Fenster. So kann das Fenster beim Wechsel zwischen
        # Tasks weich zur neuen Größe gleiten, ohne dass das Layout die Karten bei jedem Schritt neu verteilt.
        self.body = QWidget(self)
        self.outer = QVBoxLayout(self.body)
        self.outer.setContentsMargins(10, 8, 10, 10)
        self.outer.setSpacing(6)
        self.header = QHBoxLayout()
        self.name = QLabel(objectName="PanelTitle")
        self.kill = QPushButton("Task beenden", objectName="Danger")
        self.kill.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.kill.setToolTip("Beendet die App sofort wie im Task-Manager. Ungespeichertes geht verloren.")
        self.kill.clicked.connect(self._kill)
        self.header.addWidget(self.name, 1)
        self.header.addWidget(self.kill)
        self.outer.addLayout(self.header)
        self.cards = QHBoxLayout()
        self.cards.setSpacing(6)
        self.outer.addLayout(self.cards)
        self._show_timer = QTimer(self, singleShot=True, interval=self.DELAY_SHOW)
        self._show_timer.timeout.connect(self._present)
        self._hide_timer = QTimer(self, singleShot=True, interval=self.DELAY_HIDE)
        self._hide_timer.timeout.connect(self.dismiss)
        self.setAcceptDrops(True)  # nur zum Hinhalten beim Ziehen; ablegen lässt sich hier nichts
        self._drag_hover = DragHover(self)
        self._drag_hover.held.connect(self._drag_held)
        # Wechsel von einem Task zum nächsten: Fenster gleitet hin, alter Inhalt blendet über den neuen aus.
        self._morph = QVariantAnimation(self, startValue=0.0, endValue=1.0)
        self._morph.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._morph.valueChanged.connect(self._morph_step)
        self._morph.finished.connect(self._morph_done)
        self._morph_from = self._morph_to = QRect()
        self._ghost: QLabel | None = None
        self._ghost_thumbs: list[tuple[int, tuple[int, int, int, int]]] = []  # alte Live-Bilder, blenden aus
        self._thumb_cards: list[tuple[int, WindowCard]] = []

    # --- Steuerung durch die Taskbar ------------------------------------------
    def hover(self, button) -> None:
        if not self.ctx.config.get("taskbar.preview"):
            return
        self._hide_timer.stop()
        if button is self.button and self.isVisible() and not self.animator.closing:
            return  # zurück auf denselben Task: nichts neu aufbauen
        self.button = button
        self._show_timer.start(60 if self.isVisible() else self.DELAY_SHOW)

    def unhover(self) -> None:
        self._show_timer.stop()
        self._hide_timer.start()

    def enterEvent(self, event) -> None:
        self._hide_timer.stop()

    def leaveEvent(self, event) -> None:
        self._hide_timer.start()

    def dismiss(self) -> None:
        self._show_timer.stop()
        self._drag_hover.leave()
        self.animator.leave(self._release)

    # --- Hinhalten beim Ziehen ---------------------------------------------------
    def show_for_drag(self, button) -> None:
        """Die Taskbar hält etwas Gezogenes über einem Task mit mehreren Fenstern: sofort zeigen, auch ohne Einstellung."""
        self._hide_timer.stop()
        self._show_timer.stop()
        if button is self.button and self.isVisible() and not self.animator.closing:
            return
        self.button = button
        self._present()

    def _card_at(self, position: QPoint) -> "WindowCard | None":
        widget = self.childAt(position)
        while widget is not None and widget is not self:
            if isinstance(widget, WindowCard):
                return widget
            widget = widget.parentWidget()
        return None

    def dragEnterEvent(self, event) -> None:
        self._hide_timer.stop()
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()

    def dragMoveEvent(self, event) -> None:
        self._drag_hover.over(self._card_at(event.position().toPoint()))
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._drag_hover.leave()
        self._hide_timer.start()

    def dropEvent(self, event) -> None:
        self._drag_hover.leave()
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.ignore()

    def _drag_held(self, card) -> None:
        if card in self._cards:
            win_api.activate_for_drop(card.window.hwnd)
            self.dismiss()

    def _release(self) -> None:
        for handle in self._thumbnails:
            win_api.thumbnail_unregister(handle)
        self._thumbnails.clear()
        self._thumb_cards.clear()
        if not self.isVisible():  # ausgeblendet: auch ein laufender Wechsel ist vorbei
            self._end_morph()

    # --- Anzeige ----------------------------------------------------------------
    def _present(self) -> None:
        button = self.button
        if button is None or not shiboken6.isValid(button) or not button.isVisible():
            self.button = None
            return
        switch = self.isVisible() and not self.animator.closing and bool(self._cards) and self._morph_length() > 0
        old_rect = self.geometry()
        if switch:
            self._start_ghost()  # übernimmt die alten Live-Bilder, statt sie sofort abzumelden
        else:
            self._end_morph()
        self._release()
        for card in self._cards:
            self.cards.removeWidget(card)
            card.hide()
            card.deleteLater()
        self._cards.clear()
        windows = button.windows[:MAX_CARDS]
        self.kill.setVisible(bool(windows) and not any(w.popwin_app in win_api.INTERNAL_APPS for w in windows))
        # Lange Namen kürzen, sonst bestimmt der Name die Fensterbreite statt der Karten.
        room = max(1, len(windows)) * CARD_WIDTH - (HEADER_RESERVE if windows else 0)
        self.name.setText(self.name.fontMetrics().elidedText(button.display_name(), Qt.TextElideMode.ElideRight, room))
        below = button.dock.edge == "top"
        # Der Name steht immer an der Taskbar, die Tabs liegen davor.
        self.outer.setDirection(QBoxLayout.Direction.TopToBottom if below else QBoxLayout.Direction.BottomToTop)
        self.fill_cards(windows)
        self.apply_theme()
        # Sofort neu berechnen: Die alte Größe und alte Karten gelten beim Wechsel zwischen Tasks nicht mehr.
        self.outer.invalidate()
        self.outer.activate()
        self.body.resize(self.outer.sizeHint())
        self.outer.activate()
        width, height = self.body.width(), self.body.height()
        if not switch:
            self.resize(width, height)
            self.body.move(0, 0)
        anchor = button.mapToGlobal(QPoint(button.width() // 2, 0))
        area = button.screen().availableGeometry()
        x = max(area.left() + 6, min(anchor.x() - width // 2, area.right() - width - 6))
        y = button.mapToGlobal(QPoint(0, button.height())).y() + 10 if below else anchor.y() - height - 10
        # --- [Antigravity Start: Sidebar Support (links/rechts)] ---
        if button.dock.edge in ("left", "right"):
            side_y = button.mapToGlobal(QPoint(0, button.height() // 2)).y() - height // 2
            y = max(area.top() + 6, min(side_y, area.bottom() - height - 6))
            x = (button.dock.mapToGlobal(QPoint(button.dock.width(), 0)).x() + 10 if button.dock.edge == "left"
                 else button.dock.mapToGlobal(QPoint(0, 0)).x() - width - 10)
        # --- [Antigravity Ende: Sidebar Support] ---
        fresh = not self.isVisible() or self.animator.closing  # [Antigravity: Auch beim Schließen neu einblenden]
        if switch:
            self._morph_from, self._morph_to = old_rect, QRect(x, y, width, height)
            self.animator.release_position()  # ein noch laufendes Einblenden darf das Fenster nicht zurückschieben
            self._layout_body()
            self._morph.stop()
            self._morph.setDuration(self._morph_length())
            self._morph.start()
        else:
            self.move(x, y)
        self.show()
        hwnd = int(self.winId())
        win_api.set_zorder(hwnd, win_api.HWND_TOPMOST)
        # Neue Karten bekommen ihre Position erst, wenn das Fenster sichtbar ist. Vorher gemessen landet
        # das Live-Bild am falschen Platz und überdeckt alles.
        QTimer.singleShot(0, self._attach_thumbnails)
        if self._ghost is not None:
            self._ghost.raise_()
        if fresh:
            self.animator.enter(1.0, slide=-8 if below else 8)

    def fill_cards(self, windows: list[win_api.WindowInfo]) -> None:
        for window in windows:
            card = WindowCard(self, window)
            self.cards.addWidget(card)
            # Sofort zeigen: Solange das Fenster noch offen ist, zählt die Höhe sonst ohne die Karten,
            # die Vorschau sitzt zu tief und wird in den Bildschirmrand gedrückt.
            card.show()
            self._cards.append(card)

    def _attach_thumbnails(self) -> None:
        if not self.isVisible():
            return
        self.outer.activate()
        hwnd = int(self.winId())
        self._release()
        for card in self._cards:
            handle = 0 if card.blank else win_api.thumbnail_register(hwnd, card.window.hwnd)
            if not handle:
                continue
            self._thumbnails.append(handle)
            self._thumb_cards.append((handle, card))
        self._place_thumbnails()

    def _thumb_rect(self, card: WindowCard) -> tuple[int, int, int, int]:
        ratio = self.devicePixelRatio()
        corner = card.thumb.mapTo(self, QPoint(0, 0))
        left, top = round(corner.x() * ratio), round(corner.y() * ratio)
        return left, top, left + round(card.thumb.width() * ratio), top + round(card.thumb.height() * ratio)

    def _place_thumbnails(self) -> None:
        """Live-Bilder an ihre Karten setzen; während eines Wechsels blenden sie mit dem neuen Inhalt ein."""
        fade = self._fade_value()
        self.placed = []
        for handle, card in self._thumb_cards:
            if not shiboken6.isValid(card):
                continue
            rect = self._thumb_rect(card)
            win_api.thumbnail_show(handle, rect, opacity=round(255 * fade))
            self.placed.append(rect)

    # --- Weicher Wechsel zwischen Tasks ------------------------------------------
    def _morph_length(self) -> int:
        return duration_of(self.ctx.config, scale=0.85, max_reduced=0)

    def _morphing(self) -> bool:
        return self._morph.state() == QAbstractAnimation.State.Running

    def _fade_value(self) -> float:
        """Deckkraft des neuen Inhalts: kommt etwas später als die Bewegung, damit sich alt und neu nicht mischen."""
        if not self._morphing():
            return 1.0
        return max(0.0, min(1.0, (float(self._morph.currentValue() or 0.0) - 0.15) / 0.7))

    def _layout_body(self) -> None:
        """Inhalt mittig im (gerade gleitenden) Fenster; der Rand des Fensters schneidet ab, was übersteht."""
        self.body.move((self.width() - self.body.width()) // 2, (self.height() - self.body.height()) // 2)
        if self._ghost is not None:
            self._ghost.move((self.width() - self._ghost.width()) // 2, (self.height() - self._ghost.height()) // 2)

    def _start_ghost(self) -> None:
        """Standbild des alten Inhalts, darüber blenden die alten Live-Bilder mit aus."""
        old_offset = self.body.pos()
        self._drop_ghost()
        picture = self.grab(QRect(old_offset, self.body.size()))  # mit Hintergrund des Fensters
        self._ghost = QLabel(self)
        self._ghost.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._ghost.setPixmap(picture)
        self._ghost.resize(self.body.size())
        self._ghost.move(old_offset)
        effect = QGraphicsOpacityEffect(self._ghost)
        effect.setOpacity(1.0)
        self._ghost.setGraphicsEffect(effect)
        self._ghost.show()
        # Die alten Live-Bilder bleiben bis zum Ende angemeldet und wandern mit dem Standbild.
        for handle, card in self._thumb_cards:
            if shiboken6.isValid(card):
                corner = card.thumb.mapTo(self.body, QPoint(0, 0))
                self._ghost_thumbs.append((handle, (corner.x(), corner.y(), card.thumb.width(), card.thumb.height())))
                self._thumbnails.remove(handle)
            else:
                win_api.thumbnail_unregister(handle)
                self._thumbnails.remove(handle)
        self._thumb_cards.clear()

    def _drop_ghost(self) -> None:
        for handle, _rect in self._ghost_thumbs:
            win_api.thumbnail_unregister(handle)
        self._ghost_thumbs.clear()
        if self._ghost is not None:
            if shiboken6.isValid(self._ghost):
                self._ghost.hide()
                self._ghost.deleteLater()
            self._ghost = None

    def _morph_step(self, value) -> None:
        value = float(value)
        if self._morph_to.isNull() or not self.isVisible():
            return
        self.setGeometry(blend_rect(self._morph_from, self._morph_to, value))
        self._layout_body()
        fade_out = max(0.0, 1.0 - value / 0.6)  # das Alte ist nach gut der Hälfte weg
        if self._ghost is not None and shiboken6.isValid(self._ghost):
            effect = self._ghost.graphicsEffect()
            if effect is not None:
                effect.setOpacity(fade_out)
            ratio = self.devicePixelRatio()
            origin = self._ghost.pos()
            for handle, (x, y, w, h) in self._ghost_thumbs:
                left, top = round((origin.x() + x) * ratio), round((origin.y() + y) * ratio)
                win_api.thumbnail_show(handle, (left, top, left + round(w * ratio), top + round(h * ratio)),
                                       opacity=round(255 * fade_out))
        self._place_thumbnails()

    def _morph_done(self) -> None:
        if not self._morph_to.isNull() and self.isVisible():
            self.setGeometry(self._morph_to)
        self._end_morph()
        self._place_thumbnails()

    def _end_morph(self) -> None:
        if self._morphing():
            self._morph.stop()
        self._drop_ghost()
        if shiboken6.isValid(self.body):
            self._layout_body()

    def _kill(self) -> None:
        if self.button:
            for pid in {w.main_pid for w in self.button.windows}:
                win_api.terminate_process(pid)
        self.dismiss()
