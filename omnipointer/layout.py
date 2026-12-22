"""Screen layout geometry and the input router.

All devices are placed on one 2D "global" plane (the layout you drag in the UI).
The controller is the device whose physical mouse/keyboard is being shared. While the
pointer is on the controller's own screen the OS moves it natively ("local mode"); once
it crosses an edge into another device the controller grabs input and streams deltas,
and the router injects absolute positions / buttons / keys into the active target.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from . import keys as K

log = logging.getLogger("omnipointer.router")

Rect = tuple  # (x, y, w, h)

CAPTURE_DESKTOP = "desktop"   # can capture & grab physical input (Windows/macOS)
CAPTURE_TRACKPAD = "trackpad"  # virtual input source (Android trackpad screen)
CAPTURE_NONE = "none"


@dataclass
class Device:
    id: str
    name: str
    platform: str
    capture: str = CAPTURE_NONE
    monitors: list = field(default_factory=list)
    online: bool = True
    accepting: bool = True   # False while the device can't show the pointer (screen off, service off)
    status: str = ""         # why it isn't accepting, shown in the layout page

    @property
    def bbox(self) -> Rect:
        if not self.monitors:
            return (0, 0, 1920, 1080)
        x0 = min(m[0] for m in self.monitors)
        y0 = min(m[1] for m in self.monitors)
        x1 = max(m[0] + m[2] for m in self.monitors)
        y1 = max(m[1] + m[3] for m in self.monitors)
        return (x0, y0, x1 - x0, y1 - y0)

    def to_json(self):
        return {"id": self.id, "name": self.name, "platform": self.platform,
                "capture": self.capture, "monitors": [list(m) for m in self.monitors],
                "online": self.online, "accepting": self.accepting, "status": self.status}


@dataclass
class Placement:
    x: float
    y: float
    scale: float = 1.0


def _contains(r, x, y) -> bool:
    return r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]


def _clamp_into(r, x, y):
    return (min(max(x, r[0]), r[0] + r[2] - 1e-3), min(max(y, r[1]), r[1] + r[3] - 1e-3))


_DIRS = {"left": (-1, 0), "right": (1, 0), "top": (0, -1), "bottom": (0, 1)}
_OPPOSITE = {"left": "right", "right": "left", "top": "bottom", "bottom": "top"}
_BUTTONS = {"left", "right", "middle", "x1", "x2"}


class Router:
    EDGE_REACH = 64  # global px gap tolerated between neighbouring screens
    EDGE_PUSH = 32   # global px the pointer must be pushed past a remote screen's edge to leave it
    SETTLE = 0.3     # seconds after arriving on a device during which it can't go straight back

    def __init__(self, send, home_id: str | None = None):
        self._send = send
        self.home_id = home_id
        self.devices: dict[str, Device] = {}
        self.placements: dict[str, Placement] = {}
        self.settings: dict[str, dict] = {}
        self.controller: str | None = None
        self.active: str | None = None
        self.gx = 0.0
        self.gy = 0.0
        self._push = 0.0
        self._clock = time.monotonic
        self._came_from: str | None = None
        self._arrived_at = float("-inf")
        self._edge_logged: dict[str, float] = {}
        self._keys: set[str] = set()
        self._buttons: set[str] = set()

    # ---------------------------------------------------------------- devices
    def add_device(self, dev: Device, scale_hint: float | None = None):
        dev.online = True
        self.devices[dev.id] = dev
        if dev.id not in self.placements:
            self.placements[dev.id] = self._auto_place(dev, scale_hint)
        self.settings.setdefault(dev.id, {"modifier_map": "auto"})
        if self.controller == dev.id:
            self._send(dev.id, {"t": "capture", "on": True})

    def update_monitors(self, dev_id: str, monitors):
        dev = self.devices.get(dev_id)
        if dev:
            dev.monitors = [tuple(int(v) for v in m) for m in monitors]
            if dev_id == self.active and not self.local_mode:
                self.gx, self.gy = _clamp_into(self._monitor_at(dev_id, self.gx, self.gy), self.gx, self.gy)
                self._send_pos()

    def set_accepting(self, dev_id: str, accepting: bool, reason: str = ""):
        """A device reports whether it can currently show the pointer (e.g. phone screen on/off)."""
        dev = self.devices.get(dev_id)
        if not dev:
            return
        if dev.accepting != bool(accepting):
            log.info("%s %s", dev.name, "can show the pointer again" if accepting else f"is unavailable: {reason}")
        dev.accepting = bool(accepting)
        dev.status = "" if dev.accepting else (reason or "unavailable")
        if not dev.accepting and dev_id == self.active and dev_id != self.controller:
            self.return_home(why=dev.status)

    def remove_device(self, dev_id: str):
        dev = self.devices.get(dev_id)
        if not dev:
            return
        dev.online = False
        if dev_id == self.active:
            self._keys.clear()
            self._buttons.clear()
            self.active = None
        if dev_id == self.controller:
            fallback = self.home_id if self.home_id in self.devices and self.devices[self.home_id].online else None
            self.controller = None
            if fallback:
                self.set_controller(fallback)
        elif self.active is None and self.controller:
            self.return_home(why=f"{dev.name} disconnected")

    def _auto_place(self, dev: Device, scale_hint: float | None = None) -> Placement:
        right = 0.0
        top = 0.0
        for pid, p in self.placements.items():
            other = self.devices.get(pid)
            if not other:
                continue
            _, _, w, _ = other.bbox
            if p.x + w * p.scale > right:
                right, top = p.x + w * p.scale, p.y
        scale = max(0.1, min(4.0, float(scale_hint))) if scale_hint else 1.0
        return Placement(right, top, scale)

    def set_placement(self, dev_id: str, x: float, y: float, scale: float | None = None):
        p = self.placements.setdefault(dev_id, Placement(0, 0))
        p.x, p.y = float(x), float(y)
        if scale:
            p.scale = max(0.1, min(4.0, float(scale)))

    # --------------------------------------------------------------- geometry
    def global_monitors(self, dev_id: str):
        dev = self.devices[dev_id]
        p = self.placements[dev_id]
        bx, by, _, _ = dev.bbox
        s = p.scale
        return [(p.x + (m[0] - bx) * s, p.y + (m[1] - by) * s, m[2] * s, m[3] * s)
                for m in (dev.monitors or [dev.bbox])]

    def to_global(self, dev_id: str, lx: float, ly: float):
        dev = self.devices[dev_id]
        p = self.placements[dev_id]
        bx, by, _, _ = dev.bbox
        return p.x + (lx - bx) * p.scale, p.y + (ly - by) * p.scale

    def to_local(self, dev_id: str, gx: float, gy: float):
        dev = self.devices[dev_id]
        p = self.placements[dev_id]
        bx, by, _, _ = dev.bbox
        return bx + (gx - p.x) / p.scale, by + (gy - p.y) / p.scale

    def device_at(self, gx: float, gy: float, exclude: str | None = None):
        for dev_id, dev in self.devices.items():
            if not dev.online or not dev.accepting or dev_id == exclude:
                continue
            for r in self.global_monitors(dev_id):
                if _contains(r, gx, gy):
                    return dev_id, r
        return None

    def _outline_gap(self, dev_id, rect, side) -> float:
        """Empty space between a screen's `side` and the outline of its device in the layout.

        It ends at another screen of the same device lying beyond that side.
        """
        p = self.placements[dev_id]
        _, _, w, h = self.devices[dev_id].bbox
        x, y, rw, rh = rect
        gap = {"left": x - p.x, "top": y - p.y,
               "right": p.x + w * p.scale - (x + rw), "bottom": p.y + h * p.scale - (y + rh)}[side]
        for ox, oy, ow, oh in self.global_monitors(dev_id):
            if side in ("left", "right"):
                if min(y + rh, oy + oh) - max(y, oy) < 1:
                    continue
                d = x - (ox + ow) if side == "left" else ox - (x + rw)
            else:
                if min(x + rw, ox + ow) - max(x, ox) < 1:
                    continue
                d = y - (oy + oh) if side == "top" else oy - (y + rh)
            if d > -1:   # that screen lies beyond this side (itself and overlapping screens don't)
                gap = min(gap, d)
        return max(0.0, gap)

    def _facing(self, src_dev, src, side, need_accepting=True):
        """Screens of other devices across `side` of screen `src` (which belongs to `src_dev`).

        Yields (dev_id, rect, gap, effective_gap, lo, hi), where [lo, hi) is the stretch of that side
        they share. The layout page snaps devices together by their outlines, so empty space inside
        either device's outline (e.g. a monitor that sits lower than its neighbour) isn't a gap.
        """
        sx, sy, sw, sh = src
        own = self._outline_gap(src_dev, src, side)
        for dev_id, dev in self.devices.items():
            if dev_id == src_dev or not dev.online or (need_accepting and not dev.accepting):
                continue
            for r in self.global_monitors(dev_id):
                rx, ry, rw, rh = r
                if side in ("left", "right"):
                    gap = rx - (sx + sw) if side == "right" else sx - (rx + rw)
                    lo, hi = max(sy, ry), min(sy + sh, ry + rh)
                else:
                    gap = ry - (sy + sh) if side == "bottom" else sy - (ry + rh)
                    lo, hi = max(sx, rx), min(sx + sw, rx + rw)
                if hi - lo < 1 or gap < -self.EDGE_REACH:
                    continue
                eff = max(0.0, gap - own - self._outline_gap(dev_id, r, _OPPOSITE[side])) if gap > 0 else -gap
                if eff <= self.EDGE_REACH:
                    yield dev_id, r, gap, eff, lo, hi

    def _neighbour_across(self, src_dev, src, side, gx, gy):
        """Best screen of another device across `side` of screen `src`.

        Screens that touch anywhere along that side are always reachable: the pointer enters
        at the point nearest to where it left, so differently sized screens have no dead zones.
        Returns (dev_id, x, y) of the entry point, or None.
        """
        along = gy if side in ("left", "right") else gx
        best = None
        for dev_id, (rx, ry, rw, rh), gap, eff, lo, hi in self._facing(src_dev, src, side):
            pos = min(max(along, lo), hi - 1)
            cost = (abs(pos - along) + eff, gap)   # equal cost: the nearer screen wins
            if best is None or cost < best[0]:
                entry = {"right": (rx, pos), "left": (rx + rw - 1, pos),
                         "bottom": (pos, ry), "top": (pos, ry + rh - 1)}[side]
                best = (cost, dev_id, entry)
        return (best[1], *best[2]) if best else None

    def links(self):
        """Screen edges the pointer can cross between devices, as [x1, y1, x2, y2] for the layout page."""
        segs = set()
        for dev_id, dev in self.devices.items():
            if not dev.online:
                continue
            for r in self.global_monitors(dev_id):
                for side in _DIRS:
                    for _, q, _, _, lo, hi in self._facing(dev_id, r, side, need_accepting=False):
                        segs.add(_segment(r, side, lo, hi))
                        segs.add(_segment(q, _OPPOSITE[side], lo, hi))
        return [list(s) for s in sorted(segs)]

    def _primary_center(self, dev_id: str):
        r = self.global_monitors(dev_id)[0]
        return r[0] + r[2] / 2, r[1] + r[3] / 2

    @property
    def local_mode(self) -> bool:
        ctl = self.devices.get(self.controller) if self.controller else None
        return bool(ctl and ctl.capture == CAPTURE_DESKTOP and self.active == self.controller)

    def _ctl_is_desktop(self) -> bool:
        ctl = self.devices.get(self.controller) if self.controller else None
        return bool(ctl and ctl.capture == CAPTURE_DESKTOP)

    # ------------------------------------------------------------- controller
    def set_controller(self, dev_id: str):
        dev = self.devices.get(dev_id)
        if not dev or not dev.online or dev.capture == CAPTURE_NONE:
            raise ValueError("device cannot act as controller")
        if self.controller == dev_id:
            return
        self._release_active()
        prev_active = self.active
        old = self.controller
        if old and old in self.devices and self.devices[old].online:
            self._send(old, {"t": "capture", "on": False})
        self.controller = dev_id
        self._came_from = None   # a different mouse now: nothing to bounce back from
        self._send(dev_id, {"t": "capture", "on": True})
        if dev.capture == CAPTURE_DESKTOP:
            if prev_active and prev_active != dev_id and self.devices[prev_active].online:
                self._send(prev_active, {"t": "leave"})
            self.active = dev_id
            self.gx, self.gy = self._primary_center(dev_id)
        else:
            if prev_active is None or not self.devices[prev_active].online:
                self.active = dev_id
                self.gx, self.gy = self._primary_center(dev_id)
            self._send(self.active, {"t": "enter"})
            self._send_pos()

    # ----------------------------------------------------------------- events
    def handle(self, src: str, msg: dict):
        if src != self.controller:
            return
        t = msg.get("t")
        if t == "edge":
            self._on_edge(msg.get("side"), float(msg["x"]), float(msg["y"]))
        elif t == "move":
            self._on_move(float(msg.get("dx", 0)), float(msg.get("dy", 0)))
        elif t == "btn":
            self._on_button(msg.get("b"), bool(msg.get("down")))
        elif t == "wheel":
            if self.active and not self.local_mode:
                self._send(self.active, {"t": "wheel", "dx": msg.get("dx", 0), "dy": msg.get("dy", 0)})
        elif t == "key":
            self._on_key(msg.get("k"), bool(msg.get("down")))
        elif t == "hotkey":
            name = msg.get("name")
            if name in ("home", "return"):
                self.return_home(why="shortcut")
            elif name == "goto":
                self.goto(int(msg.get("n") or 0))

    def _on_edge(self, side, x, y):
        if not self.local_mode or side not in _DIRS:
            return
        gx, gy = self.to_global(self.controller, x, y)
        src = self._monitor_at(self.controller, gx, gy)
        hit = self._neighbour_across(self.controller, src, side, gx, gy)
        if hit:
            if not self._settling(hit[0]):
                self._switch(*hit, why=f"{side} edge at {int(x)},{int(y)}", crossed=True)
        elif time.monotonic() - self._edge_logged.get(side, float("-inf")) > 5:
            self._edge_logged[side] = time.monotonic()
            log.info("%s: pushed against the %s edge at %d,%d, but no device is placed there "
                     "(devices that are offline or have their screen off don't count)",
                     self._name(self.controller), side, x, y)

    def _on_move(self, dx, dy):
        if self.local_mode or self.active is None:
            return
        cur = self._monitor_at(self.active, self.gx, self.gy)
        nx, ny = self.gx + dx, self.gy + dy
        if any(_contains(r, nx, ny) for r in self.global_monitors(self.active)):
            self._push = 0.0
        else:
            # Leaving takes a small push past the edge, so a twitch right after crossing (or a
            # pointer resting on the border) doesn't send it straight back.
            self._push += _beyond(cur, nx, ny)
            if self._push >= self.EDGE_PUSH:
                hit = self._exit(cur, nx, ny)
                if hit and self._settling(hit[0]):
                    self._push = 0.0   # going back right after arriving: stay, it takes a fresh push
                elif hit:
                    self._switch(*hit, crossed=True)
                    return
            nx, ny = _clamp_into(cur, nx, ny)
        if (nx, ny) != (self.gx, self.gy):
            self.gx, self.gy = nx, ny
            self._send_pos()

    def _exit(self, cur, nx, ny):
        """Where a move off the active device's screens to (nx, ny) leads: (dev_id, x, y, why) or None."""
        hit = self.device_at(nx, ny)
        if hit:
            return hit[0], nx, ny, "moved across"
        for side in _exit_sides(cur, nx, ny):
            across = self._neighbour_across(self.active, cur, side, nx, ny)
            if across:
                return (*across, f"{side} edge")
        return None

    def _settling(self, target: str) -> bool:
        """The pointer only just arrived from `target`, so going back there now would be a bounce.

        A hand rarely stops dead at an edge: the wobble right after a crossing used to carry the pointer
        straight back. Nobody can see it arrive and decide to return that fast, so for SETTLE seconds
        it stays (other devices are still reachable).
        """
        return target == self._came_from and self._clock() - self._arrived_at < self.SETTLE

    def _monitor_at(self, dev_id, gx, gy):
        mons = self.global_monitors(dev_id)
        for r in mons:
            if _contains(r, gx, gy):
                return r
        return min(mons, key=lambda r: abs(r[0] + r[2] / 2 - gx) + abs(r[1] + r[3] / 2 - gy))

    def _on_button(self, b, down):
        if self.local_mode or self.active is None or b not in _BUTTONS:
            return
        (self._buttons.add if down else self._buttons.discard)(b)
        self._send(self.active, {"t": "btn", "b": b, "down": down})

    def _swap_for(self, target: str) -> bool:
        mode = self.settings.get(target, {}).get("modifier_map", "auto")
        if mode == "swap":
            return True
        if mode == "none":
            return False
        ctl = self.devices.get(self.controller)
        tgt = self.devices.get(target)
        return bool(ctl and tgt and (ctl.platform == "macos") != (tgt.platform == "macos")
                    and tgt.platform in ("macos", "windows", "linux")
                    and ctl.platform in ("macos", "windows", "linux"))

    def _on_key(self, k, down):
        if self.local_mode or self.active is None or k not in K.ALL_KEYS:
            return
        if self._swap_for(self.active):
            k = K.swap_ctrl_cmd(k)
        if down:
            self._keys.add(k)
        elif k in self._keys:
            self._keys.discard(k)
        else:
            return  # release of a key this device never saw pressed (e.g. held while switching)
        self._send(self.active, {"t": "key", "k": k, "down": down})

    # -------------------------------------------------------------- switching
    def _release_active(self):
        if self.active and self.active in self.devices and self.devices[self.active].online:
            for k in sorted(self._keys):
                self._send(self.active, {"t": "key", "k": k, "down": False})
            for b in sorted(self._buttons):
                self._send(self.active, {"t": "btn", "b": b, "down": False})
        self._keys.clear()
        self._buttons.clear()

    def _switch(self, target: str, gx: float, gy: float, why: str = "", crossed: bool = False):
        old = self.active
        r = self._monitor_at(target, gx, gy)
        gx, gy = _clamp_into(r, gx, gy)
        self._push = 0.0
        desktop_ctl = self._ctl_is_desktop()
        if old and old != target:
            if not (old == self.controller and desktop_ctl):
                self._release_active()
                self._send(old, {"t": "leave"})
        self.active, self.gx, self.gy = target, gx, gy
        if old != target:
            # only a crossing settles: after a shortcut or a forced return the pointer may go straight back
            self._came_from, self._arrived_at = (old if crossed else None), self._clock()
        if desktop_ctl:
            if target == self.controller:
                lx, ly = self.to_local(target, gx, gy)
                log.info("pointer %s -> %s (%s), cursor at %d,%d", self._name(old), self._name(target), why,
                         lx, ly)
                self._send(target, {"t": "grab", "on": False, "warp": [int(lx), int(ly)]})
                return
            if old == self.controller:
                self._send(self.controller, {"t": "grab", "on": True})
        lx, ly = self.to_local(target, gx, gy)
        log.info("pointer %s -> %s (%s), enters at %d,%d", self._name(old), self._name(target), why, lx, ly)
        self._send(target, {"t": "enter"})
        self._send_pos()

    def _name(self, dev_id):
        dev = self.devices.get(dev_id) if dev_id else None
        return dev.name if dev else str(dev_id)

    def return_home(self, why: str = "home"):
        """Bring the pointer back to the controller (shortcuts, target lost or unavailable)."""
        if not self.controller:
            return
        cx, cy = self._primary_center(self.controller)
        if self.active == self.controller and self.local_mode:
            return
        self._switch(self.controller, cx, cy, why=why)

    def numbered(self) -> list[str]:
        """Device order for the Ctrl+Alt+F1..F9 shortcuts: controller first, then left to right."""
        others = [d.id for d in self.devices.values() if d.online and d.id != self.controller]
        others.sort(key=lambda i: (self.placements.get(i, Placement(0, 0)).x,
                                   self.placements.get(i, Placement(0, 0)).y))
        return ([self.controller] if self.controller else []) + others

    def goto(self, n: int):
        ids = self.numbered()
        if not 1 <= n <= len(ids):
            return
        target = ids[n - 1]
        if target == self.controller:
            self.return_home(why="shortcut")
        elif self.devices[target].accepting and target != self.active:
            self._switch(target, *self._primary_center(target), why=f"shortcut #{n}")

    def _send_pos(self):
        if self.active is None:
            return
        lx, ly = self.to_local(self.active, self.gx, self.gy)
        self._send(self.active, {"t": "pos", "x": int(lx), "y": int(ly)})

    # ------------------------------------------------------------------ state
    def state(self):
        out = []
        numbers = {dev_id: i + 1 for i, dev_id in enumerate(self.numbered())}
        for dev_id, dev in self.devices.items():
            p = self.placements.get(dev_id, Placement(0, 0))
            d = dev.to_json()
            d.update({"x": p.x, "y": p.y, "scale": p.scale, "number": numbers.get(dev_id),
                      "settings": self.settings.get(dev_id, {})})
            out.append(d)
        return {"devices": out, "controller": self.controller, "active": self.active,
                "cursor": [self.gx, self.gy], "home": self.home_id, "local_mode": self.local_mode,
                "links": self.links()}


def _beyond(r, x, y) -> float:
    """How far (x, y) lies outside rect r."""
    return max(r[0] - x, x - (r[0] + r[2]), r[1] - y, y - (r[1] + r[3]), 0.0)


def _segment(r, side, lo, hi):
    """The [lo, hi) stretch of rect r's `side` as rounded (x1, y1, x2, y2)."""
    x, y, w, h = r
    if side in ("left", "right"):
        ex = x if side == "left" else x + w
        return round(ex), round(lo), round(ex), round(hi)
    ey = y if side == "top" else y + h
    return round(lo), round(ey), round(hi), round(ey)


def _exit_sides(r, x, y):
    sides = []
    if x < r[0]:
        sides.append("left")
    elif x >= r[0] + r[2]:
        sides.append("right")
    if y < r[1]:
        sides.append("top")
    elif y >= r[1] + r[3]:
        sides.append("bottom")
    return sides
