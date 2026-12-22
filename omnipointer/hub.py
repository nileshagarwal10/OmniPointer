"""The hub: accepts devices, owns the layout, routes the controller's input."""
from __future__ import annotations

import asyncio
import base64
import logging
import secrets

from . import config
from . import snapshot as snap
from .agent import Agent
from .crypto import AuthError, derive_master, group_tag, server_handshake
from .discovery import DISCOVERY_PORT, start_responder
from .layout import CAPTURE_DESKTOP, CAPTURE_NONE, CAPTURE_TRACKPAD, Device, Placement, Router
from .platforms import get_backend
from .tvinput import ADB_PORT, TvInput

log = logging.getLogger("omnipointer.hub")

HUB_PORT = 47811
UI_PORT = 47812
STATE_FILE = "hub.json"
_CAPTURES = {CAPTURE_DESKTOP, CAPTURE_TRACKPAD, CAPTURE_NONE}
CLIENT_TIMEOUT = 10      # drop a device after this many seconds without any message
TARGET_SILENCE = 6       # bring the pointer home if the device it is on goes quiet this long
POS_INTERVAL = {"android": 1 / 120, "firetv": 1 / 60}   # pointer updates per second, by platform
POS_INTERVAL_DEFAULT = 1 / 250
SNAP_EVERY = {"android": 5, "firetv": 5}   # seconds between screen previews, by platform
SNAP_EVERY_DEFAULT = 3
SNAP_GRACE = 4           # keep refreshing previews this long after the layout page last asked
BYE_REASON = "disconnected from the hub's layout page"


def _sanitize_monitors(mons):
    out = []
    for m in (mons or [])[:16]:
        try:
            x, y, w, h = (int(v) for v in m[:4])
        except (TypeError, ValueError):
            continue
        if 0 < w <= 100_000 and 0 < h <= 100_000:
            out.append((x, y, w, h))
    return out or [(0, 0, 1920, 1080)]


def _scale_hint(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if 0.1 <= v <= 4.0 else None


class Hub:
    def __init__(self, code: str, name: str | None = None, port: int = HUB_PORT,
                 ui_port: int = UI_PORT, ui_bind: str = "127.0.0.1", backend=None,
                 discovery: bool = True, discovery_port: int = DISCOVERY_PORT,
                 state_file: str = STATE_FILE, web_ui: bool = True, adb_port: int = ADB_PORT):
        self.code = code
        self.port = port
        self.ui_port = ui_port
        self.ui_bind = ui_bind
        self.backend = backend
        self.discovery = discovery
        self.discovery_port = discovery_port
        self.state_file = state_file
        self.web_ui = web_ui
        self.ui_token = secrets.token_urlsafe(16)
        self.local_id, default_name = config.device_identity()
        self.name = name or default_name
        self.clients = {}
        self.preferred_controller = None
        self.loop = None
        self.router = None
        self.agent = None
        self.server = None
        self.ui = None
        self._udp = None
        self._tasks = []
        self._last_seen = {}
        self._pos_last = {}
        self._pos_pending = {}
        self._pos_timers = {}
        self.snaps = {}           # dev_id -> {"images": [...], "types": [...], "seqs": [...]}
        self._snap_seq = 0
        self._snap_last = {}
        self._snaps_until = 0.0
        self._snap_warned = False
        self.kicked = set()       # disconnected from the UI: only a manual reconnect lets them back
        self.adb_port = adb_port
        self.peers = {}           # dev_id -> IP address it joined from
        self.tv_inputs = {}       # dev_id -> TvInput: every key on a TV, through its ADB debugging

    # ----------------------------------------------------------- lifecycle
    async def start(self):
        self.loop = asyncio.get_running_loop()
        self.master = await self.loop.run_in_executor(None, derive_master, self.code)
        self.backend = self.backend or get_backend()
        self.router = Router(self._send, home_id=self.local_id)
        self._load_state()
        self.agent = Agent(self.backend, self.loop, lambda m: self.router.handle(self.local_id, m),
                           identify=self._identify_local)
        local = Device(self.local_id, self.name, self.backend.platform, self.backend.capture_kind,
                       _sanitize_monitors(self.backend.monitors()))
        log.info("hub %s (%s), displays %s", self.name, local.platform, local.monitors)
        self.router.add_device(local)
        if local.capture == CAPTURE_DESKTOP:
            self.router.set_controller(self.local_id)
        self.server = await asyncio.start_server(self._on_conn, "0.0.0.0", self.port)
        if self.discovery:
            try:
                self._udp = await start_responder(group_tag(self.master),
                                                  {"port": self.port, "name": self.name},
                                                  self.discovery_port)
            except OSError as e:
                log.warning("LAN discovery disabled (%s); devices can still join with --host", e)
        if self.web_ui:
            from .webui import WebUI
            self.ui = WebUI(self, self.ui_bind, self.ui_port)
            self.ui.start()
        self._tasks.append(asyncio.create_task(self._watch_monitors()))
        self._tasks.append(asyncio.create_task(self._watchdog()))
        self._tasks.append(asyncio.create_task(self._snapshots()))
        self._save_state()

    @property
    def ui_url(self) -> str:
        host = "127.0.0.1" if self.ui_bind in ("0.0.0.0", "") else self.ui_bind
        return f"http://{host}:{self.ui_port}/?t={self.ui_token}"

    async def stop(self):
        for t in self._tasks:
            t.cancel()
        for timer in self._pos_timers.values():
            timer.cancel()
        self._pos_timers.clear()
        for tvi in self.tv_inputs.values():
            tvi.stop()
        if self.agent:
            self.agent.shutdown()
        for ch in list(self.clients.values()):
            ch.close()
        if self.server:
            self.server.close()
        if self._udp:
            self._udp.close()
        if self.ui:
            self.ui.stop()
        if self.router:
            self._save_state()

    async def _watch_monitors(self):
        while True:
            await asyncio.sleep(5)
            try:
                mons = _sanitize_monitors(await self.loop.run_in_executor(None, self.backend.monitors))
                dev = self.router.devices.get(self.local_id)
                if dev and dev.monitors != mons:
                    self.router.update_monitors(self.local_id, mons)
            except Exception:
                log.exception("monitor refresh")

    async def _watchdog(self):
        """Never leave the pointer stranded on a device that silently went away."""
        while True:
            await asyncio.sleep(1)
            act = self.router.active
            if not act or act == self.router.controller or act not in self.clients:
                continue
            if self.loop.time() - self._last_seen.get(act, self.loop.time()) > TARGET_SILENCE:
                dev = self.router.devices.get(act)
                log.warning("%s stopped responding; bringing the pointer back", dev.name if dev else act)
                self.router.return_home(why="device stopped responding")

    async def _snapshots(self):
        """Refresh the screen previews while the layout page is open and showing them."""
        while True:
            await asyncio.sleep(1)
            now = self.loop.time()
            if now > self._snaps_until:
                continue
            for dev_id, dev in list(self.router.devices.items()):
                every = SNAP_EVERY.get(dev.platform, SNAP_EVERY_DEFAULT)
                if not dev.online or now - self._snap_last.get(dev_id, float("-inf")) < every:
                    continue
                self._snap_last[dev_id] = now
                if dev_id == self.local_id:
                    images = await self.loop.run_in_executor(None, self._local_snapshot)
                    for i, data in enumerate(images):
                        self._store_snapshot(dev_id, i, len(images), "image/png", data)
                else:
                    self._send(dev_id, {"t": "snap", "w": snap.WIDTH})

    def _local_snapshot(self):
        try:
            return self.backend.snapshot(snap.WIDTH)
        except Exception as e:
            if not self._snap_warned:
                self._snap_warned = True
                log.warning("screen previews aren't available on this device: %r", e)
            return []

    def _store_snapshot(self, dev_id, i, n, mime, data):
        if not 0 <= i < min(n, 16) or mime not in ("image/png", "image/jpeg") or len(data) > snap.MAX_BYTES:
            return
        entry = self.snaps.setdefault(dev_id, {"images": [], "types": [], "seqs": []})
        for key, fill in (("images", b""), ("types", ""), ("seqs", 0)):
            del entry[key][n:]
            entry[key].extend([fill] * (n - len(entry[key])))
        self._snap_seq += 1
        entry["images"][i], entry["types"][i], entry["seqs"][i] = data, mime, self._snap_seq

    def _on_snapshot(self, dev_id, msg):
        try:
            data = base64.b64decode(msg.get("image") or "", validate=True)
            self._store_snapshot(dev_id, int(msg.get("i", 0)), int(msg.get("n", 1)), str(msg.get("type")), data)
        except (TypeError, ValueError):
            pass

    # ----------------------------------------------------------- transport
    def _send(self, dev_id, msg):
        if dev_id == self.local_id:
            self.agent.handle(msg)
            return
        ch = self.clients.get(dev_id)
        if not ch:
            return
        tvi = self.tv_inputs.get(dev_id)
        if tvi and tvi.handle(msg):
            return
        if msg.get("t") == "pos":
            self._throttle_pos(dev_id, ch, msg)
            return
        self._flush_pos(dev_id)  # keep order: latest position before clicks, keys, leave
        ch.send(msg)

    def _throttle_pos(self, dev_id, ch, msg):
        """Coalesce pointer updates: raw mice report up to 1000/s, far more than a phone can draw."""
        dev = self.router.devices.get(dev_id)
        interval = POS_INTERVAL.get(dev.platform if dev else "", POS_INTERVAL_DEFAULT)
        now = self.loop.time()
        wait = self._pos_last.get(dev_id, float("-inf")) + interval - now
        if wait <= 0 and dev_id not in self._pos_timers:
            self._pos_last[dev_id] = now
            ch.send(msg)
            return
        self._pos_pending[dev_id] = msg
        if dev_id not in self._pos_timers:
            self._pos_timers[dev_id] = self.loop.call_later(max(wait, 0), self._flush_pos, dev_id)

    def _flush_pos(self, dev_id):
        timer = self._pos_timers.pop(dev_id, None)
        if timer:
            timer.cancel()
        msg = self._pos_pending.pop(dev_id, None)
        ch = self.clients.get(dev_id)
        if msg and ch:
            self._pos_last[dev_id] = self.loop.time()
            ch.send(msg)

    async def _on_conn(self, reader, writer):
        peer = writer.get_extra_info("peername")
        try:
            ch = await asyncio.wait_for(server_handshake(reader, writer, self.master), 5)
            hello = await asyncio.wait_for(ch.recv(), 5)
            if hello.get("t") != "hello" or not hello.get("id"):
                raise AuthError("expected hello")
        except (AuthError, asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, ValueError) as e:
            log.warning("rejected connection from %s: %s", peer, e)
            writer.close()
            return
        capture = hello.get("capture") if hello.get("capture") in _CAPTURES else CAPTURE_NONE
        dev = Device(str(hello["id"])[:64], str(hello.get("name") or "device")[:64],
                     str(hello.get("platform") or "unknown")[:32], capture,
                     _sanitize_monitors(hello.get("monitors")))
        if dev.id == self.local_id:
            log.warning("rejected %s: same device id as hub", peer)
            ch.close()
            return
        if dev.id in self.kicked:
            if not hello.get("manual"):
                log.debug("%s tried to rejoin by itself after being disconnected; refused", dev.name)
                ch.send({"t": "bye", "reason": BYE_REASON})
                ch.close()
                return
            self.kicked.discard(dev.id)
        old = self.clients.pop(dev.id, None)
        if old:
            old.close()
            self.router.remove_device(dev.id)
        self.clients[dev.id] = ch
        self._last_seen[dev.id] = self.loop.time()
        if peer:
            self.peers[dev.id] = peer[0]
        self.router.add_device(dev, scale_hint=_scale_hint(hello.get("scale")))
        self.router.set_accepting(dev.id, hello.get("accepting", True) is not False,
                                  str(hello.get("reason") or "")[:80])
        ch.send({"t": "welcome", "hub": self.local_id, "name": self.name})
        if self.preferred_controller == dev.id and dev.capture != CAPTURE_NONE:
            self._try_set_controller(dev.id)
        self._save_state()
        p = self.router.placements[dev.id]
        log.info("%s (%s) joined from %s; displays %s, placed at (%.0f, %.0f) size x%.2f",
                 dev.name, dev.platform, peer[0] if peer else "?", dev.monitors, p.x, p.y, p.scale)
        tvi = self.tv_inputs.get(dev.id)
        if tvi and tvi.host != self.peers.get(dev.id):
            tvi.stop()   # the TV has a new address
            del self.tv_inputs[dev.id]
            tvi = None
        if tvi:
            ch.send({"t": "keys", "state": tvi.state, "text": tvi.text})
        if (dev.platform == "firetv" and dev.id in self.peers
                and self.router.settings.get(dev.id, {}).get("tv_keys")):
            self._tv_input(dev.id).start(may_ask=False)   # allowed on the TV before: reconnect by itself
        try:
            while True:
                msg = await asyncio.wait_for(ch.recv(), CLIENT_TIMEOUT)
                self._last_seen[dev.id] = self.loop.time()
                t = msg.get("t")
                if t == "ping":
                    ch.send({"t": "pong"})
                elif t == "monitors":
                    self.router.update_monitors(dev.id, _sanitize_monitors(msg.get("monitors")))
                elif t == "status":
                    self.router.set_accepting(dev.id, msg.get("accepting") is not False,
                                              str(msg.get("reason") or "")[:80])
                elif t == "snapshot":
                    self._on_snapshot(dev.id, msg)
                elif t == "request_controller":
                    self._try_set_controller(dev.id, remember=True)
                elif t == "release_controller":
                    if self.router.controller == dev.id:
                        self.preferred_controller = None
                        self._try_set_controller(self.local_id)
                        self._save_state()
                elif t == "keys":
                    if msg.get("on") and dev.platform == "firetv" and dev.id in self.peers:
                        self._tv_input(dev.id).start(may_ask=True)   # the user pressed the button on the TV
                else:
                    self.router.handle(dev.id, msg)
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, AuthError, ValueError) as e:
            log.info("%s disconnected (%s)", dev.name, type(e).__name__)
        finally:
            if self.clients.get(dev.id) is ch:
                del self.clients[dev.id]
                self._last_seen.pop(dev.id, None)
                self._pos_pending.pop(dev.id, None)
                timer = self._pos_timers.pop(dev.id, None)
                if timer:
                    timer.cancel()
                tvi = self.tv_inputs.pop(dev.id, None)
                if tvi:
                    tvi.stop()
                self.router.remove_device(dev.id)
            ch.close()

    def _try_set_controller(self, dev_id, remember=False):
        try:
            self.router.set_controller(dev_id)
            if remember:
                self.preferred_controller = dev_id
                self._save_state()
        except ValueError as e:
            log.warning("cannot use %s as controller: %s", dev_id, e)

    def _identify_local(self, label):
        from . import overlay
        overlay.show(label)

    # --------------------------------------------------------- TV keyboard
    def _tv_input(self, dev_id) -> TvInput:
        tvi = self.tv_inputs.get(dev_id)
        if tvi is None:
            tvi = TvInput(self.peers[dev_id], self.adb_port, name=f"OmniPointer@{self.name}",
                          on_state=lambda state, text: self._on_tv_keys(dev_id, state, text),
                          on_shot=lambda data: self._store_snapshot(dev_id, 0, 1, "image/jpeg", data))
            self.tv_inputs[dev_id] = tvi
        return tvi

    def _on_tv_keys(self, dev_id, state, text):
        ch = self.clients.get(dev_id)
        if ch:
            ch.send({"t": "keys", "state": state, "text": text})
        dev = self.router.devices.get(dev_id)
        name = dev.name if dev else dev_id
        if state == "ready":
            log.info("%s: every keyboard key works (sent through its ADB debugging)", name)
            s = self.router.settings.setdefault(dev_id, {})
            if not s.get("tv_keys"):
                s["tv_keys"] = True   # from now on the hub reconnects by itself, also after restarts
                self._save_state()
        elif state == "asking":
            log.info("%s: waiting for OK on its \"Allow USB debugging?\" prompt", name)
        elif state == "failed":
            log.warning("%s: every keyboard key isn't available: %s", name, text)

    # ---------------------------------------------------------- UI actions
    def ui_state(self, want_snaps=False):
        if want_snaps:
            self._snaps_until = self.loop.time() + SNAP_GRACE
        st = self.router.state()
        for d in st["devices"]:
            d["snaps"] = self.snaps.get(d["id"], {}).get("seqs", [])
            tvi = self.tv_inputs.get(d["id"])
            if tvi:
                d["keys"] = {"state": tvi.state, "text": tvi.text}
        st.update({"code": self.code, "hub": self.local_id, "hub_name": self.name,
                   "port": self.port, "preferred_controller": self.preferred_controller})
        return st

    def ui_snapshot(self, dev_id, i):
        entry = self.snaps.get(dev_id)
        if entry and 0 <= i < len(entry["images"]) and entry["images"][i]:
            return entry["types"][i], entry["images"][i]
        return None

    def ui_disconnect(self, dev_id):
        ch = self.clients.get(dev_id)
        if dev_id == self.local_id or not ch:
            raise ValueError("that device isn't connected to this hub")
        dev = self.router.devices.get(dev_id)
        log.info("%s disconnected from the layout page", dev.name if dev else dev_id)
        self.kicked.add(dev_id)
        ch.send({"t": "bye", "reason": BYE_REASON})
        ch.close()

    def ui_keys(self, dev_id):
        dev = self.router.devices.get(dev_id)
        if not dev or dev.platform != "firetv" or dev_id not in self.clients or dev_id not in self.peers:
            raise ValueError("only a connected Fire TV can get every keyboard key this way")
        self._tv_input(dev_id).start(may_ask=True)

    def ui_set_layout(self, items):
        for it in items:
            if it.get("id") in self.router.devices:
                self.router.set_placement(it["id"], float(it["x"]), float(it["y"]), it.get("scale"))
        log.info("layout: %s", "; ".join(f"{d.name} at ({p.x:.0f}, {p.y:.0f}) x{p.scale:.2f}"
                                           for d in self.router.devices.values()
                                           for p in [self.router.placements[d.id]]))
        self._save_state()

    def ui_set_controller(self, dev_id):
        self.router.set_controller(dev_id)
        self.preferred_controller = None if dev_id == self.local_id else dev_id
        self._save_state()

    def ui_settings(self, dev_id, values):
        s = self.router.settings.setdefault(dev_id, {})
        if values.get("modifier_map") in ("auto", "swap", "none"):
            s["modifier_map"] = values["modifier_map"]
        if isinstance(values.get("label"), str):
            s["label"] = values["label"][:40]
        self._save_state()

    def ui_identify(self, dev_id=None):
        for did, dev in self.router.devices.items():
            if dev.online and (dev_id is None or did == dev_id):
                label = self.router.settings.get(did, {}).get("label") or dev.name
                self._send(did, {"t": "identify", "label": label})

    def ui_forget(self, dev_id):
        dev = self.router.devices.get(dev_id)
        if dev and not dev.online:
            del self.router.devices[dev_id]
            self.router.placements.pop(dev_id, None)
            self.router.settings.pop(dev_id, None)
            self.snaps.pop(dev_id, None)
            self._save_state()

    # ------------------------------------------------------------- persist
    def _load_state(self):
        data = config.load(self.state_file)
        for dev_id, d in data.get("devices", {}).items():
            self.router.devices[dev_id] = Device(dev_id, d.get("name", "device"), d.get("platform", "unknown"),
                                                 d.get("capture", CAPTURE_NONE),
                                                 _sanitize_monitors(d.get("monitors")), online=False)
        for dev_id, p in data.get("placements", {}).items():
            self.router.placements[dev_id] = Placement(p["x"], p["y"], p.get("scale", 1.0))
        self.router.settings.update(data.get("settings", {}))
        self.preferred_controller = data.get("preferred_controller")

    def _save_state(self):
        r = self.router
        data = config.load(self.state_file)
        data.update({
            "code": self.code,
            "devices": {i: {"name": d.name, "platform": d.platform, "capture": d.capture,
                            "monitors": [list(m) for m in d.monitors]} for i, d in r.devices.items()},
            "placements": {i: {"x": p.x, "y": p.y, "scale": p.scale} for i, p in r.placements.items()},
            "settings": r.settings,
            "preferred_controller": self.preferred_controller,
        })
        config.save(self.state_file, data)
