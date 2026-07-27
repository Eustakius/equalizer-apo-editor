"""One row of the configuration list: checkbox, type selector, parameter fields."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QSpinBox,
    QToolButton,
    QWidget,
)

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
from .graphiceqdialog import GraphicEqDialog


class LineWidget(QFrame):
    """Editor for a single ConfigLine."""

    changed = Signal()
    structureChanged = Signal()
    selected = Signal(object)
    command = Signal(str, object)  # command name, this widget

    def __init__(self, line: ConfigLine, config_dir: str = "", parent=None) -> None:
        super().__init__(parent)
        self.line = line
        self.config_dir = config_dir
        self._updating = False

        self.setFrameShape(QFrame.StyledPanel)
        self.setAutoFillBackground(True)
        self.setFocusPolicy(Qt.StrongFocus)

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

        self.enabled_box = QCheckBox(self)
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
            for widget in self._param_widgets:
                self._layout.removeWidget(widget)
                widget.deleteLater()
            self._param_widgets.clear()

            self.enabled_box.setChecked(self.line.enabled)
            index = self.type_combo.findData(self.line.key)
            self.type_combo.setCurrentIndex(index if index >= 0 else 0)
            self.type_combo.setEnabled(True)

            for spec in self.line.params():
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
            browse.clicked.connect(lambda: self._browse(edit, name))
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
        path, _ = QFileDialog.getOpenFileName(
            self, "Select file", self.config_dir, filters
        )
        if not path:
            return
        # Paths inside the config directory are stored relative, as APO expects.
        import os

        if self.config_dir:
            try:
                relative = os.path.relpath(path, self.config_dir)
                if not relative.startswith(".."):
                    path = relative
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
        self.setStyleSheet(
            "LineWidget { background: #dceaf7; border: 1px solid #7aa7d0; }"
            if is_selected
            else ""
        )

    def refresh_filter_number(self) -> None:
        if isinstance(self.line, FilterLine):
            self.menu_button.setToolTip(f"Filter {self.line.index}")
