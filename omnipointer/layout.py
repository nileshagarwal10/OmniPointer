"""Screen layout geometry and the input router.

All devices are placed on one 2D "global" plane (the layout you drag in the UI).
The controller is the device whose physical mouse/keyboard is being shared. While the
pointer is on the controller's own screen the OS moves it natively ("local mode"); once
it crosses an edge into another device the controller grabs input and streams deltas,
and the router injects absolute positions / buttons / keys into the active target.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import keys as K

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
                "online": self.online}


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
_BUTTONS = {"left", "right", "middle", "x1", "x2"}


class Router:
    EDGE_REACH = 64  # global px gap tolerated between neighbouring screens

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
        self._keys: set[str] = set()
        self._buttons: set[str] = set()

    # ---------------------------------------------------------------- devices
    def add_device(self, dev: Device):
        dev.online = True
        self.devices[dev.id] = dev
        if dev.id not in self.placements:
            self.placements[dev.id] = self._auto_place(dev)
        self.settings.setdefault(dev.id, {"modifier_map": "auto"})
        if self.controller == dev.id:
            self._send(dev.id, {"t": "capture", "on": True})

    def update_monitors(self, dev_id: str, monitors):
        dev = self.devices.get(dev_id)
        if dev:
            dev.monitors = [tuple(int(v) for v in m) for m in monitors]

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
            self._return_home()

    def _auto_place(self, dev: Device) -> Placement:
        right = 0.0
        top = 0.0
        for pid, p in self.placements.items():
            other = self.devices.get(pid)
            if not other:
                continue
            _, _, w, _ = other.bbox
            if p.x + w * p.scale > right:
                right, top = p.x + w * p.scale, p.y
        return Placement(right, top, 1.0)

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
            if not dev.online or dev_id == exclude:
                continue
            for r in self.global_monitors(dev_id):
                if _contains(r, gx, gy):
                    return dev_id, r
        return None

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
        elif t == "hotkey" and msg.get("name") == "return":
            self._return_home()

    def _on_edge(self, side, x, y):
        if not self.local_mode or side not in _DIRS:
            return
        dx, dy = _DIRS[side]
        gx, gy = self.to_global(self.controller, x, y)
        for step in range(1, self.EDGE_REACH + 1):
            px, py = gx + dx * step, gy + dy * step
            hit = self.device_at(px, py, exclude=self.controller)
            if hit:
                self._switch(hit[0], px, py)
                return

    def _on_move(self, dx, dy):
        if self.local_mode or self.active is None:
            return
        nx, ny = self.gx + dx, self.gy + dy
        hit = self.device_at(nx, ny)
        if hit:
            if hit[0] != self.active:
                self._switch(hit[0], nx, ny)
                return
        else:
            cur = self._monitor_at(self.active, self.gx, self.gy)
            nx, ny = _clamp_into(cur, nx, ny)
        if (nx, ny) != (self.gx, self.gy):
            self.gx, self.gy = nx, ny
            self._send_pos()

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

    def _switch(self, target: str, gx: float, gy: float):
        old = self.active
        r = self._monitor_at(target, gx, gy)
        gx, gy = _clamp_into(r, gx, gy)
        desktop_ctl = self._ctl_is_desktop()
        if old and old != target:
            if not (old == self.controller and desktop_ctl):
                self._release_active()
                self._send(old, {"t": "leave"})
        self.active, self.gx, self.gy = target, gx, gy
        if desktop_ctl:
            if target == self.controller:
                lx, ly = self.to_local(target, gx, gy)
                self._send(target, {"t": "grab", "on": False, "warp": [int(lx), int(ly)]})
                return
            if old == self.controller:
                self._send(self.controller, {"t": "grab", "on": True})
        self._send(target, {"t": "enter"})
        self._send_pos()

    def _return_home(self):
        if not self.controller:
            return
        cx, cy = self._primary_center(self.controller)
        if self.active == self.controller and self.local_mode:
            return
        self._switch(self.controller, cx, cy)

    def _send_pos(self):
        if self.active is None:
            return
        lx, ly = self.to_local(self.active, self.gx, self.gy)
        self._send(self.active, {"t": "pos", "x": int(lx), "y": int(ly)})

    # ------------------------------------------------------------------ state
    def state(self):
        out = []
        for dev_id, dev in self.devices.items():
            p = self.placements.get(dev_id, Placement(0, 0))
            d = dev.to_json()
            d.update({"x": p.x, "y": p.y, "scale": p.scale,
                      "settings": self.settings.get(dev_id, {})})
            out.append(d)
        return {"devices": out, "controller": self.controller, "active": self.active,
                "cursor": [self.gx, self.gy], "home": self.home_id, "local_mode": self.local_mode}
