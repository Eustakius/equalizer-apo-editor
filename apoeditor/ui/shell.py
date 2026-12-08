"""Window furniture: sidebar navigation, inspector and command palette."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .linewidget import LineWidget


class Sidebar(QWidget):
    """Vertical page switcher: icon above a short label."""

    pageChanged = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedWidth(72)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 6, 0, 6)
        self._layout.setSpacing(2)
        self._layout.addStretch(1)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._group.idClicked.connect(self.pageChanged)
        self.buttons: list[QToolButton] = []

    def add_page(self, text: str, icon, tip: str = "") -> int:
        button = QToolButton(self)
        button.setText(text)
        button.setIcon(icon)
        button.setIconSize(QSize(22, 22))
        button.setCheckable(True)
        button.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        button.setFixedWidth(72)
        button.setToolTip(tip or text)
        button.setAccessibleName(f"{text} page")
        index = len(self.buttons)
        self._group.addButton(button, index)
        self._layout.insertWidget(index, button)
        self.buttons.append(button)
        if index == 0:
            button.setChecked(True)
        return index

    def set_current(self, index: int) -> None:
        if 0 <= index < len(self.buttons):
            self.buttons[index].setChecked(True)

    def set_icon(self, index: int, icon) -> None:
        self.buttons[index].setIcon(icon)


class Inspector(QWidget):
    """Editor for the selected chain line."""

    changed = Signal()
    command = Signal(str, object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("inspector")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.line_widget: LineWidget | None = None

        self.title = QLabel("Inspector", self)
        self.title.setObjectName("title")
        self.subtitle = QLabel("", self)
        self.subtitle.setObjectName("subtitle")
        self.subtitle.setWordWrap(True)
        self.subtitle.setTextInteractionFlags(Qt.TextSelectableByMouse)

        self.empty = QLabel("Select a line in the chain to edit it.", self)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 8, 8)
        layout.setSpacing(4)
        layout.addWidget(self.title)
        layout.addWidget(self.subtitle)
        layout.addWidget(self.scroll, 1)
        layout.addWidget(self.empty, 1)
        self.show_line(None)

    def show_line(self, line, config_dir: str = "") -> None:
        if self.line_widget is not None:
            self.line_widget.hide()
            self.line_widget.deleteLater()
            self.line_widget = None
        if line is None:
            self.title.setText("Inspector")
            self.subtitle.setText("")
            self.scroll.hide()
            self.empty.show()
            return
        self.line_widget = LineWidget(line, config_dir, None, form=True)
        self.line_widget.changed.connect(self._on_changed)
        self.line_widget.command.connect(self.command)
        self.scroll.setWidget(self.line_widget)
        self.empty.hide()
        self.scroll.show()
        self._update_header()

    def refresh(self) -> None:
        """The line changed outside the inspector (toggle, undo, drag)."""
        if self.line_widget is not None:
            self.line_widget.rebuild()
            self._update_header()

    def _on_changed(self) -> None:
        self._update_header()
        self.changed.emit()

    def _update_header(self) -> None:
        line = self.line_widget.line
        number = f" {line.index}" if line.key == "filter" else ""
        self.title.setText(f"{line.display_name}{number}")
        self.subtitle.setText(line.to_text())


# ---------------------------------------------------------------------------
# Command palette
# ---------------------------------------------------------------------------
@dataclass
class PaletteEntry:
    text: str
    callback: Callable[[], None]
    hint: str = ""
    keywords: str = field(default="")


def fuzzy_score(query: str, text: str) -> int | None:
    """Subsequence match score (higher is better), None when not a match.

    Consecutive characters and matches at word starts score more, so "lp"
    ranks "Load preset" above "Help".
    """
    query = query.lower()
    text_lower = text.lower()
    if not query:
        return 0
    if query in text_lower:
        return 1000 - text_lower.index(query) * 3 - len(text)
    score = 0
    position = -1
    previous = -2
    for char in query:
        position = text_lower.find(char, position + 1)
        if position < 0:
            return None
        if position == previous + 1:
            score += 8
        if position == 0 or not text_lower[position - 1].isalnum():
            score += 12
        score -= position - previous
        previous = position
    return score


class CommandPalette(QDialog):
    """Type to find any action, preset or headphone model; Enter runs it."""

    def __init__(self, provider: Callable[[], list[PaletteEntry]], parent=None) -> None:
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setObjectName("palette")
        self.provider = provider
        self.entries: list[PaletteEntry] = []

        self.input = QLineEdit(self)
        self.input.setPlaceholderText("Type a command, preset or headphone…")
        self.input.textChanged.connect(self._filter)
        self.input.installEventFilter(self)

        self.results = QListWidget(self)
        self.results.itemActivated.connect(self._run)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        layout.addWidget(self.input)
        layout.addWidget(self.results)
        self.resize(560, 380)

    def open(self) -> None:  # noqa: A003 (QDialog.open)
        self.entries = self.provider()
        self.input.clear()
        self._filter("")
        parent = self.parentWidget()
        if parent is not None:
            top_left = parent.mapToGlobal(parent.rect().topLeft())
            self.move(top_left.x() + (parent.width() - self.width()) // 2, top_left.y() + 60)
        self.show()
        self.input.setFocus()

    def _filter(self, text: str) -> None:
        scored = []
        for entry in self.entries:
            score = fuzzy_score(text, f"{entry.text} {entry.keywords}")
            if score is not None:
                scored.append((score, entry))
        scored.sort(key=lambda pair: -pair[0])
        self.results.clear()
        for _score, entry in scored[:60]:
            label = f"{entry.text}    {entry.hint}" if entry.hint else entry.text
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, entry)
            self.results.addItem(item)
        if self.results.count():
            self.results.setCurrentRow(0)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is self.input and event.type() == event.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key_Down, Qt.Key_Up):
                row = self.results.currentRow() + (1 if key == Qt.Key_Down else -1)
                self.results.setCurrentRow(max(0, min(row, self.results.count() - 1)))
                return True
            if key in (Qt.Key_Return, Qt.Key_Enter):
                self._run(self.results.currentItem())
                return True
            if event.matches(QKeySequence.Cancel):
                self.close()
                return True
        return super().eventFilter(watched, event)

    def _run(self, item) -> None:
        if item is None:
            return
        entry: PaletteEntry = item.data(Qt.UserRole)
        self.close()
        entry.callback()
