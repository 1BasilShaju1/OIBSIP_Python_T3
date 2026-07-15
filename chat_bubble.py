

from __future__ import annotations

from typing import Callable, List, Optional

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Slot
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect,
    QLabel,
    QLayout,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtCore import QPropertyAnimation, QEasingCurve, QParallelAnimationGroup

MAX_CONTENT_WIDTH = 420


def _reading_duration_ms(word_count: int) -> int:
    """How long a user bubble (no TTS to sync to) stays on screen before
    auto-fading, scaled by how much there is to read. A fixed 4s for
    everything meant short utterances lingered pointlessly and long ones
    could vanish before you'd finished reading them."""
    return max(2200, min(8000, 1800 + word_count * 220))


class FlowLayout(QLayout):
    """Lays child widgets left-to-right, wrapping to the next row when the
    current row would exceed the available width. Used so bubble text
    wraps naturally at the bubble's edge like real text, while still
    letting each word be an individually addressable/animatable widget."""

    def __init__(self, parent=None, margin=0, h_spacing=6, v_spacing=4):
        super().__init__(parent)
        self._items: List[QWidget] = []
        self._h_spacing = h_spacing
        self._v_spacing = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientations(Qt.Orientation(0))

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(margins.left() + margins.right(), margins.top() + margins.bottom())
        return size

    def natural_single_row_width(self) -> int:
        """Width needed if every word sat on a single row, no wrapping.
        Used once at bubble construction to decide whether the bubble
        should hug its content (short text) or clamp to the max width
        and wrap (long text) — see ChatBubble.__init__."""
        if not self._items:
            return 0
        left, top, right, bottom = self.getContentsMargins()
        widths = [item.sizeHint().width() for item in self._items]
        return sum(widths) + self._h_spacing * (len(widths) - 1) + left + right

    def _do_layout(self, rect, test_only):
        left, top, right, bottom = self.getContentsMargins()
        effective_rect = rect.adjusted(left, top, -right, -bottom)
        x, y = effective_rect.x(), effective_rect.y()
        line_height = 0

        for item in self._items:
            item_size = item.sizeHint()
            next_x = x + item_size.width() + self._h_spacing
            if next_x - self._h_spacing > effective_rect.right() and line_height > 0:
                x = effective_rect.x()
                y = y + line_height + self._v_spacing
                next_x = x + item_size.width() + self._h_spacing
                line_height = 0

            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), item_size))

            x = next_x
            line_height = max(line_height, item_size.height())

        return y + line_height - rect.y() + bottom


class _BubbleBackground(QWidget):
    """Paints the rounded rect with the soft magenta->blue gradient border
    from the reference image; the FlowLayout of word-labels sits on top."""

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        rect = self.rect().adjusted(2, 2, -2, -2)
        path = QPainterPath()
        path.addRoundedRect(rect, 18, 18)

        painter.fillPath(path, QColor(14, 12, 28, 160))

        border_gradient = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
        border_gradient.setColorAt(0.0, QColor(236, 88, 200, 220))   # magenta
        border_gradient.setColorAt(1.0, QColor(88, 150, 255, 220))   # blue
        pen = QPen(border_gradient, 1.6)
        painter.setPen(pen)
        painter.drawPath(path)


class ChatBubble(QWidget):
    def __init__(self, text: str, mode: str = "assistant", parent=None,
                 on_finished: Optional[Callable[["ChatBubble"], None]] = None,
                 spoken_words: Optional[List[str]] = None):
        super().__init__(parent)
        self.mode = mode
        self._on_finished = on_finished
        self._word_labels: List[QLabel] = []
        self._word_effects: List[QGraphicsOpacityEffect] = []
        self._collapsing = False

        self._bg = _BubbleBackground(self)
        
        bg_layout = FlowLayout(self._bg, margin=14, h_spacing=8, v_spacing=10)
        self._bg.setLayout(bg_layout)

        
        if mode == "assistant" and spoken_words:
            words = spoken_words
        else:
            words = text.split()

        font = QFont("Segoe UI", 9)  # was 11 — smaller text in the bubbles
        for word in words:
            label = QLabel(word, self._bg)
            label.setFont(font)
            label.setStyleSheet("color: rgba(235, 240, 255, 235); background: transparent;")
            label.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            if mode == "assistant":
                
                effect = QGraphicsOpacityEffect(label)
                effect.setOpacity(1.0)
                label.setGraphicsEffect(effect)
                self._word_effects.append(effect)
            bg_layout.addWidget(label)
            self._word_labels.append(label)

        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.addWidget(self._bg)

       
        natural_w = bg_layout.natural_single_row_width()
        desired_w = min(natural_w, MAX_CONTENT_WIDTH) if natural_w > 0 else 40
        self._bg.setFixedWidth(desired_w)
        self.setFixedWidth(desired_w)

        self._safety_timer: Optional[QTimer] = None
        if mode == "user":
            QTimer.singleShot(_reading_duration_ms(len(words)), self._fade_and_remove_whole_bubble)
        elif mode == "assistant":
           
            safety_ms = _reading_duration_ms(len(words)) * 2
            self._safety_timer = QTimer(self)
            self._safety_timer.setSingleShot(True)
            self._safety_timer.timeout.connect(self._fade_and_remove_whole_bubble)
            self._safety_timer.start(safety_ms)

   
    @Slot(int)
    def fade_word(self, index: int):
        if self.mode != "assistant" or self._collapsing:
            return
        if 0 <= index < len(self._word_effects):
            label = self._word_labels[index]
            effect = self._word_effects[index]
            anim = QPropertyAnimation(effect, b"opacity", self)
            anim.setDuration(220)
            anim.setStartValue(1.0)
            anim.setEndValue(0.0)
            anim.setEasingCurve(QEasingCurve.OutCubic)

            def _on_word_faded(lbl=label):
               
                lbl.setGraphicsEffect(None)
                lbl.hide()

            anim.finished.connect(_on_word_faded)
            anim.start(QPropertyAnimation.DeleteWhenStopped)
            if index == len(self._word_effects) - 1:
                anim.finished.connect(self._fade_and_remove_whole_bubble)

    def _fade_and_remove_whole_bubble(self):
        if self._collapsing:
            return
        self._collapsing = True
        if self._safety_timer is not None and self._safety_timer.isActive():
            self._safety_timer.stop()
        whole_effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(whole_effect)
        anim = QPropertyAnimation(whole_effect, b"opacity", self)
        anim.setDuration(350)
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.finished.connect(self._finish_removal)
        anim.start(QPropertyAnimation.DeleteWhenStopped)
        self._collapse_anim = anim  # keep a reference so it isn't GC'd mid-animation

    def _finish_removal(self):
        if self._on_finished:
            self._on_finished(self)

