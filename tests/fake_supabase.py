"""A minimal in-memory stand-in for Supabase Auth + PostgREST, for offline tests.

Implements only what apoeditor/cloud.py uses, with the same rules the real
schema enforces: users read their own rows plus public ones, write only their
own, share codes are unique, unconfirmed emails cannot sign in, and expired
access tokens get a 401 so the client's refresh path runs.
"""

from __future__ import annotations

import itertools
import json
import secrets
import threading
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ANON_KEY = "anon-test-key"


class FakeSupabase:
    def __init__(self, autoconfirm: bool = False) -> None:
        self.autoconfirm = autoconfirm
        self.users: dict[str, dict] = {}        # email -> {id, password, confirmed}
        self.access: dict[str, str] = {}        # access token -> user id
        self.refresh: dict[str, str] = {}       # refresh token -> user id
        self.presets: list[dict] = []
        self.device_state: dict[str, dict] = {}
        #: redirect_to of the last sign-up / recover call.
        self.last_redirect: str | None = None
        self._clock = itertools.count(1)
        self._lock = threading.Lock()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(self))
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    # test helpers -----------------------------------------------------------
    def confirm(self, email: str) -> None:
        self.users[email]["confirmed"] = True

    def click(self, email: str, kind: str = "signup") -> dict:
        """What the email link hands the browser: confirms and returns a session."""
        user = self.users[email]
        user["confirmed"] = True
        return dict(self.tokens(user["id"], email), type=kind)

    def expire_access_tokens(self) -> None:
        self.access.clear()

    def now(self) -> str:
        return f"2026-12-10T00:00:00.{next(self._clock):06d}+00:00"

    def tokens(self, user_id: str, email: str) -> dict:
        access, refresh = secrets.token_hex(8), secrets.token_hex(8)
        self.access[access] = user_id
        self.refresh[refresh] = user_id
        return {"access_token": access, "token_type": "bearer", "expires_in": 3600,
                "refresh_token": refresh, "user": {"id": user_id, "email": email}}


def _handler(fake: FakeSupabase):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        # plumbing -------------------------------------------------------------
        def _send(self, status: int, payload=None) -> None:
            body = b"" if payload is None else json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            length = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(length)) if length else None

        def _who(self):
            """('anon', None), ('user', id), or None for a bad/expired token."""
            if self.headers.get("apikey") != ANON_KEY:
                return None
            token = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
            if not token:
                return ("anon", None)
            if token in fake.access:
                return ("user", fake.access[token])
            return None

        def _route(self):
            parsed = urllib.parse.urlparse(self.path)
            return parsed.path, dict(urllib.parse.parse_qsl(parsed.query))

        # auth --------------------------------------------------------------
        def do_POST(self) -> None:  # noqa: N802
            path, query = self._route()
            body = self._body()
            with fake._lock:
                if path in ("/auth/v1/signup", "/auth/v1/recover"):
                    fake.last_redirect = query.get("redirect_to")
                if path == "/auth/v1/signup":
                    email, password = body["email"], body["password"]
                    if email in fake.users:
                        return self._send(400, {"msg": "User already registered"})
                    if len(password) < 6:
                        return self._send(422, {"msg": "Password should be at least 6 characters."})
                    user_id = str(uuid.uuid4())
                    fake.users[email] = {"id": user_id, "password": password, "confirmed": fake.autoconfirm}
                    if fake.autoconfirm:
                        return self._send(200, fake.tokens(user_id, email))
                    return self._send(200, {"id": user_id, "email": email})
                if path == "/auth/v1/token":
                    if query.get("grant_type") == "password":
                        user = fake.users.get(body.get("email"))
                        if not user or user["password"] != body.get("password"):
                            return self._send(400, {"error": "invalid_grant", "error_description": "Invalid login credentials"})
                        if not user["confirmed"]:
                            return self._send(400, {"error": "invalid_grant", "error_description": "Email not confirmed"})
                        return self._send(200, fake.tokens(user["id"], body["email"]))
                    if query.get("grant_type") == "refresh_token":
                        user_id = fake.refresh.pop(body.get("refresh_token"), None)  # rotated
                        if user_id is None:
                            return self._send(400, {"error": "invalid_grant", "error_description": "Invalid Refresh Token"})
                        email = next(e for e, u in fake.users.items() if u["id"] == user_id)
                        return self._send(200, fake.tokens(user_id, email))
                if path == "/auth/v1/recover":
                    return self._send(200, {})
                if path == "/auth/v1/logout":
                    return self._send(204)
                if path.startswith("/rest/v1/"):
                    return self._rest("POST", path, query, body)
            self._send(404, {"message": "not found"})

        def _user_id(self):
            token = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
            return fake.access.get(token)

        def do_GET(self) -> None:  # noqa: N802
            path, query = self._route()
            with fake._lock:
                if path == "/auth/v1/user":
                    user_id = self._user_id()
                    if user_id is None:
                        return self._send(401, {"msg": "invalid JWT"})
                    email = next(e for e, u in fake.users.items() if u["id"] == user_id)
                    return self._send(200, {"id": user_id, "email": email})
                self._rest("GET", path, query, None)

        def do_PUT(self) -> None:  # noqa: N802
            path, _query = self._route()
            body = self._body()
            with fake._lock:
                user_id = self._user_id()
                if path != "/auth/v1/user" or user_id is None:
                    return self._send(401, {"msg": "invalid JWT"})
                user = next(u for u in fake.users.values() if u["id"] == user_id)
                if body.get("password") == user["password"]:
                    return self._send(422, {"msg": "New password should be different from the old password."})
                user["password"] = body["password"]
                return self._send(200, {"id": user_id})

        def do_PATCH(self) -> None:  # noqa: N802
            path, query = self._route()
            body = self._body()
            with fake._lock:
                self._rest("PATCH", path, query, body)

        # PostgREST ------------------------------------------------------------
        def _rest(self, method, path, query, body) -> None:
            who = self._who()
            if who is None:
                return self._send(401, {"message": "JWT expired"})
            role, uid = who
            table = path.removeprefix("/rest/v1/")
            filters = {k: v.removeprefix("eq.") for k, v in query.items() if v.startswith("eq.")}

            if table == "presets":
                visible = [r for r in fake.presets
                           if (role == "user" and r["user_id"] == uid) or (r["is_public"] and not r["deleted"])]
                if method == "GET":
                    rows = [r for r in visible if all(str(r.get(k)).lower() == v.lower() for k, v in filters.items())]
                    return self._send(200, sorted(rows, key=lambda r: r["name"]))
                if role != "user":
                    return self._send(401, {"message": "permission denied"})
                if method == "POST":
                    out = []
                    for item in body:
                        if item.get("user_id") != uid:
                            return self._send(403, {"message": "new row violates row-level security policy"})
                        row = next((r for r in fake.presets if r["user_id"] == uid and r["name"] == item["name"]), None)
                        if row is None:
                            row = {"id": str(uuid.uuid4()), "user_id": uid, "is_public": False, "share_code": None,
                                   "deleted": False, "device_hint": None}
                            fake.presets.append(row)
                        row.update(item)
                        row["updated_at"] = fake.now()
                        out.append(dict(row))
                    return self._send(201, out)
                if method == "PATCH":
                    rows = [r for r in fake.presets if r["user_id"] == uid and r["id"] == filters.get("id")]
                    code = body.get("share_code")
                    if code and any(r["share_code"] == code for r in fake.presets):
                        return self._send(409, {"message": "duplicate key value violates unique constraint"})
                    for r in rows:
                        r.update(body)
                        r["updated_at"] = fake.now()
                    return self._send(200, [dict(r) for r in rows])

            if table == "device_state":
                if role != "user":
                    return self._send(401, {"message": "permission denied"})
                if method == "GET":
                    row = fake.device_state.get(uid)
                    return self._send(200, [dict(row)] if row else [])
                if method == "POST":
                    item = body[0]
                    if item.get("user_id") != uid:
                        return self._send(403, {"message": "new row violates row-level security policy"})
                    row = fake.device_state.setdefault(uid, {"user_id": uid})
                    row.update(item)
                    row["updated_at"] = fake.now()
                    return self._send(201, [dict(row)])
            self._send(404, {"message": f"unknown table {table}"})

    return Handler
