"""Account and preset storage on Supabase, over its REST APIs.

No SDK: Supabase Auth (`/auth/v1`) and PostgREST (`/rest/v1`) are plain HTTPS
and JSON, so `urllib` keeps the build free of extra dependencies. The schema
and its row-level security live in `cloud/schema.sql`; the app only ever holds
the project's public anon key and the signed-in user's own tokens.

Passwords are never stored. The refresh token is kept encrypted for the
current Windows user with DPAPI, so a signed-in session survives restarts.
"""

from __future__ import annotations

import base64
import json
import secrets
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from . import __version__

#: The project builds talk to when Preferences leave the fields empty. The anon
#: key is public by design: row-level security in cloud/schema.sql guards data.
DEFAULT_URL = "https://fxjnwzvetvacgqyoomoy.supabase.co"
DEFAULT_ANON_KEY = "sb_publishable_XH7pw5yf1TNf5dsU4Nhm3A_0f1kZm62"

#: Where email links send the browser: ApoEditor's own link catcher
#: (`linkcatcher.py`). Must be in the project's Auth redirect allow list.
REDIRECT_PORT = 47615
REDIRECT_URL = f"http://127.0.0.1:{REDIRECT_PORT}/"

TIMEOUT = 15
SHARE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I


class CloudError(Exception):
    """A failure worth showing to the user as-is.

    `offline` marks failures that say nothing about the account (no network,
    server down or paused): a saved sign-in must survive those.
    """

    def __init__(self, message: str, offline: bool = False) -> None:
        super().__init__(message)
        self.offline = offline


@dataclass
class Session:
    access_token: str
    refresh_token: str
    expires_at: float
    user_id: str
    email: str


def device_name() -> str:
    return socket.gethostname() or "this PC"


# ---------------------------------------------------------------------------
# Token storage
# ---------------------------------------------------------------------------
class MemoryTokenStore:
    def __init__(self) -> None:
        self.value: str | None = None

    def load(self) -> str | None:
        return self.value

    def save(self, token: str | None) -> None:
        self.value = token


class DpapiTokenStore:
    """Refresh token in QSettings, encrypted for this Windows user (DPAPI)."""

    KEY = "cloud/refresh"

    def load(self) -> str | None:
        from . import settings

        stored = settings.get(self.KEY)
        if not stored:
            return None
        try:
            return _dpapi(base64.b64decode(str(stored)), protect=False).decode("utf-8")
        except (OSError, ValueError):
            return None

    def save(self, token: str | None) -> None:
        from . import settings

        if token is None:
            settings.set(self.KEY, "")
            return
        settings.set(self.KEY, base64.b64encode(_dpapi(token.encode("utf-8"), protect=True)).decode("ascii"))


def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buffer = ctypes.create_string_buffer(data, len(data))
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    result = Blob()
    crypt32 = ctypes.windll.crypt32
    call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = call(ctypes.byref(source), None, None, None, None, 0x1, ctypes.byref(result))  # UI_FORBIDDEN
    if not ok:
        raise OSError("DPAPI failed")
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(result.pbData)


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------
class Cloud:
    def __init__(self, url: str, anon_key: str, store=None) -> None:
        self.url = url.rstrip("/")
        self.anon_key = anon_key
        self.store = store if store is not None else MemoryTokenStore()
        self.session: Session | None = None

    @property
    def configured(self) -> bool:
        return bool(self.url and self.anon_key)

    @property
    def signed_in(self) -> bool:
        return self.session is not None

    # -- HTTP --------------------------------------------------------------
    def _request(self, method: str, path: str, body=None, auth: bool = True,
                 headers: dict | None = None, retry: bool = True):
        if not self.configured:
            raise CloudError("Cloud sync is not set up: add the project URL and anon key in Preferences.")
        # Signed out, only the apikey header is sent: publishable keys
        # (sb_publishable_...) are not JWTs and do not belong in Authorization.
        user = {"Authorization": f"Bearer {self.session.access_token}"} if (auth and self.session) else {}
        request = urllib.request.Request(
            self.url + path,
            data=None if body is None else json.dumps(body).encode("utf-8"),
            method=method,
            headers={
                "apikey": self.anon_key,
                **user,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": f"ApoEditor/{__version__}",
                **(headers or {}),
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                raw = response.read()
        except urllib.error.HTTPError as error:
            raw = error.read()
            if error.code == 401 and auth and retry and self.session is not None:
                self.refresh()
                return self._request(method, path, body, auth, headers, retry=False)
            raise CloudError(_message(error.code, raw), offline=error.code >= 500) from None
        except (urllib.error.URLError, OSError) as error:
            raise CloudError(f"Cannot reach the sync server ({getattr(error, 'reason', error)}). "
                             "Check your internet connection.", offline=True) from None
        return json.loads(raw) if raw.strip() else None

    def _rest(self, method: str, table_query: str, body=None, prefer: str | None = None, auth: bool = True):
        headers = {"Prefer": prefer} if prefer else None
        return self._request(method, "/rest/v1/" + table_query, body, auth=auth, headers=headers)

    # -- auth --------------------------------------------------------------
    def sign_up(self, email: str, password: str, redirect_to: str | None = None) -> str:
        """Creates the account; returns what to tell the user next."""
        result = self._request("POST", "/auth/v1/signup" + _redirect(redirect_to),
                               {"email": email, "password": password}, auth=False)
        if isinstance(result, dict) and result.get("access_token"):
            self._adopt(result)
            return "Account created and signed in."
        return (f"Account created. Click the link in the email sent to {email} on this PC "
                "while ApoEditor is open: it signs you in here.")

    def sign_in(self, email: str, password: str) -> Session:
        result = self._request("POST", "/auth/v1/token?grant_type=password",
                               {"email": email, "password": password}, auth=False)
        return self._adopt(result)

    def refresh(self) -> Session:
        token = self.session.refresh_token if self.session else self.store.load()
        if not token:
            raise CloudError("Signed out: sign in again.")
        try:
            result = self._request("POST", "/auth/v1/token?grant_type=refresh_token",
                                   {"refresh_token": token}, auth=False)
        except CloudError as error:
            if error.offline:
                raise  # the token may be fine: keep it for when the server is back
            self.session = None
            self.store.save(None)
            raise CloudError("Your sign-in expired: sign in again.") from None
        return self._adopt(result)

    def restore(self) -> bool:
        """Resume the saved session, if any. False when signed out.

        Raises an offline CloudError when the server cannot be reached; the
        saved sign-in is kept so a later call can resume it.
        """
        if not self.configured or not self.store.load():
            return False
        try:
            self.refresh()
        except CloudError as error:
            if error.offline:
                raise
            return False
        return True

    def sign_out(self) -> None:
        if self.session is not None:
            try:
                self._request("POST", "/auth/v1/logout", {}, retry=False)
            except CloudError:
                pass  # signing out locally is what matters
        self.session = None
        self.store.save(None)

    def reset_password(self, email: str, redirect_to: str | None = None) -> str:
        self._request("POST", "/auth/v1/recover" + _redirect(redirect_to), {"email": email}, auth=False)
        return (f"If {email} has an account, a reset email is on its way. Click its link on this PC "
                "while ApoEditor is open, then choose a new password.")

    def user_for(self, access_token: str) -> dict:
        """The account an access token belongs to. Changes no state, so any thread may call it."""
        request = urllib.request.Request(self.url + "/auth/v1/user", headers={
            "apikey": self.anon_key, "Authorization": f"Bearer {access_token}",
            "Accept": "application/json", "User-Agent": f"ApoEditor/{__version__}",
        })
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            raise CloudError(_message(error.code, error.read())) from None
        except (urllib.error.URLError, OSError) as error:
            raise CloudError(f"Cannot reach the sync server ({getattr(error, 'reason', error)}).") from None

    def adopt_link(self, access_token: str, refresh_token: str, expires_in, user: dict) -> Session:
        """Sign in with the tokens an email link delivered (see linkcatcher.py)."""
        return self._adopt({"access_token": access_token, "refresh_token": refresh_token,
                            "expires_in": expires_in or 3600, "user": user})

    def set_password(self, password: str) -> None:
        self._request("PUT", "/auth/v1/user", {"password": password})

    def _adopt(self, result: dict) -> Session:
        user = result.get("user") or {}
        self.session = Session(
            access_token=result["access_token"],
            refresh_token=result["refresh_token"],
            expires_at=time.time() + float(result.get("expires_in", 3600)),
            user_id=user.get("id", ""),
            email=user.get("email", ""),
        )
        self.store.save(self.session.refresh_token)
        return self.session

    def _uid(self) -> str:
        if self.session is None:
            raise CloudError("Sign in first.")
        return self.session.user_id

    # -- presets -----------------------------------------------------------
    def list_presets(self) -> list[dict]:
        """Every preset of this user, tombstones included (sync needs them)."""
        query = urllib.parse.urlencode({
            "select": "id,name,body,device_hint,is_public,share_code,deleted,updated_at",
            "user_id": f"eq.{self._uid()}",
            "order": "name.asc",
        })
        return self._rest("GET", f"presets?{query}") or []

    def upsert_preset(self, name: str, body: str, deleted: bool = False) -> dict:
        rows = self._rest(
            "POST", "presets?on_conflict=user_id,name",
            [{"user_id": self._uid(), "name": name, "body": body, "device_hint": device_name(), "deleted": deleted}],
            prefer="resolution=merge-duplicates,return=representation",
        )
        return rows[0]

    def update_preset(self, preset_id: str, **fields) -> dict:
        rows = self._rest("PATCH", f"presets?id=eq.{preset_id}", fields, prefer="return=representation")
        if not rows:
            raise CloudError("That preset no longer exists in your account.")
        return rows[0]

    def delete_preset(self, preset_id: str) -> dict:
        """Soft delete, so other devices learn about it on their next sync."""
        return self.update_preset(preset_id, deleted=True, is_public=False, share_code=None)

    def publish(self, preset_id: str) -> str:
        for _attempt in range(5):
            code = "".join(secrets.choice(SHARE_ALPHABET) for _ in range(8))
            try:
                self.update_preset(preset_id, is_public=True, share_code=code)
                return code
            except CloudError as error:
                if "duplicate" not in str(error).lower():
                    raise
        raise CloudError("Could not create a share code; try again.")

    def unpublish(self, preset_id: str) -> None:
        self.update_preset(preset_id, is_public=False, share_code=None)

    def fetch_shared(self, code: str) -> dict:
        """A public preset by its share code; works signed out too."""
        code = "".join(ch for ch in code.upper() if ch.isalnum())
        query = urllib.parse.urlencode({
            "select": "name,body,device_hint", "share_code": f"eq.{code}", "is_public": "eq.true",
        })
        rows = self._rest("GET", f"presets?{query}", auth=self.session is not None)
        if not rows:
            raise CloudError(f"No public preset has the code {code}.")
        return rows[0]

    # -- active preset -------------------------------------------------------
    def get_active(self) -> dict | None:
        query = urllib.parse.urlencode({"select": "active_preset_id,updated_by,updated_at", "user_id": f"eq.{self._uid()}"})
        rows = self._rest("GET", f"device_state?{query}")
        return rows[0] if rows else None

    def set_active(self, preset_id: str | None) -> dict:
        rows = self._rest(
            "POST", "device_state?on_conflict=user_id",
            [{"user_id": self._uid(), "active_preset_id": preset_id, "updated_by": device_name()}],
            prefer="resolution=merge-duplicates,return=representation",
        )
        return rows[0]


def _redirect(url: str | None) -> str:
    return "?" + urllib.parse.urlencode({"redirect_to": url}) if url else ""


def _message(status: int, raw: bytes) -> str:
    """Supabase's error body, turned into something a user can act on."""
    try:
        data = json.loads(raw)
    except ValueError:
        data = {}
    text = ""
    if isinstance(data, dict):
        text = data.get("msg") or data.get("error_description") or data.get("message") or data.get("error") or ""
    lowered = text.lower()
    if "email not confirmed" in lowered:
        return "Confirm your email first: open the link in the confirmation email, then sign in."
    if "invalid login" in lowered or "invalid_grant" in lowered:
        return "Wrong email or password."
    if "already registered" in lowered:
        return "That email already has an account: sign in instead."
    if "not authorized" in lowered and "email" in lowered:
        # Supabase's built-in mailer only sends to the project team's addresses.
        return ("The sync server cannot send a confirmation email to that address yet. "
                "Ask the server owner to set up email sending (custom SMTP).")
    if "same as the old" in lowered or "should be different" in lowered:
        return "Choose a password different from the old one."
    if "email rate limit" in lowered:
        return "The sync server has sent all the emails it may this hour: try again later."
    if "password" in lowered and ("weak" in lowered or "least" in lowered):
        return text
    if status == 429:
        return "Too many attempts: wait a minute and try again."
    if "duplicate" in lowered or status == 409:
        return f"Conflict: {text or 'duplicate'}"
    return text or f"Sync server error (HTTP {status})."
