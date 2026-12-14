"""Catches the link in Supabase's sign-up and password-reset emails.

The email link confirms the address on Supabase, then sends the browser to
`cloud.REDIRECT_URL` with the new session in the URL fragment
(`#access_token=...&refresh_token=...&type=signup`). Browsers never send the
fragment to a server, so this serves a small page whose script posts it back
here; the editor then signs in, or asks for a new password after a reset.

Guards, because any web page could try to post tokens to a local port:
- listens on 127.0.0.1 only, and only while the editor waits for a link;
- accepts posts only from its own page (Host and Origin must be this server);
- the editor accepts the tokens only for the email address it is waiting for,
  so a forged post cannot sign it in to someone else's account.
"""

from __future__ import annotations

import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>ApoEditor</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  :root { color-scheme: light dark; }
  body { font-family: "Segoe UI", system-ui, sans-serif; margin: 0; min-height: 100vh;
         display: grid; place-items: center; background: Canvas; color: CanvasText; }
  main { max-width: 440px; padding: 24px; }
  h1 { font-size: 22px; margin: 0 0 8px; }
  p { margin: 0; line-height: 1.5; opacity: .85; }
</style></head>
<body><main><h1 id="title">ApoEditor</h1><p id="text">One moment...</p></main>
<script>
  const params = location.hash.slice(1);
  history.replaceState(null, "", "/");
  const hash = new URLSearchParams(params);
  const show = (title, text) => {
    document.getElementById("title").textContent = title;
    document.getElementById("text").textContent = text;
  };
  if (hash.get("error")) {
    show("That link did not work", (hash.get("error_description") || hash.get("error")) +
         ". Ask for a new email in ApoEditor.");
  } else if (hash.get("access_token")) {
    fetch("/token", {method: "POST", headers: {"Content-Type": "text/plain"}, body: params})
      .then(r => r.json())
      .then(j => show(j.ok ? "Done" : "Not signed in", j.message))
      .catch(() => show("ApoEditor is not listening", "Open ApoEditor, then click the link again."));
  } else {
    show("ApoEditor", "Nothing to do here. Links from ApoEditor emails open this page.");
  }
</script></body></html>
"""


class LinkCatcher:
    """`on_tokens(params) -> (ok, message)` runs on the server thread."""

    def __init__(self, port: int, on_tokens) -> None:
        self.port = port
        self.on_tokens = on_tokens
        self.server = ThreadingHTTPServer(("127.0.0.1", port), _handler(self))  # OSError if taken
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def origins(self) -> set[str]:
        return {f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}"}

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def _handler(catcher: LinkCatcher):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass  # the request line can carry tokens: never log it

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, ok: bool, message: str) -> None:
            self._send(status, json.dumps({"ok": ok, "message": message}).encode(), "application/json")

        def _own_host(self) -> bool:
            # Refuses DNS-rebinding: another site's name pointed at 127.0.0.1.
            return f"http://{self.headers.get('Host', '')}" in catcher.origins

        def do_GET(self) -> None:  # noqa: N802
            if not self._own_host():
                return self._send(403, b"forbidden", "text/plain")
            self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")

        def do_POST(self) -> None:  # noqa: N802
            if (self.path != "/token" or not self._own_host()
                    or self.headers.get("Origin") not in catcher.origins):
                return self._json(403, False, "Refused.")
            length = min(int(self.headers.get("Content-Length") or 0), 16384)
            params = dict(urllib.parse.parse_qsl(self.rfile.read(length).decode("utf-8", "replace")))
            if not params.get("access_token") or not params.get("refresh_token"):
                return self._json(400, False, "The link had no sign-in in it.")
            try:
                ok, message = catcher.on_tokens(params)
            except Exception as error:  # reported on the page, never fatal
                ok, message = False, str(error) or "Something went wrong."
            self._json(200 if ok else 409, ok, message)

    return Handler
