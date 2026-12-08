"""One row of the configuration list: checkbox, type selector, parameter fields."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QSpinBox,
    QToolButton,
    QWidget,
)

import os

from ..config.model import (
    COEFFS,
    COMBO,
    FILE,
    FLOAT,
    GRAPHICEQ,
    INT,
    LINE_TYPES,
    TEXT,
    ConfigLine,
    FilterLine,
    fmt_num,
)
from ..config.parser import parse_number
from ..paths import find_config_dir
from .graphiceqdialog import GraphicEqDialog


class LineWidget(QFrame):
    """Editor for a single ConfigLine.

    As a row (the original layout) everything sits on one line. With
    `form=True` it is the inspector layout: enable and type on top, then one
    labelled row per parameter.
    """

    changed = Signal()
    structureChanged = Signal()
    selected = Signal(object)
    command = Signal(str, object)  # command name, this widget

    def __init__(
        self, line: ConfigLine, config_dir: str = "", parent=None, form: bool = False
    ) -> None:
        super().__init__(parent)
        self.line = line
        self.config_dir = config_dir or find_config_dir()
        self._updating = False
        self.form = form

        self.setFrameShape(QFrame.StyledPanel)
        self.setAutoFillBackground(True)
        self.setFocusPolicy(Qt.StrongFocus)

        if form:
            self._form = QFormLayout(self)
            self._form.setContentsMargins(10, 10, 10, 10)
            self._form.setHorizontalSpacing(10)
            self._form.setVerticalSpacing(8)
            self._form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self._layout = QHBoxLayout()
            self._layout.setContentsMargins(0, 0, 0, 0)
            self._layout.setSpacing(8)
            self._form.addRow(self._layout)
        else:
            self._layout = QHBoxLayout(self)
            self._layout.setContentsMargins(4, 2, 6, 2)
            self._layout.setSpacing(6)

        self.menu_button = QToolButton(self)
        self.menu_button.setText("⋮")
        self.menu_button.setAutoRaise(True)
        self.menu_button.setFixedWidth(16)
        self.menu_button.setToolTip("Line actions")
        self.menu_button.clicked.connect(self._show_menu)
        self._layout.addWidget(self.menu_button)
        self.menu_button.setVisible(not form)

        self.enabled_box = QCheckBox("Enabled" if form else "", self)
        self.enabled_box.setToolTip("Enable or disable this line")
        self.enabled_box.toggled.connect(self._on_enabled_toggled)
        self._layout.addWidget(self.enabled_box)

        self.type_combo = QComboBox(self)
        for cls in LINE_TYPES:
            self.type_combo.addItem(cls.display_name, cls.key)
        self.type_combo.setFixedWidth(150)
        self.type_combo.currentIndexChanged.connect(self._on_type_changed)
        self._layout.addWidget(self.type_combo)

        # Parameter widgets are inserted before this stretch, which keeps the
        # row left-aligned however many fields the current line type has.
        self._layout.addStretch(1)

        self._param_widgets: list[QWidget] = []
        self.rebuild()

    # -- construction --------------------------------------------------
    def rebuild(self) -> None:
        """Rebuild the parameter widgets for the current line type."""
        self._updating = True
        try:
            if self.form:
                # takeRow + deleteLater, not removeRow: a rebuild can be
                # triggered by a combo inside the row being removed.
                while self._form.rowCount() > 1:
                    taken = self._form.takeRow(1)
                    for item in (taken.labelItem, taken.fieldItem):
                        if item is not None and item.widget() is not None:
                            item.widget().hide()
                            item.widget().deleteLater()
            else:
                for widget in self._param_widgets:
                    self._layout.removeWidget(widget)
                    widget.deleteLater()
            self._param_widgets.clear()

            self.enabled_box.setChecked(self.line.enabled)
            index = self.type_combo.findData(self.line.key)
            self.type_combo.setCurrentIndex(index if index >= 0 else 0)
            self.type_combo.setEnabled(True)

            for spec in self.line.params():
                if self.form:
                    self._add_form_row(spec)
                    continue
                if spec.label:
                    label = QLabel(spec.label + ":", self)
                    self._add(label)
                for widget in self._build_param(spec):
                    self._add(widget)
        finally:
            self._updating = False

    def _add(self, widget: QWidget) -> None:
        self._layout.insertWidget(self._layout.count() - 1, widget)
        self._param_widgets.append(widget)

    def _add_form_row(self, spec) -> None:
        field = QWidget(self)
        row = QHBoxLayout(field)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        for widget in self._build_param(spec):
            widget.setParent(field)
            row.addWidget(widget)
        row.addStretch(1)
        label = QLabel(spec.label or ("Type" if spec.kind == COMBO else ""), self)
        self._form.addRow(label, field)
        self._param_widgets.extend([label, field])

    def _build_param(self, spec) -> list[QWidget]:
        name = spec.name
        value = self.line.get(name)

        if spec.kind in (FLOAT, INT):
            if spec.kind == FLOAT:
                box = QDoubleSpinBox(self)
                box.setRange(spec.minimum, spec.maximum)
                box.setDecimals(spec.decimals)
                box.setSingleStep(spec.step)
                box.setValue(float(value) if value is not None else 0.0)
            else:
                box = QSpinBox(self)
                box.setRange(int(spec.minimum), int(spec.maximum))
                box.setSingleStep(int(spec.step))
                box.setValue(int(value) if value is not None else 0)
            box.setFixedWidth(spec.width)
            box.setAlignment(Qt.AlignRight)
            box.setKeyboardTracking(False)
            if spec.tooltip:
                box.setToolTip(spec.tooltip)
            box.valueChanged.connect(lambda v, n=name: self._set(n, v))
            widgets: list[QWidget] = [box]
            if spec.suffix:
                widgets.append(QLabel(spec.suffix, self))
            return widgets

        if spec.kind == COMBO:
            combo = QComboBox(self)
            for key, label in spec.options:
                combo.addItem(label, key)
            position = combo.findData(value)
            if position < 0:
                combo.addItem(str(value), value)
                position = combo.findData(value)
            combo.setCurrentIndex(position)
            combo.setFixedWidth(spec.width)
            combo.currentIndexChanged.connect(
                lambda _i, c=combo, n=name: self._set_combo(n, c)
            )
            return [combo]

        if spec.kind == TEXT:
            edit = QLineEdit(str(value), self)
            edit.setMinimumWidth(spec.width)
            if spec.tooltip:
                edit.setPlaceholderText(spec.tooltip)
            edit.textEdited.connect(lambda text, n=name: self._set(n, text))
            return [edit]

        if spec.kind == FILE:
            edit = QLineEdit(str(value), self)
            edit.setMinimumWidth(spec.width)
            if spec.tooltip:
                edit.setToolTip(spec.tooltip)
            edit.textEdited.connect(lambda text, n=name: self._set(n, text))
            browse = QToolButton(self)
            browse.setText("...")
            browse.clicked.connect(
                lambda _checked=False, e=edit, n=name: self._browse(e, n)
            )
            return [edit, browse]

        if spec.kind == COEFFS:
            edit = QLineEdit(" ".join(fmt_num(c) for c in value), self)
            edit.setMinimumWidth(spec.width)
            edit.setPlaceholderText("b0 b1 b2 a0 a1 a2")
            edit.textEdited.connect(
                lambda text: self._set(
                    "coeffs", [parse_number(tok) for tok in text.split()]
                )
            )
            return [edit]

        if spec.kind == GRAPHICEQ:
            summary = QLabel(self._graphic_eq_summary(), self)
            summary.setMinimumWidth(300)
            button = QToolButton(self)
            button.setText("Edit points...")
            button.clicked.connect(lambda: self._edit_graphic_eq(summary))
            return [button, summary]

        return []

    def _graphic_eq_summary(self) -> str:
        points = self.line.get("points")
        if not points:
            return "no points"
        lowest = min(points)
        highest = max(points)
        return (
            f"{len(points)} points, {fmt_num(lowest[0])}-{fmt_num(highest[0])} Hz"
        )

    # -- editing -------------------------------------------------------
    def _set(self, name: str, value) -> None:
        if self._updating:
            return
        self.line.set(name, value)
        if name == "filter_type":
            self.rebuild()
        self.changed.emit()

    def _set_combo(self, name: str, combo: QComboBox) -> None:
        self._set(name, combo.currentData())

    def _on_enabled_toggled(self, checked: bool) -> None:
        if self._updating:
            return
        self.line.enabled = checked
        self.changed.emit()

    def _on_type_changed(self) -> None:
        if self._updating:
            return
        self.command.emit("change-type:" + self.type_combo.currentData(), self)

    def _browse(self, edit: QLineEdit, name: str) -> None:
        filters = (
            "Wave files (*.wav);;All files (*.*)"
            if name == "path" and self.line.key == "convolution"
            else "Configuration files (*.txt);;All files (*.*)"
        )
        start_dir = self.config_dir or ""
        current_val = edit.text().strip()
        if current_val:
            cand = (
                current_val
                if os.path.isabs(current_val)
                else os.path.join(self.config_dir, current_val)
            )
            if os.path.isfile(cand):
                start_dir = os.path.dirname(cand)
            elif os.path.isdir(cand):
                start_dir = cand
        if not start_dir or not os.path.isdir(start_dir):
            if self.line.key == "convolution" and self.config_dir:
                conv_dir = os.path.normpath(
                    os.path.join(self.config_dir, "..", "Convolution")
                )
                if os.path.isdir(conv_dir):
                    start_dir = conv_dir
            if not start_dir or not os.path.isdir(start_dir):
                start_dir = self.config_dir

        path, _ = QFileDialog.getOpenFileName(
            self, "Select file", start_dir, filters
        )
        if not path:
            return

        # Paths on the same drive are stored relative to config_dir, as APO expects.
        if self.config_dir:
            try:
                path = os.path.relpath(path, self.config_dir)
            except ValueError:
                pass

        edit.setText(path)
        self._set(name, path)

    def _edit_graphic_eq(self, summary: QLabel) -> None:
        dialog = GraphicEqDialog(self.line.get("points"), self)
        if dialog.exec() == QDialog.Accepted:
            self.line.set("points", dialog.points())
            summary.setText(self._graphic_eq_summary())
            self.changed.emit()

    # -- context menu --------------------------------------------------
    def _show_menu(self) -> None:
        menu = QMenu(self)
        for label, command in (
            ("Insert line above", "insert-above"),
            ("Insert line below", "insert-below"),
            ("Duplicate", "duplicate"),
            (None, None),
            ("Move up", "move-up"),
            ("Move down", "move-down"),
            (None, None),
            ("Remove", "remove"),
        ):
            if label is None:
                menu.addSeparator()
                continue
            menu.addAction(label).triggered.connect(
                lambda _checked=False, c=command: self.command.emit(c, self)
            )
        menu.exec(self.menu_button.mapToGlobal(self.menu_button.rect().bottomLeft()))

    # -- selection -----------------------------------------------------
    def mousePressEvent(self, event) -> None:  # noqa: N802
        self.selected.emit(self)
        super().mousePressEvent(event)

    def set_selected(self, is_selected: bool) -> None:
        from .theme import get_theme
        theme = get_theme()
        self.setStyleSheet(
            f"LineWidget {{ background-color: {theme.bg_row_selected}; border: 1px solid {theme.border_hover}; border-left: 3px solid {theme.accent}; border-radius: 5px; }}"
            if is_selected
            else ""
        )

    def refresh_filter_number(self) -> None:
        if isinstance(self.line, FilterLine):
            self.menu_button.setToolTip(f"Filter {self.line.index}")
