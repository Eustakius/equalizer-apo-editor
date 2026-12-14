"""The processing chain as a virtualized list.

One painted row per configuration line, instead of a widget per line, so a
file of any length opens instantly. The selected line is edited in the
inspector. Rows show nesting (If blocks, Device/Channel/Stage sections), can
be collapsed, filtered by text and reordered by dragging.
"""

from __future__ import annotations

from PySide6.QtCore import (
    QAbstractListModel,
    QMimeData,
    QModelIndex,
    QPointF,
    QRect,
    QRectF,
    QSize,
    QSortFilterProxyModel,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractItemView, QListView, QMenu, QStyle, QStyledItemDelegate

from ..config.model import (
    LINE_TYPES,
    BlankLine,
    ChannelLine,
    CommentLine,
    DeviceLine,
    ElseIfLine,
    ElseLine,
    EndIfLine,
    FilterLine,
    GraphicEqLine,
    IfLine,
    PreampLine,
    StageLine,
    UnknownLine,
    fmt_num,
)

LINE_ROLE = Qt.UserRole + 1
DEPTH_ROLE = Qt.UserRole + 2
HEADER_ROLE = Qt.UserRole + 3
COLLAPSED_ROLE = Qt.UserRole + 4
HIDDEN_COUNT_ROLE = Qt.UserRole + 5

_MIME = "application/x-apoeditor-rows"
ROW_HEIGHT = 28
INDENT = 16

#: Section headers: lines whose following rows belong to them until the next
#: header of a kind in `ends`.
_SECTION_ENDS = {
    DeviceLine: (DeviceLine,),
    StageLine: (StageLine, DeviceLine),
    ChannelLine: (ChannelLine, StageLine, DeviceLine),
}


def describe(line) -> str:
    """Compact one-line description for the chain row."""
    if isinstance(line, FilterLine):
        if line.filter_type in ("IIR", "None"):
            return line.spec[0]
        parts = [f"{line.filter_type:<4}"]
        if line.uses_fc:
            parts.append(f"{fmt_num(round(line.fc, 1))} Hz")
        if line.uses_gain:
            parts.append(f"{line.gain:+.1f} dB")
        if line.uses_q:
            parts.append(f"BW {fmt_num(line.bw_oct)} oct" if line.bw_oct is not None
                         else f"Q {line.q:.2f}")
        return "   ".join(parts)
    if isinstance(line, PreampLine):
        return f"{line.gain:+.1f} dB"
    if isinstance(line, GraphicEqLine):
        return line.summary().split(":", 1)[1].strip()
    if isinstance(line, CommentLine):
        return line.text
    if isinstance(line, BlankLine):
        return ""
    if isinstance(line, UnknownLine):
        return line.raw
    body = line.body()
    return body.split(":", 1)[1].strip() if ":" in body else body


def badge(line) -> str:
    if isinstance(line, FilterLine):
        return f"F{line.index}"
    return {
        "preamp": "PRE", "graphiceq": "GEQ", "convolution": "CONV", "copy": "COPY",
        "delay": "DLY", "device": "DEV", "channel": "CH", "stage": "STG",
        "include": "INC", "if": "IF", "elseif": "ELIF", "else": "ELSE",
        "endif": "END", "eval": "EVAL", "comment": "#", "blank": "", "unknown": "?",
    }.get(line.key, line.key.upper())


def structure(lines) -> tuple[list[int], dict[int, int]]:
    """(display depth per row, header row -> last row of its block)."""
    depths = [0] * len(lines)
    ends: dict[int, int] = {}
    if_stack: list[int] = []
    open_sections: list[tuple[int, type]] = []  # (row, header class)

    def close_sections(row: int, kind: type) -> None:
        while open_sections and any(
            issubclass(kind, end) for end in _SECTION_ENDS[open_sections[-1][1]]
        ):
            start, _ = open_sections.pop()
            ends[start] = row - 1

    for row, line in enumerate(lines):
        header_kind = next((k for k in _SECTION_ENDS if isinstance(line, k)), None)
        if header_kind is not None:
            close_sections(row, header_kind)

        if isinstance(line, (ElseIfLine, ElseLine)):
            depths[row] = len(open_sections) + max(len(if_stack) - 1, 0)
            continue
        if isinstance(line, EndIfLine):
            if if_stack:
                ends[if_stack.pop()] = row
            depths[row] = len(open_sections) + len(if_stack)
            continue

        depths[row] = len(open_sections) + len(if_stack)
        if isinstance(line, IfLine):
            if_stack.append(row)
        elif header_kind is not None:
            open_sections.append((row, header_kind))

    last = len(lines) - 1
    for start in if_stack:
        ends[start] = last
    for start, _ in open_sections:
        ends[start] = last
    return depths, {start: end for start, end in ends.items() if end > start}


class ChainModel(QAbstractListModel):
    """Read-only view of `MainWindow.lines`; edits go through the window."""

    moveRequested = Signal(list, int)  # source rows, destination row
    collapsedChanged = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.lines: list = []
        self.depths: list[int] = []
        self.block_ends: dict[int, int] = {}
        #: Collapsed headers, by line identity so edits elsewhere keep them.
        self.collapsed: set[int] = set()

    def set_lines(self, lines) -> None:
        self.beginResetModel()
        self.lines = lines
        self._restructure()
        alive = {id(line) for line in lines}
        self.collapsed &= alive
        self.endResetModel()

    def _restructure(self) -> None:
        self.depths, self.block_ends = structure(self.lines)

    def refresh_row(self, row: int) -> None:
        """A line's parameters changed; its row (and structure) may have."""
        self._restructure()
        if 0 <= row < len(self.lines):
            index = self.index(row)
            self.dataChanged.emit(index, index)

    def refresh_all(self) -> None:
        self._restructure()
        if self.lines:
            self.dataChanged.emit(self.index(0), self.index(len(self.lines) - 1))

    def is_collapsed(self, row: int) -> bool:
        return 0 <= row < len(self.lines) and id(self.lines[row]) in self.collapsed

    def toggle_collapsed(self, row: int) -> None:
        if row not in self.block_ends:
            return
        key = id(self.lines[row])
        self.collapsed.symmetric_difference_update({key})
        # Only which rows are shown changes, not the source layout: a bare
        # layoutChanged (no layoutAboutToBeChanged) left the proxy's persistent
        # indexes dangling and crashed the next filter change.
        index = self.index(row)
        self.dataChanged.emit(index, index)
        self.collapsedChanged.emit()

    # -- Qt model API ----------------------------------------------------
    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.lines)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self.lines):
            return None
        row = index.row()
        line = self.lines[row]
        if role == Qt.DisplayRole:
            return describe(line)
        if role == Qt.ToolTipRole:
            return line.to_text()
        if role == LINE_ROLE:
            return line
        if role == DEPTH_ROLE:
            return self.depths[row] if row < len(self.depths) else 0
        if role == HEADER_ROLE:
            return row in self.block_ends
        if role == COLLAPSED_ROLE:
            return self.is_collapsed(row)
        if role == HIDDEN_COUNT_ROLE:
            return self.block_ends.get(row, row) - row
        if role == Qt.AccessibleTextRole:
            state = "on" if line.enabled else "off"
            return f"{line.display_name}, {state}: {describe(line)}"
        return None

    def flags(self, index):
        base = super().flags(index)
        if index.isValid():
            return base | Qt.ItemIsDragEnabled | Qt.ItemIsSelectable | Qt.ItemIsEnabled
        return base | Qt.ItemIsDropEnabled

    def supportedDropActions(self):  # noqa: N802
        return Qt.MoveAction

    def mimeTypes(self):  # noqa: N802
        return [_MIME]

    def mimeData(self, indexes):  # noqa: N802
        data = QMimeData()
        rows = sorted({i.row() for i in indexes})
        data.setData(_MIME, ",".join(map(str, rows)).encode())
        return data

    def dropMimeData(self, data, action, row, column, parent):  # noqa: N802
        if not data.hasFormat(_MIME):
            return False
        rows = [int(r) for r in bytes(data.data(_MIME)).decode().split(",") if r]
        if row < 0:
            row = parent.row() if parent.isValid() else len(self.lines)
        self.moveRequested.emit(rows, row)
        # The window rebuilds the model itself; returning False stops the
        # view from also removing the dragged rows.
        return False


class ChainFilter(QSortFilterProxyModel):
    """Hides rows inside collapsed blocks, and rows not matching the search."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.text = ""

    def setSourceModel(self, model) -> None:  # noqa: N802
        super().setSourceModel(model)
        model.collapsedChanged.connect(self.invalidateFilter)

    def set_text(self, text: str) -> None:
        self.text = text.strip().lower()
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent) -> bool:  # noqa: N802
        model: ChainModel = self.sourceModel()
        if self.text:
            line = model.lines[row]
            haystack = f"{line.display_name} {describe(line)} {line.to_text()}".lower()
            return all(word in haystack for word in self.text.split())
        for start, end in model.block_ends.items():
            if start < row <= end and model.is_collapsed(start):
                return False
        return True

    def source_row(self, proxy_row: int) -> int:
        index = self.mapToSource(self.index(proxy_row, 0))
        return index.row() if index.isValid() else -1

    def proxy_row(self, source_row: int) -> int:
        index = self.mapFromSource(self.sourceModel().index(source_row))
        return index.row() if index.isValid() else -1


class ChainDelegate(QStyledItemDelegate):
    """Paints a chain row: chevron, enable dot, badge, description."""

    def __init__(self, theme, parent=None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.mono = QFont("Consolas")
        self.mono.setStyleHint(QFont.Monospace)
        self.mono.setPointSizeF(9.0)
        self.small = QFont()
        self.small.setPointSizeF(7.5)
        self.small.setBold(True)

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return QSize(option.rect.width(), ROW_HEIGHT)

    # Geometry shared with ChainView's hit testing.
    @staticmethod
    def chevron_rect(rect: QRect, depth: int) -> QRect:
        return QRect(rect.left() + 4 + depth * INDENT, rect.top(), 14, rect.height())

    @staticmethod
    def dot_rect(rect: QRect, depth: int) -> QRect:
        left = rect.left() + 20 + depth * INDENT
        return QRect(left, rect.center().y() - 6, 12, 12)

    def paint(self, painter: QPainter, option, index) -> None:
        theme = self.theme
        line = index.data(LINE_ROLE)
        depth = index.data(DEPTH_ROLE) or 0
        rect = option.rect.adjusted(2, 1, -2, -1)
        selected = bool(option.state & QStyle.State_Selected)
        hovered = bool(option.state & QStyle.State_MouseOver)

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)

        background = theme.bg_row_selected if selected else (
            theme.bg_row_hover if hovered else theme.bg_row
        )
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect), 4, 4)
        painter.fillPath(path, QColor(background))
        if selected:
            painter.fillRect(QRect(rect.left(), rect.top() + 3, 3, rect.height() - 6),
                             QColor(theme.accent))

        # Nesting guides.
        painter.setPen(QPen(QColor(theme.border_default), 1))
        for level in range(depth):
            x = rect.left() + 11 + level * INDENT
            painter.drawLine(x, rect.top() + 2, x, rect.bottom() - 2)

        # Collapse chevron for block headers.
        if index.data(HEADER_ROLE):
            chevron = self.chevron_rect(rect, depth)
            cx, cy = chevron.center().x(), chevron.center().y()
            painter.setPen(QPen(QColor(theme.text_secondary), 1.5, Qt.SolidLine, Qt.RoundCap))
            if index.data(COLLAPSED_ROLE):
                painter.drawPolyline([_pt(cx - 2, cy - 4), _pt(cx + 2, cy), _pt(cx - 2, cy + 4)])
            else:
                painter.drawPolyline([_pt(cx - 4, cy - 2), _pt(cx, cy + 2), _pt(cx + 4, cy - 2)])

        enabled = line.enabled
        muted = QColor(theme.text_muted)
        ink = QColor(theme.text_primary if enabled else theme.text_muted)

        # Enable dot (click target).
        if not isinstance(line, (BlankLine, CommentLine)):
            dot = self.dot_rect(rect, depth)
            painter.setPen(QPen(QColor(theme.accent if enabled else theme.border_hover), 1.5))
            painter.setBrush(QColor(theme.accent) if enabled else Qt.NoBrush)
            painter.drawEllipse(QRectF(dot).adjusted(1.5, 1.5, -1.5, -1.5))
            painter.setBrush(Qt.NoBrush)

        # Type badge.
        left = rect.left() + 38 + depth * INDENT
        text = badge(line)
        if text:
            painter.setFont(self.small)
            width = max(QFontMetrics(self.small).horizontalAdvance(text) + 10, 30)
            pill = QRectF(left, rect.center().y() - 8, width, 16)
            pill_path = QPainterPath()
            pill_path.addRoundedRect(pill, 3, 3)
            tint = QColor(theme.accent if enabled else theme.border_hover)
            tint.setAlpha(46 if enabled else 60)
            painter.fillPath(pill_path, tint)
            painter.setPen(QColor(theme.accent_highlight if enabled else theme.text_muted))
            painter.drawText(pill, Qt.AlignCenter, text)
            left += width + 8

        # Description.
        description = index.data(Qt.DisplayRole) or ""
        if isinstance(line, CommentLine):
            painter.setFont(self.mono)
            painter.setPen(muted)
            description = "# " + description
        else:
            painter.setFont(self.mono)
            painter.setPen(ink)
        if index.data(COLLAPSED_ROLE):
            description += f"   … {index.data(HIDDEN_COUNT_ROLE)} hidden"
        text_rect = QRect(left, rect.top(), rect.right() - left - 8, rect.height())
        elided = QFontMetrics(painter.font()).elidedText(
            description, Qt.ElideRight, text_rect.width()
        )
        painter.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft, elided)

        painter.restore()


def _pt(x, y) -> QPointF:
    return QPointF(x, y)


class ChainView(QListView):
    """List of chain rows with keyboard, mouse and context-menu editing."""

    selectedRowChanged = Signal(int)  # source row, -1 for none
    toggleRequested = Signal(int)  # source row
    command = Signal(str, int)  # command, source row

    def __init__(self, model: ChainModel, proxy: ChainFilter, theme, parent=None) -> None:
        super().__init__(parent)
        self.chain = model
        self.proxy = proxy
        self.delegate = ChainDelegate(theme, self)
        self.setModel(proxy)
        self.setItemDelegate(self.delegate)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)
        self.setAccessibleName("Processing chain")
        self.empty_text = (
            "No lines yet.\nCtrl+Enter adds a filter, Ctrl+L loads a preset,\n"
            "and the AutoEQ page builds a correction for your headphones."
        )

    def set_theme(self, theme) -> None:
        self.delegate.theme = theme
        self.viewport().update()

    # -- selection -------------------------------------------------------
    def current_source_row(self) -> int:
        index = self.currentIndex()
        return self.proxy.source_row(index.row()) if index.isValid() else -1

    def select_source_row(self, row: int) -> None:
        proxy_row = self.proxy.proxy_row(row) if row >= 0 else -1
        if proxy_row < 0:
            self.clearSelection()
            self.setCurrentIndex(QModelIndex())
            return
        index = self.proxy.index(proxy_row, 0)
        self.setCurrentIndex(index)
        self.scrollTo(index)

    def currentChanged(self, current, previous) -> None:  # noqa: N802
        super().currentChanged(current, previous)
        self.selectedRowChanged.emit(
            self.proxy.source_row(current.row()) if current.isValid() else -1
        )

    # -- mouse -----------------------------------------------------------
    def mousePressEvent(self, event) -> None:  # noqa: N802
        index = self.indexAt(event.position().toPoint())
        if index.isValid() and event.button() == Qt.LeftButton:
            row = self.proxy.source_row(index.row())
            rect = self.visualRect(index).adjusted(2, 1, -2, -1)
            depth = index.data(DEPTH_ROLE) or 0
            point = event.position().toPoint()
            if index.data(HEADER_ROLE) and ChainDelegate.chevron_rect(rect, depth).contains(point):
                self.chain.toggle_collapsed(row)
                return
            if ChainDelegate.dot_rect(rect, depth).adjusted(-3, -3, 3, 3).contains(point):
                self.toggleRequested.emit(row)
                return
        super().mousePressEvent(event)

    # -- keyboard --------------------------------------------------------
    def keyPressEvent(self, event) -> None:  # noqa: N802
        row = self.current_source_row()
        key, mods = event.key(), event.modifiers()
        if row >= 0 and key == Qt.Key_Space:
            self.toggleRequested.emit(row)
            return
        if row >= 0 and key == Qt.Key_Delete and not mods:
            self.command.emit("remove", row)
            return
        if row >= 0 and mods & Qt.ControlModifier and key in (Qt.Key_Up, Qt.Key_Down):
            self.command.emit("move-up" if key == Qt.Key_Up else "move-down", row)
            return
        if row >= 0 and key in (Qt.Key_Left, Qt.Key_Right) and row in self.chain.block_ends:
            collapsed = self.chain.is_collapsed(row)
            if (key == Qt.Key_Left) != collapsed:
                self.chain.toggle_collapsed(row)
            return
        super().keyPressEvent(event)

    # -- context menu ----------------------------------------------------
    def _context_menu(self, pos) -> None:
        index = self.indexAt(pos)
        row = self.proxy.source_row(index.row()) if index.isValid() else -1
        menu = QMenu(self)
        add = menu.addMenu("Insert line")
        for cls in LINE_TYPES:
            add.addAction(cls.display_name).triggered.connect(
                lambda _c=False, k=cls.key: self.command.emit(f"insert:{k}", row)
            )
        if row >= 0:
            change = menu.addMenu("Change type")
            for cls in LINE_TYPES:
                change.addAction(cls.display_name).triggered.connect(
                    lambda _c=False, k=cls.key: self.command.emit(f"change-type:{k}", row)
                )
            menu.addSeparator()
            for label, command in (
                ("Enable / disable\tSpace", "toggle"),
                ("Duplicate", "duplicate"),
                ("Move up\tCtrl+Up", "move-up"),
                ("Move down\tCtrl+Down", "move-down"),
                (None, None),
                ("Remove\tDel", "remove"),
            ):
                if label is None:
                    menu.addSeparator()
                    continue
                menu.addAction(label).triggered.connect(
                    lambda _c=False, c=command: self.command.emit(c, row)
                )
        menu.exec(self.viewport().mapToGlobal(pos))

    # -- empty state -----------------------------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if self.proxy.rowCount() == 0:
            painter = QPainter(self.viewport())
            painter.setPen(QColor(self.delegate.theme.text_muted))
            text = "No lines match the search." if self.proxy.text else self.empty_text
            painter.drawText(self.viewport().rect(), Qt.AlignCenter, text)
