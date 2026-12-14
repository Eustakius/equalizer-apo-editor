"""Cloud accounts and preset sync, against an in-memory fake Supabase.

Run with: python tests/test_cloud.py
"""

import os
import sys
import tempfile

os.environ.setdefault("APOEDITOR_DATA_DIR", tempfile.mkdtemp(prefix="apoeditor-test-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from apoeditor import sync
from apoeditor.cloud import Cloud, CloudError, MemoryTokenStore
from fake_supabase import ANON_KEY, FakeSupabase

FAILURES = []


def check(label, condition, detail=""):
    if not condition:
        FAILURES.append(label)
    status = "PASS" if condition else "FAIL"
    print(f"{status}  {label}" + (f"   {detail}" if detail else ""))


def raises(call, needle):
    try:
        call()
    except CloudError as error:
        return needle.lower() in str(error).lower(), str(error)
    return False, "no error"


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read().replace("\r\n", "\n")


def main():
    fake = FakeSupabase()
    try:
        store = MemoryTokenStore()
        cloud = Cloud(fake.url, ANON_KEY, store)

        # -- accounts ------------------------------------------------------
        message = cloud.sign_up("me@example.com", "secret123")
        check("sign up asks to confirm the email", "Click the link" in message, message)
        ok, text = raises(lambda: cloud.sign_in("me@example.com", "secret123"), "confirm your email")
        check("unconfirmed email cannot sign in, with a clear message", ok, text)
        fake.confirm("me@example.com")
        ok, text = raises(lambda: cloud.sign_in("me@example.com", "nope"), "wrong email or password")
        check("wrong password is reported plainly", ok, text)
        session = cloud.sign_in("me@example.com", "secret123")
        check("sign in works after confirming", cloud.signed_in and session.email == "me@example.com")
        check("only the refresh token is stored, never the password",
              store.value == session.refresh_token and "secret123" not in str(store.value))
        ok, text = raises(lambda: cloud.sign_up("me@example.com", "secret123"), "already has an account")
        check("duplicate sign up is explained", ok, text)

        resumed = Cloud(fake.url, ANON_KEY, store)
        check("a saved session resumes after restart", resumed.restore() and resumed.session.user_id == session.user_id)
        cloud = resumed

        fake.expire_access_tokens()
        check("an expired access token is refreshed transparently", cloud.list_presets() == [])

        # -- sync between two devices of one account -----------------------
        root = tempfile.mkdtemp()
        pc, laptop = os.path.join(root, "pc"), os.path.join(root, "laptop")
        index_pc, index_laptop = os.path.join(root, "pc.json"), os.path.join(root, "laptop.json")
        write(os.path.join(pc, "Warm.txt"), "Preamp: -2 dB\n")
        write(os.path.join(pc, "Voicings", "Cinematic.txt"), "Preamp: -3 dB\n")
        write(os.path.join(pc, "notes.ini"), "not a preset")
        report = sync.sync(cloud, pc, index_pc)
        check("first sync uploads presets, voicings included", sorted(report.uploaded) == ["Voicings/Cinematic", "Warm"],
              str(report))

        laptop_cloud = Cloud(fake.url, ANON_KEY, MemoryTokenStore())
        laptop_cloud.sign_in("me@example.com", "secret123")
        report = sync.sync(laptop_cloud, laptop, index_laptop)
        check("second device downloads them",
              sorted(report.downloaded) == ["Voicings/Cinematic", "Warm"]
              and read(os.path.join(laptop, "Voicings", "Cinematic.txt")) == "Preamp: -3 dB\n")
        check("non-preset files are never synced", not os.path.exists(os.path.join(laptop, "notes.ini")))
        check("a repeat sync has nothing to do", sync.sync(cloud, pc, index_pc).summary() == "everything was already in sync")

        write(os.path.join(pc, "Warm.txt"), "Preamp: -4 dB\n")
        check("an edit uploads", sync.sync(cloud, pc, index_pc).uploaded == ["Warm"])
        check("and arrives on the other device", sync.sync(laptop_cloud, laptop, index_laptop).downloaded == ["Warm"]
              and read(os.path.join(laptop, "Warm.txt")) == "Preamp: -4 dB\n")

        write(os.path.join(pc, "Warm.txt"), "Preamp: -5 dB\n")
        write(os.path.join(laptop, "Warm.txt"), "Preamp: -6 dB\n")
        sync.sync(cloud, pc, index_pc)
        report = sync.sync(laptop_cloud, laptop, index_laptop)
        copies = [n for n in os.listdir(laptop) if n.startswith("Warm (from ")]
        check("edits on both sides keep both", report.conflicts == ["Warm"] and len(copies) == 1
              and read(os.path.join(laptop, "Warm.txt")) == "Preamp: -6 dB\n"
              and read(os.path.join(laptop, copies[0])) == "Preamp: -5 dB\n", f"{report} {copies}")
        sync.sync(cloud, pc, index_pc)
        check("the conflict copy reaches the first device too", os.path.exists(os.path.join(pc, copies[0])))

        os.remove(os.path.join(pc, "Voicings", "Cinematic.txt"))
        check("a local delete becomes a cloud tombstone",
              sync.sync(cloud, pc, index_pc).deleted_remote == ["Voicings/Cinematic"])
        report = sync.sync(laptop_cloud, laptop, index_laptop)
        check("the other device moves it to the sync trash, not oblivion",
              report.deleted_local == ["Voicings/Cinematic"]
              and not os.path.exists(os.path.join(laptop, "Voicings", "Cinematic.txt")))

        cloud.upsert_preset("../escape", "Preamp: 0 dB\n")
        cloud.upsert_preset("Other/Folder", "Preamp: 0 dB\n")
        sync.sync(cloud, pc, index_pc)
        check("cloud names that would leave the folder are ignored",
              not os.path.exists(os.path.join(root, "escape.txt")) and not os.path.exists(os.path.join(pc, "Other")))

        # Sharing bumps updated_at without touching the text: not an edit.
        write(os.path.join(pc, "Shared.txt"), "Preamp: -1 dB\n")
        sync.sync(cloud, pc, index_pc)
        sync.sync(laptop_cloud, laptop, index_laptop)
        shared_row = next(r for r in cloud.list_presets() if r["name"] == "Shared")
        cloud.unpublish(cloud.publish(shared_row["id"]) and shared_row["id"])
        write(os.path.join(laptop, "Shared.txt"), "Preamp: -2 dB\n")
        report = sync.sync(laptop_cloud, laptop, index_laptop)
        check("an edit after sharing elsewhere uploads, no false conflict",
              report.uploaded == ["Shared"] and not report.conflicts, str(report))
        sync.sync(cloud, pc, index_pc)
        cloud.publish(next(r for r in cloud.list_presets() if r["name"] == "Shared")["id"])
        os.remove(os.path.join(pc, "Shared.txt"))
        report = sync.sync(cloud, pc, index_pc)
        check("deleting a shared preset deletes it, it does not come back",
              report.deleted_remote == ["Shared"] and not os.path.exists(os.path.join(pc, "Shared.txt")), str(report))

        # -- sharing --------------------------------------------------------
        row = next(r for r in cloud.list_presets() if r["name"] == "Warm")
        code = cloud.publish(row["id"])
        check("publishing returns an 8-character code", len(code) == 8 and code.isalnum(), code)
        stranger = Cloud(fake.url, ANON_KEY, MemoryTokenStore())
        shared = stranger.fetch_shared(code.lower()[:4] + "-" + code.lower()[4:])
        check("anyone can fetch it by code, signed out, case and dashes forgiven",
              shared["name"] == "Warm" and "Preamp" in shared["body"])
        cloud.unpublish(row["id"])
        ok, text = raises(lambda: stranger.fetch_shared(code), "no public preset")
        check("unpublishing stops the code working", ok, text)

        stranger.sign_up("other@example.com", "secret456")
        fake.confirm("other@example.com")
        stranger.sign_in("other@example.com", "secret456")
        check("another account cannot see private presets", stranger.list_presets() == [])

        # -- active preset ---------------------------------------------------
        check("no active preset at first", cloud.get_active() is None)
        cloud.set_active(row["id"])
        state = laptop_cloud.get_active()
        check("the active preset is visible from the other device",
              state["active_preset_id"] == row["id"] and state["updated_by"])

        cloud.sign_out()
        check("sign out forgets the session and the stored token", not cloud.signed_in and cloud.store.load() is None)

        # -- offline ----------------------------------------------------------
        kept = MemoryTokenStore()
        kept.save("a-saved-refresh-token")
        offline = Cloud("http://127.0.0.1:9", ANON_KEY, kept)  # nothing listens on port 9
        try:
            offline.restore()
            check("offline at start is reported as offline", False)
        except CloudError as error:
            check("offline at start is reported as offline", error.offline, str(error))
        check("offline at start keeps the saved sign-in", kept.load() == "a-saved-refresh-token")
        online = Cloud(fake.url, ANON_KEY, MemoryTokenStore())
        online.sign_in("me@example.com", "secret123")
        online.url = "http://127.0.0.1:9"
        fake.expire_access_tokens()
        try:
            online.list_presets()
        except CloudError as error:
            check("losing the network mid-session keeps the session",
                  error.offline and online.signed_in and online.store.load())
        online.url = fake.url
        check("and it carries on once the network is back", isinstance(online.list_presets(), list))
        fake.refresh.clear()
        try:
            online.refresh()
        except CloudError as error:
            check("a token the server rejects still signs out",
                  not error.offline and not online.signed_in and online.store.load() is None, str(error))

        from apoeditor.cloud import _message
        check("the built-in mailer's team-only refusal is explained",
              "custom SMTP" in _message(400, b'{"code":"email_address_not_authorized","msg":"Email address not authorized"}'))
        check("the hourly email limit is explained",
              "this hour" in _message(429, b'{"code":"over_email_send_rate_limit","msg":"email rate limit exceeded"}'))
    finally:
        fake.stop()

    print("\nALL PASS" if not FAILURES else f"\n{len(FAILURES)} FAILED: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
