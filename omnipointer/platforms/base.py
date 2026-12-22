"""Backend interface: capture (controller side) and injection (target side)."""
from __future__ import annotations

import logging
import time

from ..hotkeys import HotkeyMatcher
from ..hotkeys import to_message as hotkey_message

log = logging.getLogger("omnipointer.backend")


def _covered(monitors, x, y) -> bool:
    return any(m[0] <= x < m[0] + m[2] and m[1] <= y < m[1] + m[3] for m in monitors)


def edge_push(monitors, pt, cursor):
    """Which outer edge a mouse move pushes against: (side, x, y) with (x, y) on that edge, or None.

    Windows tells the hook where a move *would* put the cursor, also past the last pixel of a screen,
    and then keeps the cursor on the screen. So pushing into an edge shows up as a position off every
    screen, while the cursor stays on the edge. `cursor()` returns where the cursor is before the move;
    it is only called for such positions.
    """
    x, y = pt
    if _covered(monitors, x, y):
        return None
    cx, cy = cursor()
    m = next((r for r in monitors if r[0] <= cx < r[0] + r[2] and r[1] <= cy < r[1] + r[3]), None)
    if m is None:
        m = min(monitors, key=lambda r: max(r[0] - cx, cx - (r[0] + r[2] - 1), 0)
                + max(r[1] - cy, cy - (r[1] + r[3] - 1), 0))
    mx, my, mw, mh = m
    ex, ey = min(max(x, mx), mx + mw - 1), min(max(y, my), my + mh - 1)
    best = None
    for side, over, behind in (("left", mx - x, (mx - 1, ey)), ("right", x - (mx + mw - 1), (mx + mw, ey)),
                               ("top", my - y, (ex, my - 1)), ("bottom", y - (my + mh - 1), (ex, my + mh))):
        if over > 0 and not _covered(monitors, *behind) and (best is None or over > best[1]):
            best = (side, over)
    return (best[0], ex, ey) if best else None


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
        # capture side (controller): set by start_capture/set_grab, read on the hook thread
        self._cb = None
        self._grabbed = False
        self.hotkeys = HotkeyMatcher()
        self._local_keys: set[str] = set()     # pressed while local: the OS must see the release
        self._remote_keys: set[str] = set()    # pressed while grabbed: the OS must never see the release
        self._local_buttons: set[str] = set()
        self._remote_buttons: set[str] = set()
        self._edge_hold = False   # just came home onto an edge: ignore it until the cursor leaves it

    # ------------------------------------------------------------- info
    def monitors(self) -> list[tuple[int, int, int, int]]:
        raise NotImplementedError

    def snapshot(self, max_w: int) -> list[bytes]:
        """Small images of each screen (same order as monitors()) for the layout page, or []."""
        return []

    # -------------------------------------------------------- clipboard
    def clipboard_seq(self):
        """A value that changes whenever the clipboard does, or None if this platform can't watch it."""
        return None

    def read_clipboard(self) -> dict | None:
        """{"text": ...} or {"files": [paths]}; None when empty, unsupported, or marked private by a
        password manager."""
        return None

    def write_clipboard_text(self, text: str):
        """Puts text on the clipboard and returns clipboard_seq() right after."""
        raise NotImplementedError("no clipboard on this platform")

    def write_clipboard_files(self, paths: list[str]):
        """Puts files on the clipboard the way the file manager copies them; returns clipboard_seq()."""
        raise NotImplementedError("can't put files on the clipboard on this platform")

    # ---------------------------------------------------------- capture
    def start_capture(self, callback) -> None:
        raise NotImplementedError("input capture not supported on this platform")

    def stop_capture(self) -> None:
        pass

    def set_grab(self, on: bool, warp=None) -> None:
        pass

    def _emit(self, ev) -> None:
        cb = self._cb
        if cb:
            cb(ev)

    def _route_key(self, name: str, down: bool) -> bool:
        """Decide what happens to a physical key event. Returns True to swallow it.

        Shortcuts are recognised in both modes. While grabbed, keys go to the remote device,
        except releases of keys the local OS saw being pressed. While local, keys go to the OS,
        except releases of keys that were pressed on a remote device.
        """
        action, eat = self.hotkeys.feed(name, down)
        if action:
            self._emit(hotkey_message(action))
            return True
        if eat:
            return True
        if self._grabbed:
            if name in self._local_keys:
                if not down:
                    self._local_keys.discard(name)
                    return False
                return True  # auto-repeat of a key held down before the pointer left
            (self._remote_keys.add if down else self._remote_keys.discard)(name)
            self._emit({"t": "key", "k": name, "down": down})
            return True
        if name in self._remote_keys:
            if not down:
                self._remote_keys.discard(name)
            return True
        (self._local_keys.add if down else self._local_keys.discard)(name)
        return False

    def _route_button(self, b: str, down: bool) -> bool:
        """Same pairing rules as _route_key for mouse buttons. Returns True to swallow."""
        if self._grabbed:
            if b in self._local_buttons and not down:
                self._local_buttons.discard(b)
                return False
            (self._remote_buttons.add if down else self._remote_buttons.discard)(b)
            self._emit({"t": "btn", "b": b, "down": down})
            return True
        if b in self._remote_buttons:
            if not down:
                self._remote_buttons.discard(b)
            return True
        (self._local_buttons.add if down else self._local_buttons.discard)(b)
        return False

    def _reset_capture_state(self) -> None:
        self.hotkeys.reset()
        self._edge_hold = False
        for s in (self._local_keys, self._remote_keys, self._local_buttons, self._remote_buttons):
            s.clear()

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
