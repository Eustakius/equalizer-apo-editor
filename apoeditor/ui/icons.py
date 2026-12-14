"""Pro Audio vector toolbar icons, drawn at runtime with clean stroke geometry."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from .theme import get_theme

_SIZE = 20
_current = get_theme()
_ACCENT = QColor(_current.accent)
_INK = QColor(_current.text_primary)
_MUTED = QColor(_current.text_muted)


def set_theme(theme) -> None:
    global _ACCENT, _INK, _MUTED
    _ACCENT = QColor(theme.accent)
    _INK = QColor(theme.text_primary)
    _MUTED = QColor(theme.text_muted)


def _canvas() -> tuple[QPixmap, QPainter]:
    pixmap = QPixmap(_SIZE, _SIZE)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(_INK, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    return pixmap, painter


def _finish(pixmap: QPixmap, painter: QPainter) -> QIcon:
    painter.end()
    return QIcon(pixmap)


def new_icon() -> QIcon:
    """Document glyph with clean folded corner and subtle plus badge."""
    pixmap, painter = _canvas()
    # Document outline
    path = QPainterPath()
    path.moveTo(4.5, 2.5)
    path.lineTo(11.5, 2.5)
    path.lineTo(15.5, 6.5)
    path.lineTo(15.5, 17.5)
    path.lineTo(4.5, 17.5)
    path.closeSubpath()
    painter.drawPath(path)
    # Fold line
    fold = QPainterPath()
    fold.moveTo(11.5, 2.5)
    fold.lineTo(11.5, 6.5)
    fold.lineTo(15.5, 6.5)
    painter.drawPath(fold)
    # Plus badge inside
    painter.setPen(QPen(_ACCENT, 1.8, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(8.0, 12.0), QPointF(12.0, 12.0))
    painter.drawLine(QPointF(10.0, 10.0), QPointF(10.0, 14.0))
    return _finish(pixmap, painter)


def open_icon() -> QIcon:
    """Clean outline folder glyph with subtle tab."""
    pixmap, painter = _canvas()
    path = QPainterPath()
    path.moveTo(2.5, 5.5)
    path.lineTo(7.0, 5.5)
    path.lineTo(8.5, 7.5)
    path.lineTo(17.5, 7.5)
    path.lineTo(17.5, 16.5)
    path.lineTo(2.5, 16.5)
    path.closeSubpath()
    painter.drawPath(path)
    # Accent interior tab line
    painter.setPen(QPen(_ACCENT, 1.4, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(5.0, 11.0), QPointF(15.0, 11.0))
    return _finish(pixmap, painter)


def _floppy(painter: QPainter) -> None:
    """Technical disk glyph with top shutter and label notch."""
    path = QPainterPath()
    path.moveTo(3.5, 3.5)
    path.lineTo(13.5, 3.5)
    path.lineTo(16.5, 6.5)
    path.lineTo(16.5, 16.5)
    path.lineTo(3.5, 16.5)
    path.closeSubpath()
    painter.drawPath(path)
    # Top shutter
    shutter = QPainterPath()
    shutter.moveTo(6.5, 3.5)
    shutter.lineTo(6.5, 7.5)
    shutter.lineTo(13.5, 7.5)
    shutter.lineTo(13.5, 3.5)
    painter.setPen(QPen(_MUTED, 1.2))
    painter.drawPath(shutter)
    # Bottom label
    painter.setPen(QPen(_ACCENT, 1.4, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(6.5, 11.5), QPointF(13.5, 11.5))
    painter.drawLine(QPointF(6.5, 14.0), QPointF(11.5, 14.0))


def save_icon() -> QIcon:
    pixmap, painter = _canvas()
    _floppy(painter)
    return _finish(pixmap, painter)


def save_as_icon() -> QIcon:
    pixmap, painter = _canvas()
    # Floppy outline
    path = QPainterPath()
    path.moveTo(3.5, 3.5)
    path.lineTo(11.5, 3.5)
    path.lineTo(14.0, 6.0)
    path.lineTo(14.0, 11.0)
    path.lineTo(11.0, 11.0)
    path.lineTo(11.0, 16.5)
    path.lineTo(3.5, 16.5)
    path.closeSubpath()
    painter.drawPath(path)
    # Arrow in electric blue
    painter.setPen(QPen(_ACCENT, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.drawLine(QPointF(12.0, 12.0), QPointF(17.5, 17.5))
    painter.drawLine(QPointF(14.0, 17.5), QPointF(17.5, 17.5))
    painter.drawLine(QPointF(17.5, 14.0), QPointF(17.5, 17.5))
    return _finish(pixmap, painter)


def preset_icon() -> QIcon:
    """Equalizer / channel fader sliders (pro audio preset glyph)."""
    pixmap, painter = _canvas()
    painter.setPen(QPen(_MUTED, 1.3, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(5.0, 4.0), QPointF(5.0, 16.0))
    painter.drawLine(QPointF(10.0, 4.0), QPointF(10.0, 16.0))
    painter.drawLine(QPointF(15.0, 4.0), QPointF(15.0, 16.0))
    # Fader knobs in electric blue
    painter.setPen(QPen(_ACCENT, 2.4, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(3.2, 8.0), QPointF(6.8, 8.0))
    painter.drawLine(QPointF(8.2, 13.0), QPointF(11.8, 13.0))
    painter.drawLine(QPointF(13.2, 6.5), QPointF(16.8, 6.5))
    return _finish(pixmap, painter)


def _arrow(painter: QPainter, flip: bool) -> None:
    painter.setPen(QPen(_INK, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(Qt.NoBrush)
    path = QPainterPath()
    if flip:
        # Redo
        path.moveTo(14.5, 13.0)
        path.cubicTo(14.0, 6.5, 6.5, 6.0, 5.0, 9.0)
        painter.drawPath(path)
        head = QPainterPath()
        head.moveTo(11.0, 13.0)
        head.lineTo(14.5, 13.0)
        head.lineTo(14.5, 9.5)
        painter.drawPath(head)
    else:
        # Undo
        path.moveTo(5.5, 13.0)
        path.cubicTo(6.0, 6.5, 13.5, 6.0, 15.0, 9.0)
        painter.drawPath(path)
        head = QPainterPath()
        head.moveTo(9.0, 13.0)
        head.lineTo(5.5, 13.0)
        head.lineTo(5.5, 9.5)
        painter.drawPath(head)


def undo_icon() -> QIcon:
    pixmap, painter = _canvas()
    _arrow(painter, flip=False)
    return _finish(pixmap, painter)


def redo_icon() -> QIcon:
    pixmap, painter = _canvas()
    _arrow(painter, flip=True)
    return _finish(pixmap, painter)


def cut_icon() -> QIcon:
    pixmap, painter = _canvas()
    painter.setPen(QPen(_INK, 1.5, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(5.5, 4.0), QPointF(14.0, 13.0))
    painter.drawLine(QPointF(14.5, 4.0), QPointF(6.0, 13.0))
    painter.setPen(QPen(_INK, 1.4))
    painter.drawEllipse(QRectF(3.0, 12.0, 4.5, 4.5))
    painter.drawEllipse(QRectF(12.5, 12.0, 4.5, 4.5))
    return _finish(pixmap, painter)


def copy_icon() -> QIcon:
    pixmap, painter = _canvas()
    # Back sheet
    painter.setPen(QPen(_MUTED, 1.3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    back = QPainterPath()
    back.moveTo(7.5, 3.5)
    back.lineTo(16.5, 3.5)
    back.lineTo(16.5, 13.5)
    painter.drawPath(back)
    # Front sheet
    painter.setPen(QPen(_INK, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    front = QPainterPath()
    front.addRoundedRect(QRectF(3.5, 6.5, 9.0, 10.0), 1.5, 1.5)
    painter.drawPath(front)
    return _finish(pixmap, painter)


def paste_icon() -> QIcon:
    pixmap, painter = _canvas()
    # Clipboard
    painter.setPen(QPen(_MUTED, 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    clip = QPainterPath()
    clip.moveTo(6.5, 4.5)
    clip.lineTo(3.5, 4.5)
    clip.lineTo(3.5, 16.5)
    clip.lineTo(16.5, 16.5)
    clip.lineTo(16.5, 4.5)
    clip.lineTo(13.5, 4.5)
    painter.drawPath(clip)
    # Top clip in accent
    painter.setPen(QPen(_ACCENT, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    top = QPainterPath()
    top.moveTo(6.5, 5.0)
    top.lineTo(6.5, 2.5)
    top.lineTo(13.5, 2.5)
    top.lineTo(13.5, 5.0)
    painter.drawPath(top)
    # Paper lines inside
    painter.setPen(QPen(_INK, 1.3, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(6.5, 9.0), QPointF(13.5, 9.0))
    painter.drawLine(QPointF(6.5, 12.0), QPointF(11.5, 12.0))
    return _finish(pixmap, painter)


def add_icon() -> QIcon:
    """Pro audio Add filter symbol with electric cyan accent."""
    pixmap, painter = _canvas()
    painter.setPen(QPen(_ACCENT, 2.2, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(4.0, 10.0), QPointF(16.0, 10.0))
    painter.drawLine(QPointF(10.0, 4.0), QPointF(10.0, 16.0))
    return _finish(pixmap, painter)


def device_icon() -> QIcon:
    """Audio endpoint / speaker device glyph with acoustic radiating wave."""
    pixmap, painter = _canvas()
    # Speaker cone outline
    path = QPainterPath()
    path.moveTo(3.5, 7.0)
    path.lineTo(7.0, 7.0)
    path.lineTo(11.5, 3.5)
    path.lineTo(11.5, 16.5)
    path.lineTo(7.0, 13.0)
    path.lineTo(3.5, 13.0)
    path.closeSubpath()
    painter.drawPath(path)
    # Acoustic radiating waves in accent
    painter.setPen(QPen(_ACCENT, 1.5, Qt.SolidLine, Qt.RoundCap))
    wave1 = QPainterPath()
    wave1.arcMoveTo(QRectF(10.5, 7.0, 5.0, 6.0), -40)
    wave1.arcTo(QRectF(10.5, 7.0, 5.0, 6.0), -40, 80)
    painter.drawPath(wave1)
    wave2 = QPainterPath()
    wave2.arcMoveTo(QRectF(12.0, 5.0, 9.0, 10.0), -40)
    wave2.arcTo(QRectF(12.0, 5.0, 9.0, 10.0), -40, 80)
    painter.drawPath(wave2)
    return _finish(pixmap, painter)


def eq_icon() -> QIcon:
    """Three slider tracks with knobs: the editor page."""
    pixmap, painter = _canvas()
    for x, knob in ((5.0, 12.5), (10.0, 6.0), (15.0, 10.0)):
        painter.setPen(QPen(_MUTED, 1.4, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(x, 3.5), QPointF(x, 16.5))
        painter.setPen(QPen(_ACCENT, 1.6))
        painter.setBrush(QColor(_ACCENT))
        painter.drawEllipse(QPointF(x, knob), 1.9, 1.9)
    painter.setBrush(Qt.NoBrush)
    return _finish(pixmap, painter)


def library_icon() -> QIcon:
    """Stacked presets: the library page."""
    pixmap, painter = _canvas()
    painter.drawRoundedRect(QRectF(3.5, 8.0, 13.0, 8.5), 1.5, 1.5)
    painter.setPen(QPen(_MUTED, 1.4, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(5.0, 5.5), QPointF(15.0, 5.5))
    painter.drawLine(QPointF(6.5, 3.0), QPointF(13.5, 3.0))
    painter.setPen(QPen(_ACCENT, 1.4, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(6.5, 12.2), QPointF(13.5, 12.2))
    return _finish(pixmap, painter)


def headphones_icon() -> QIcon:
    """Headband and cups: the AutoEQ page."""
    pixmap, painter = _canvas()
    band = QPainterPath()
    band.arcMoveTo(QRectF(3.5, 3.0, 13.0, 13.0), 180)
    band.arcTo(QRectF(3.5, 3.0, 13.0, 13.0), 180, -180)
    painter.drawPath(band)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(_ACCENT))
    painter.drawRoundedRect(QRectF(2.5, 10.0, 4.0, 6.5), 1.5, 1.5)
    painter.drawRoundedRect(QRectF(13.5, 10.0, 4.0, 6.5), 1.5, 1.5)
    return _finish(pixmap, painter)


def account_icon() -> QIcon:
    """Head and shoulders with a sync dot: the account page."""
    pixmap, painter = _canvas()
    painter.drawEllipse(QPointF(10.0, 6.8), 3.2, 3.2)
    shoulders = QPainterPath()
    shoulders.moveTo(3.5, 17.0)
    shoulders.cubicTo(4.0, 12.0, 16.0, 12.0, 16.5, 17.0)
    painter.drawPath(shoulders)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(_ACCENT))
    painter.drawEllipse(QPointF(15.5, 4.5), 2.0, 2.0)
    return _finish(pixmap, painter)


def health_icon(colour: str | None = None) -> QIcon:
    """Pulse line: the health page. `colour` tints it by worst finding."""
    pixmap, painter = _canvas()
    painter.setPen(QPen(QColor(colour) if colour else _ACCENT, 1.6,
                        Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    path = QPainterPath()
    path.moveTo(2.5, 10.5)
    path.lineTo(6.0, 10.5)
    path.lineTo(8.0, 5.0)
    path.lineTo(11.0, 15.5)
    path.lineTo(13.0, 9.0)
    path.lineTo(14.5, 10.5)
    path.lineTo(17.5, 10.5)
    painter.drawPath(path)
    return _finish(pixmap, painter)


def bypass_icon() -> QIcon:
    """A signal path with a switch lifted: bypass."""
    pixmap, painter = _canvas()
    painter.drawLine(QPointF(2.5, 12.5), QPointF(7.0, 12.5))
    painter.drawLine(QPointF(13.0, 12.5), QPointF(17.5, 12.5))
    painter.setPen(QPen(_ACCENT, 1.7, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(7.0, 12.5), QPointF(12.5, 6.5))
    painter.setBrush(QColor(_INK))
    painter.drawEllipse(QPointF(7.0, 12.5), 1.4, 1.4)
    painter.drawEllipse(QPointF(13.0, 12.5), 1.4, 1.4)
    painter.setBrush(Qt.NoBrush)
    return _finish(pixmap, painter)


def measure_icon() -> QIcon:
    """Measurement microphone: the Measure page."""
    pixmap, painter = _canvas()
    painter.drawRoundedRect(QRectF(7.0, 2.5, 6.0, 9.5), 3.0, 3.0)
    path = QPainterPath()
    path.arcMoveTo(QRectF(4.5, 5.0, 11.0, 9.5), 180)
    path.arcTo(QRectF(4.5, 5.0, 11.0, 9.5), 180, 180)
    painter.drawPath(path)
    painter.setPen(QPen(_ACCENT, 1.6, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(10.0, 14.5), QPointF(10.0, 17.5))
    painter.drawLine(QPointF(7.0, 17.5), QPointF(13.0, 17.5))
    return _finish(pixmap, painter)


def search_icon() -> QIcon:
    pixmap, painter = _canvas()
    painter.drawEllipse(QRectF(3.5, 3.5, 9.0, 9.0))
    painter.setPen(QPen(_ACCENT, 2.0, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(11.5, 11.5), QPointF(16.0, 16.0))
    return _finish(pixmap, painter)


#: Equaliser bars for app badge
_BARS = [
    (0.46, "#38bdf8"),
    (0.74, "#38bdf8"),
    (0.92, "#60a5fa"),
    (0.62, "#38bdf8"),
    (0.36, "#0284c7"),
]


def app_pixmap(size: int) -> QPixmap:
    """Render the application icon at an arbitrary size with dark plate."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)

    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#0f141f"))
    inset = size * 0.02
    painter.drawRoundedRect(
        QRectF(inset, inset, size - 2 * inset, size - 2 * inset),
        size * 0.22,
        size * 0.22,
    )

    count = len(_BARS)
    margin = size * 0.16
    span = size - 2 * margin
    slot = span / count
    width = slot * 0.56
    radius = min(width / 2.0, size * 0.06)
    floor = size - margin

    for index, (height, colour) in enumerate(_BARS):
        bar_height = span * height
        x = margin + index * slot + (slot - width) / 2.0
        painter.setBrush(QColor(colour))
        painter.drawRoundedRect(
            QRectF(x, floor - bar_height, width, bar_height), radius, radius
        )

    painter.end()
    return pixmap


def app_icon() -> QIcon:
    """Window and taskbar icon carrying every size."""
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        icon.addPixmap(app_pixmap(size))
    return icon
