from __future__ import annotations

import ctypes
import random
import sys
from typing import List, Optional

from PySide6.QtCore import (
    QEasingCurve,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QFont,
    QIcon,
    QKeyEvent,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSystemTrayIcon,
    QWidget,
)

from assistant_core import AssistantCore
from chat_bubble import ChatBubble
from waveform_widget import WaveformWidget

BUBBLE_GAP = 8
BUBBLE_BOTTOM_MARGIN = 90
WAVEFORM_WIDTH_FRACTION = 0.62
WAVEFORM_HEIGHT_FRACTION = 0.14  
WAVEFORM_CENTER_Y_FRACTION = 0.46  

RESIZE_MARGIN = 8       
MINIMUM_SIZE = (640, 420)
SMALL_WINDOW_SIZE = (760, 500)  


IS_WINDOWS = sys.platform.startswith("win")
_SW_RESTORE = 9
_VK_MENU = 0x12  # ALT key
_KEYEVENTF_KEYUP = 0x0002
_user32 = ctypes.windll.user32 if IS_WINDOWS else None


def force_foreground(hwnd: int) -> bool:
    """Best-effort: restore (if minimized) and force `hwnd` to the
    foreground/focused window. See module docstring above for caveats."""
    if not IS_WINDOWS or _user32 is None or not hwnd:
        return False
    try:
        _user32.keybd_event(_VK_MENU, 0, 0, 0)
        _user32.keybd_event(_VK_MENU, 0, _KEYEVENTF_KEYUP, 0)
        _user32.ShowWindow(hwnd, _SW_RESTORE)
        _user32.SetForegroundWindow(hwnd)
        _user32.BringWindowToTop(hwnd)
        return True
    except Exception as e:
        print(f"[app_window] force_foreground failed: {e}")
        return False




class CircuitBackground:
    def __init__(self, seed: int = 42):
        self._seed = seed
        self._cache: Optional[QPixmap] = None
        self._cache_size = (0, 0)

    def pixmap_for_size(self, width: int, height: int) -> QPixmap:
        width, height = max(1, width), max(1, height)
        if self._cache is not None and self._cache_size == (width, height):
            return self._cache

        pixmap = QPixmap(width, height)
        pixmap.fill(QColor(4, 6, 14))

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)

        grad = QRadialGradient(width * 0.5, height * 0.6, max(width, height) * 0.75)
        grad.setColorAt(0.0, QColor(20, 14, 42))
        grad.setColorAt(0.45, QColor(9, 9, 24))
        grad.setColorAt(1.0, QColor(3, 4, 10))
        painter.fillRect(QRectF(0, 0, width, height), grad)

        vgrad = QLinearGradient(0, 0, 0, height)
        vgrad.setColorAt(0.0, QColor(2, 3, 8, 160))
        vgrad.setColorAt(0.5, QColor(0, 0, 0, 0))
        vgrad.setColorAt(1.0, QColor(2, 3, 8, 140))
        painter.fillRect(QRectF(0, 0, width, height), vgrad)

        rng = random.Random(self._seed)
        self._draw_traces(painter, width, height, rng)
        self._draw_nodes(painter, width, height, rng)

        painter.end()
        self._cache = pixmap
        self._cache_size = (width, height)
        return pixmap

    @staticmethod
    def _draw_traces(painter, w, h, rng):
        from PySide6.QtGui import QPen
        trace_count = max(14, (w * h) // 45000)
        for _ in range(trace_count):
            color = QColor(120, 90, 220, 38) if rng.random() < 0.5 else QColor(60, 190, 220, 34)
            painter.setPen(QPen(color, 1))
            x, y = rng.uniform(0, w), rng.uniform(0, h)
            for _ in range(rng.randint(2, 5)):
                horizontal = rng.random() < 0.5
                length = rng.uniform(30, 140)
                nx = x + (length if horizontal else 0) * rng.choice([-1, 1])
                ny = y + (0 if horizontal else length) * rng.choice([-1, 1])
                painter.drawLine(int(x), int(y), int(nx), int(ny))
                x, y = nx, ny

    @staticmethod
    def _draw_nodes(painter, w, h, rng):
        node_count = max(10, (w * h) // 60000)
        for _ in range(node_count):
            x, y = rng.uniform(0, w), rng.uniform(0, h)
            size = rng.uniform(2, 5)
            bright = rng.random() < 0.12
            color = QColor(150, 220, 255, 200) if bright else QColor(90, 70, 160, 85)
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            painter.drawRect(QRectF(x, y, size, size))




def _build_tray_icon() -> QIcon:
    size = 64
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)

    center = size / 2
    glow = QRadialGradient(center, center, center)
    glow.setColorAt(0.0, QColor(90, 220, 235, 255))
    glow.setColorAt(0.55, QColor(200, 90, 220, 200))
    glow.setColorAt(1.0, QColor(30, 20, 60, 0))
    painter.setPen(Qt.NoPen)
    painter.setBrush(glow)
    painter.drawEllipse(QRectF(4, 4, size - 8, size - 8))

    painter.setPen(QPen(QColor(220, 230, 255, 230), 3))
    painter.setBrush(Qt.NoBrush)
    painter.drawEllipse(QRectF(18, 18, size - 36, size - 36))
    painter.end()
    return QIcon(pixmap)




def _edges_at(pos: QPoint, window_size: QSize) -> Qt.Edges:
    edges = Qt.Edges()
    if pos.x() <= RESIZE_MARGIN:
        edges |= Qt.LeftEdge
    elif pos.x() >= window_size.width() - RESIZE_MARGIN:
        edges |= Qt.RightEdge
    if pos.y() <= RESIZE_MARGIN:
        edges |= Qt.TopEdge
    elif pos.y() >= window_size.height() - RESIZE_MARGIN:
        edges |= Qt.BottomEdge
    return edges


def _cursor_for_edges(edges: Qt.Edges) -> Qt.CursorShape:
    has_left = bool(edges & Qt.LeftEdge)
    has_right = bool(edges & Qt.RightEdge)
    has_top = bool(edges & Qt.TopEdge)
    has_bottom = bool(edges & Qt.BottomEdge)

    if (has_left and has_top) or (has_right and has_bottom):
        return Qt.SizeFDiagCursor
    if (has_right and has_top) or (has_left and has_bottom):
        return Qt.SizeBDiagCursor
    if has_left or has_right:
        return Qt.SizeHorCursor
    if has_top or has_bottom:
        return Qt.SizeVerCursor
    return Qt.ArrowCursor




class TitleBar(QWidget):
    minimize_clicked = Signal()
    maximize_clicked = Signal()
    close_clicked = Signal()

    HEIGHT = 34

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(self.HEIGHT)
        self.setMouseTracking(True)
        self._drag_offset: Optional[QPoint] = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 0, 8, 0)
        layout.setSpacing(4)

        label = QLabel("SKY")
        label.setStyleSheet(
            "color: rgba(180, 200, 255, 150); background: transparent; "
            "font: 600 9pt 'Segoe UI';"
        )
        layout.addWidget(label)
        layout.addStretch(1)

        self._min_btn = self._make_button("minimize")
        self._max_btn = self._make_button("maximize")
        self._close_btn = self._make_button("close")
        for btn in (self._min_btn, self._max_btn, self._close_btn):
            layout.addWidget(btn)

        self._min_btn.clicked.connect(self.minimize_clicked)
        self._max_btn.clicked.connect(self.maximize_clicked)
        self._close_btn.clicked.connect(self.close_clicked)

    def _make_button(self, kind: str) -> QPushButton:
        btn = QPushButton()
        btn.setFixedSize(28, 22)
        btn.setCursor(Qt.PointingHandCursor)
        hover_color = "rgba(220, 70, 70, 190)" if kind == "close" else "rgba(255, 255, 255, 30)"
        btn.setStyleSheet(f"""
            QPushButton {{ background: transparent; border: none; border-radius: 4px; }}
            QPushButton:hover {{ background: {hover_color}; }}
        """)
        btn.setIcon(self._make_icon(kind))
        btn.setIconSize(QSize(11, 11))
        return btn

    @staticmethod
    def _make_icon(kind: str) -> QIcon:
        pixmap = QPixmap(16, 16)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(220, 228, 245, 225), 1.4)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)

        if kind == "minimize":
            painter.drawLine(3, 12, 13, 12)
        elif kind == "maximize":
            painter.drawRect(3, 3, 10, 10)
        elif kind == "close":
            painter.drawLine(3, 3, 13, 13)
            painter.drawLine(13, 3, 3, 13)

        painter.end()
        return QIcon(pixmap)

    # -- resize (top edge + top corners) and drag-to-move everywhere else --
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            window = self.window()
            if not (window.isMaximized() or window.isFullScreen()):
                window_pos = self.mapTo(window, event.position().toPoint())
                edges = _edges_at(window_pos, window.size())
                if edges:
                    handle = window.windowHandle()
                    if handle is not None:
                        handle.startSystemResize(edges)
                        event.accept()
                        return
            self._drag_offset = event.globalPosition().toPoint() - window.pos()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and event.buttons() & Qt.LeftButton:
            self.window().move(event.globalPosition().toPoint() - self._drag_offset)
        elif not event.buttons():
            window = self.window()
            window_pos = self.mapTo(window, event.position().toPoint())
            self.setCursor(_cursor_for_edges(_edges_at(window_pos, window.size())))
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_offset = None
        super().mouseReleaseEvent(event)



class StatusLabel(QWidget):
    STATE_TEXT = {
        "listening": "Listening...",
        "processing": "Thinking...",
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._text = ""

    @Slot(str)
    def set_state(self, state: str):
        self._text = self.STATE_TEXT.get(state, "")
        self.update()

    def paintEvent(self, event):
        if not self._text:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QColor(160, 190, 255, 205))
        font = QFont("Segoe UI", 10)
        font.setLetterSpacing(QFont.PercentageSpacing, 108)
        painter.setFont(font)
        painter.drawText(self.rect(), Qt.AlignCenter, self._text)


#   Main window

class SkyOverlayWindow(QWidget):
    def __init__(self, core: AssistantCore):
        super().__init__()
        self.core = core

        self.setWindowTitle("Sky")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setMinimumSize(*MINIMUM_SIZE)
        self.resize(1280, 760)
        self.setMouseTracking(True)

        self._background = CircuitBackground()
        self._bubbles: List[ChatBubble] = []
        self._speaking_bubble: Optional[ChatBubble] = None
        self._wake_animation_group: Optional[QParallelAnimationGroup] = None

        self._waveform = WaveformWidget(self)
        self._status_label = StatusLabel(self)

        self._title_bar = TitleBar(self)
        self._title_bar.minimize_clicked.connect(self._minimize_to_tray)
        self._title_bar.maximize_clicked.connect(self._toggle_maximize)
        self._title_bar.close_clicked.connect(self.close)

        self._build_tray_icon()
        self._connect_core_signals()

        self._relayout()

    
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._relayout()

    def _relayout(self):
        w, h = self.width(), self.height()

        self._title_bar.setGeometry(0, 0, w, TitleBar.HEIGHT)

        wave_w = int(w * WAVEFORM_WIDTH_FRACTION)
        wave_h = int(h * WAVEFORM_HEIGHT_FRACTION)
        wave_y = int(h * WAVEFORM_CENTER_Y_FRACTION - wave_h / 2)
        self._waveform.setGeometry((w - wave_w) // 2, wave_y, wave_w, wave_h)

        self._status_label.setGeometry(0, wave_y + wave_h + 4, w, 24)

        self._relayout_bubbles()
        self.update()

    def _relayout_bubbles(self):
        """Stack active bubbles bottom-up, centered horizontally. Order:
        assistant bubbles first (higher up), user bubbles second (lower),
        whenever both are on screen at once — newest within each group
        sits closest to the anchor at the bottom."""
        w, h = self.width(), self.height()

        assistant_bubbles = [b for b in self._bubbles if b.mode == "assistant"]
        user_bubbles = [b for b in self._bubbles if b.mode != "assistant"]
        
        ordered_bottom_up = list(reversed(user_bubbles)) + list(reversed(assistant_bubbles))

        y = h - BUBBLE_BOTTOM_MARGIN
        for bubble in ordered_bottom_up:
            bubble.adjustSize()
            bw, bh = bubble.width(), bubble.height()
            y -= bh
            bubble.move((w - bw) // 2, y)
            bubble.show()
            bubble.raise_()
            y -= BUBBLE_GAP

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._background.pixmap_for_size(self.width(), self.height()))

    
    def _connect_core_signals(self):
        self.core.state_changed.connect(self._on_state_changed)
        self.core.amplitude.connect(self._waveform.set_amplitude)

        self.core.user_text.connect(self._on_user_text)
        self.core.assistant_text_ready.connect(self._on_assistant_text_ready)
        self.core.word_progress.connect(self._on_word_progress)
        self.core.speaking_finished.connect(self._on_speaking_finished)

        self.core.wake_detected.connect(self._on_wake_detected)
        self.core.sleep_requested.connect(self._minimize_to_tray)
        self.core.error.connect(lambda msg: print(f"[app_window] core error: {msg}"))

    def _on_state_changed(self, state: str):
        self._waveform.set_speaking(state == "speaking")
        self._status_label.set_state(state)

    def _on_user_text(self, text: str):
        self._add_bubble(ChatBubble(text, mode="user", parent=self, on_finished=self._remove_bubble))

    def _on_assistant_text_ready(self, text: str, spoken_words: list):
        bubble = ChatBubble(text, mode="assistant", parent=self,
                             on_finished=self._remove_bubble, spoken_words=spoken_words)
        self._speaking_bubble = bubble
        self._add_bubble(bubble)

    def _on_word_progress(self, index: int):
        if self._speaking_bubble is not None:
            self._speaking_bubble.fade_word(index)

    def _on_speaking_finished(self):
        self._speaking_bubble = None

    def _on_wake_detected(self):
        """Force this window to the foreground, restored, and
        borderless-fullscreen, with a smooth pop-in (fade + grow from a
        smaller centered rect) instead of an instant snap — even if
        minimized to the tray or sitting behind other windows. Also used
        by the tray menu's "Restore" action, so both restore paths get
        the same animation."""
        screen = QApplication.primaryScreen()
        target_rect = screen.availableGeometry() if screen is not None else QRect(0, 0, 1280, 760)

        shrink = 0.85
        start_w = max(self.minimumWidth(), int(target_rect.width() * shrink))
        start_h = max(self.minimumHeight(), int(target_rect.height() * shrink))
        start_rect = QRect(
            target_rect.x() + (target_rect.width() - start_w) // 2,
            target_rect.y() + (target_rect.height() - start_h) // 2,
            start_w, start_h,
        )

        self.setWindowOpacity(0.0)
        self.setGeometry(start_rect)
        self.showNormal()

        if IS_WINDOWS:
            force_foreground(int(self.winId()))
        else:
            self.raise_()
            self.activateWindow()

        opacity_anim = QPropertyAnimation(self, b"windowOpacity", self)
        opacity_anim.setDuration(320)
        opacity_anim.setStartValue(0.0)
        opacity_anim.setEndValue(1.0)
        opacity_anim.setEasingCurve(QEasingCurve.OutCubic)

        geometry_anim = QPropertyAnimation(self, b"geometry", self)
        geometry_anim.setDuration(320)
        geometry_anim.setStartValue(start_rect)
        geometry_anim.setEndValue(target_rect)
        geometry_anim.setEasingCurve(QEasingCurve.OutCubic)

        group = QParallelAnimationGroup(self)
        group.addAnimation(opacity_anim)
        group.addAnimation(geometry_anim)
        group.finished.connect(self.showFullScreen)
        group.start(QParallelAnimationGroup.DeleteWhenStopped)
        self._wake_animation_group = group  # keep a reference so it isn't GC'd mid-animation

    def _toggle_maximize(self):
        if self.isFullScreen() or self.isMaximized():
            self._restore_to_small_centered_window()
        else:
            self.showMaximized()

    def _restore_to_small_centered_window(self):
        """A specific, predictable, centered size — not showNormal()'s
        default of "whatever geometry it happened to have before going
        maximized/fullscreen", which could be anywhere. Requested
        specifically so clicking the maximize button to un-maximize
        always lands in the same place at the same size, usable for
        screen recording."""
        screen = QApplication.primaryScreen()
        screen_rect = screen.availableGeometry() if screen is not None else QRect(0, 0, 1280, 800)

        w, h = SMALL_WINDOW_SIZE
        x = screen_rect.x() + (screen_rect.width() - w) // 2
        y = screen_rect.y() + (screen_rect.height() - h) // 2

        self.showNormal()
        self.setGeometry(QRect(x, y, w, h))

    def _add_bubble(self, bubble: ChatBubble):
        self._bubbles.append(bubble)
        self._relayout_bubbles()

    def _remove_bubble(self, bubble: ChatBubble):
        if bubble in self._bubbles:
            self._bubbles.remove(bubble)
        bubble.setParent(None)
        bubble.deleteLater()
        self._relayout_bubbles()

    # ------------------------------------------------------------------
    # system tray
    # ------------------------------------------------------------------
    def _build_tray_icon(self):
        self._tray = QSystemTrayIcon(_build_tray_icon(), self)
        self._tray.setToolTip("Sky")

        menu = QMenu()
        menu.addAction("Restore").triggered.connect(self._on_wake_detected)
        menu.addAction("Quit").triggered.connect(self._quit_app)
        self._tray.setContextMenu(menu)

        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self._on_wake_detected()

    def _quit_app(self):
        self.core.stop()
        QApplication.quit()

    def _minimize_to_tray(self):
        """The one place any 'make the window go away without quitting'
        action routes through: the tray/Restore menu, Escape, closing the
        (frameless, so button-less) window, and now saying the sleep
        phrase ('goodbye', 'bye', 'go to sleep') all end up here. Having
        one path means the toast notification always fires — previously
        Escape called a bare hide() with no feedback at all, which is the
        most likely reason minimizing felt invisible."""
        self.hide()
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._tray.showMessage(
                "Sky", "Minimized — say the wake word to bring it back.",
                QSystemTrayIcon.Information, 3000,
            )

    def closeEvent(self, event: QCloseEvent):
        if QSystemTrayIcon.isSystemTrayAvailable():
            event.ignore()
            self._minimize_to_tray()
        else:
            self.core.stop()
            event.accept()

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key_Escape:
            self._minimize_to_tray()
        else:
            super().keyPressEvent(event)

    
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and not (self.isMaximized() or self.isFullScreen()):
            edges = _edges_at(event.position().toPoint(), self.size())
            if edges:
                handle = self.windowHandle()
                if handle is not None:
                    handle.startSystemResize(edges)
                    event.accept()
                    return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not event.buttons():
            edges = _edges_at(event.position().toPoint(), self.size())
            self.setCursor(_cursor_for_edges(edges))
        super().mouseMoveEvent(event)
