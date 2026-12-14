"""Smaller dialogs: backups, sharing to a phone, preferences."""

from __future__ import annotations

import os

from PySide6.QtCore import QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QKeySequence, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .. import backup, settings, share
from ..config.parser import parse_config
from .tray import ACTION_LABELS


class BackupDialog(QDialog):
    """Browse this file's rotating backups and restore one (undoable)."""

    def __init__(self, window) -> None:
        super().__init__(window)
        self.window = window
        self.setWindowTitle("Restore a backup")
        self.resize(820, 520)

        self.list = QListWidget(self)
        self.preview = QPlainTextEdit(self)
        self.preview.setReadOnly(True)
        self.list.currentItemChanged.connect(self._show)

        splitter = QSplitter(Qt.Horizontal, self)
        splitter.addWidget(self.list)
        splitter.addWidget(self.preview)
        splitter.setSizes([260, 560])

        note = QLabel(
            "A backup is taken when the editor opens a file and before anything "
            "replaces it (presets, imports, AutoEQ, bypass). Restoring is an "
            "ordinary edit: Undo brings the current version back.", self,
        )
        note.setWordWrap(True)
        note.setObjectName("subtitle")

        buttons = QDialogButtonBox(self)
        self.restore_button = buttons.addButton("Restore", QDialogButtonBox.AcceptRole)
        folder_button = buttons.addButton("Open folder", QDialogButtonBox.ActionRole)
        buttons.addButton(QDialogButtonBox.Close)
        buttons.accepted.connect(self._restore)
        buttons.rejected.connect(self.reject)
        folder_button.clicked.connect(self._open_folder)

        layout = QVBoxLayout(self)
        layout.addWidget(note)
        layout.addWidget(splitter, 1)
        layout.addWidget(buttons)

        paths = backup.list_backups(window.path) if window.path else []
        for path in paths:
            item = QListWidgetItem(backup.describe(path))
            item.setData(Qt.UserRole, path)
            self.list.addItem(item)
        if paths:
            self.list.setCurrentRow(0)
        else:
            self.preview.setPlainText("No backups yet for this file.")
        self.restore_button.setEnabled(bool(paths))

    def _text(self, path: str) -> str:
        try:
            with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
                return handle.read()
        except OSError as error:
            return f"(cannot read: {error})"

    def _show(self, item) -> None:
        if item is not None:
            self.preview.setPlainText(self._text(item.data(Qt.UserRole)))

    def _restore(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        path = item.data(Qt.UserRole)
        self.window.replace_lines(
            parse_config(self._text(path)), f"Restored the backup from {backup.describe(path)}"
        )
        self.accept()

    def _open_folder(self) -> None:
        if self.window.path:
            folder = backup.backup_dir(self.window.path)
            os.makedirs(folder, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))


class _QrWidget(QWidget):
    def __init__(self, matrix, parent=None) -> None:
        super().__init__(parent)
        self.matrix = matrix
        self.setFixedSize(220, 220)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#ffffff"))
        count = len(self.matrix)
        cell = self.width() / count
        for y, row in enumerate(self.matrix):
            for x, dark in enumerate(row):
                if dark:
                    painter.fillRect(QRectF(x * cell, y * cell, cell + 0.5, cell + 0.5),
                                     QColor("#000000"))


class ShareDialog(QDialog):
    """Shows the share URL (and a QR code) while the server runs."""

    def __init__(self, window, server: share.ShareServer) -> None:
        super().__init__(window)
        self.setWindowTitle("Share to phone")
        self.server = server

        title = QLabel("Open this address in APOM on your phone", self)
        title.setObjectName("title")
        url = QLabel(server.url, self)
        url.setTextInteractionFlags(Qt.TextSelectableByMouse)
        url.setStyleSheet("font-family: Consolas, monospace; font-size: 13px;")

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        matrix = share.qr_matrix(server.url)
        if matrix is not None:
            layout.addWidget(_QrWidget(matrix, self), 0, Qt.AlignHCenter)
        layout.addWidget(url, 0, Qt.AlignHCenter)

        minutes = int(server.lifetime // 60)
        info = QLabel(
            f"Read-only: the phone can fetch the current preset and nothing else. "
            f"The link contains a random key and stops working after {minutes} "
            "minutes, when you press Stop, or when the editor closes. The phone "
            "must be on the same network. Windows may ask whether to allow the "
            "editor on private networks."
            + ("" if matrix is not None else
               "\n\nInstall the optional 'qrcode' package for a scannable code."),
            self,
        )
        info.setWordWrap(True)
        info.setObjectName("subtitle")
        layout.addWidget(info)

        buttons = QDialogButtonBox(self)
        stop = buttons.addButton("Stop sharing", QDialogButtonBox.DestructiveRole)
        buttons.addButton("Keep sharing", QDialogButtonBox.AcceptRole)
        stop.clicked.connect(self._stop)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)
        self.setMinimumWidth(460)

    def _stop(self) -> None:
        self.server.stop()
        self.accept()


class SettingsDialog(QDialog):
    def __init__(self, window) -> None:
        super().__init__(window)
        self.window = window
        self.setWindowTitle("Preferences")

        self.tray = QCheckBox("Closing the window keeps the editor in the notification area", self)
        self.tray.setChecked(settings.minimize_to_tray())
        self.updates = QCheckBox("Check GitHub for new versions (at most once a day)", self)
        self.updates.setChecked(settings.update_check_enabled())

        form = QFormLayout()
        self.keys: dict[str, QKeySequenceEdit] = {}
        for action, text in settings.hotkeys().items():
            edit = QKeySequenceEdit(QKeySequence(text), self)
            edit.setMaximumSequenceLength(1)
            clear = QPushButton("Clear", self)
            clear.clicked.connect(edit.clear)
            row = QHBoxLayout()
            row.addWidget(edit, 1)
            row.addWidget(clear)
            holder = QWidget(self)
            holder.setLayout(row)
            row.setContentsMargins(0, 0, 0, 0)
            form.addRow(ACTION_LABELS.get(action, action), holder)
            self.keys[action] = edit

        hint = QLabel(
            "Global hotkeys work while other programs have focus. Use at least one "
            "modifier with a letter, digit or F-key.", self,
        )
        hint.setWordWrap(True)
        hint.setObjectName("subtitle")

        url, key = settings.cloud_project()
        self.cloud_url = QLineEdit(url, self)
        self.cloud_url.setPlaceholderText("https://<project>.supabase.co")
        self.cloud_key = QLineEdit(key, self)
        self.cloud_key.setPlaceholderText("Project API key: anon / public")
        cloud_form = QFormLayout()
        cloud_form.addRow("Project URL", self.cloud_url)
        cloud_form.addRow("Anon key", self.cloud_key)
        cloud_hint = QLabel(
            "Your Supabase project for accounts and preset sync. Use the public anon "
            "key, never the service_role key.", self,
        )
        cloud_hint.setWordWrap(True)
        cloud_hint.setObjectName("subtitle")

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.tray)
        layout.addWidget(self.updates)
        heading = QLabel("GLOBAL HOTKEYS", self)
        heading.setObjectName("sectionLabel")
        layout.addSpacing(8)
        layout.addWidget(heading)
        layout.addLayout(form)
        layout.addWidget(hint)
        cloud_heading = QLabel("CLOUD SYNC", self)
        cloud_heading.setObjectName("sectionLabel")
        layout.addSpacing(8)
        layout.addWidget(cloud_heading)
        layout.addLayout(cloud_form)
        layout.addWidget(cloud_hint)
        layout.addWidget(buttons)
        self.setMinimumWidth(480)

    def _save(self) -> None:
        settings.set_minimize_to_tray(self.tray.isChecked())
        settings.set_update_check_enabled(self.updates.isChecked())
        mapping = {
            action: edit.keySequence().toString(QKeySequence.PortableText)
            for action, edit in self.keys.items()
        }
        settings.set_hotkeys(mapping)
        self.window.apply_hotkeys()
        if (self.cloud_url.text().strip(), self.cloud_key.text().strip()) != settings.cloud_project():
            settings.set_cloud_project(self.cloud_url.text(), self.cloud_key.text())
            self.window.account_page.reconnect()
        self.accept()
