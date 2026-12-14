"""Account page: sign in, sync, follow the active preset, share, import, delete.

Runs offscreen against the in-memory fake Supabase.
Run with: python tests/test_gui_account.py
"""

import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["APOEDITOR_SETTINGS_ORG"] = "ApoEditorTests"
os.environ.setdefault("APOEDITOR_DATA_DIR", tempfile.mkdtemp(prefix="apoeditor-test-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QMessageBox

from apoeditor import settings, sync
from apoeditor.cloud import REDIRECT_URL, Cloud, MemoryTokenStore, device_name
from apoeditor.ui import accountpage
from apoeditor.ui.dialogs import SettingsDialog
from apoeditor.ui.mainwindow import MainWindow
from fake_supabase import ANON_KEY, FakeSupabase

app = QApplication.instance() or QApplication(sys.argv)

FAILURES = []


def check(label, condition, detail=""):
    if not condition:
        FAILURES.append(label)
    status = "PASS" if condition else "FAIL"
    print(f"{status}  {label}" + (f"   {detail}" if detail else ""))


def wait(condition, seconds=10.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    return False


def settle(page):
    """Until the page's one-thread pool has nothing queued or running."""
    return wait(lambda: not page._jobs and not page._syncing and not page._polling)


def post_link(tokens, origin=REDIRECT_URL.rstrip("/")):
    """What the catcher page's script does with the link's URL fragment."""
    body = urllib.parse.urlencode({k: tokens[k] for k in ("access_token", "refresh_token", "expires_in", "type")})
    request = urllib.request.Request(REDIRECT_URL + "token", data=body.encode(), method="POST",
                                     headers={"Origin": origin, "Content-Type": "text/plain"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read().replace("\r\n", "\n")


def main():
    fake = FakeSupabase()
    settings.set_cloud_project(fake.url, ANON_KEY)
    settings.set("cloud/activeSeen", "")
    settings.set("cloud/pendingEmail", "")
    settings.set_cloud_follow(True)
    accountpage.QMessageBox.question = staticmethod(lambda *_a, **_k: QMessageBox.Yes)
    try:
        with tempfile.TemporaryDirectory() as folder:
            presets = os.path.join(folder, "Presets")
            write(os.path.join(folder, "config.txt"), "Preamp: 0 dB\n")
            write(os.path.join(presets, "Alpha.txt"), "Preamp: -1 dB\n")
            write(os.path.join(presets, "Beta.txt"), "Preamp: -2 dB\n")
            win = MainWindow(os.path.join(folder, "config.txt"))
            win.instant_action.setChecked(True)
            win.dirty = False
            page = win.account_page
            wait(lambda: False, 2.8)  # let the start-up reconnect fire first
            page.store = MemoryTokenStore()
            page.reconnect()

            check("the page is in the sidebar", "account" in win.pages)
            check("signed out: the sign-in form shows",
                  not page.signin_box.isHidden() and page.account_box.isHidden())
            dialog = SettingsDialog(win)
            check("Preferences shows the project", dialog.cloud_url.text() == fake.url)
            dialog.deleteLater()

            page.email.setText("me@example.com")
            page.password.setText("secret123")
            check("no local port is open before a link is expected", page.catcher is None)
            page.create_account()
            check("create account says to click the emailed link",
                  wait(lambda: "Click the link" in page.message.text()), page.message.text())
            check("the email link is sent to the editor's catcher", fake.last_redirect == REDIRECT_URL)
            check("the catcher listens while the link is expected", page.catcher is not None)
            with urllib.request.urlopen(REDIRECT_URL, timeout=10) as response:
                check("the catcher serves its page", b"ApoEditor" in response.read())

            tokens = fake.click("me@example.com")
            status, _body = post_link(tokens, origin="https://evil.example")
            check("posts from other web pages are refused", status == 403 and not page.signed_in, str(status))
            fake.users["other@example.com"] = {"id": "other-id", "password": "x" * 8, "confirmed": True}
            status, body = post_link(fake.click("other@example.com"))
            wait(lambda: False, 0.3)
            check("a link for another account is ignored", status == 409 and not page.signed_in, body)
            status, body = post_link(tokens)
            check("clicking the link signs the editor in and syncs",
                  status == 200 and wait(lambda: page.signed_in and len(page.rows) == 2) and settle(page),
                  f"{status} {body} | {page.sync_status.text()}")
            check("the page tells the browser it worked", "signed in" in body)
            check("the catcher stops once signed in", page.catcher is None)
            check("the password field is cleared", page.password.text() == "")
            check("the table lists the cloud presets", page.table.rowCount() == 2)
            check("timers run while signed in", page.sync_timer.isActive() and page.poll_timer.isActive())

            # -- this device's choice becomes the active preset --------------
            win.load_preset_path(os.path.join(presets, "Beta.txt"))
            beta = next(r for r in page.rows if r["name"] == "Beta")
            uid = page.cloud.session.user_id
            check("loading a preset makes it active in the cloud",
                  wait(lambda: fake.device_state.get(uid, {}).get("active_preset_id") == beta["id"])
                  and fake.device_state[uid]["updated_by"] == device_name())
            settle(page)

            write(os.path.join(presets, "Gamma.txt"), "Preamp: -3 dB\n")
            page.preset_used(os.path.join(presets, "Gamma.txt"), saved=True)
            check("a newly saved preset is uploaded, then made active",
                  wait(lambda: any(r["name"] == "Gamma" for r in page.rows)
                       and fake.device_state[uid]["active_preset_id"]
                       == next((r["id"] for r in page.rows if r["name"] == "Gamma"), None)))
            settle(page)
            check("files outside the Presets folder are not announced",
                  page.preset_name(os.path.join(folder, "config.txt")) is None
                  and page.preset_name(os.path.join(presets, "Voicings", "V.txt")) == "Voicings/V")

            # -- following another device ------------------------------------
            page.poll_active()
            settle(page)
            phone = Cloud(fake.url, ANON_KEY, MemoryTokenStore())
            phone.sign_in("me@example.com", "secret123")
            phone_folder = os.path.join(folder, "phone")
            sync.sync(phone, phone_folder, os.path.join(folder, "phone.json"))
            write(os.path.join(phone_folder, "Alpha.txt"), "Preamp: -7 dB\n")
            sync.sync(phone, phone_folder, os.path.join(folder, "phone.json"))
            alpha = next(r for r in phone.list_presets() if r["name"] == "Alpha")
            phone.set_active(alpha["id"])
            fake.device_state[uid]["updated_by"] = "Phone"
            page.poll_active()
            check("another device's choice is synced and loaded here",
                  wait(lambda: "Preamp: -7 dB" in read(os.path.join(folder, "config.txt"))),
                  read(os.path.join(folder, "config.txt")))
            settle(page)
            check("following does not announce it back as this device's choice",
                  fake.device_state[uid]["updated_by"] == "Phone")

            page.follow.setChecked(False)
            phone.set_active(beta["id"])
            fake.device_state[uid]["updated_by"] = "Phone"
            page.poll_active()
            settle(page)
            check("with Follow off nothing is loaded",
                  "Preamp: -7 dB" in read(os.path.join(folder, "config.txt")))
            page.follow.setChecked(True)

            # -- sharing ------------------------------------------------------
            page.table.selectRow(next(i for i in range(page.table.rowCount())
                                      if page.table.item(i, 0).text() == "Alpha"))
            page.share_selected()
            check("Share publishes and copies a code",
                  wait(lambda: "-" in QGuiApplication.clipboard().text()
                       and page.table.item(page.table.currentRow(), 1).text() != ""),
                  QGuiApplication.clipboard().text())
            code = QGuiApplication.clipboard().text()
            check("the button turns into Copy share code", page.share_button.text() == "Copy share code")
            check("the code works for anyone", phone.fetch_shared(code)["name"] == "Alpha")
            page.unshare_selected()
            check("Stop sharing clears it", wait(lambda: page.table.item(page.table.currentRow(), 1).text() == ""))
            settle(page)

            friend = Cloud(fake.url, ANON_KEY, MemoryTokenStore())
            friend.sign_up("friend@example.com", "secret456")
            fake.confirm("friend@example.com")
            friend.sign_in("friend@example.com", "secret456")
            gift = friend.upsert_preset("Friend tune", "Preamp: -9 dB\n")
            gift_code = friend.publish(gift["id"])
            page.code.setText(gift_code.lower())
            page.import_code()
            check("importing a code saves it to Presets and loads it",
                  wait(lambda: os.path.exists(os.path.join(presets, "Friend tune.txt"))
                       and "Preamp: -9 dB" in read(os.path.join(folder, "config.txt"))),
                  page.message.text())
            settle(page)
            page.code.setText("nope")
            page.import_code()
            check("a malformed code is explained", "8 letters" in page.message.text())

            # -- deleting -----------------------------------------------------
            page.table.selectRow(next(i for i in range(page.table.rowCount())
                                      if page.table.item(i, 0).text() == "Beta"))
            page.delete_selected()
            check("Delete from cloud removes it here too (to the sync trash)",
                  wait(lambda: not os.path.exists(os.path.join(presets, "Beta.txt"))
                       and all(r["name"] != "Beta" for r in page.rows)))
            settle(page)

            # -- signing out --------------------------------------------------
            page.sign_out()
            check("sign out returns to the form and forgets the token",
                  wait(lambda: not page.signin_box.isHidden()) and page.store.load() is None
                  and not page.sync_timer.isActive())
            check("presets stay on this PC", os.path.exists(os.path.join(presets, "Alpha.txt")))

            # -- forgot password ------------------------------------------------
            accountpage.QInputDialog.getText = staticmethod(lambda *_a, **_k: ("brandnew1", True))
            page.email.setText("me@example.com")
            page.forgot_password()
            check("forgot password says to click the emailed link",
                  wait(lambda: "reset email" in page.message.text()) and page.catcher is not None,
                  page.message.text())
            status, body = post_link(fake.click("me@example.com", "recovery"))
            check("the reset link signs in and sets the new password",
                  status == 200 and wait(lambda: "Password changed" in page.message.text())
                  and fake.users["me@example.com"]["password"] == "brandnew1",
                  f"{status} {body} | {page.message.text()}")
            settle(page)
            page.sign_out()
            wait(lambda: not page.signin_box.isHidden())
            page.password.setText("brandnew1")
            page.sign_in()
            check("signing in with the new password works",
                  wait(lambda: page.signed_in) and settle(page) and page.password.text() == "")
            page.sign_out()
            wait(lambda: not page.signin_box.isHidden())

            # -- offline at start ----------------------------------------------
            settings.set_cloud_project("http://127.0.0.1:9", ANON_KEY)
            page.store = MemoryTokenStore()
            page.store.save("a-saved-refresh-token")
            page.reconnect()
            check("offline at start says so and keeps the sign-in",
                  wait(lambda: "Offline" in page.message.text())
                  and page.store.load() == "a-saved-refresh-token" and page.retry_timer.isActive(),
                  page.message.text())
            page.retry_timer.stop()
            settings.set_cloud_project(fake.url, ANON_KEY)

            win.dirty = False
            win.close()
            page.pool.waitForDone(5000)
    finally:
        settings.set_cloud_project("", "")
        settings.set("cloud/activeSeen", "")
        settings.set("cloud/refresh", "")
        settings.set("cloud/pendingEmail", "")
        fake.stop()

    print("\nALL PASS" if not FAILURES else f"\n{len(FAILURES)} FAILED: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
