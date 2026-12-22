"""Backend interface: capture (controller side) and injection (target side)."""
from __future__ import annotations

import logging
import time

log = logging.getLogger("omnipointer.backend")


def _covered(monitors, x, y) -> bool:
    return any(m[0] <= x < m[0] + m[2] and m[1] <= y < m[1] + m[3] for m in monitors)


def edge_side(monitors, x, y):
    """Return which outer edge of the desktop (x, y) touches, or None.

    Edges shared with another local monitor are ignored so normal multi-monitor
    movement keeps working on the controller.
    """
    for mx, my, mw, mh in monitors:
        if mx <= x < mx + mw and my <= y < my + mh:
            if x <= mx and not _covered(monitors, x - 1, y):
                return "left"
            if x >= mx + mw - 1 and not _covered(monitors, x + 1, y):
                return "right"
            if y <= my and not _covered(monitors, x, y - 1):
                return "top"
            if y >= my + mh - 1 and not _covered(monitors, x, y + 1):
                return "bottom"
            return None
    return None


class EdgeThrottle:
    """Avoid flooding the hub while the cursor rests against a border."""

    def __init__(self, interval=0.05):
        self.interval = interval
        self._last = (None, 0.0)

    def ready(self, side) -> bool:
        now = time.monotonic()
        if side == self._last[0] and now - self._last[1] < self.interval:
            return False
        self._last = (side, now)
        return True


class Backend:
    platform = "unknown"
    capture_kind = "none"  # "desktop" when start_capture() is supported

    def __init__(self):
        self._held_keys: set[str] = set()
        self._held_buttons: set[str] = set()

    # ------------------------------------------------------------- info
    def monitors(self) -> list[tuple[int, int, int, int]]:
        raise NotImplementedError

    # ---------------------------------------------------------- capture
    def start_capture(self, callback) -> None:
        raise NotImplementedError("input capture not supported on this platform")

    def stop_capture(self) -> None:
        pass

    def set_grab(self, on: bool, warp=None) -> None:
        pass

    # --------------------------------------------------------- injection
    def move_to(self, x: int, y: int) -> None:
        raise NotImplementedError

    def button(self, b: str, down: bool) -> None:
        (self._held_buttons.add if down else self._held_buttons.discard)(b)
        self._button(b, down)

    def key(self, name: str, down: bool) -> None:
        (self._held_keys.add if down else self._held_keys.discard)(name)
        self._key(name, down)

    def scroll(self, dx: float, dy: float) -> None:
        raise NotImplementedError

    def release_all(self) -> None:
        for k in list(self._held_keys):
            try:
                self.key(k, False)
            except Exception:
                log.exception("release key %s", k)
        for b in list(self._held_buttons):
            try:
                self.button(b, False)
            except Exception:
                log.exception("release button %s", b)

    def _button(self, b: str, down: bool) -> None:
        raise NotImplementedError

    def _key(self, name: str, down: bool) -> None:
        raise NotImplementedError
