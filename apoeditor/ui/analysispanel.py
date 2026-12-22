"""The analysis panel: an interactive log-frequency plot of the chain's response.

In magnitude mode every filter with a centre frequency gets a node: drag it to
change frequency and gain, scroll over it to change Q, double-click empty space
to add a peaking filter, right-click a node for its type. The selected line's
own contribution is shaded under the total curve, the region above 0 dB is
tinted as the clipping zone, and saved curves can be overlaid for comparison.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass

from PySide6.QtCore import (
    QObject,
    QPointF,
    QRectF,
    QRunnable,
    Qt,
    QThreadPool,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMenu,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..config.model import ChannelLine, FilterLine, PreampLine
from ..dsp import analysis, convolution, curves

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
_OVERLAY_COLOURS = ["#e5e7eb", "#fbbf24", "#a78bfa", "#f472b6"]

#: Node hit radius in pixels.
_HIT = 10
_F_MIN, _F_MAX = 10.0, 24000.0


def _format_frequency(value: float) -> str:
    if value >= 1000:
        text = f"{value / 1000:.2f}".rstrip("0").rstrip(".")
        return f"{text}k"
    return f"{value:.0f}"


@dataclass
class Node:
    row: int
    fc: float
    value: float  # dB as plotted (filter gain + preamp offset)
    has_gain: bool
    enabled: bool
    label: str


@dataclass
class Overlay:
    name: str
    values: list[float]
    colour: str


class ResponseGraph(QWidget):
    """Draws the response curves and handles node interaction."""

    nodePressed = Signal(int)
    nodeDragged = Signal(int, float, float)  # row, frequency, plotted dB
    nodeReleased = Signal(int)
    nodeWheel = Signal(int, int)  # row, steps
    nodeMenu = Signal(int, object)  # row, global position
    addRequested = Signal(float, float)  # frequency, plotted dB

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(180)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setAutoFillBackground(True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)
        self.setAccessibleName("Frequency response graph")

        from .theme import get_theme
        self.theme = get_theme()

        self.freqs = analysis.log_frequencies()
        self.curves: dict[str, list[float]] = {}
        self.mode = MAGNITUDE
        self.nodes: list[Node] = []
        self.selected_row: int | None = None
        self.contribution: list[float] | None = None
        self.baseline = 0.0
        self.overlays: list[Overlay] = []
        #: Live analyzer spectrum in dBFS (Pro), drawn behind the curves.
        self.live: list[float] | None = None
        #: None = automatic, otherwise the fixed +/- span in dB.
        self.fixed_span: float | None = None
        self._locked: tuple[float, float, float] | None = None
        #: Bypass is on: what is heard is flat, so the chain is drawn dimmed.
        self.bypassed = False

        self._drag_row: int | None = None
        self._drag_origin: QPointF | None = None
        self._drag_start: tuple[float, float] | None = None
        self._hover: QPointF | None = None
        self._hover_row: int | None = None

        self._margin_left = 46
        self._margin_bottom = 22
        self._margin_top = 8
        self._margin_right = 10

    def set_theme(self, theme) -> None:
        self.theme = theme
        self.update()

    def set_bypassed(self, bypassed: bool) -> None:
        self.bypassed = bypassed
        self.update()

    def set_curves(self, curves: dict[str, list[float]], freqs, mode: str) -> None:
        self.curves = curves
        self.freqs = freqs
        self.mode = mode
        self.update()

    # -- axis helpers --------------------------------------------------
    def _value_range(self) -> tuple[float, float, float]:
        if self._locked is not None:
            return self._locked
        if self.mode == MAGNITUDE and self.fixed_span is not None:
            span = self.fixed_span
            return -span, span, _nice_step(2 * span)

        stacked = [v for values in self.curves.values() for v in values if math.isfinite(v)]
        if self.mode == MAGNITUDE:
            stacked += [n.value for n in self.nodes]
            stacked += [v for o in self.overlays for v in o.values if math.isfinite(v)]
        if not stacked:
            return -20.0, 20.0, 5.0

        low, high = min(stacked), max(stacked)
        if self.mode == MAGNITUDE:
            low, high = min(low, -3.0), max(high, 3.0)
        span = max(high - low, 1e-6)
        step = _nice_step(span)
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
        fraction = (math.log10(max(freq, 1e-6)) - low) / (high - low)
        return rect.left() + fraction * rect.width()

    def _freq_for(self, x: float, rect: QRectF) -> float:
        low, high = math.log10(self.freqs[0]), math.log10(self.freqs[-1])
        fraction = (x - rect.left()) / max(rect.width(), 1.0)
        return 10.0 ** (low + fraction * (high - low))

    def _y_for(self, value: float, low: float, high: float, rect: QRectF) -> float:
        fraction = (value - low) / max(high - low, 1e-9)
        return rect.bottom() - fraction * rect.height()

    def _value_for(self, y: float, low: float, high: float, rect: QRectF) -> float:
        fraction = (rect.bottom() - y) / max(rect.height(), 1.0)
        return low + fraction * (high - low)

    def _node_at(self, point: QPointF) -> Node | None:
        if self.mode != MAGNITUDE:
            return None
        rect = self._plot_rect()
        low, high, _ = self._value_range()
        best, best_distance = None, _HIT
        for node in self.nodes:
            dx = self._x_for(node.fc, rect) - point.x()
            dy = self._y_for(node.value, low, high, rect) - point.y()
            distance = math.hypot(dx, dy)
            if distance <= best_distance:
                best, best_distance = node, distance
        return best

    def _curve_value_at(self, freq: float) -> float | None:
        if not self.curves:
            return None
        values = next(iter(self.curves.values()))
        index = min(range(len(self.freqs)), key=lambda i: abs(self.freqs[i] - freq))
        return values[index]

    # -- interaction -----------------------------------------------------
    def mousePressEvent(self, event) -> None:  # noqa: N802
        point = event.position()
        node = self._node_at(point)
        if node is None:
            return super().mousePressEvent(event)
        if event.button() == Qt.LeftButton:
            self._drag_row = node.row
            self._drag_origin = point
            self._drag_start = (node.fc, node.value)
            self._locked = self._value_range()
            self.nodePressed.emit(node.row)
        elif event.button() == Qt.RightButton:
            self.nodePressed.emit(node.row)
            self.nodeMenu.emit(node.row, event.globalPosition().toPoint())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        point = event.position()
        if self._drag_row is not None and self._drag_origin is not None:
            rect = self._plot_rect()
            low, high, _ = self._value_range()
            scale = 0.2 if event.modifiers() & Qt.ShiftModifier else 1.0
            fc0, value0 = self._drag_start
            x0 = self._x_for(fc0, rect)
            y0 = self._y_for(value0, low, high, rect)
            x = x0 + (point.x() - self._drag_origin.x()) * scale
            y = y0 + (point.y() - self._drag_origin.y()) * scale
            fc = min(max(self._freq_for(x, rect), _F_MIN), _F_MAX)
            value = min(max(self._value_for(y, low, high, rect), low), high)
            self.nodeDragged.emit(self._drag_row, fc, value)
            self._hover = point
            return
        self._hover = point if self._plot_rect().contains(point) else None
        node = self._node_at(point)
        self._hover_row = node.row if node else None
        self.setCursor(Qt.SizeAllCursor if node else Qt.CrossCursor)
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._drag_row is not None:
            row = self._drag_row
            self._drag_row = None
            self._drag_origin = None
            self._locked = None
            self.nodeReleased.emit(row)
            self.update()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        point = event.position()
        rect = self._plot_rect()
        if self.mode != MAGNITUDE or not rect.contains(point) or self._node_at(point):
            return
        low, high, _ = self._value_range()
        self.addRequested.emit(
            self._freq_for(point.x(), rect), self._value_for(point.y(), low, high, rect)
        )

    def wheelEvent(self, event) -> None:  # noqa: N802
        node = self._node_at(event.position())
        row = node.row if node else None
        if row is None:
            return super().wheelEvent(event)
        steps = event.angleDelta().y() // 120 or (1 if event.angleDelta().y() > 0 else -1)
        self.nodeWheel.emit(row, int(steps))
        event.accept()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = None
        self._hover_row = None
        self.update()
        super().leaveEvent(event)

    # -- painting ------------------------------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self._plot_rect()
        low, high, step = self._value_range()
        theme = self.theme

        painter.fillRect(self.rect(), QColor(theme.plot_bg))
        painter.fillRect(rect, QColor(theme.plot_rect))

        font = QFont("Consolas")
        font.setStyleHint(QFont.Monospace)
        font.setPointSizeF(7.5)
        painter.setFont(font)

        # Clipping zone: anything drawn here makes loud audio clip.
        if self.mode == MAGNITUDE and high > 0:
            zero = min(max(self._y_for(0.0, low, high, rect), rect.top()), rect.bottom())
            tint = QColor(theme.danger)
            tint.setAlpha(22)
            painter.fillRect(QRectF(rect.left(), rect.top(), rect.width(), zero - rect.top()), tint)

        minor_pen = QPen(QColor(theme.plot_minor_grid), 1)
        major_pen = QPen(QColor(theme.plot_major_grid), 1)
        zero_pen = QPen(QColor(theme.plot_zero_line), 1.2, Qt.SolidLine)

        for freq in _GRID:
            if freq < self.freqs[0] or freq > self.freqs[-1]:
                continue
            x = self._x_for(freq, rect)
            labelled = freq in _LABELLED
            painter.setPen(major_pen if labelled else minor_pen)
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            if labelled:
                painter.setPen(QColor(theme.text_muted))
                painter.drawText(
                    QRectF(x - 20, rect.bottom() + 3, 40, 16),
                    Qt.AlignHCenter | Qt.AlignTop,
                    _format_frequency(freq),
                )

        steps = int(round((high - low) / step))
        for i in range(steps + 1):
            value = low + i * step
            y = self._y_for(value, low, high, rect)
            is_zero = abs(value) < 1e-9
            painter.setPen(zero_pen if is_zero else (major_pen if i % 2 == 0 else minor_pen))
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            painter.setPen(QColor(theme.text_secondary if is_zero else theme.text_muted))
            painter.drawText(
                QRectF(0, y - 8, self._margin_left - 5, 16),
                Qt.AlignRight | Qt.AlignVCenter,
                f"{value:g}",
            )

        painter.setPen(QPen(QColor(theme.border_muted), 1))
        painter.drawRect(rect)
        painter.setClipRect(rect)

        if self.mode == MAGNITUDE and self.live is not None and len(self.live) == len(self.freqs):
            self._paint_live(painter, rect, low, high)

        if self.mode == MAGNITUDE:
            for overlay in self.overlays:
                pen = QPen(QColor(overlay.colour), 1.3, Qt.DashLine)
                painter.setPen(pen)
                painter.drawPath(self._path(overlay.values, low, high, rect))

            if self.contribution is not None:
                path = self._path(self.contribution, low, high, rect)
                base_y = self._y_for(self.baseline, low, high, rect)
                fill = QPainterPath(path)
                fill.lineTo(QPointF(rect.right(), base_y))
                fill.lineTo(QPointF(rect.left(), base_y))
                fill.closeSubpath()
                shade = QColor(theme.accent)
                shade.setAlpha(40)
                painter.fillPath(fill, shade)
                edge = QColor(theme.accent_highlight)
                edge.setAlpha(140)
                painter.setPen(QPen(edge, 1.0))
                painter.drawPath(path)

        # Curves. Identical channels are drawn once so a stereo config looks clean.
        colors = [QColor(c) for c in theme.curve_colors] or _CURVE_COLOURS
        drawn: list[list[float]] = []
        for index, (_name, values) in enumerate(self.curves.items()):
            if any(
                len(values) == len(other)
                and all(abs(a - b) < 1e-9 for a, b in zip(values, other))
                for other in drawn
            ):
                continue
            drawn.append(values)
            colour = QColor(colors[index % len(colors)])
            if self.bypassed:
                colour.setAlpha(70)
            painter.setPen(QPen(colour, 2.0, Qt.DashLine if self.bypassed else Qt.SolidLine))
            painter.drawPath(self._path(values, low, high, rect))

        if self.bypassed and self.mode == MAGNITUDE:
            # What is actually heard while bypassed: no processing at all.
            flat = self._y_for(0.0, low, high, rect)
            painter.setPen(QPen(QColor(theme.warn), 2.0))
            painter.drawLine(QPointF(rect.left(), flat), QPointF(rect.right(), flat))

        if self.mode == MAGNITUDE:
            self._paint_nodes(painter, rect, low, high)
        painter.setClipping(False)

        self._paint_hover(painter, rect, low, high)

        unit = {MAGNITUDE: "dB", PHASE: "°", GROUP_DELAY: "ms"}[self.mode]
        painter.setPen(QColor(theme.text_muted))
        legend = f"{self.mode} ({unit})"
        if self.mode == MAGNITUDE and self.nodes:
            legend += "   drag nodes · scroll for Q · double-click to add"
        if self.bypassed:
            painter.setPen(QColor(theme.warn))
            painter.drawText(
                QRectF(rect.left() + 6, rect.top() + 4, rect.width() - 12, 14),
                Qt.AlignRight | Qt.AlignTop,
                "BYPASSED · you hear the flat orange line",
            )
            painter.setPen(QColor(theme.text_muted))
        painter.drawText(
            QRectF(rect.left() + 6, rect.top() + 4, rect.width() - 12, 14),
            Qt.AlignLeft | Qt.AlignTop,
            legend,
        )

    def _path(self, values, low, high, rect) -> QPainterPath:
        path = QPainterPath()
        for i, freq in enumerate(self.freqs):
            if i >= len(values):
                break
            point = QPointF(self._x_for(freq, rect), self._y_for(values[i], low, high, rect))
            if i == 0:
                path.moveTo(point)
            else:
                path.lineTo(point)
        return path

    def _paint_live(self, painter: QPainter, rect: QRectF, low: float, high: float) -> None:
        """The music's spectrum as a soft backdrop, its loudest band near the top.

        dBFS and the EQ's relative dB are different scales, so only the
        shape is meaningful; it is shifted to sit inside the plot.
        """
        shift = (high - 2.0) - max(self.live)
        values = [v + shift for v in self.live]
        path = self._path(values, low, high, rect)
        fill = QPainterPath(path)
        fill.lineTo(QPointF(rect.right(), rect.bottom()))
        fill.lineTo(QPointF(rect.left(), rect.bottom()))
        fill.closeSubpath()
        colour = QColor(self.theme.text_secondary)
        colour.setAlpha(34)
        painter.fillPath(fill, colour)
        colour.setAlpha(90)
        painter.setPen(QPen(colour, 1.0))
        painter.drawPath(path)

    def _paint_nodes(self, painter: QPainter, rect: QRectF, low: float, high: float) -> None:
        theme = self.theme
        label_font = QFont()
        label_font.setPointSizeF(7.0)
        label_font.setBold(True)
        for node in self.nodes:
            x = self._x_for(node.fc, rect)
            y = self._y_for(node.value, low, high, rect)
            selected = node.row == self.selected_row
            hovered = node.row == self._hover_row
            radius = 7.5 if selected else (6.5 if hovered else 5.5)
            colour = QColor(theme.accent if node.enabled else theme.text_muted)
            if selected:
                halo = QColor(colour)
                halo.setAlpha(60)
                painter.setPen(Qt.NoPen)
                painter.setBrush(halo)
                painter.drawEllipse(QPointF(x, y), radius + 5, radius + 5)
            painter.setPen(QPen(QColor(theme.plot_bg), 1.5))
            painter.setBrush(colour if node.enabled else QColor(theme.plot_rect))
            if not node.enabled:
                painter.setPen(QPen(colour, 1.5))
            painter.drawEllipse(QPointF(x, y), radius, radius)
            painter.setBrush(Qt.NoBrush)
            painter.setFont(label_font)
            painter.setPen(QColor(theme.text_primary if selected else theme.text_secondary))
            painter.drawText(QRectF(x - 20, y - radius - 15, 40, 12), Qt.AlignCenter, node.label)

    def _paint_hover(self, painter: QPainter, rect: QRectF, low: float, high: float) -> None:
        if self._hover is None or not rect.contains(self._hover):
            return
        theme = self.theme
        x = self._hover.x()
        freq = self._freq_for(x, rect)
        guide = QColor(theme.text_muted)
        guide.setAlpha(110)
        painter.setPen(QPen(guide, 1, Qt.DotLine))
        painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))

        value = self._curve_value_at(freq)
        unit = {MAGNITUDE: "dB", PHASE: "°", GROUP_DELAY: "ms"}[self.mode]
        text = f"{_format_frequency(freq)} Hz"
        if value is not None:
            text += f"   {value:+.1f} {unit}"
            y = self._y_for(value, low, high, rect)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.text_primary))
            painter.drawEllipse(QPointF(x, y), 2.5, 2.5)
            painter.setBrush(Qt.NoBrush)

        metrics = QFontMetrics(painter.font())
        width = metrics.horizontalAdvance(text) + 12
        box_x = x + 10 if x + 10 + width < rect.right() else x - 10 - width
        box = QRectF(box_x, rect.top() + 20, width, 18)
        background = QColor(theme.bg_panel)
        background.setAlpha(230)
        painter.setPen(QPen(QColor(theme.border_default), 1))
        painter.setBrush(background)
        painter.drawRoundedRect(box, 4, 4)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QColor(theme.text_primary))
        painter.drawText(box, Qt.AlignCenter, text)


def _nice_step(span: float) -> float:
    """Round the tick spacing to a value that reads naturally on an axis."""
    step = 10.0 ** math.floor(math.log10(max(span, 1e-6) / 4.0))
    for multiplier in (1, 2, 2.5, 5, 10):
        if span / (step * multiplier) <= 6:
            return step * multiplier
    return step * 10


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


def line_levels(lines) -> list[float]:
    """The level each line works at, where its node sits: the enabled Preamps
    on its path added up. Lines for channels that `Copy` created, such as an
    echo, have a level of their own below the main one."""
    known = {name.lower() for name in analysis.CHANNEL_NAMES} | {"all"}
    totals, path, paths = [0.0], 0, []  # path 0 is the main one
    for line in lines:
        if line.enabled and isinstance(line, ChannelLine):
            names = line.channels.lower().replace(",", " ").split()
            if not names or any(name in known or name.isdigit() for name in names):
                path = 0
            else:
                path = len(totals)
                totals.append(0.0)
        elif line.enabled and isinstance(line, PreampLine):
            totals[path] += line.gain
        paths.append(path)
    return [totals[0] + (totals[path] if path else 0.0) for path in paths]


class AnalysisPanel(QWidget):
    """Graph plus its controls."""

    #: Highest gain of the whole chain at the selected rate, in dB.
    peakChanged = Signal(float)
    nodeSelected = Signal(int)
    #: row, frequency, filter gain (the line's level already removed)
    nodeDragged = Signal(int, float, float)
    nodeReleased = Signal(int)
    nodeWheel = Signal(int, int)
    nodeMenu = Signal(int, object)
    addRequested = Signal(float, float)  # frequency, filter gain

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
        #: Per line, what its gain is measured from; see line_levels.
        self._levels: list[float] = []
        #: Overlays as (name, raw points or None, fixed values or None).
        self._overlay_sources: list[tuple[str, list | None, list | None]] = []

        self.graph = ResponseGraph(self)
        self.graph.nodePressed.connect(self.nodeSelected)
        self.graph.nodeDragged.connect(
            lambda row, fc, value: self.nodeDragged.emit(row, fc, value - self._level(row))
        )
        self.graph.nodeReleased.connect(self.nodeReleased)
        self.graph.nodeWheel.connect(self.nodeWheel)
        self.graph.nodeMenu.connect(self.nodeMenu)
        self.graph.addRequested.connect(
            lambda fc, value: self.addRequested.emit(
                fc, value - self._level(self._selected_index))
        )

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

        self.range_combo = QComboBox(self)
        self.range_combo.setToolTip("Vertical range of the magnitude plot")
        for label, span in (("Auto", None), ("±6 dB", 6.0), ("±12 dB", 12.0),
                            ("±18 dB", 18.0), ("±30 dB", 30.0)):
            self.range_combo.addItem(label, span)
        self.range_combo.currentIndexChanged.connect(self._on_range)

        self.whole_file = QCheckBox("Whole file", self)
        self.whole_file.setToolTip(
            "Uncheck to show the response only up to the selected line"
        )
        self.whole_file.setChecked(True)
        self.whole_file.stateChanged.connect(self.refresh)

        self.overlay_button = QToolButton(self)
        self.overlay_button.setText("Compare")
        self.overlay_button.setToolTip("Overlay a snapshot, a measurement or another preset")
        self.overlay_button.setPopupMode(QToolButton.InstantPopup)
        self.overlay_menu = QMenu(self)
        self.overlay_button.setMenu(self.overlay_menu)

        controls = QHBoxLayout()
        controls.setContentsMargins(6, 4, 6, 2)
        controls.setSpacing(6)
        for label, widget in (("Show", self.mode_combo), ("Rate", self.rate_combo),
                              ("Channels", self.channels_combo), ("Range", self.range_combo)):
            controls.addWidget(QLabel(label, self))
            controls.addWidget(widget)
        controls.addWidget(self.whole_file)
        controls.addStretch(1)
        controls.addWidget(self.overlay_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addLayout(controls)
        layout.addWidget(self.graph, 1)

        self._selected_index: int | None = None

    @property
    def rate(self) -> float:
        return float(self.rate_combo.currentData())

    @property
    def channels(self) -> list[str]:
        return list(self.channels_combo.currentData())

    def set_theme(self, theme) -> None:
        self.graph.set_theme(theme)

    def set_bypassed(self, bypassed: bool) -> None:
        self.graph.set_bypassed(bypassed)

    def set_lines(
        self, lines: list, selected_index: int | None = None, base_dir: str | None = None
    ) -> None:
        self._lines = lines
        self._selected_index = selected_index
        self._base_dir = base_dir
        self.refresh()

    def _on_range(self) -> None:
        self.graph.fixed_span = self.range_combo.currentData()
        self.graph.update()

    def refresh(self) -> None:
        freqs = analysis.log_frequencies()
        fs = self.rate
        stop = None if self.whole_file.isChecked() else self._selected_index

        self.notes = []
        responses = analysis.compute_response(
            self._lines, freqs, fs=fs, channels=self.channels, stop_index=stop,
            base_dir=self._base_dir, notes=self.notes,
        )
        self._load_pending_irs()
        if stop is None:
            self.peakChanged.emit(analysis.peak_gain_db(responses))

        mode = self.mode_combo.currentText()
        if mode == MAGNITUDE:
            curves_db = {k: analysis.magnitude_db(v) for k, v in responses.items()}
        elif mode == PHASE:
            curves_db = {k: analysis.phase_degrees(v) for k, v in responses.items()}
        else:
            curves_db = {k: analysis.group_delay_ms(v, freqs) for k, v in responses.items()}

        self._levels = line_levels(self._lines)
        self.graph.nodes = self._nodes()
        self.graph.selected_row = self._selected_index
        self.graph.baseline = self._level(self._selected_index)
        self.graph.contribution = self._contribution(freqs, fs)
        self.graph.freqs = freqs
        self.graph.overlays = self._overlays(freqs, curves_db)
        self._rebuild_overlay_menu()
        self.graph.set_curves(curves_db, freqs, mode)

    def _level(self, row: int | None) -> float:
        """The level at `row`; without one, where a line added at the end works."""
        if not self._levels:
            return 0.0
        return self._levels[row if row is not None and 0 <= row < len(self._levels) else -1]

    def _nodes(self) -> list[Node]:
        nodes = []
        for row, line in enumerate(self._lines):
            if isinstance(line, FilterLine) and line.uses_fc:
                gain = line.gain if line.uses_gain else 0.0
                nodes.append(Node(row, line.fc, gain + self._levels[row], line.uses_gain,
                                  line.enabled, str(line.index)))
        return nodes

    def _contribution(self, freqs, fs) -> list[float] | None:
        index = self._selected_index
        if index is None or not 0 <= index < len(self._lines):
            return None
        line = self._lines[index]
        if isinstance(line, PreampLine):
            return None
        section = analysis.line_response(line, freqs, fs)
        if section is None:
            return None
        return [v + self._levels[index] for v in analysis.magnitude_db(section)]

    # -- overlays ------------------------------------------------------
    def add_snapshot(self, name: str = "Snapshot") -> None:
        """Freeze the current curve as an overlay, for A/B comparison."""
        if not self.graph.curves:
            return
        values = list(next(iter(self.graph.curves.values())))
        self._overlay_sources.append((name, None, values))
        self.refresh()

    def add_curve(self, name: str, points: list[tuple[float, float]]) -> None:
        """A measured or target curve; aligned to the EQ curve at 1 kHz."""
        self._overlay_sources.append((name, points, None))
        self.refresh()

    def add_config_overlay(self, name: str, lines, base_dir: str | None = None) -> None:
        freqs = analysis.log_frequencies()
        response = analysis.compute_response(
            lines, freqs, fs=self.rate, channels=self.channels, base_dir=base_dir,
            compute_ir=True,
        )
        values = analysis.magnitude_db(next(iter(response.values())))
        self._overlay_sources.append((name, None, values))
        self.refresh()

    def clear_overlays(self) -> None:
        self._overlay_sources.clear()
        self.refresh()

    def _overlays(self, freqs, curves_db) -> list[Overlay]:
        reference = next(iter(curves_db.values()), [])
        out = []
        for i, (name, points, fixed) in enumerate(self._overlay_sources):
            if fixed is not None:
                values = fixed
            else:
                values = curves.align(curves.sample(points, freqs), freqs, reference)
            out.append(Overlay(name, values, _OVERLAY_COLOURS[i % len(_OVERLAY_COLOURS)]))
        return out

    def _rebuild_overlay_menu(self) -> None:
        """Lists active overlays; the window adds the commands that add them."""
        for action in self.overlay_menu.actions():
            if action.property("overlay"):
                self.overlay_menu.removeAction(action)
        for name, *_rest in self._overlay_sources:
            action = self.overlay_menu.addAction(f"• {name}")
            action.setProperty("overlay", True)
            action.setEnabled(False)
        self.overlay_button.setText(
            f"Compare ({len(self._overlay_sources)})" if self._overlay_sources else "Compare"
        )

    # -- convolution IRs -------------------------------------------------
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
