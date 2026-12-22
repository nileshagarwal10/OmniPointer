"""Local web UI for arranging screens (drag & drop) and managing the group."""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import mimetypes
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

log = logging.getLogger("omnipointer.ui")

WEB_DIR = Path(__file__).with_name("web")
_STATIC = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/style.css": "style.css"}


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

            def do_GET(self):
                path, _, query = self.path.partition("?")
                if path in _STATIC:
                    data = (WEB_DIR / _STATIC[path]).read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", mimetypes.guess_type(_STATIC[path])[0] or "text/plain")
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
                    return self._json(401, {"error": "missing or invalid token"})
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                    body = json.loads(self.rfile.read(min(n, 1 << 20)) or b"{}")
                except ValueError:
                    return self._json(400, {"error": "bad json"})
                path = self.path.split("?", 1)[0]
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
                    else:
                        return self._json(404, {"error": "not found"})
                except ValueError as e:
                    return self._json(400, {"error": str(e)})
                self._json(200, call(hub.ui_state))

        self.httpd = ThreadingHTTPServer((self.bind, self.port), Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="omp-ui", daemon=True)
        self.thread.start()

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
