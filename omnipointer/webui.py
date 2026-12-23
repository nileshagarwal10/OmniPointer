"""Local web UI for arranging screens (drag & drop) and managing the group."""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import mimetypes
import socketserver
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from . import files as F

log = logging.getLogger("omnipointer.ui")

WEB_DIR = Path(__file__).with_name("web")
_PAGE = WEB_DIR / "index.html"
_STATIC = {"/": _PAGE, "/index.html": _PAGE, "/app.js": WEB_DIR / "app.js", "/style.css": WEB_DIR / "style.css",
           "/icon.png": Path(__file__).with_name("assets") / "icon-64.png"}


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        # HTTPServer looks up its address's name here (socket.getfqdn), which can take half a minute on a Mac;
        # nothing uses that name.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class WebUI:
    def __init__(self, hub, bind: str, port: int):
        self.hub = hub
        self.bind = bind
        self.port = port
        self.httpd = None
        self.thread = None

    def start(self):
        hub = self.hub

        def call(fn, *args):
            async def run():
                return fn(*args)
            return asyncio.run_coroutine_threadsafe(run(), hub.loop).result(5)

        class Handler(BaseHTTPRequestHandler):
            server_version = "OmniPointer"
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):
                log.debug(fmt, *args)

            def _json(self, code, obj):
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def _authorized(self):
                token = self.headers.get("X-OMP-Token", "")
                return hmac.compare_digest(token, hub.ui_token)

            def _length(self):
                try:
                    return int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    return -1

            def _drain(self, n):
                """Reads and drops n bytes of request body nobody wants, before an error reply: a connection
                closed with unread data is reset, and the browser loses the reply ("Failed to fetch")."""
                if not 0 <= n <= F.SEND_MAX:
                    self.close_connection = True   # not worth reading
                    return
                while n > 0:
                    chunk = self.rfile.read(min(n, 1 << 20))
                    if not chunk:
                        self.close_connection = True
                        return
                    n -= len(chunk)

            def do_GET(self):
                path, _, query = self.path.partition("?")
                if path in _STATIC:
                    data = _STATIC[path].read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", mimetypes.guess_type(_STATIC[path].name)[0] or "text/plain")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                elif path == "/api/state":
                    if not self._authorized():
                        return self._json(401, {"error": "missing or invalid token"})
                    self._json(200, call(hub.ui_state, "snaps=1" in query.split("&")))
                elif path == "/api/snap":
                    if not self._authorized():
                        return self._json(401, {"error": "missing or invalid token"})
                    q = parse_qs(query)
                    try:
                        found = call(hub.ui_snapshot, q.get("d", [""])[0], int(q.get("i", ["0"])[0]))
                    except ValueError:
                        found = None
                    if not found:
                        return self._json(404, {"error": "no preview"})
                    mime, data = found
                    self.send_response(200)
                    self.send_header("Content-Type", mime)
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(data)
                else:
                    self._json(404, {"error": "not found"})

            def do_POST(self):
                if not self._authorized():
                    self._drain(self._length())
                    return self._json(401, {"error": "missing or invalid token"})
                path, _, query = self.path.partition("?")
                if path == "/api/upload":
                    return self._upload(parse_qs(query))
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                    body = json.loads(self.rfile.read(min(n, 1 << 20)) or b"{}")
                except ValueError:
                    return self._json(400, {"error": "bad json"})
                try:
                    if path == "/api/layout":
                        call(hub.ui_set_layout, body.get("devices", []))
                    elif path == "/api/controller":
                        call(hub.ui_set_controller, body.get("id"))
                    elif path == "/api/settings":
                        call(hub.ui_settings, body.get("id"), body)
                    elif path == "/api/identify":
                        call(hub.ui_identify, body.get("id"))
                    elif path == "/api/forget":
                        call(hub.ui_forget, body.get("id"))
                    elif path == "/api/disconnect":
                        call(hub.ui_disconnect, body.get("id"))
                    elif path == "/api/keys":
                        call(hub.ui_keys, body.get("id"))
                    elif path == "/api/send":
                        call(hub.ui_send, body.get("id"), body.get("batch"))
                    elif path == "/api/options":
                        call(hub.ui_options, body)
                    else:
                        return self._json(404, {"error": "not found"})
                except (ValueError, OSError) as e:
                    return self._json(400, {"error": str(e)})
                self._json(200, call(hub.ui_state))

            def _upload(self, q):
                """One file dropped on a device in the layout page: the raw body, saved until /api/send."""
                n = self._length() if "Content-Length" in self.headers else -1
                try:
                    if not 0 <= n <= F.SEND_MAX:
                        raise ValueError(f"files of up to {F.SEND_MAX // 2 ** 30} GB can be sent")
                    dest = hub.upload_path(q.get("b", [""])[0], q.get("name", [""])[0])
                except (ValueError, OSError) as e:
                    self._drain(n)
                    return self._json(400, {"error": str(e)})
                left = n
                failed = False
                try:
                    with open(dest, "wb") as f:
                        while left:
                            chunk = self.rfile.read(min(left, 1 << 20))
                            if not chunk:
                                break
                            left -= len(chunk)
                            f.write(chunk)
                except OSError as e:
                    log.warning("upload failed: %s", e)
                    failed = True
                    self._drain(left)
                if failed or left:
                    try:
                        dest.unlink(missing_ok=True)
                    except OSError:
                        pass
                    self.close_connection = True
                    return self._json(400, {"error": "the upload didn't finish"})
                self._json(200, {"ok": True})

        self.httpd = _Server((self.bind, self.port), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="omp-ui", daemon=True)
        self.thread.start()

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
