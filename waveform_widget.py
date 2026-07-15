

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt, QTimer, Slot
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

NUM_LINES = 16
POINTS_PER_LINE = 64
IDLE_AMPLITUDE = 0.34
SMOOTHING = 0.22  


class WaveformWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

        self._phase = 0.0
        self._target_amplitude = IDLE_AMPLITUDE
        self._render_amplitude = IDLE_AMPLITUDE
        self._speaking = False
        self._idle_breath_phase = 0.0

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)  # ~60fps

    
    @Slot(float)
    def set_amplitude(self, value: float):
        if self._speaking:
            self._target_amplitude = max(IDLE_AMPLITUDE, min(1.0, value))

    @Slot(bool)
    def set_speaking(self, is_speaking: bool):
        self._speaking = is_speaking
        if not is_speaking:
            self._target_amplitude = IDLE_AMPLITUDE

    # ------------------------------------------------------------------
    def _tick(self):
        self._phase += 0.045
        self._idle_breath_phase += 0.014
        self._render_amplitude += (self._target_amplitude - self._render_amplitude) * SMOOTHING
        self.update()

    def _idle_envelope(self) -> float:
        return IDLE_AMPLITUDE * (0.6 + 0.4 * math.sin(self._idle_breath_phase))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w, h = self.width(), self.height()
        if w <= 2 or h <= 2:
            return
        mid_y = h / 2.0

        effective_amp = self._render_amplitude if self._speaking else self._idle_envelope()

        for line_index in range(NUM_LINES):
            self._draw_line(painter, w, h, mid_y, line_index, effective_amp)

    def _draw_line(self, painter: QPainter, w: float, h: float, mid_y: float,
                    line_index: int, amplitude: float):
        line_phase = self._phase + line_index * 0.31
        line_scale = 0.5 + 0.5 * math.sin(line_index * 0.55 + 1.1)
        vertical_offset = (line_index - (NUM_LINES - 1) / 2.0) * (h * 0.010)

        points = []
        for i in range(POINTS_PER_LINE):
            t = i / (POINTS_PER_LINE - 1)
            x = w * t
            envelope = math.sin(t * math.pi)
          
            macro = (
                math.sin(line_phase + t * 5.0)
                + 0.4 * math.sin(line_phase * 1.7 + t * 9.0)
            )
            micro = 0.22 * math.sin(line_phase * 3.1 + t * 26.0 + line_index)
            noise = macro + micro
            y = (
                mid_y
                + vertical_offset
                + envelope * noise * h * 0.34 * amplitude * line_scale
            )
            points.append(QPointF(x, y))

        path = QPainterPath()
        path.moveTo(points[0])
        for i in range(1, len(points) - 1):
            ctrl = QPointF(
                (points[i].x() + points[i + 1].x()) / 2.0,
                (points[i].y() + points[i + 1].y()) / 2.0,
            )
            path.quadTo(points[i], ctrl)
        path.lineTo(points[-1])

        gradient = QLinearGradient(0, 0, w, 0)
        # cyan -> magenta, matching the new reference image
        gradient.setColorAt(0.0, QColor(70, 220, 235, 200))
        gradient.setColorAt(0.5, QColor(150, 130, 220, 190))
        gradient.setColorAt(1.0, QColor(230, 60, 160, 200))

        pen = QPen()
        pen.setBrush(gradient)
        pen.setWidthF(0.9 if line_index % 2 == 0 else 1.3)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.drawPath(path)
