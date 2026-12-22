"""Device-side message handling shared by the hub's own device and every joined device."""
from __future__ import annotations

import logging

from . import overlay

log = logging.getLogger("omnipointer.agent")

_HOTKEY_MODS = ({"ctrl_l", "ctrl_r"}, {"alt_l", "alt_r"}, {"shift_l", "shift_r"})
HOTKEY_RETURN = "q"  # Ctrl+Alt+Shift+Q: bring the pointer back to the controller


class Agent:
    def __init__(self, backend, loop, emit, identify=overlay.show):
        self.backend = backend
        self.loop = loop
        self.emit = emit          # emit(msg): deliver a captured event to the router
        self.identify = identify
        self.capturing = False
        self._held = set()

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
        except Exception:
            log.exception("failed to handle %s", t)

    def _set_capture(self, on: bool):
        if on == self.capturing:
            return
        if on:
            self.backend.start_capture(self._from_backend)
            self.capturing = True
        else:
            self.capturing = False
            self._held.clear()
            self.backend.set_grab(False)
            self.backend.stop_capture()

    def _from_backend(self, ev):
        # Called on the backend's hook thread.
        self.loop.call_soon_threadsafe(self._dispatch, ev)

    def _dispatch(self, ev):
        if not self.capturing:
            return
        if ev.get("t") == "key":
            k, down = ev["k"], ev["down"]
            if down:
                if k == HOTKEY_RETURN and all(self._held & m for m in _HOTKEY_MODS):
                    self.emit({"t": "hotkey", "name": "return"})
                    return
                self._held.add(k)
            else:
                self._held.discard(k)
        self.emit(ev)

    def shutdown(self):
        try:
            self._set_capture(False)
        finally:
            try:
                self.backend.release_all()
            except Exception:
                log.exception("release_all")
