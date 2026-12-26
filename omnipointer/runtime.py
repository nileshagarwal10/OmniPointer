"""Runs the sharing for the desktop app (gui.py): an asyncio loop on its own thread, running either the hub
(this computer leads) or a client (this computer joins a hub elsewhere)."""
from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import threading

from . import android_setup as A
from . import config

log = logging.getLogger("omnipointer.runtime")

JOIN_WAIT = 20   # seconds a newly set-up phone or TV gets to show up in the group


class StartError(Exception):
    """Sharing couldn't start; the message says why."""


class Runtime:
    def __init__(self, backend_factory=None, hub_options=None, client_options=None):
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="omp-runtime", daemon=True)
        self._thread.start()
        self._backend_factory = backend_factory   # tests: a fake input/output backend
        self._hub_options = hub_options or {}
        self._client_options = client_options or {}
        self.mode = None   # "host", "join" or None
        self.hub = None
        self.client = None
        self._client_task = None

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def submit(self, coro) -> concurrent.futures.Future:
        """Runs a coroutine on the runtime's loop (from any thread)."""
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def close(self, timeout=10):
        """Stops sharing and the loop (from the GUI thread, when the app quits)."""
        try:
            self.submit(self.stop()).result(timeout)
        except Exception:
            log.exception("stopping")
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(timeout)
        if not self._thread.is_alive():
            self.loop.close()

    def _backend(self):
        return self._backend_factory() if self._backend_factory else None

    # ------------------------------------------------------------ hub / client
    async def start_host(self, code: str):
        from .hub import Hub

        await self.stop()
        hub = Hub(code, backend=self._backend(), **self._hub_options)
        try:
            await hub.start()
        except OSError as e:
            await hub.stop()
            raise StartError(f"Couldn't start the hub: {e.strerror or e}. Is OmniPointer (or another program) "
                             f"already using port {hub.port} or {hub.ui_port}? Close it, then press Start.") from None
        self.hub, self.mode = hub, "host"
        log.info("sharing as the hub")

    async def start_join(self, code: str, host: str | None = None, controller: bool = False):
        from .client import Client

        await self.stop()
        client = Client(code, host=host or None, backend=self._backend(), want_controller=controller,
                        **self._client_options)
        self.client, self.mode = client, "join"
        self._client_task = asyncio.get_running_loop().create_task(client.run())
        log.info("joining group %s%s", code, f" at {host}" if host else "")

    async def stop(self):
        hub, client, task = self.hub, self.client, self._client_task
        self.hub = self.client = self._client_task = None
        self.mode = None
        if hub:
            await hub.stop()
        if client:
            client.stop()
            if task:
                # A client that's still connecting is cancelled rather than waited for.
                done, _ = await asyncio.wait({task}, timeout=2)
                if not done:
                    task.cancel()
                    done, _ = await asyncio.wait({task}, timeout=3)
                if not done:
                    log.warning("the connection to the hub didn't close in time")
                elif not task.cancelled() and task.exception():
                    log.error("the connection to the hub ended with an error", exc_info=task.exception())

    def set_paused(self, paused: bool):
        c = self.client
        if c:
            self.loop.call_soon_threadsafe(c.pause if paused else c.resume)

    # ------------------------------------------------------------ what the window shows
    async def snapshot(self) -> dict:
        if self.hub:
            st = self.hub.ui_state()
            devices = []
            for d in st["devices"]:
                devices.append({"id": d["id"], "name": d["name"], "platform": d["platform"], "online": d["online"],
                                "status": d.get("status", ""), "local": d["id"] == self.hub.local_id,
                                "active": d["id"] == st.get("active")})
            return {"mode": "host", "code": self.hub.code, "ui_url": self.hub.ui_url, "devices": devices,
                    "lan_blocked": self.hub.lan_blocked}
        if self.client:
            c = self.client
            return {"mode": "join", "code": c.code, "connected": c.connected.is_set(), "paused": c.paused,
                    "hub_name": c.hub_name, "hub_host": c.hub_host, "controller": c.want_controller,
                    "lan_blocked": c.lan_blocked}
        return {"mode": None}

    # ------------------------------------------------------------ "Add a phone or TV"
    async def add_device(self, req: A.Request, report) -> str:
        """Sets up a phone or TV and joins it to this group. Returns what to tell the user at the end."""
        apk = A.bundled_apk()
        if apk is None:
            raise A.SetupError("This copy of OmniPointer doesn't include the Android app. Download "
                               "OmniPointer-Android.apk from the OmniPointer website instead.")
        if self.hub:
            code, me = self.hub.code, self.hub.name
        elif self.client:
            code, me = self.client.code, self.client.name
        else:
            raise A.SetupError("Start OmniPointer first (Host or Join), then add the phone or TV.")
        dev = await A.connect(req, report, f"OmniPointer@{me}")
        try:
            await A.install(dev, apk, report)
            tv = await A.switch_on(dev, report)
            report("join", "running", "")
            if not self.hub:
                # This computer joins a hub elsewhere: the device finds the hub the way this computer does.
                await A.join(dev, code, (self.client.host or "") if self.client else "", req.name, tv)
                report("join", "done", "")
                return "It's set up and joins your group by itself."
            # Find the hub on the Wi-Fi first (keeps working if this computer's address changes). If that
            # doesn't reach it, give it this computer's address.
            started = self.loop.time()
            await A.join(dev, code, "", req.name, tv)
            name = await self._joined(dev.host, started)
            ip = A.local_ip_toward(dev.host or "192.0.2.1")
            if not name and ip:
                report("join", "running", "Looking for this computer at its address instead…")
                started = self.loop.time()
                await A.join(dev, code, ip, req.name, tv)
                name = await self._joined(dev.host, started)
            if not name:
                raise A.SetupError("OmniPointer is set up on the device, but it hasn't joined yet. Check that it's "
                                   "on the same Wi-Fi as this computer, and that Windows Firewall (or macOS) lets "
                                   "OmniPointer accept connections on private networks.")
            report("join", "done", "")
            return f"{name} joined your group. Drag its screen into place in Arrange screens."
        finally:
            await dev.close()

    async def _joined(self, host: str | None, since: float, timeout: float | None = None) -> str | None:
        """The name of the device from `host` (any phone or TV, for USB) that joined after `since`."""
        end = self.loop.time() + (JOIN_WAIT if timeout is None else timeout)
        while self.loop.time() < end and self.hub:
            hub = self.hub
            for dev_id, when in list(hub.joined.items()):
                dev = hub.router.devices.get(dev_id)
                if when < since or not dev or not dev.online:
                    continue
                if (hub.peers.get(dev_id) == host) if host else dev.platform in ("android", "firetv"):
                    return dev.name
            await asyncio.sleep(0.5)
        return None


def saved_code() -> str:
    """The Group ID this computer used last: as the hub, or to join one."""
    return config.load("hub.json").get("code") or config.load("client.json").get("code") or ""
