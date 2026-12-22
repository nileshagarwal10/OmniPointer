"""Device-side message handling shared by the hub's own device and every joined device."""
from __future__ import annotations

import base64
import logging

from . import overlay
from . import snapshot as snap

log = logging.getLogger("omnipointer.agent")


class Agent:
    def __init__(self, backend, loop, emit, identify=overlay.show):
        self.backend = backend
        self.loop = loop
        self.emit = emit          # emit(msg): deliver a captured event to the router
        self.identify = identify
        self.capturing = False
        self._snapping = False
        self._snap_warned = False
        self._closed = False

    def handle(self, msg: dict) -> None:
        t = msg.get("t")
        b = self.backend
        try:
            if t == "pos":
                b.move_to(int(msg["x"]), int(msg["y"]))
            elif t == "btn":
                b.button(msg["b"], bool(msg["down"]))
            elif t == "key":
                b.key(msg["k"], bool(msg["down"]))
            elif t == "wheel":
                b.scroll(float(msg.get("dx", 0)), float(msg.get("dy", 0)))
            elif t == "leave":
                b.release_all()
            elif t == "grab":
                b.set_grab(bool(msg.get("on")), msg.get("warp"))
            elif t == "capture":
                self._set_capture(bool(msg.get("on")))
            elif t == "identify":
                self.identify(msg.get("label", "OmniPointer"))
            elif t == "snap":
                self._snapshot(int(msg.get("w") or snap.WIDTH))
        except Exception:
            log.exception("failed to handle %s", t)

    def _snapshot(self, max_w):
        """Capture screen previews off the event loop and send one message per screen."""
        if self._snapping:
            return
        self._snapping = True
        fut = self.loop.run_in_executor(None, self._capture, max(16, min(max_w, 640)))
        fut.add_done_callback(self._snapshot_done)

    def _capture(self, max_w):
        try:
            return self.backend.snapshot(max_w)
        except Exception as e:
            if not self._snap_warned:
                self._snap_warned = True
                log.warning("screen previews aren't available on this device: %r", e)
            return []

    def _snapshot_done(self, fut):
        self._snapping = False
        if self._closed or fut.cancelled() or fut.exception():
            return
        images = fut.result()
        for i, data in enumerate(images):
            if len(data) <= snap.MAX_BYTES:
                self.emit({"t": "snapshot", "i": i, "n": len(images), "type": "image/png",
                           "image": base64.b64encode(data).decode()})

    def _set_capture(self, on: bool):
        if on == self.capturing:
            return
        if on:
            self.backend.start_capture(self._from_backend)
            self.capturing = True
        else:
            self.capturing = False
            self.backend.set_grab(False)
            self.backend.stop_capture()

    def _from_backend(self, ev):
        # Called on the backend's hook thread; shortcuts are already recognised there.
        self.loop.call_soon_threadsafe(self._dispatch, ev)

    def _dispatch(self, ev):
        if self.capturing:
            self.emit(ev)

    def shutdown(self):
        self._closed = True
        try:
            self._set_capture(False)
        finally:
            try:
                self.backend.release_all()
            except Exception:
                log.exception("release_all")
