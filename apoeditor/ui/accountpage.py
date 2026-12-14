"""Account page: sign in, sync presets across devices, share them by code,
and follow the preset that is active on another device.

All network work runs on a one-thread pool, so requests never overlap and a
token refresh can never race another one.
"""

from __future__ import annotations

import os
import time

from PySide6.QtCore import QObject, QThreadPool, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import settings, sync
from ..cloud import REDIRECT_PORT, REDIRECT_URL, Cloud, DpapiTokenStore, device_name
from ..linkcatcher import LinkCatcher
from .pages import _heading, _page, _start, write_preset

SYNC_EVERY_MS = 5 * 60 * 1000
POLL_EVERY_MS = 30 * 1000
#: Offline at start: try the saved sign-in again this often.
RETRY_EVERY_MS = 60 * 1000
#: Window activation re-checks the active preset at most this often.
ACTIVATION_GAP_S = 10.0


class _LinkSignals(QObject):
    arrived = Signal(object, object)  # link parameters, user


def format_code(code: str | None) -> str:
    return f"{code[:4]}-{code[4:]}" if code and len(code) == 8 else (code or "")


class AccountPage:
    def __init__(self, window) -> None:
        self.window = window
        self._jobs: list = []
        self.pool = QThreadPool(window)
        self.pool.setMaxThreadCount(1)
        self.store = DpapiTokenStore()
        self.cloud: Cloud | None = None
        #: The user's cloud presets, tombstones left out.
        self.rows: list[dict] = []
        self._syncing = False
        self._sync_again = False
        self._after_sync: list = []
        self._polling = False
        self._last_poll = 0.0
        #: Set while loading a preset because another device chose it, so the
        #: load is not announced back as this device's choice.
        self._following = False
        self._pending_active: str | None = None
        #: Listens for the sign-up / reset email link while one is expected.
        self.catcher: LinkCatcher | None = None
        self._link = _LinkSignals()
        self._link.arrived.connect(self._link_arrived)

        self.widget, layout = _page(window)
        layout.addWidget(_heading(
            self.widget, "Account and preset sync",
            "Sign in to keep your presets on every PC and phone, follow the preset "
            "you pick on another device, and share presets with a code.",
        ))

        # -- not set up ----------------------------------------------------
        self.setup_box = QWidget(self.widget)
        setup = QVBoxLayout(self.setup_box)
        setup.setContentsMargins(0, 0, 0, 0)
        setup_text = QLabel(
            "Cloud sync needs a Supabase project. Add its Project URL and anon key "
            "in Preferences.", self.setup_box,
        )
        setup_text.setWordWrap(True)
        setup_button = QPushButton("Open Preferences", self.setup_box)
        setup_button.clicked.connect(self.window.open_settings)
        setup.addWidget(setup_text)
        setup.addWidget(setup_button, 0, Qt.AlignLeft)

        # -- signed out ----------------------------------------------------
        self.signin_box = QWidget(self.widget)
        self.email = QLineEdit(self.signin_box)
        self.email.setPlaceholderText("you@example.com")
        self.email.setObjectName("plain")
        self.password = QLineEdit(self.signin_box)
        self.password.setObjectName("plain")
        self.password.setEchoMode(QLineEdit.Password)
        self.password.returnPressed.connect(self.sign_in)
        form = QFormLayout()
        form.addRow("Email", self.email)
        form.addRow("Password", self.password)
        self.signin_button = QPushButton("Sign in", self.signin_box)
        self.signin_button.setObjectName("primary")
        self.signin_button.clicked.connect(self.sign_in)
        self.create_button = QPushButton("Create account", self.signin_box)
        self.create_button.clicked.connect(self.create_account)
        self.forgot_button = QPushButton("Forgot password", self.signin_box)
        self.forgot_button.clicked.connect(self.forgot_password)
        row = QHBoxLayout()
        for button in (self.signin_button, self.create_button, self.forgot_button):
            row.addWidget(button)
        row.addStretch(1)
        # A sign-in form reads as one block; full-width fields on a wide
        # window turned it into two long bars.
        self.signin_box.setMaximumWidth(520)
        signin = QVBoxLayout(self.signin_box)
        signin.setContentsMargins(0, 0, 0, 0)
        signin.addLayout(form)
        signin.addLayout(row)

        # -- signed in -----------------------------------------------------
        self.account_box = QWidget(self.widget)
        self.who = QLabel("", self.account_box)
        self.who.setObjectName("title")
        signout_button = QPushButton("Sign out", self.account_box)
        signout_button.clicked.connect(self.sign_out)
        self.sync_button = QPushButton("Sync now", self.account_box)
        self.sync_button.setObjectName("primary")
        self.sync_button.clicked.connect(lambda: self.sync_now())
        self.sync_status = QLabel("Not synced yet", self.account_box)
        self.sync_status.setObjectName("subtitle")
        self.sync_status.setWordWrap(True)
        self.follow = QCheckBox("Follow the active preset: when another device picks a "
                                "preset, load it here too", self.account_box)
        self.follow.setChecked(settings.cloud_follow())
        self.follow.toggled.connect(settings.set_cloud_follow)

        self.table = QTableWidget(0, 3, self.account_box)
        self.table.setHorizontalHeaderLabels(["Preset", "Shared", "Last saved on"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.itemDoubleClicked.connect(lambda _item: self.load_selected())

        self.load_button = QPushButton("Load", self.account_box)
        self.load_button.clicked.connect(self.load_selected)
        self.share_button = QPushButton("Share", self.account_box)
        self.share_button.setToolTip("Make a code anyone can use to import this preset")
        self.share_button.clicked.connect(self.share_selected)
        self.unshare_button = QPushButton("Stop sharing", self.account_box)
        self.unshare_button.clicked.connect(self.unshare_selected)
        self.delete_button = QPushButton("Delete from cloud", self.account_box)
        self.delete_button.clicked.connect(self.delete_selected)

        top = QHBoxLayout()
        top.addWidget(self.who, 1)
        top.addWidget(signout_button)
        sync_row = QHBoxLayout()
        sync_row.addWidget(self.sync_button)
        sync_row.addWidget(self.sync_status, 1)
        actions = QHBoxLayout()
        for button in (self.delete_button, self.unshare_button):
            actions.addWidget(button)
        actions.addStretch(1)
        actions.addWidget(self.share_button)
        actions.addWidget(self.load_button)
        heading = QLabel("YOUR CLOUD PRESETS", self.account_box)
        heading.setObjectName("sectionLabel")
        account = QVBoxLayout(self.account_box)
        account.setContentsMargins(0, 0, 0, 0)
        account.addLayout(top)
        account.addLayout(sync_row)
        account.addWidget(self.follow)
        account.addWidget(heading)
        account.addWidget(self.table, 1)
        account.addLayout(actions)

        # -- shared presets (signed in or not) -----------------------------
        self.import_box = QWidget(self.widget)
        import_heading = QLabel("IMPORT A SHARED PRESET", self.import_box)
        import_heading.setObjectName("sectionLabel")
        self.code = QLineEdit(self.import_box)
        self.code.setPlaceholderText("Share code, e.g. ABCD-EFGH")
        self.code.returnPressed.connect(self.import_code)
        self.import_button = QPushButton("Import into editor", self.import_box)
        self.import_button.clicked.connect(self.import_code)
        import_row = QHBoxLayout()
        self.code.setMaximumWidth(360)
        import_row.addWidget(self.code, 1)
        import_row.addWidget(self.import_button)
        import_row.addStretch(1)
        import_layout = QVBoxLayout(self.import_box)
        import_layout.setContentsMargins(0, 8, 0, 0)
        import_layout.addWidget(import_heading)
        import_layout.addLayout(import_row)

        self.message = QLabel("", self.widget)
        self.message.setObjectName("subtitle")
        self.message.setWordWrap(True)
        self.message.setTextInteractionFlags(Qt.TextSelectableByMouse)

        layout.addWidget(self.setup_box)
        layout.addWidget(self.signin_box)
        layout.addWidget(self.account_box, 1)
        layout.addWidget(self.import_box)
        layout.addWidget(self.message)
        layout.addStretch(0)

        self.sync_timer = QTimer(self.widget)
        self.sync_timer.setInterval(SYNC_EVERY_MS)
        self.sync_timer.timeout.connect(lambda: self.sync_now())
        self.poll_timer = QTimer(self.widget)
        self.poll_timer.setInterval(POLL_EVERY_MS)
        self.poll_timer.timeout.connect(self.poll_active)
        self.retry_timer = QTimer(self.widget)
        self.retry_timer.setSingleShot(True)
        self.retry_timer.setInterval(RETRY_EVERY_MS)
        self.retry_timer.timeout.connect(self.reconnect)
        app = QGuiApplication.instance()
        if app is not None:
            app.applicationStateChanged.connect(self._on_app_state)

        self._make_cloud()
        self._show_state()

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------
    @property
    def signed_in(self) -> bool:
        return self.cloud is not None and self.cloud.signed_in

    def presets_folder(self) -> str:
        return os.path.join(self.window.config_dir, "Presets")

    def _make_cloud(self) -> None:
        url, key = settings.cloud_project()
        self.cloud = Cloud(url, key, self.store) if url and key else None
        self.rows = []

    def reconnect(self) -> None:
        """Pick up the project settings and resume a saved sign-in."""
        self._make_cloud()
        self._show_state()
        if self.cloud is None or not self.store.load():
            return
        self._say("Signing in...")
        _start(self, self.cloud.restore, self._restored, self.pool)

    def _restored(self, ok, error) -> None:
        if error:
            # Offline: the editor works as usual and the sign-in is kept.
            self._say("Offline: your presets work as usual. ApoEditor signs in and syncs "
                      "when the internet is back.")
            self.retry_timer.start()
            return
        self._say("" if ok else "Your saved sign-in expired: sign in again.")
        self._show_state()
        if ok:
            self.sync_now()

    def _show_state(self) -> None:
        configured = self.cloud is not None
        self.setup_box.setVisible(not configured)
        self.signin_box.setVisible(configured and not self.signed_in)
        self.account_box.setVisible(self.signed_in)
        self.import_box.setVisible(configured)
        if self.signed_in:
            self.who.setText(f"Signed in as {self.cloud.session.email}")
            self.sync_timer.start()
            self.poll_timer.start()
        else:
            self.sync_timer.stop()
            self.poll_timer.stop()
        self._update_catcher()
        self._fill_table()

    def _say(self, text: str) -> None:
        self.message.setText(text)

    def _busy(self, busy: bool) -> None:
        for button in (self.signin_button, self.create_button, self.forgot_button):
            button.setEnabled(not busy)

    # ------------------------------------------------------------------
    # Sign in / out
    # ------------------------------------------------------------------
    def _credentials(self) -> tuple[str, str] | None:
        email, password = self.email.text().strip(), self.password.text()
        if not email or "@" not in email:
            self._say("Enter your email address.")
            return None
        if len(password) < 6:
            self._say("Passwords have at least 6 characters.")
            return None
        return email, password

    def sign_in(self) -> None:
        credentials = self._credentials()
        if self.cloud is None or credentials is None:
            return
        self._busy(True)
        self._say("Signing in...")
        _start(self, lambda: self.cloud.sign_in(*credentials), self._signed_in, self.pool)

    def _signed_in(self, _session, error) -> None:
        self._busy(False)
        if error:
            self._say(error)
            return
        self.password.clear()
        self._say("")
        settings.set("cloud/pendingEmail", "")
        self._show_state()
        self.sync_now()

    def create_account(self) -> None:
        credentials = self._credentials()
        if self.cloud is None or credentials is None:
            return
        self._busy(True)
        self._say("Creating your account...")
        self._expect_link(credentials[0])
        _start(self, lambda: self.cloud.sign_up(*credentials, redirect_to=REDIRECT_URL),
               self._created, self.pool)

    def _created(self, text, error) -> None:
        self._busy(False)
        self._say(error or text)
        if not error and self.signed_in:
            self._signed_in(None, None)

    def forgot_password(self) -> None:
        email = self.email.text().strip()
        if self.cloud is None or "@" not in email:
            self._say("Enter your email address first.")
            return
        self._expect_link(email)
        _start(self, lambda: self.cloud.reset_password(email, redirect_to=REDIRECT_URL),
               lambda text, error: self._say(error or text), self.pool)

    def sign_out(self) -> None:
        if self.cloud is None:
            return
        _start(self, self.cloud.sign_out, lambda *_a: self._signed_out(), self.pool)

    def _signed_out(self) -> None:
        self.rows = []
        self._after_sync.clear()
        self.sync_status.setText("Not synced yet")
        self._say("Signed out. Your presets stay on this PC.")
        self._show_state()

    # ------------------------------------------------------------------
    # Sync
    # ------------------------------------------------------------------
    def sync_now(self, then=None) -> None:
        """Two-way sync of the Presets folder; `then` runs after a successful one."""
        if not self.signed_in:
            return
        if then is not None:
            self._after_sync.append(then)
        if self._syncing:
            self._sync_again = True
            return
        self._syncing = True
        self.sync_button.setEnabled(False)
        self.sync_status.setText("Syncing...")
        cloud, folder = self.cloud, self.presets_folder()

        def work():
            report = sync.sync(cloud, folder)
            return report, cloud.list_presets()

        _start(self, work, self._synced, self.pool)

    def _synced(self, result, error) -> None:
        self._syncing = False
        self.sync_button.setEnabled(True)
        callbacks, self._after_sync = self._after_sync, []
        if error:
            self.sync_status.setText(f"Sync failed: {error}")
            if not self.cloud.signed_in:  # the refresh token was refused
                self._signed_out()
                self._say(error)
            return
        report, rows = result
        self.rows = [row for row in rows if not row["deleted"]]
        self.sync_status.setText(f"Synced at {time.strftime('%H:%M')}: {report.summary()}.")
        if report.downloaded or report.deleted_local or report.conflicts:
            self.window.library_page.refresh()
        self._fill_table()
        for callback in callbacks:
            callback()
        if self._sync_again:
            self._sync_again = False
            self.sync_now()

    # ------------------------------------------------------------------
    # Cloud preset list
    # ------------------------------------------------------------------
    def _fill_table(self) -> None:
        selected = self._selected()
        self.table.setRowCount(0)
        for row in self.rows:
            index = self.table.rowCount()
            self.table.insertRow(index)
            name = QTableWidgetItem(row["name"])
            name.setData(Qt.UserRole, row["id"])
            self.table.setItem(index, 0, name)
            self.table.setItem(index, 1, QTableWidgetItem(
                format_code(row.get("share_code")) if row.get("is_public") else ""))
            self.table.setItem(index, 2, QTableWidgetItem(row.get("device_hint") or ""))
            if selected is not None and row["id"] == selected["id"]:
                self.table.selectRow(index)
        self._update_buttons()

    def _selected(self) -> dict | None:
        items = self.table.selectedItems()
        if not items:
            return None
        preset_id = self.table.item(items[0].row(), 0).data(Qt.UserRole)
        return next((row for row in self.rows if row["id"] == preset_id), None)

    def _update_buttons(self) -> None:
        row = self._selected()
        for button in (self.load_button, self.share_button, self.delete_button):
            button.setEnabled(row is not None)
        self.unshare_button.setEnabled(row is not None and bool(row.get("is_public")))
        if row is not None and row.get("is_public"):
            self.share_button.setText("Copy share code")
        else:
            self.share_button.setText("Share")

    def load_selected(self) -> None:
        row = self._selected()
        if row is not None:
            self.load_name(row["name"])

    def load_name(self, name: str) -> None:
        path = sync._path(self.presets_folder(), name)
        if os.path.exists(path):
            self.window.load_preset_path(path)
            self.window.show_page("editor")
        else:
            self.sync_now(then=lambda: os.path.exists(path) and self.load_name(name))

    def share_selected(self) -> None:
        row = self._selected()
        if row is None:
            return
        if row.get("is_public") and row.get("share_code"):
            self._copy_code(row)
            return

        def shared(code, error) -> None:
            if error:
                self._say(error)
                return
            row["is_public"], row["share_code"] = True, code
            self._fill_table()
            self._copy_code(row)

        _start(self, lambda: self.cloud.publish(row["id"]), shared, self.pool)

    def _copy_code(self, row: dict) -> None:
        code = format_code(row["share_code"])
        QGuiApplication.clipboard().setText(code)
        self._say(f"Share code {code} for \"{row['name']}\" is on the clipboard. Anyone can "
                  "import it here or in APOM, without an account. Stop sharing turns it off.")

    def unshare_selected(self) -> None:
        row = self._selected()
        if row is None:
            return

        def done(_result, error) -> None:
            if error:
                self._say(error)
                return
            row["is_public"], row["share_code"] = False, None
            self._fill_table()
            self._say(f"\"{row['name']}\" is private again; its old code no longer works.")

        _start(self, lambda: self.cloud.unpublish(row["id"]), done, self.pool)

    def delete_selected(self) -> None:
        row = self._selected()
        if row is None:
            return
        answer = QMessageBox.question(
            self.window, "Delete from cloud",
            f"Delete \"{row['name']}\" from your account?\n\nEvery device removes it at its "
            "next sync. Local copies go to the sync trash, not straight to oblivion.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return

        def done(_result, error) -> None:
            if error:
                self._say(error)
                return
            self.sync_now()

        _start(self, lambda: self.cloud.delete_preset(row["id"]), done, self.pool)

    # ------------------------------------------------------------------
    # Shared presets
    # ------------------------------------------------------------------
    def import_code(self) -> None:
        code = self.code.text().strip()
        if self.cloud is None or len("".join(ch for ch in code if ch.isalnum())) != 8:
            self._say("A share code has 8 letters and digits, like ABCD-EFGH.")
            return
        self.import_button.setEnabled(False)
        _start(self, lambda: self.cloud.fetch_shared(code), self._imported, self.pool)

    def _imported(self, row, error) -> None:
        self.import_button.setEnabled(True)
        if error:
            self._say(error)
            return
        title = row["name"].split("/")[-1].strip() or "Shared preset"
        text = row["body"].replace("\r\n", "\n")
        path = write_preset(self.window, title, text)
        if path is None:
            return
        self.code.clear()
        self.window.library_page.refresh()
        self.window.load_preset_path(path)
        self._say(f"Imported \"{title}\" into your Presets folder and loaded it. "
                  "Undo (Ctrl+Z) puts your previous chain back.")
        if self.signed_in:
            self.sync_now()

    # ------------------------------------------------------------------
    # Active preset
    # ------------------------------------------------------------------
    def preset_name(self, path: str) -> str | None:
        """The cloud name of a preset file, or None when it is not synced."""
        try:
            relative = os.path.relpath(os.path.abspath(path), os.path.abspath(self.presets_folder()))
        except ValueError:  # another drive
            return None
        parts = relative.replace("\\", "/").split("/")
        if not parts[-1].lower().endswith(".txt") or parts[0] == "..":
            return None
        name = "/".join(parts)[:-4]
        return name if sync._safe_name(name) else None

    def preset_used(self, path: str, saved: bool = False) -> None:
        """Called when this device loads or saves a preset: make it the active one."""
        if not self.signed_in or self._following:
            return
        name = self.preset_name(path)
        if name is None:
            return
        self._pending_active = name
        if saved or not any(row["name"] == name for row in self.rows):
            self.sync_now(then=self._push_active)
        else:
            self._push_active()

    def _push_active(self) -> None:
        name, self._pending_active = self._pending_active, None
        row = next((r for r in self.rows if r["name"] == name), None)
        if row is None or not self.signed_in:
            return

        def done(state, error) -> None:
            if not error and state:
                settings.set("cloud/activeSeen", state.get("updated_at") or "")

        _start(self, lambda: self.cloud.set_active(row["id"]), done, self.pool)

    def _on_app_state(self, state) -> None:
        if state == Qt.ApplicationActive and time.monotonic() - self._last_poll > ACTIVATION_GAP_S:
            self.poll_active()

    def poll_active(self) -> None:
        if not self.signed_in or not self.follow.isChecked() or self._polling:
            return
        self._polling = True
        self._last_poll = time.monotonic()
        _start(self, self.cloud.get_active, self._polled, self.pool)

    def _polled(self, state, error) -> None:
        self._polling = False
        if error or not state:
            return
        seen = str(settings.get("cloud/activeSeen", "") or "")
        stamp = state.get("updated_at") or ""
        if stamp == seen:
            return
        settings.set("cloud/activeSeen", stamp)
        # The first look only records where things stand: following starts
        # from changes made after this device signed in.
        if not seen or state.get("updated_by") == device_name() or not state.get("active_preset_id"):
            return
        preset_id, device = state["active_preset_id"], state.get("updated_by") or "another device"
        self.sync_now(then=lambda: self._follow(preset_id, device))

    def _follow(self, preset_id: str, device: str) -> None:
        row = next((r for r in self.rows if r["id"] == preset_id), None)
        if row is None:
            return
        path = sync._path(self.presets_folder(), row["name"])
        if not os.path.exists(path):
            return
        self._following = True
        try:
            self.window.load_preset_path(path)
        finally:
            self._following = False
        self.window.statusBar().showMessage(f"Following {device}: loaded {row['name']}", 8000)

    # ------------------------------------------------------------------
    # Email links (sign-up confirmation, password reset)
    # ------------------------------------------------------------------
    def _expect_link(self, email: str) -> None:
        settings.set("cloud/pendingEmail", email.lower())
        self._update_catcher()

    def _update_catcher(self) -> None:
        waiting = (self.cloud is not None and not self.signed_in
                   and bool(settings.get("cloud/pendingEmail", "")))
        if waiting and self.catcher is None:
            try:
                self.catcher = LinkCatcher(REDIRECT_PORT, self._on_tokens)
            except OSError:
                self._say(f"Port {REDIRECT_PORT} is used by another program, so ApoEditor cannot "
                          "catch the email link. The link still confirms your account: then "
                          "sign in here.")
        elif not waiting and self.catcher is not None:
            self.shutdown()

    def shutdown(self) -> None:
        if self.catcher is not None:
            self.catcher.stop()
            self.catcher = None

    def _on_tokens(self, params: dict) -> tuple[bool, str]:
        """Server thread: check the link is for the awaited account, then hand it over."""
        pending = str(settings.get("cloud/pendingEmail", "") or "").lower()
        cloud = self.cloud
        if not pending or cloud is None:
            return False, "ApoEditor is not waiting for a link. Sign in there instead."
        user = cloud.user_for(params["access_token"])
        if (user.get("email") or "").lower() != pending:
            return False, ("This link belongs to a different account than the one ApoEditor "
                           "is waiting for, so it was ignored.")
        self._link.arrived.emit(params, user)
        if params.get("type") == "recovery":
            return True, "Go back to ApoEditor and choose a new password."
        return True, "Your email is confirmed and ApoEditor is signed in. You can close this tab."

    def _link_arrived(self, params: dict, user: dict) -> None:
        if self.cloud is None:
            return
        self.cloud.adopt_link(params["access_token"], params["refresh_token"],
                              params.get("expires_in"), user)
        settings.set("cloud/pendingEmail", "")
        self.email.setText(user.get("email") or "")
        self.password.clear()
        self._show_state()
        self.window.show_page("account")
        self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()
        if params.get("type") == "recovery":
            self._ask_new_password()
        else:
            self._say("Email confirmed: you are signed in.")
        self.sync_now()

    def _ask_new_password(self) -> None:
        while True:
            password, ok = QInputDialog.getText(
                self.window, "Choose a new password", "New password (at least 6 characters):",
                QLineEdit.Password)
            if not ok:
                self._say("Signed in. Your password is unchanged: use Forgot password again "
                          "to change it.")
                return
            if len(password) >= 6:
                break

        def done(_result, error) -> None:
            self._say(error or "Password changed. You are signed in.")

        _start(self, lambda: self.cloud.set_password(password), done, self.pool)
