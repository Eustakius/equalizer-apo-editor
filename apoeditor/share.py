"""Share the current preset with a phone on the same network.

A small read-only HTTP server the user starts by hand. It binds to the LAN
address only, every URL carries a random token, it serves three fixed
documents and nothing else, and it stops by itself after a while.

    GET /<token>/preset.txt   Equalizer APO text
    GET /<token>/wavelet.txt  one GraphicEQ line for Wavelet
    GET /<token>/meta.json    {"name": ..., "app_version": ...}

Anything else, including a wrong token, is a 404.
"""

from __future__ import annotations

import json
import secrets
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__

#: Minutes the server stays up unless stopped earlier.
DEFAULT_LIFETIME = 10 * 60

_TYPES = {
    "preset.txt": "text/plain; charset=utf-8",
    "wavelet.txt": "text/plain; charset=utf-8",
    "meta.json": "application/json; charset=utf-8",
}


def lan_address() -> str:
    """The address other devices on the network reach this PC at.

    Connecting a UDP socket sends nothing; it only asks the OS which local
    interface routes outwards. Falls back to loopback when offline.
    """
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("10.255.255.255", 1))
        return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        probe.close()


class ShareServer:
    def __init__(self, lifetime: float = DEFAULT_LIFETIME, host: str | None = None) -> None:
        self.lifetime = lifetime
        self.host = host
        self.token = secrets.token_urlsafe(12)
        self._documents: dict[str, bytes] = {}
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self._timer: threading.Timer | None = None
        self.on_stopped = None

    # -- content ---------------------------------------------------------
    def update(self, name: str, preset_text: str, wavelet_text: str) -> None:
        """Replace what is served; called from the UI thread on every edit."""
        meta = json.dumps({"name": name, "app_version": __version__})
        with self._lock:
            self._documents = {
                "preset.txt": preset_text.encode("utf-8"),
                "wavelet.txt": wavelet_text.encode("utf-8"),
                "meta.json": meta.encode("utf-8"),
            }

    def document(self, path: str) -> tuple[bytes, str] | None:
        parts = path.split("?", 1)[0].strip("/").split("/")
        if len(parts) != 2 or not secrets.compare_digest(parts[0], self.token):
            return None
        with self._lock:
            body = self._documents.get(parts[1])
        return (body, _TYPES[parts[1]]) if body is not None else None

    # -- lifecycle -------------------------------------------------------
    @property
    def running(self) -> bool:
        return self._server is not None

    @property
    def url(self) -> str:
        if self._server is None:
            return ""
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/{self.token}/"

    def start(self, port: int = 0) -> str:
        if self._server is not None:
            return self.url
        handler = _make_handler(self)
        self._server = ThreadingHTTPServer((self.host or lan_address(), port), handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self._timer = threading.Timer(self.lifetime, self.stop)
        self._timer.daemon = True
        self._timer.start()
        return self.url

    def stop(self) -> None:
        server, self._server = self._server, None
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if server is not None:
            server.shutdown()
            server.server_close()
            if self.on_stopped is not None:
                self.on_stopped()


def _make_handler(share: ShareServer):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ApoEditorShare"
        sys_version = ""

        def do_GET(self) -> None:  # noqa: N802
            found = share.document(self.path)
            if found is None:
                self.send_error(404)
                return
            body, content_type = found
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_HEAD(self) -> None:  # noqa: N802
            self.send_error(405)

        do_POST = do_PUT = do_DELETE = do_HEAD

        def log_message(self, format, *args) -> None:  # noqa: A002
            pass

    return Handler


def qr_matrix(text: str) -> list[list[bool]] | None:
    """QR modules for `text`, or None when the optional qrcode package is absent."""
    try:
        import qrcode
    except ImportError:
        return None
    code = qrcode.QRCode(border=2)
    code.add_data(text)
    code.make(fit=True)
    return code.get_matrix()
