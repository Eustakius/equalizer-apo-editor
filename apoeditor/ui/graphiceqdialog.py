"""Editor for the point list of a GraphicEQ line."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ..config.model import fmt_num
from ..config.parser import parse_number


class GraphicEqDialog(QDialog):
    def __init__(self, points: list[tuple[float, float]], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Graphic EQ")
        self.resize(420, 460)

        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels(["Frequency (Hz)", "Gain (dB)"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setDefaultSectionSize(20)
        for freq, gain in points:
            self._append(freq, gain)

        add_button = QPushButton("Add", self)
        add_button.clicked.connect(lambda: self._append(1000.0, 0.0))
        remove_button = QPushButton("Remove", self)
        remove_button.clicked.connect(self._remove_selected)
        paste_button = QPushButton("Paste text...", self)
        paste_button.clicked.connect(self._paste_text)

        buttons = QHBoxLayout()
        buttons.addWidget(add_button)
        buttons.addWidget(remove_button)
        buttons.addWidget(paste_button)
        buttons.addStretch(1)

        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel("Gain is interpolated between these points on a log scale.", self)
        )
        layout.addWidget(self.table, 1)
        layout.addLayout(buttons)
        layout.addWidget(box)

    def _append(self, freq: float, gain: float) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(fmt_num(freq)))
        self.table.setItem(row, 1, QTableWidgetItem(fmt_num(gain)))

    def _remove_selected(self) -> None:
        for index in sorted(
            {i.row() for i in self.table.selectedIndexes()}, reverse=True
        ):
            self.table.removeRow(index)

    def _paste_text(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Paste GraphicEQ text")
        dialog.resize(520, 300)
        editor = QPlainTextEdit(dialog)
        editor.setPlaceholderText("GraphicEQ: 20 -5.4; 25 -5.1; 31.5 -4.8; ...")
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, dialog)
        box.accepted.connect(dialog.accept)
        box.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(editor)
        layout.addWidget(box)
        if dialog.exec() != QDialog.Accepted:
            return

        text = editor.toPlainText()
        if ":" in text:
            text = text.split(":", 1)[1]
        points: list[tuple[float, float]] = []
        for chunk in text.split(";"):
            tokens = chunk.split()
            if len(tokens) >= 2:
                points.append((parse_number(tokens[0]), parse_number(tokens[1])))
        if not points:
            QMessageBox.warning(self, "Graphic EQ", "No valid points were found.")
            return
        self.table.setRowCount(0)
        for freq, gain in points:
            self._append(freq, gain)

    def points(self) -> list[tuple[float, float]]:
        result: list[tuple[float, float]] = []
        for row in range(self.table.rowCount()):
            freq_item = self.table.item(row, 0)
            gain_item = self.table.item(row, 1)
            if freq_item is None or gain_item is None:
                continue
            result.append(
                (parse_number(freq_item.text()), parse_number(gain_item.text()))
            )
        return result
