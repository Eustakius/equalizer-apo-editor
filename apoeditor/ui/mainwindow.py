"""Main window: toolbar, configuration line list and analysis panel."""

from __future__ import annotations

import copy
import os

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QScrollArea,
    QSplitter,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..config.model import (
    LINE_TYPES_BY_KEY,
    BlankLine,
    ConfigLine,
    DeviceLine,
    FilterLine,
    PreampLine,
)
from ..config.parser import parse_config, renumber_filters, serialize_config
from ..paths import default_config_path, find_config_dir
from . import icons
from .analysispanel import AnalysisPanel
from .linewidget import LineWidget
from .theme import THEMES, build_stylesheet, get_theme, save_theme_preference

#: Above this many lines the widget-per-line list becomes unusably slow.
LARGE_FILE_LINES = 2000


class MainWindow(QMainWindow):
    def __init__(self, path: str | None = None) -> None:
        super().__init__()
        self.config_dir = find_config_dir()
        self.path: str | None = None
        self.lines: list[ConfigLine] = []
        self.widgets: list[LineWidget] = []
        self.selected_index: int | None = None
        self.dirty = False

        self._undo_stack: list[str] = []
        self._redo_stack: list[str] = []
        #: Serialised state as of the last committed edit.
        self._snapshot = ""

        self.current_theme = get_theme()
        icons.set_theme(self.current_theme)
        self._build_ui()

        self._instant_timer = QTimer(self)
        self._instant_timer.setSingleShot(True)
        self._instant_timer.setInterval(300)
        self._instant_timer.timeout.connect(self._instant_save)

        self._analysis_timer = QTimer(self)
        self._analysis_timer.setSingleShot(True)
        self._analysis_timer.setInterval(60)
        self._analysis_timer.timeout.connect(self._refresh_analysis)

        self.load(path or default_config_path())

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self.resize(1000, 720)
        self.setWindowIcon(icons.app_icon())
        self.setStyleSheet(build_stylesheet(self.current_theme))

        toolbar = QToolBar("Main", self)
        toolbar.setMovable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.addToolBar(toolbar)

        def add_action(text, icon, shortcut, slot, tip=""):
            action = QAction(icon, text, self)
            if shortcut:
                action.setShortcut(QKeySequence(shortcut))
            action.setToolTip(f"{tip or text} ({shortcut})" if shortcut else text)
            action.triggered.connect(slot)
            toolbar.addAction(action)
            return action

        add_action("New", icons.new_icon(), "Ctrl+N", self.new_file)
        add_action("Open", icons.open_icon(), "Ctrl+O", self.open_file)
        self.save_action = add_action("Save", icons.save_icon(), "Ctrl+S", self.save)
        add_action("Save as", icons.save_as_icon(), "Ctrl+Shift+S", self.save_as)
        add_action(
            "Load preset", icons.preset_icon(), "Ctrl+L", self.load_preset,
            "Replace the current configuration with a preset, keeping this file",
        )
        add_action(
            "Devices", icons.device_icon(), "Ctrl+D", self.open_device_selector,
            "Manage Equalizer APO installed audio devices and endpoints",
        )
        toolbar.addSeparator()

        self.undo_action = add_action("Undo", icons.undo_icon(), "Ctrl+Z", self.undo)
        self.redo_action = add_action("Redo", icons.redo_icon(), "Ctrl+Y", self.redo)
        toolbar.addSeparator()

        add_action("Cut", icons.cut_icon(), "Ctrl+X", self.cut_line)
        add_action("Copy", icons.copy_icon(), "Ctrl+C", self.copy_line)
        add_action("Paste", icons.paste_icon(), "Ctrl+V", self.paste_line)
        toolbar.addSeparator()

        add_action(
            "Add filter", icons.add_icon(), "Ctrl+Return",
            lambda: self.add_line("filter"), "Add a filter after the selected line",
        )

        delete_action = QAction("Delete line", self)
        delete_action.setShortcut(QKeySequence("Ctrl+Delete"))
        delete_action.triggered.connect(self.remove_selected)
        self.addAction(delete_action)
        toolbar.addSeparator()

        self.instant_box = QCheckBox("Instant mode", self)
        self.instant_box.setToolTip(
            "Write every change to the file immediately so Equalizer APO applies it live"
        )
        self.instant_box.setChecked(True)
        toolbar.addWidget(self.instant_box)

        self.analysis_box = QCheckBox("Analysis panel", self)
        self.analysis_box.setChecked(True)
        self.analysis_box.toggled.connect(self._toggle_analysis)
        toolbar.addWidget(self.analysis_box)

        toolbar.addSeparator()

        self.theme_combo = QComboBox(self)
        self.theme_combo.setToolTip("Switch visual theme")
        for key, theme in THEMES.items():
            self.theme_combo.addItem(theme.name, key)
        self.theme_combo.setCurrentIndex(
            self.theme_combo.findData(self.current_theme.key)
        )
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)
        toolbar.addWidget(self.theme_combo)

        # -- central area ------------------------------------------------
        self.list_container = QWidget()
        self.list_layout = QVBoxLayout(self.list_container)
        self.list_layout.setContentsMargins(6, 6, 6, 6)
        self.list_layout.setSpacing(2)
        self.list_layout.addStretch(1)

        self.add_button = QToolButton(self)
        self.add_button.setIcon(icons.add_icon())
        self.add_button.setText(" Add line")
        self.add_button.setPopupMode(QToolButton.InstantPopup)
        self.add_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self._build_add_menu()

        add_row = QWidget()
        add_row_layout = QVBoxLayout(add_row)
        add_row_layout.setContentsMargins(6, 0, 6, 6)
        add_row_layout.addWidget(self.add_button, 0, Qt.AlignLeft)

        inner = QWidget()
        inner_layout = QVBoxLayout(inner)
        inner_layout.setContentsMargins(0, 0, 0, 0)
        inner_layout.setSpacing(0)
        inner_layout.addWidget(self.list_container)
        inner_layout.addWidget(add_row)
        inner_layout.addStretch(1)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(inner)
        self.scroll.setFrameShape(QFrame.NoFrame)

        self.analysis = AnalysisPanel(self)

        self.splitter = QSplitter(Qt.Vertical, self)
        self.splitter.addWidget(self.scroll)
        self.splitter.addWidget(self.analysis)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 2)
        self.splitter.setSizes([440, 280])
        self.setCentralWidget(self.splitter)

        self.status_label = QLabel("", self)
        self.statusBar().addWidget(self.status_label, 1)

    def _on_theme_changed(self) -> None:
        key = self.theme_combo.currentData()
        self.apply_theme(key)

    def apply_theme(self, key: str) -> None:
        theme = get_theme(key)
        self.current_theme = theme
        icons.set_theme(theme)
        self.setStyleSheet(build_stylesheet(theme))
        self.analysis.set_theme(theme)
        save_theme_preference(key)
        self.add_button.setIcon(icons.add_icon())
        if self.selected_index is not None and 0 <= self.selected_index < len(self.widgets):
            self.widgets[self.selected_index].set_selected(True)

    def _build_add_menu(self) -> None:
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self)
        for key, cls in LINE_TYPES_BY_KEY.items():
            menu.addAction(cls.display_name).triggered.connect(
                lambda _checked=False, k=key: self.add_line(k)
            )
        self.add_button.setMenu(menu)

    # ------------------------------------------------------------------
    # File handling
    # ------------------------------------------------------------------
    def load(self, path: str) -> None:
        if not os.path.isfile(path):
            self.path = path
            if path:
                self.config_dir = os.path.dirname(os.path.abspath(path))
            self.lines = [PreampLine(0.0)]
            self._reset_history()
            return

        try:
            with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
                text = handle.read()
        except OSError as error:
            QMessageBox.critical(self, "Open", f"Could not read the file:\n{error}")
            return

        line_count = text.count("\n") + 1
        if line_count > LARGE_FILE_LINES:
            answer = QMessageBox.warning(
                self,
                "Large file",
                f"{os.path.basename(path)} has {line_count:,} lines.\n\n"
                "Building an editor row for each one will make the window very "
                "slow. Open it anyway?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return

        self.path = path
        self.config_dir = os.path.dirname(os.path.abspath(path))
        self.lines = parse_config(text)
        self._reset_history()

    def _reset_history(self) -> None:
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._snapshot = serialize_config(self.lines)
        self.selected_index = None
        self._rebuild_list()
        self._set_dirty(False)
        self._update_undo_actions()

    def new_file(self) -> None:
        if not self._confirm_discard():
            return
        self.path = None
        self.config_dir = find_config_dir()
        self.lines = [PreampLine(0.0)]
        self._reset_history()

    def open_file(self) -> None:
        if not self._confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open configuration",
            self.config_dir,
            "Configuration files (*.txt);;All files (*.*)",
        )
        if path:
            self.load(path)

    def load_preset(self) -> None:
        """Pull a preset's contents into the file currently being edited.

        Unlike Open, this keeps the current path, so with instant mode on the
        preset lands in config.txt and Equalizer APO applies it immediately.
        """
        presets = os.path.join(self.config_dir, "Presets")
        start = presets if os.path.isdir(presets) else self.config_dir
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Load preset into the current configuration",
            start,
            "Configuration files (*.txt);;All files (*.*)",
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
                text = handle.read()
        except OSError as error:
            QMessageBox.critical(self, "Load preset", f"Could not read it:\n{error}")
            return

        self.lines = parse_config(text)
        self.selected_index = None
        self._rebuild_list()
        self._commit()
        target = os.path.basename(self.path) if self.path else "the configuration"
        self.statusBar().showMessage(
            f"Loaded {os.path.basename(path)} into {target}", 6000
        )

    def save(self) -> bool:
        if not self.path:
            return self.save_as()
        renumber_filters(self.lines)
        try:
            with open(self.path, "w", encoding="utf-8", newline="\r\n") as handle:
                handle.write(serialize_config(self.lines))
        except OSError as error:
            QMessageBox.critical(self, "Save", f"Could not write the file:\n{error}")
            return False
        # Renumbering can change the text, so re-baseline the undo snapshot.
        self._snapshot = serialize_config(self.lines)
        self._set_dirty(False)
        self._sync_filter_numbers()
        return True

    def save_as(self) -> bool:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save configuration",
            self.path or os.path.join(self.config_dir, "config.txt"),
            "Configuration files (*.txt);;All files (*.*)",
        )
        if not path:
            return False
        self.path = path
        self.config_dir = os.path.dirname(os.path.abspath(path))
        for widget in self.widgets:
            widget.config_dir = self.config_dir
        return self.save()

    def _confirm_discard(self) -> bool:
        if not self.dirty:
            return True
        answer = QMessageBox.question(
            self,
            "Unsaved changes",
            "The configuration has unsaved changes. Save them now?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )
        if answer == QMessageBox.Cancel:
            return False
        if answer == QMessageBox.Save:
            return self.save()
        return True

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._confirm_discard():
            event.accept()
        else:
            event.ignore()

    # ------------------------------------------------------------------
    # Line list
    # ------------------------------------------------------------------
    def _rebuild_list(self) -> None:
        for widget in self.widgets:
            self.list_layout.removeWidget(widget)
            widget.deleteLater()
        self.widgets.clear()

        for index, line in enumerate(self.lines):
            widget = LineWidget(line, self.config_dir, self)
            widget.changed.connect(self._on_line_changed)
            widget.command.connect(self._on_command)
            widget.selected.connect(self._on_selected)
            self.list_layout.insertWidget(index, widget)
            self.widgets.append(widget)

        self._sync_filter_numbers()
        self._update_selection()
        self._schedule_analysis()
        self._update_title()

    def _sync_filter_numbers(self) -> None:
        index = 1
        for line in self.lines:
            if isinstance(line, FilterLine):
                line.index = index
                index += 1
        for widget in self.widgets:
            widget.refresh_filter_number()

    def _on_selected(self, widget: LineWidget) -> None:
        if widget in self.widgets:
            self.selected_index = self.widgets.index(widget)
            self._update_selection()
            self._schedule_analysis()

    def _update_selection(self) -> None:
        if self.selected_index is not None and self.selected_index >= len(self.widgets):
            self.selected_index = len(self.widgets) - 1 if self.widgets else None
        for index, widget in enumerate(self.widgets):
            widget.set_selected(index == self.selected_index)

    def _on_line_changed(self) -> None:
        self._commit()

    def _on_command(self, command: str, widget: LineWidget) -> None:
        index = self.widgets.index(widget) if widget in self.widgets else None
        if index is None:
            return

        if command.startswith("change-type:"):
            key = command.split(":", 1)[1]
            self.lines[index] = LINE_TYPES_BY_KEY[key]()
        elif command == "insert-above":
            self.lines.insert(index, BlankLine())
        elif command == "insert-below":
            self.lines.insert(index + 1, BlankLine())
        elif command == "duplicate":
            self.lines.insert(index + 1, copy.deepcopy(self.lines[index]))
        elif command == "remove":
            del self.lines[index]
        elif command == "move-up" and index > 0:
            self.lines[index - 1], self.lines[index] = (
                self.lines[index],
                self.lines[index - 1],
            )
            self.selected_index = index - 1
        elif command == "move-down" and index < len(self.lines) - 1:
            self.lines[index + 1], self.lines[index] = (
                self.lines[index],
                self.lines[index + 1],
            )
            self.selected_index = index + 1

        self._rebuild_list()
        self._commit()

    def add_line(self, key: str) -> None:
        line = LINE_TYPES_BY_KEY[key]()
        insert_at = (
            self.selected_index + 1 if self.selected_index is not None else len(self.lines)
        )
        self.lines.insert(insert_at, line)
        self.selected_index = insert_at
        self._rebuild_list()
        self._commit()

    def remove_selected(self) -> None:
        if self.selected_index is None:
            return
        del self.lines[self.selected_index]
        self._rebuild_list()
        self._commit()

    def insert_device_line(self, name: str, guid: str) -> None:
        """Insert a Device directive locked to the specified endpoint."""
        pattern = f'"{name}" {guid}' if name else guid
        line = DeviceLine(patterns=pattern)
        insert_at = (
            self.selected_index + 1 if self.selected_index is not None else len(self.lines)
        )
        self.lines.insert(insert_at, line)
        self.selected_index = insert_at
        self._rebuild_list()
        self._commit()

    def open_device_selector(self) -> None:
        """Open the Equalizer APO device manager & configurator dialog."""
        from .deviceselectordialog import DeviceSelectorDialog

        dialog = DeviceSelectorDialog(self)
        dialog.exec()

    # -- clipboard -----------------------------------------------------
    def _focused_text_editor(self):
        """The line edit the user is typing in, if any.

        Cut/copy/paste act on the selected configuration line, but must not
        steal the shortcuts while a text field has focus.
        """
        widget = QApplication.focusWidget()
        if isinstance(widget, QLineEdit):
            return widget
        if isinstance(widget, QAbstractSpinBox):
            return widget.lineEdit()
        return None

    def copy_line(self) -> None:
        editor = self._focused_text_editor()
        if editor is not None and editor.hasSelectedText():
            editor.copy()
            return
        if self.selected_index is None:
            return
        QApplication.clipboard().setText(self.lines[self.selected_index].to_text())

    def cut_line(self) -> None:
        editor = self._focused_text_editor()
        if editor is not None and editor.hasSelectedText():
            editor.cut()
            return
        if self.selected_index is None:
            return
        QApplication.clipboard().setText(self.lines[self.selected_index].to_text())
        del self.lines[self.selected_index]
        self._rebuild_list()
        self._commit()

    def paste_line(self) -> None:
        editor = self._focused_text_editor()
        if editor is not None:
            editor.paste()
            return
        text = QApplication.clipboard().text().strip()
        if not text:
            return
        pasted = parse_config(text)
        if not pasted:
            return
        insert_at = (
            self.selected_index + 1 if self.selected_index is not None else len(self.lines)
        )
        self.lines[insert_at:insert_at] = pasted
        self.selected_index = insert_at + len(pasted) - 1
        self._rebuild_list()
        self._commit()

    # -- undo / redo ---------------------------------------------------
    def _commit(self) -> None:
        """Record the edit that was just applied and react to it.

        Undo works on whole-file snapshots: `self._snapshot` always holds the
        state before the change now being committed.
        """
        current = serialize_config(self.lines)
        if current != self._snapshot:
            self._undo_stack.append(self._snapshot)
            del self._undo_stack[:-200]
            self._redo_stack.clear()
            self._snapshot = current
            self._set_dirty(True)

        self._update_undo_actions()
        self._schedule_analysis()
        if self.instant_box.isChecked():
            self._instant_timer.start()

    def _restore(self, text: str) -> None:
        self._snapshot = text
        self.lines = parse_config(text)
        self._rebuild_list()
        self._set_dirty(True)
        self._update_undo_actions()
        self._schedule_analysis()
        if self.instant_box.isChecked():
            self._instant_timer.start()

    def undo(self) -> None:
        if not self._undo_stack:
            return
        self._redo_stack.append(self._snapshot)
        self._restore(self._undo_stack.pop())

    def redo(self) -> None:
        if not self._redo_stack:
            return
        self._undo_stack.append(self._snapshot)
        self._restore(self._redo_stack.pop())

    def _update_undo_actions(self) -> None:
        self.undo_action.setEnabled(bool(self._undo_stack))
        self.redo_action.setEnabled(bool(self._redo_stack))

    # ------------------------------------------------------------------
    # Analysis, status, instant mode
    # ------------------------------------------------------------------
    def _toggle_analysis(self, visible: bool) -> None:
        self.analysis.setVisible(visible)
        if visible:
            self._schedule_analysis()

    def _schedule_analysis(self) -> None:
        if self.analysis_box.isChecked():
            self._analysis_timer.start()

    def _refresh_analysis(self) -> None:
        self.analysis.set_lines(self.lines, self.selected_index)

    def _instant_save(self) -> None:
        if self.path:
            self.save()

    def _set_dirty(self, dirty: bool) -> None:
        self.dirty = dirty
        self._update_title()

    def _update_title(self) -> None:
        name = os.path.basename(self.path) if self.path else "Untitled"
        marker = "*" if self.dirty else ""
        self.setWindowTitle(f"{name}{marker} - Configuration Editor")
        self.status_label.setText(self.path or "No file")
