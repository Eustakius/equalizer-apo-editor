"""Small vector toolbar icons, drawn at runtime so no image files are needed."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

_SIZE = 20
_INK = QColor("#3c3c3c")
_ACCENT = QColor("#2c6fb5")
_PAPER = QColor("#fdfdfd")


def _canvas() -> tuple[QPixmap, QPainter]:
    pixmap = QPixmap(_SIZE, _SIZE)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(_INK, 1.2))
    return pixmap, painter


def _finish(pixmap: QPixmap, painter: QPainter) -> QIcon:
    painter.end()
    return QIcon(pixmap)


def _document(painter: QPainter) -> None:
    """A page with a folded corner."""
    path = QPainterPath()
    path.moveTo(4.5, 2.5)
    path.lineTo(12.0, 2.5)
    path.lineTo(15.5, 6.0)
    path.lineTo(15.5, 17.5)
    path.lineTo(4.5, 17.5)
    path.closeSubpath()
    painter.fillPath(path, _PAPER)
    painter.drawPath(path)
    painter.drawLine(QPointF(12.0, 2.5), QPointF(12.0, 6.0))
    painter.drawLine(QPointF(12.0, 6.0), QPointF(15.5, 6.0))


def new_icon() -> QIcon:
    pixmap, painter = _canvas()
    _document(painter)
    painter.setPen(QPen(_ACCENT, 2.0))
    painter.drawLine(QPointF(7.0, 12.0), QPointF(13.0, 12.0))
    painter.drawLine(QPointF(10.0, 9.0), QPointF(10.0, 15.0))
    return _finish(pixmap, painter)


def open_icon() -> QIcon:
    pixmap, painter = _canvas()
    painter.setBrush(QColor("#f0c96a"))
    path = QPainterPath()
    path.moveTo(2.5, 15.5)
    path.lineTo(2.5, 5.5)
    path.lineTo(7.5, 5.5)
    path.lineTo(9.0, 7.5)
    path.lineTo(14.5, 7.5)
    path.lineTo(14.5, 15.5)
    path.closeSubpath()
    painter.drawPath(path)
    painter.setBrush(QColor("#f7dea0"))
    front = QPainterPath()
    front.moveTo(2.5, 15.5)
    front.lineTo(5.5, 9.5)
    front.lineTo(17.5, 9.5)
    front.lineTo(14.5, 15.5)
    front.closeSubpath()
    painter.drawPath(front)
    return _finish(pixmap, painter)


def _floppy(painter: QPainter) -> None:
    painter.setBrush(QColor("#5f88bb"))
    painter.drawRect(QRectF(3.0, 3.0, 14.0, 14.0))
    painter.setBrush(_PAPER)
    painter.drawRect(QRectF(6.0, 3.0, 8.0, 5.5))
    painter.drawRect(QRectF(5.5, 11.0, 9.0, 6.0))


def save_icon() -> QIcon:
    pixmap, painter = _canvas()
    _floppy(painter)
    return _finish(pixmap, painter)


def save_as_icon() -> QIcon:
    pixmap, painter = _canvas()
    _floppy(painter)
    painter.setPen(QPen(_ACCENT, 1.8))
    painter.drawLine(QPointF(11.0, 16.0), QPointF(17.5, 9.5))
    painter.drawLine(QPointF(17.5, 9.5), QPointF(18.5, 10.5))
    return _finish(pixmap, painter)


def _arrow(painter: QPainter, flip: bool) -> None:
    painter.setPen(QPen(_ACCENT, 1.8, Qt.SolidLine, Qt.RoundCap))
    painter.setBrush(Qt.NoBrush)
    path = QPainterPath()
    if flip:
        path.moveTo(15.5, 13.5)
        path.cubicTo(15.0, 6.0, 6.0, 5.0, 4.5, 8.5)
        painter.drawPath(path)
        head = QPainterPath()
        head.moveTo(4.5, 8.5)
        head.lineTo(9.0, 8.0)
        head.moveTo(4.5, 8.5)
        head.lineTo(5.5, 4.0)
        painter.drawPath(head)
    else:
        path.moveTo(4.5, 13.5)
        path.cubicTo(5.0, 6.0, 14.0, 5.0, 15.5, 8.5)
        painter.drawPath(path)
        head = QPainterPath()
        head.moveTo(15.5, 8.5)
        head.lineTo(11.0, 8.0)
        head.moveTo(15.5, 8.5)
        head.lineTo(14.5, 4.0)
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
    painter.setPen(QPen(_INK, 1.3))
    painter.drawLine(QPointF(6.0, 3.0), QPointF(13.0, 13.0))
    painter.drawLine(QPointF(14.0, 3.0), QPointF(7.0, 13.0))
    painter.setBrush(Qt.NoBrush)
    painter.drawEllipse(QRectF(4.0, 13.0, 5.0, 5.0))
    painter.drawEllipse(QRectF(11.0, 13.0, 5.0, 5.0))
    return _finish(pixmap, painter)


def copy_icon() -> QIcon:
    pixmap, painter = _canvas()
    painter.setBrush(_PAPER)
    painter.drawRect(QRectF(3.5, 2.5, 9.0, 12.0))
    painter.drawRect(QRectF(7.0, 5.5, 9.0, 12.0))
    return _finish(pixmap, painter)


def paste_icon() -> QIcon:
    pixmap, painter = _canvas()
    painter.setBrush(QColor("#c9a06a"))
    painter.drawRect(QRectF(3.5, 3.5, 13.0, 14.0))
    painter.setBrush(_PAPER)
    painter.drawRect(QRectF(7.5, 1.5, 5.0, 3.5))
    painter.drawRect(QRectF(6.0, 8.0, 8.5, 8.0))
    return _finish(pixmap, painter)


def add_icon() -> QIcon:
    pixmap, painter = _canvas()
    painter.setPen(QPen(QColor("#2e8b46"), 2.4, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(4.0, 10.0), QPointF(16.0, 10.0))
    painter.drawLine(QPointF(10.0, 4.0), QPointF(10.0, 16.0))
    return _finish(pixmap, painter)


def preset_icon() -> QIcon:
    """A page with a down arrow: load a preset into the current file."""
    pixmap, painter = _canvas()
    _document(painter)
    painter.setPen(QPen(_ACCENT, 1.8, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(10.0, 8.5), QPointF(10.0, 14.5))
    painter.drawLine(QPointF(7.0, 11.5), QPointF(10.0, 14.5))
    painter.drawLine(QPointF(13.0, 11.5), QPointF(10.0, 14.5))
    return _finish(pixmap, painter)


#: Equaliser bars, tallest in the middle. Bar heights as a fraction of the
#: icon, and the colour of each.
_BARS = [
    (0.46, "#5AC8FA"),
    (0.74, "#7BE0A4"),
    (0.92, "#FFD166"),
    (0.62, "#FF8A73"),
    (0.36, "#C792EA"),
]


def app_pixmap(size: int) -> QPixmap:
    """Render the application icon at an arbitrary size.

    Drawn rather than loaded so it stays sharp at every size Windows asks
    for, from the 16 px tree view up to the 256 px preview.
    """
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)

    # Dark rounded plate so the bars stay legible on any desktop background.
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#232A38"))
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
    """Window and taskbar icon, carrying every size Windows may ask for."""
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        icon.addPixmap(app_pixmap(size))
    return icon
