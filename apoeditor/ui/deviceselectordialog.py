"""Equalizer APO Audio Device Manager & Configurator Dialog.

Allows inspecting, selecting, and installing/uninstalling Equalizer APO on
Windows audio endpoints (Render and Capture), as well as inserting Device
directives directly into the active configuration.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..devices import (
    AudioDevice,
    apply_apo_configuration,
    format_device_directive,
    is_admin,
    list_devices,
)
from . import icons
from .theme import get_theme

if TYPE_CHECKING:
    from .mainwindow import MainWindow


class DeviceSelectorDialog(QDialog):
    """Equalizer APO endpoint manager and device configuration dialog."""

    def __init__(self, parent: MainWindow | None = None) -> None:
        super().__init__(parent)
        self.main_window = parent
        self.theme = get_theme()

        self.show_disconnected = False
        self.devices_render: list[AudioDevice] = []
        self.devices_capture: list[AudioDevice] = []

        # Maps (flow, guid) -> bool
        self.initial_checked: dict[tuple[str, str], bool] = {}
        self.current_checked: dict[tuple[str, str], bool] = {}

        self._updating_ui = False
        self._init_ui()
        self.refresh_devices()

    def _init_ui(self) -> None:
        self.setWindowTitle("Equalizer APO — Audio Device Manager")
        self.setWindowIcon(icons.device_icon())
        self.resize(860, 540)
        self.setMinimumSize(720, 420)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 16, 16, 16)
        main_layout.setSpacing(12)

        # Header description
        header_layout = QVBoxLayout()
        header_layout.setSpacing(4)
        title_label = QLabel("Audio Endpoints & Equalizer APO Registration")
        title_font = QFont()
        title_font.setPointSize(13)
        title_font.setBold(True)
        title_label.setFont(title_font)
        title_label.setStyleSheet(f"color: {self.theme.accent};")

        subtitle_label = QLabel(
            "Check devices to install Equalizer APO (LFX/EFX audio processing objects) "
            "into the Windows registry. Select a device to insert a Device directive into your editor."
        )
        subtitle_label.setStyleSheet(f"color: {self.theme.text_secondary};")
        subtitle_label.setWordWrap(True)

        header_layout.addWidget(title_label)
        header_layout.addWidget(subtitle_label)
        main_layout.addLayout(header_layout)

        # Filter bar
        filter_bar = QHBoxLayout()
        self.disconnected_check = QCheckBox("Show disconnected / unplugged endpoints")
        self.disconnected_check.setChecked(self.show_disconnected)
        self.disconnected_check.toggled.connect(self._on_filter_toggled)
        filter_bar.addWidget(self.disconnected_check)
        filter_bar.addStretch(1)

        admin_badge = QLabel()
        if is_admin():
            admin_badge.setText("🛡 Running Elevated (Administrator)")
            admin_badge.setStyleSheet("color: #34d399; font-weight: bold;")
        else:
            admin_badge.setText("🛡 Standard User (UAC will elevate on Apply)")
            admin_badge.setStyleSheet(f"color: {self.theme.text_muted};")
        filter_bar.addWidget(admin_badge)
        main_layout.addLayout(filter_bar)

        # Tabs for Render (Playback) vs Capture (Recording)
        self.tabs = QTabWidget(self)
        self.render_table = self._create_table("Render")
        self.capture_table = self._create_table("Capture")

        self.tabs.addTab(self.render_table, "Playback Devices (Render)")
        self.tabs.addTab(self.capture_table, "Recording Devices (Capture)")
        main_layout.addWidget(self.tabs, 1)

        # Bottom actions
        action_layout = QHBoxLayout()
        action_layout.setSpacing(8)

        self.insert_btn = QPushButton("Insert into Config")
        self.insert_btn.setIcon(icons.device_icon())
        self.insert_btn.setToolTip("Insert a Device directive for the selected endpoint into the active editor.")
        self.insert_btn.clicked.connect(self._on_insert_directive)
        action_layout.addWidget(self.insert_btn)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setToolTip("Re-scan Windows audio endpoints from registry.")
        self.refresh_btn.clicked.connect(self.refresh_devices)
        action_layout.addWidget(self.refresh_btn)

        action_layout.addStretch(1)

        mode_label = QLabel("Install Mode:")
        mode_label.setStyleSheet(f"color: {self.theme.text_secondary}; font-weight: bold;")
        action_layout.addWidget(mode_label)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("LFX/GFX (USB DAC / Legacy - Recommended)", "LFX/GFX")
        self.mode_combo.addItem("SFX/EFX (Windows 10/11 Default)", "SFX/EFX")
        self.mode_combo.addItem("SFX/MFX (Alternative)", "SFX/MFX")
        self.mode_combo.setToolTip(
            "Equalizer APO installation mode:\n"
            "• LFX/GFX: Vital for USB DACs (usbaudio.sys) and older audio interfaces.\n"
            "• SFX/EFX: Standard mode for modern onboard Realtek / Intel audio drivers.\n"
            "• SFX/MFX: Alternative modern mode if SFX/EFX or LFX/GFX fails."
        )
        action_layout.addWidget(self.mode_combo)

        self.apply_btn = QPushButton("Apply Changes")
        self.apply_btn.setStyleSheet(
            f"QPushButton {{ background-color: {self.theme.accent_deep}; "
            f"color: #ffffff; font-weight: bold; border-color: {self.theme.accent}; }} "
            f"QPushButton:hover {{ background-color: {self.theme.accent}; }}"
        )
        self.apply_btn.setToolTip("Apply APO registration changes to the Windows registry and restart the audio service.")
        self.apply_btn.clicked.connect(self._on_apply)
        action_layout.addWidget(self.apply_btn)

        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self._on_close)
        action_layout.addWidget(self.close_btn)

        main_layout.addLayout(action_layout)

    def _create_table(self, flow: str) -> QTableWidget:
        table = QTableWidget(0, 5, self)
        table.setHorizontalHeaderLabels([
            "APO", "Device Name", "Status", "Adapter / Connector", "Endpoint GUID"
        ])
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        table.setShowGrid(True)

        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        table.setColumnWidth(0, 55)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)

        table.itemChanged.connect(lambda item: self._on_table_item_changed(item, flow))
        table.doubleClicked.connect(self._on_table_double_clicked)
        return table

    def _on_filter_toggled(self, checked: bool) -> None:
        self.show_disconnected = checked
        self.refresh_devices()

    def refresh_devices(self) -> None:
        """Scan registry and populate both Playback and Recording tables."""
        self._updating_ui = True
        try:
            self.devices_render = list_devices("Render", include_unplugged=self.show_disconnected)
            self.devices_capture = list_devices("Capture", include_unplugged=self.show_disconnected)

            # Store baseline states
            self.initial_checked.clear()
            self.current_checked.clear()
            for dev in self.devices_render:
                key = (dev.flow, dev.guid)
                self.initial_checked[key] = dev.apo_installed
                self.current_checked[key] = dev.apo_installed
            for dev in self.devices_capture:
                key = (dev.flow, dev.guid)
                self.initial_checked[key] = dev.apo_installed
                self.current_checked[key] = dev.apo_installed

            self._populate_table(self.render_table, self.devices_render, "Render")
            self._populate_table(self.capture_table, self.devices_capture, "Capture")
        finally:
            self._updating_ui = False

    def _populate_table(self, table: QTableWidget, devices: list[AudioDevice], flow: str) -> None:
        table.setRowCount(len(devices))
        for row, dev in enumerate(devices):
            key = (dev.flow, dev.guid)
            checked = self.current_checked.get(key, dev.apo_installed)

            # Checkbox item (APO installation)
            check_item = QTableWidgetItem()
            check_item.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            check_item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
            check_item.setTextAlignment(Qt.AlignCenter)
            if dev.apo_installed and dev.apo_mode:
                check_item.setText(f" {dev.apo_mode}")
                check_item.setForeground(QColor("#34d399"))
            check_item.setData(Qt.UserRole, dev)
            table.setItem(row, 0, check_item)

            # Device Name
            name_item = QTableWidgetItem(dev.name)
            name_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            if dev.state == 1:
                name_item.setForeground(QColor(self.theme.text_primary))
            else:
                name_item.setForeground(QColor(self.theme.text_muted))
            name_item.setData(Qt.UserRole, dev)
            table.setItem(row, 1, name_item)

            # Status
            status_item = QTableWidgetItem(dev.state_str)
            status_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            status_item.setTextAlignment(Qt.AlignCenter)
            if dev.state == 1:
                status_item.setForeground(QColor("#34d399"))  # Green active
            else:
                status_item.setForeground(QColor(self.theme.text_muted))
            status_item.setData(Qt.UserRole, dev)
            table.setItem(row, 2, status_item)

            # Adapter
            adapter_item = QTableWidgetItem(dev.adapter or "—")
            adapter_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            adapter_item.setForeground(QColor(self.theme.text_secondary))
            adapter_item.setData(Qt.UserRole, dev)
            table.setItem(row, 3, adapter_item)

            # GUID
            guid_item = QTableWidgetItem(dev.guid)
            guid_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            guid_font = QFont("Consolas", 9)
            guid_item.setFont(guid_font)
            guid_item.setForeground(QColor(self.theme.text_muted))
            guid_item.setData(Qt.UserRole, dev)
            table.setItem(row, 4, guid_item)

    def _on_table_item_changed(self, item: QTableWidgetItem, flow: str) -> None:
        if self._updating_ui:
            return
        if item.column() == 0:
            dev: AudioDevice | None = item.data(Qt.UserRole)
            if dev:
                key = (dev.flow, dev.guid)
                self.current_checked[key] = (item.checkState() == Qt.Checked)

    def _get_selected_device(self) -> AudioDevice | None:
        table = self.render_table if self.tabs.currentIndex() == 0 else self.capture_table
        selected_rows = table.selectionModel().selectedRows()
        if not selected_rows:
            return None
        row = selected_rows[0].row()
        item = table.item(row, 0)
        if item:
            return item.data(Qt.UserRole)
        return None

    def _on_table_double_clicked(self) -> None:
        self._on_insert_directive()

    def _on_insert_directive(self) -> None:
        dev = self._get_selected_device()
        if not dev:
            QMessageBox.information(
                self, "Select Device", "Please select a device row from the table first."
            )
            return

        if self.main_window is not None:
            self.main_window.insert_device_line(dev.name, dev.guid)
            QMessageBox.information(
                self,
                "Directive Inserted",
                f'Inserted device directive:\n\nDevice: {format_device_directive(dev)}\n\n'
                f'Filters following this directive will apply specifically to {dev.name}.',
            )

    def _get_pending_changes(self) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
        installs: list[tuple[str, str]] = []
        uninstalls: list[tuple[str, str]] = []
        for key, checked in self.current_checked.items():
            initial = self.initial_checked.get(key, False)
            if checked and not initial:
                installs.append(key)
            elif not checked and initial:
                uninstalls.append(key)
        return installs, uninstalls

    def _on_apply(self) -> None:
        installs, uninstalls = self._get_pending_changes()
        if not installs and not uninstalls:
            QMessageBox.information(
                self, "No Changes", "No modifications have been made to device selections."
            )
            return

        summary_lines = []
        if installs:
            summary_lines.append(f"• Install Equalizer APO on {len(installs)} device(s)")
        if uninstalls:
            summary_lines.append(f"• Remove Equalizer APO from {len(uninstalls)} device(s)")

        msg = (
            "Apply the following Equalizer APO changes to the Windows registry?\n\n"
            + "\n".join(summary_lines)
            + "\n\nThe Windows Audio service (Audiosrv) will restart immediately. "
            "Audio playback will briefly pause."
        )

        reply = QMessageBox.question(
            self,
            "Apply APO Device Configuration",
            msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )

        if reply != QMessageBox.StandardButton.Yes:
            return

        mode = self.mode_combo.currentData() or "SFX/EFX"
        success, result_message = apply_apo_configuration(installs, uninstalls, mode=mode)
        if success:
            QMessageBox.information(self, "Success", result_message)
            self.refresh_devices()
        else:
            QMessageBox.critical(self, "Error Applying Changes", result_message)

    def _on_close(self) -> None:
        installs, uninstalls = self._get_pending_changes()
        if installs or uninstalls:
            reply = QMessageBox.question(
                self,
                "Unapplied Changes",
                "You have unapplied device changes. Discard and exit?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        self.accept()
