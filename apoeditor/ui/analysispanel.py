"""The analysis panel: a log-frequency plot of the configuration's response."""

from __future__ import annotations

import math
import os

from PySide6.QtCore import QObject, QPointF, QRectF, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..dsp import analysis, convolution

MAGNITUDE, PHASE, GROUP_DELAY = "Magnitude", "Phase", "Group delay"

#: Frequencies that get a labelled grid line.
_LABELLED = [20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000]
_GRID = [
    20, 30, 40, 50, 60, 70, 80, 90,
    100, 200, 300, 400, 500, 600, 700, 800, 900,
    1000, 2000, 3000, 4000, 5000, 6000, 7000, 8000, 9000,
    10000, 20000,
]

_CURVE_COLOURS = [
    QColor("#38bdf8"),  # Electric Cyan/Blue (Ch 1)
    QColor("#34d399"),  # Emerald Green (Ch 2)
    QColor("#f59e0b"),  # Amber (Ch 3)
    QColor("#a855f7"),  # Purple (Ch 4)
    QColor("#ec4899"),  # Pink (Ch 5)
    QColor("#06b6d4"),  # Cyan (Ch 6)
    QColor("#f43f5e"),  # Rose (Ch 7)
    QColor("#94a3b8"),  # Cool Gray (Ch 8)
]


def _format_frequency(value: int) -> str:
    return f"{value // 1000}k" if value >= 1000 else str(value)


class ResponseGraph(QWidget):
    """Draws the response curves. Pure painting, no interaction."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(180)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setAutoFillBackground(True)

        from .theme import get_theme
        self.theme = get_theme()

        self.freqs = analysis.log_frequencies()
        self.curves: dict[str, list[float]] = {}
        self.mode = MAGNITUDE
        self._margin_left = 46
        self._margin_bottom = 22
        self._margin_top = 8
        self._margin_right = 10

    def set_theme(self, theme):
        self.theme = theme
        self.update()

    def set_curves(self, curves: dict[str, list[float]], freqs, mode: str):
        self.curves = curves
        self.freqs = freqs
        self.mode = mode
        self.update()

    # -- axis helpers --------------------------------------------------
    def _value_range(self) -> tuple[float, float, float]:
        stacked = [
            v
            for values in self.curves.values()
            for v in values
            if math.isfinite(v)
        ]
        if not stacked:
            return -20.0, 20.0, 5.0

        low, high = min(stacked), max(stacked)
        if self.mode == MAGNITUDE:
            low, high = min(low, -3.0), max(high, 3.0)
        span = max(high - low, 1e-6)
        # Round the tick spacing to a value that reads naturally on an axis.
        step = 10.0 ** math.floor(math.log10(span / 4.0))
        for multiplier in (1, 2, 2.5, 5, 10):
            if span / (step * multiplier) <= 6:
                step *= multiplier
                break
        return math.floor(low / step) * step, math.ceil(high / step) * step, step

    def _plot_rect(self) -> QRectF:
        return QRectF(
            self._margin_left,
            self._margin_top,
            max(self.width() - self._margin_left - self._margin_right, 1),
            max(self.height() - self._margin_top - self._margin_bottom, 1),
        )

    def _x_for(self, freq: float, rect: QRectF) -> float:
        f_min, f_max = self.freqs[0], self.freqs[-1]
        low, high = math.log10(f_min), math.log10(f_max)
        fraction = (math.log10(freq) - low) / (high - low)
        return rect.left() + fraction * rect.width()

    def _y_for(self, value: float, low: float, high: float, rect: QRectF) -> float:
        fraction = (value - low) / max(high - low, 1e-9)
        return rect.bottom() - fraction * rect.height()

    # -- painting ------------------------------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self._plot_rect()
        low, high, step = self._value_range()

        painter.fillRect(self.rect(), QColor(self.theme.plot_bg))
        painter.fillRect(rect, QColor(self.theme.plot_rect))

        font = QFont("Consolas")
        font.setStyleHint(QFont.Monospace)
        font.setPointSizeF(7.5)
        painter.setFont(font)

        minor_pen = QPen(QColor(self.theme.plot_minor_grid), 1)
        major_pen = QPen(QColor(self.theme.plot_major_grid), 1)
        zero_pen = QPen(QColor(self.theme.plot_zero_line), 1.2, Qt.SolidLine)

        # Vertical (frequency) grid.
        for freq in _GRID:
            if freq < self.freqs[0] or freq > self.freqs[-1]:
                continue
            x = self._x_for(freq, rect)
            labelled = freq in _LABELLED
            painter.setPen(major_pen if labelled else minor_pen)
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            if labelled:
                painter.setPen(QColor(self.theme.text_muted))
                painter.drawText(
                    QRectF(x - 20, rect.bottom() + 3, 40, 16),
                    Qt.AlignHCenter | Qt.AlignTop,
                    _format_frequency(freq),
                )

        # Horizontal (value) grid.
        steps = int(round((high - low) / step))
        for i in range(steps + 1):
            value = low + i * step
            y = self._y_for(value, low, high, rect)
            is_zero = abs(value) < 1e-9
            painter.setPen(zero_pen if is_zero else (major_pen if i % 2 == 0 else minor_pen))
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            painter.setPen(QColor(self.theme.text_secondary if is_zero else self.theme.text_muted))
            text = f"{value:g}"
            painter.drawText(
                QRectF(0, y - 8, self._margin_left - 5, 16),
                Qt.AlignRight | Qt.AlignVCenter,
                text,
            )

        painter.setPen(QPen(QColor(self.theme.border_muted), 1))
        painter.drawRect(rect)

        # Curves. Identical channels are drawn once so a stereo config looks clean.
        colors = [QColor(c) for c in self.theme.curve_colors] or _CURVE_COLOURS
        painter.setClipRect(rect)
        drawn: list[list[float]] = []
        for index, (name, values) in enumerate(self.curves.items()):
            if any(
                len(values) == len(other)
                and all(abs(a - b) < 1e-9 for a, b in zip(values, other))
                for other in drawn
            ):
                continue
            drawn.append(values)
            path = QPainterPath()
            for i, freq in enumerate(self.freqs):
                point = QPointF(
                    self._x_for(freq, rect), self._y_for(values[i], low, high, rect)
                )
                if i == 0:
                    path.moveTo(point)
                else:
                    path.lineTo(point)
            painter.setPen(QPen(colors[index % len(colors)], 1.8))
            painter.drawPath(path)
        painter.setClipping(False)

        unit = {MAGNITUDE: "dB", PHASE: "°", GROUP_DELAY: "ms"}[self.mode]
        painter.setPen(QColor(self.theme.text_muted))
        painter.drawText(
            QRectF(rect.left() + 6, rect.top() + 4, 200, 14),
            Qt.AlignLeft | Qt.AlignTop,
            f"{self.mode} ({unit})",
        )


class _IrSignals(QObject):
    done = Signal(str, bool)  # path, transformed successfully


class _IrLoader(QRunnable):
    """Transforms one convolution IR off the UI thread."""

    def __init__(self, path: str, signals: _IrSignals) -> None:
        super().__init__()
        self.path = path
        self.signals = signals

    def run(self) -> None:
        try:
            convolution.load(self.path)
        except (OSError, ValueError):
            self.signals.done.emit(self.path, False)
            return
        self.signals.done.emit(self.path, True)


class AnalysisPanel(QWidget):
    """Graph plus its controls, mirroring the stock editor's analysis panel."""

    #: Highest gain of the whole chain at the selected rate, in dB.
    peakChanged = Signal(float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._lines: list = []
        self._base_dir: str | None = None
        self.notes: list = []
        self._loading: set[str] = set()
        #: IRs that could not be read; not retried until the file changes.
        self._failed: dict[str, float] = {}
        self._ir_signals = _IrSignals(self)
        self._ir_signals.done.connect(self._on_ir_loaded)

        self.graph = ResponseGraph(self)

        self.mode_combo = QComboBox(self)
        self.mode_combo.addItems([MAGNITUDE, PHASE, GROUP_DELAY])
        self.mode_combo.currentIndexChanged.connect(self.refresh)

        self.rate_combo = QComboBox(self)
        for rate in (44100, 48000, 88200, 96000, 176400, 192000):
            self.rate_combo.addItem(f"{rate} Hz", rate)
        self.rate_combo.setCurrentIndex(1)
        self.rate_combo.currentIndexChanged.connect(self.refresh)

        self.channels_combo = QComboBox(self)
        self.channels_combo.addItem("Stereo (L R)", ["L", "R"])
        self.channels_combo.addItem("Mono (C)", ["C"])
        self.channels_combo.addItem(
            "5.1 (L R C LFE RL RR)", ["L", "R", "C", "LFE", "RL", "RR"]
        )
        self.channels_combo.addItem("7.1", analysis.CHANNEL_NAMES)
        self.channels_combo.currentIndexChanged.connect(self.refresh)

        self.whole_file = QCheckBox("Whole file", self)
        self.whole_file.setToolTip(
            "Uncheck to show the response only up to the selected line"
        )
        self.whole_file.setChecked(True)
        self.whole_file.stateChanged.connect(self.refresh)

        controls = QHBoxLayout()
        controls.setContentsMargins(4, 2, 4, 2)
        controls.setSpacing(6)
        controls.addWidget(QLabel("Show:", self))
        controls.addWidget(self.mode_combo)
        controls.addWidget(QLabel("Rate:", self))
        controls.addWidget(self.rate_combo)
        controls.addWidget(QLabel("Channels:", self))
        controls.addWidget(self.channels_combo)
        controls.addWidget(self.whole_file)
        controls.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addLayout(controls)
        layout.addWidget(self.graph, 1)

        self._selected_index: int | None = None

    def set_theme(self, theme) -> None:
        self.graph.set_theme(theme)

    def set_lines(
        self, lines: list, selected_index: int | None = None, base_dir: str | None = None
    ) -> None:
        self._lines = lines
        self._selected_index = selected_index
        self._base_dir = base_dir
        self.refresh()

    def refresh(self) -> None:
        freqs = analysis.log_frequencies()
        fs = float(self.rate_combo.currentData())
        channels = self.channels_combo.currentData()
        stop = None if self.whole_file.isChecked() else self._selected_index

        self.notes = []
        responses = analysis.compute_response(
            self._lines, freqs, fs=fs, channels=channels, stop_index=stop,
            base_dir=self._base_dir, notes=self.notes,
        )
        self._load_pending_irs()
        if stop is None:
            self.peakChanged.emit(analysis.peak_gain_db(responses))
        mode = self.mode_combo.currentText()
        if mode == MAGNITUDE:
            curves = {k: analysis.magnitude_db(v) for k, v in responses.items()}
        elif mode == PHASE:
            curves = {k: analysis.phase_degrees(v) for k, v in responses.items()}
        else:
            curves = {
                k: analysis.group_delay_ms(v, freqs) for k, v in responses.items()
            }
        self.graph.set_curves(curves, freqs, mode)

    def _load_pending_irs(self) -> None:
        for kind, path in self.notes:
            if kind != analysis.NOTE_PENDING_IR or path in self._loading:
                continue
            if self._failed.get(path) == _mtime(path):
                continue
            self._loading.add(path)
            QThreadPool.globalInstance().start(_IrLoader(path, self._ir_signals))

    def _on_ir_loaded(self, path: str, ok: bool) -> None:
        self._loading.discard(path)
        if ok:
            self._failed.pop(path, None)
            self.refresh()
        else:
            self._failed[path] = _mtime(path)


def _mtime(path: str) -> float:
    try:
        return os.path.getmtime(path)
    except OSError:
        return -1.0
