"""A device that joins a hub's group: receives injected input, and can act as controller."""
from __future__ import annotations

import asyncio
import logging
import threading

from . import config
from .agent import Agent
from .crypto import AuthError, client_handshake, derive_master, group_tag
from .discovery import DISCOVERY_PORT, discover, keeps_off_lan
from .hub import HUB_PORT
from .platforms import get_backend

log = logging.getLogger("omnipointer.client")

PING_INTERVAL = 2  # the hub returns the pointer if the device it is on goes quiet for ~6 s


class Kicked(Exception):
    """The hub disconnected this device on purpose (from its layout page)."""


def _on_daemon_thread(fn, *args) -> asyncio.Future:
    """Runs a blocking call on a thread of its own, so that quitting never waits for it (threads of the default
    executor are waited for when the program exits)."""
    loop = asyncio.get_running_loop()
    fut = loop.create_future()

    def deliver(result, error):
        if fut.done():
            return
        if error:
            fut.set_exception(error)
        else:
            fut.set_result(result)

    def run():
        try:
            result, error = fn(*args), None
        except Exception as e:
            result, error = None, e
        try:
            loop.call_soon_threadsafe(deliver, result, error)
        except RuntimeError:
            pass   # the loop has closed: nobody is waiting any more
    threading.Thread(target=run, name="omp-discover", daemon=True).start()
    return fut


_WOKEN = object()


class Client:
    def __init__(self, code: str, host: str | None = None, port: int = HUB_PORT, name: str | None = None,
                 backend=None, want_controller: bool = False, discovery_port: int = DISCOVERY_PORT):
        self.code = code
        self.host = host
        self.port = port
        self.backend = backend
        self.want_controller = want_controller
        self.discovery_port = discovery_port
        self.dev_id, default_name = config.device_identity()
        self.name = name or default_name
        self.connected = asyncio.Event()
        self.agent = None
        self.paused = False             # disconnected on purpose: wait for resume()
        self.exit_when_kicked = False   # no way to reconnect by hand (no console): stop instead
        self.paused_hint = ""           # how to reconnect, added to the "disconnected" message
        self.hub_name = ""              # the hub it last connected to, and that hub's address
        self.hub_host = ""
        self.lan_blocked = False        # macOS keeps this app off the local network (discovery.keeps_off_lan)
        self._stop = False
        self._manual = True             # the next hello comes from a user action, not a retry
        self._wake = asyncio.Event()
        self._ch = None

    async def run(self, once: bool = False):
        loop = asyncio.get_running_loop()
        self.master = await loop.run_in_executor(None, derive_master, self.code)
        tag = group_tag(self.master)
        self.backend = self.backend or get_backend()
        delay = 1
        while not self._stop:
            if self.paused:
                await self._wake.wait()
                self._wake.clear()
                delay = 1
                continue
            host, port = self.host, self.port
            if not host:
                seen = {}
                found = await self._unless_woken(_on_daemon_thread(discover, tag, 2.5, self.discovery_port, seen))
                if found is _WOKEN:
                    continue   # stop(), pause() or resume() came first
                self._set_lan_blocked(bool(not found and seen.get("lan") and not seen.get("sent")
                                           and keeps_off_lan(seen.get("error"))))
                if not found:
                    log.info("Searching for the hub of this group on the LAN...")
                    await self._sleep(delay)
                    delay = min(delay * 2, 10)
                    continue
                host, port = found[0], int(found[1].get("port", self.port))
            try:
                await self._session(host, port)
                delay = 1
            except Kicked as e:
                self.paused = True
                log.warning("The hub disconnected this device (%s). %s", e, self.paused_hint)
                if self.exit_when_kicked:
                    break
                continue
            except AuthError as e:
                log.error("Hub at %s refused us: %s", host, e)
            except (OSError, asyncio.IncompleteReadError, asyncio.TimeoutError) as e:
                if self.paused or self._stop:
                    continue
                if keeps_off_lan(e):
                    self._set_lan_blocked(True)
                log.warning("Connection to %s:%s lost: %s", host, port, e or type(e).__name__)
            if once or self._stop:
                break
            await self._sleep(delay)
            delay = min(delay * 2, 10)

    async def _sleep(self, seconds):
        """Wait before retrying; pause(), resume() and stop() cut the wait short."""
        try:
            await asyncio.wait_for(self._wake.wait(), seconds)
        except asyncio.TimeoutError:
            pass
        self._wake.clear()

    def _set_lan_blocked(self, blocked: bool):
        if blocked and not self.lan_blocked:
            log.warning("macOS isn't letting OmniPointer on the local network, so it can't reach the hub: choose "
                        "Allow when macOS asks to find devices on local networks, or turn on OmniPointer in System "
                        "Settings → Privacy & Security → Local Network")
        elif self.lan_blocked and not blocked:
            log.info("macOS lets OmniPointer on the local network now")
        self.lan_blocked = blocked

    async def _unless_woken(self, fut):
        """fut's result, or _WOKEN if pause(), resume() or stop() comes first."""
        waker = asyncio.ensure_future(self._wake.wait())
        try:
            done, _ = await asyncio.wait({fut, waker}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            waker.cancel()
        if fut in done:
            return fut.result()
        fut.cancel()
        self._wake.clear()
        return _WOKEN

    def stop(self):
        self._stop = True
        self._drop()

    def pause(self):
        """Disconnect from the hub and stay disconnected until resume()."""
        self.paused = True
        self._drop()

    def resume(self):
        self.paused = False
        self._manual = True
        self._wake.set()

    def _drop(self):
        if self._ch:
            self._ch.close()
        self._wake.set()

    def _hello(self):
        msg = {"t": "hello", "v": 1, "id": self.dev_id, "name": self.name,
               "platform": self.backend.platform, "capture": self.backend.capture_kind,
               "monitors": [list(m) for m in self.backend.monitors()], "manual": self._manual}
        self._manual = False
        return msg

    async def _session(self, host, port):
        loop = asyncio.get_running_loop()
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 5)
        ch = await asyncio.wait_for(client_handshake(reader, writer, self.master), 5)
        self._ch = ch
        if self.paused or self._stop:   # disconnected while this connection was being set up
            self._ch = None
            ch.close()
            return
        self.agent = agent = Agent(self.backend, loop, ch.send)
        pinger = None
        try:
            ch.send(self._hello())
            try:
                welcome = await asyncio.wait_for(ch.recv(), 5)
            except asyncio.IncompleteReadError:
                raise AuthError("hub closed the connection - is the Group ID correct?") from None
            if welcome.get("t") == "bye":
                raise Kicked(welcome.get("reason") or "disconnected")
            if welcome.get("t") != "welcome":
                raise AuthError("unexpected reply")
            log.info("Connected to hub '%s' at %s:%s", welcome.get("name"), host, port)
            self.hub_name, self.hub_host = str(welcome.get("name") or "the hub")[:64], host
            self._set_lan_blocked(False)
            self.connected.set()
            if self.want_controller:
                ch.send({"t": "request_controller"})
            pinger = asyncio.create_task(self._pinger(ch))
            while True:
                msg = await asyncio.wait_for(ch.recv(), 4 * PING_INTERVAL)
                t = msg.get("t")
                if t == "bye":
                    raise Kicked(msg.get("reason") or "disconnected")
                if t not in ("pong", "welcome"):
                    agent.handle(msg)
        finally:
            self._ch = None
            self.connected.clear()
            if pinger:
                pinger.cancel()
            agent.shutdown()
            ch.close()

    async def _pinger(self, ch):
        loop = asyncio.get_running_loop()
        last = None
        while True:
            await asyncio.sleep(PING_INTERVAL)
            ch.send({"t": "ping"})
            try:
                mons = [list(m) for m in await loop.run_in_executor(None, self.backend.monitors)]
                if last is not None and mons != last:
                    ch.send({"t": "monitors", "monitors": mons})
                last = mons
            except Exception:
                log.exception("monitor refresh")
