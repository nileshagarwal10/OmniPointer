import asyncio
import errno
import json
import os
import socket
import struct
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

os.environ["OMNIPOINTER_HOME"] = tempfile.mkdtemp(prefix="omp-test-")

from omnipointer.client import Client  # noqa: E402
from omnipointer.crypto import (AuthError, SecureChannel, client_handshake, derive_master,  # noqa: E402
                                generate_code, server_handshake)
from omnipointer.hub import Hub  # noqa: E402
from omnipointer.platforms.fake import FakeBackend  # noqa: E402


def free_port(kind=socket.SOCK_STREAM):
    s = socket.socket(socket.AF_INET, kind)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


async def wait_for(pred, timeout=5.0):
    end = asyncio.get_running_loop().time() + timeout
    while not pred():
        if asyncio.get_running_loop().time() > end:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.02)


class CryptoTests(unittest.IsolatedAsyncioTestCase):
    async def test_roundtrip_and_wrong_code(self):
        good = derive_master("ABCDE-FGHJK")
        bad = derive_master("ZZZZZ-ZZZZZ")
        got = asyncio.Queue()

        async def handler(r, w):
            ch = await server_handshake(r, w, good)
            try:
                await got.put(await ch.recv())
            except AuthError as e:
                await got.put(e)
            ch.close()

        srv = await asyncio.start_server(handler, "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        for key, expect_ok in ((good, True), (bad, False)):
            r, w = await asyncio.open_connection("127.0.0.1", port)
            ch = await client_handshake(r, w, key)
            ch.send({"t": "hello", "x": 1})
            res = await asyncio.wait_for(got.get(), 5)
            if expect_ok:
                self.assertEqual(res, {"t": "hello", "x": 1})
            else:
                self.assertIsInstance(res, AuthError)
            ch.close()
        srv.close()

    def test_generated_codes(self):
        c = generate_code()
        self.assertRegex(c, r"^[A-Z2-9]{5}-[A-Z2-9]{5}$")
        self.assertEqual(derive_master(c), derive_master(c.lower().replace("-", " ")))

    async def test_a_reset_while_a_frame_is_arriving_ends_recv(self):
        reader = asyncio.StreamReader()
        ch = SecureChannel(reader, None, bytes(32), bytes(32))
        receiving = asyncio.create_task(ch.recv())
        reader.feed_data(struct.pack(">I", 1000) + b"x" * 10)   # a big frame starts arriving
        await asyncio.sleep(0)
        reader.feed_data(b"y" * 10)                    # more of it wakes recv() up...
        reader.set_exception(ConnectionResetError())   # ...and the link is reset before recv() runs again
        with self.assertRaises(ConnectionResetError):
            await asyncio.wait_for(receiving, 2)


class EndToEndTests(unittest.IsolatedAsyncioTestCase):
    async def test_hub_and_client_over_lan(self):
        code = generate_code()
        hub_b = FakeBackend([(0, 0, 1920, 1080)])
        hub_b.platform = "windows"
        mac_b = FakeBackend([(0, 0, 1440, 900)])
        mac_b.platform = "macos"
        udp = free_port(socket.SOCK_DGRAM)
        hub = Hub(code, name="pc", port=free_port(), ui_port=free_port(), backend=hub_b,
                  discovery_port=udp, state_file="hub-test.json")
        hub.local_id = "pc"
        await hub.start()
        client = Client(code, port=hub.port, name="mac", backend=mac_b, discovery_port=udp)
        client.dev_id = "mac"
        task = asyncio.create_task(client.run())
        try:
            await asyncio.wait_for(client.connected.wait(), 10)  # found via UDP discovery
            await wait_for(lambda: "mac" in hub.router.devices and hub.router.devices["mac"].online)
            self.assertEqual(hub.router.controller, "pc")
            self.assertIn(("capture", True), hub_b.calls)

            # Physical mouse on the PC hits the right edge -> pointer jumps to the Mac.
            hub_b.emit({"t": "edge", "side": "right", "x": 1919, "y": 450})
            await wait_for(lambda: ("pos", 0, 450) in mac_b.calls)
            self.assertTrue(hub_b.grabbed)
            hub_b.emit({"t": "move", "dx": 25, "dy": -50})
            hub_b.physical_key("ctrl_l", True)
            hub_b.physical_key("c", True)
            hub_b.physical_button("left", True)
            await wait_for(lambda: ("btn", "left", True) in mac_b.calls)
            self.assertIn(("pos", 25, 400), mac_b.calls)
            self.assertIn(("key", "cmd_l", True), mac_b.calls)  # Ctrl -> Cmd on the Mac

            # Ctrl+Alt+Shift+Q on the controller brings the pointer home and releases held input.
            for k in ("alt_l", "shift_l", "q"):
                hub_b.physical_key(k, True)
            await wait_for(lambda: not hub_b.grabbed)
            await wait_for(lambda: ("btn", "left", False) in mac_b.calls)
            self.assertIn(("key", "cmd_l", False), mac_b.calls)
            self.assertNotIn(("key", "q", True), mac_b.calls)
            # Releasing the chord afterwards must not leak to either side.
            for k in ("q", "shift_l", "alt_l", "ctrl_l", "c"):
                self.assertTrue(hub_b.physical_key(k, False))

            # Ctrl+Alt+F2 (device #2 = the Mac) jumps straight there from the PC.
            hub_b.physical_key("ctrl_l", True)
            hub_b.physical_key("alt_l", True)
            self.assertTrue(hub_b.physical_key("f2", True))
            await wait_for(lambda: hub.router.active == "mac" and hub_b.grabbed)
            self.assertFalse(hub_b.physical_key("ctrl_l", False))  # pressed locally: released locally
            self.assertFalse(hub_b.physical_key("alt_l", False))
            hub_b.physical_key("ctrl_l", True)
            hub_b.physical_key("alt_l", True)
            hub_b.physical_key("f1", True)
            await wait_for(lambda: hub.router.active == "pc" and not hub_b.grabbed)
            for k in ("f1", "alt_l", "ctrl_l"):
                hub_b.physical_key(k, False)

            # Layout UI API (token protected).
            base = f"http://127.0.0.1:{hub.ui_port}"

            def get_state(token):
                req = urllib.request.Request(base + "/api/state", headers={"X-OMP-Token": token})
                return json.loads(urllib.request.urlopen(req, timeout=5).read())

            def post(path, body):
                req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                             headers={"X-OMP-Token": hub.ui_token,
                                                      "Content-Type": "application/json"})
                return json.loads(urllib.request.urlopen(req, timeout=5).read())

            st = await asyncio.to_thread(get_state, hub.ui_token)
            self.assertEqual({d["id"] for d in st["devices"]}, {"pc", "mac"})
            self.assertEqual(st["code"], code)
            with self.assertRaises(urllib.error.HTTPError) as cm:
                await asyncio.to_thread(get_state, "wrong")
            self.assertEqual(cm.exception.code, 401)
            html = await asyncio.to_thread(lambda: urllib.request.urlopen(base + "/", timeout=5).read())
            self.assertIn(b"OmniPointer", html)

            # While the page asks for them, every device sends small previews of its screens.
            def get(path, token):
                req = urllib.request.Request(base + path, headers={"X-OMP-Token": token})
                return urllib.request.urlopen(req, timeout=5).read()

            await asyncio.to_thread(get, "/api/state?snaps=1", hub.ui_token)
            await wait_for(lambda: hub.ui_snapshot("mac", 0) and hub.ui_snapshot("pc", 0))
            self.assertTrue((await asyncio.to_thread(get, "/api/snap?d=mac&i=0", hub.ui_token)).startswith(b"\x89PNG"))
            st = await asyncio.to_thread(get_state, hub.ui_token)
            self.assertEqual(len(next(d for d in st["devices"] if d["id"] == "mac")["snaps"]), 1)
            with self.assertRaises(urllib.error.HTTPError) as cm:
                await asyncio.to_thread(get, "/api/snap?d=mac&i=0", "wrong")
            self.assertEqual(cm.exception.code, 401)

            # Drag the Mac above the PC in the UI, then cross the top edge.
            await asyncio.to_thread(post, "/api/layout", {"devices": [{"id": "mac", "x": 0, "y": -900, "scale": 1}]})
            hub_b.emit({"t": "edge", "side": "top", "x": 100, "y": 0})
            await wait_for(lambda: ("pos", 100, 899) in mac_b.calls)

            # Hand control to the Mac's own mouse & keyboard from the UI.
            await asyncio.to_thread(post, "/api/controller", {"id": "mac"})
            await wait_for(lambda: mac_b.callback is not None)
            self.assertIsNone(hub_b.callback)
            mac_b.emit({"t": "edge", "side": "bottom", "x": 100, "y": 899})
            await wait_for(lambda: hub.router.active == "pc")
            await wait_for(lambda: mac_b.grabbed)

            # A device that requested control (e.g. Android trackpad) can hand it back.
            client.agent.emit({"t": "release_controller"})
            await wait_for(lambda: hub.router.controller == "pc")
            await wait_for(lambda: mac_b.callback is None and hub_b.callback is not None)

            # Wrong Group ID is rejected.
            bad = Client("WRONG-CODE9", host="127.0.0.1", port=hub.port, backend=FakeBackend())
            bad.dev_id = "intruder"
            await asyncio.wait_for(bad.run(once=True), 10)
            self.assertNotIn("intruder", hub.router.devices)
        finally:
            client.stop()
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            await hub.stop()


class DisconnectTests(unittest.IsolatedAsyncioTestCase):
    """The layout page's Disconnect button, and reconnecting from the device afterwards."""

    async def test_disconnected_device_stays_out_until_reconnected_by_hand(self):
        code = generate_code()
        hub = Hub(code, name="pc", port=free_port(), backend=FakeBackend(), discovery=False, web_ui=False,
                  state_file="hub-disconnect.json")
        hub.local_id = "pc"
        await hub.start()
        client = Client(code, host="127.0.0.1", port=hub.port, name="mac", backend=FakeBackend())
        client.dev_id = "mac"
        task = asyncio.create_task(client.run())
        try:
            await wait_for(lambda: "mac" in hub.router.devices and hub.router.devices["mac"].online)
            hub.ui_disconnect("mac")
            await wait_for(lambda: client.paused and not hub.router.devices["mac"].online)
            await asyncio.sleep(1.5)
            self.assertFalse(hub.router.devices["mac"].online)   # it doesn't come back by itself

            client.paused = False   # like an older app that keeps retrying on its own: refused again
            client._wake.set()
            await wait_for(lambda: client.paused)
            self.assertFalse(hub.router.devices["mac"].online)

            client.resume()          # the user reconnects from the device
            await wait_for(lambda: hub.router.devices["mac"].online)
            self.assertNotIn("mac", hub.kicked)
        finally:
            client.stop()
            await asyncio.wait_for(task, 5)
            await hub.stop()


class SlowLookupTests(unittest.IsolatedAsyncioTestCase):
    """A Mac can take many seconds to look up its own host name or address (it goes through mDNS)."""

    async def test_the_layout_page_starts_without_looking_up_names(self):
        def lookup(*args):
            raise AssertionError("looked up a name")

        hub = Hub(generate_code(), name="pc", port=free_port(), ui_port=free_port(), backend=FakeBackend(),
                  discovery=False, state_file="hub-lookup.json")
        with mock.patch("socket.getfqdn", lookup), mock.patch("socket.gethostbyaddr", lookup):
            await hub.start()
        try:
            url = f"http://127.0.0.1:{hub.ui_port}/"
            page = await asyncio.to_thread(lambda: urllib.request.urlopen(url, timeout=5).read())
            self.assertIn(b"Arrange screens", page)
        finally:
            await hub.stop()

    async def test_looking_for_the_hub_keeps_to_its_time_limit(self):
        from omnipointer import discovery

        release = threading.Event()
        self.addCleanup(release.set)

        def stuck_lookup(*args, **kwargs):
            release.wait(5)
            raise OSError("no answer")

        with mock.patch.object(discovery.socket, "getaddrinfo", stuck_lookup):
            started = time.monotonic()
            found = await asyncio.to_thread(discovery.discover, "nobody", 1.0, free_port(socket.SOCK_DGRAM))
            self.assertIsNone(found)
            self.assertLess(time.monotonic() - started, 2.5)

    async def test_stopping_doesnt_wait_for_the_search_for_the_hub(self):
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def stuck_discover(*args):
            entered.set()
            release.wait(5)

        client = Client(generate_code(), name="mac", backend=FakeBackend(), discovery_port=free_port(socket.SOCK_DGRAM))
        with mock.patch("omnipointer.client.discover", stuck_discover):
            task = asyncio.create_task(client.run())
            await wait_for(entered.is_set)
            client.stop()
            await asyncio.wait_for(task, 1)


class LocalNetworkTests(unittest.IsolatedAsyncioTestCase):
    """macOS refuses every packet to the local network until it has let the app on it (Privacy & Security → Local
    Network). The app must say so, rather than look for the hub forever."""

    def test_the_search_tells_packets_that_went_out_from_refused_ones(self):
        from omnipointer import discovery

        refused = OSError(errno.EHOSTUNREACH, "No route to host")
        real_socket = socket.socket

        class KeptOffTheNetwork(real_socket):
            def sendto(self, data, addr):
                if not addr[0].startswith("127."):
                    raise refused
                return super().sendto(data, addr)

        seen = {}
        with mock.patch.object(discovery.socket, "socket", KeptOffTheNetwork):
            self.assertIsNone(discovery.discover("nobody", 0.3, free_port(socket.SOCK_DGRAM), seen))
        self.assertEqual(seen["sent"], 0)
        self.assertIs(seen["error"], refused)
        with mock.patch.object(discovery, "MAC", True):
            self.assertTrue(discovery.keeps_off_lan(refused))
        with mock.patch.object(discovery, "MAC", False):
            self.assertFalse(discovery.keeps_off_lan(refused))   # elsewhere it doesn't mean that

    def test_a_mac_hub_checks_whether_macos_lets_it_on_the_network(self):
        from omnipointer import discovery

        refused = OSError(errno.EHOSTUNREACH, "No route to host")
        real_socket = socket.socket
        connected, refuse = [], [True]

        class Probe(real_socket):
            def connect(self, addr):
                connected.append(addr)
                if refuse[0]:
                    raise refused

        with mock.patch.object(discovery, "MAC", True), mock.patch.object(discovery.socket, "socket", Probe), \
                mock.patch.object(discovery, "local_ip_toward", return_value="192.168.1.5"):
            self.assertTrue(discovery.lan_blocked_now())
            refuse[0] = False
            self.assertFalse(discovery.lan_blocked_now())
        self.assertEqual(connected, [("192.168.1.255", discovery.DISCOVERY_PORT)] * 2)   # a UDP connect sends nothing
        with mock.patch.object(discovery, "MAC", True), mock.patch.object(discovery, "local_ip_toward", return_value=None):
            self.assertFalse(discovery.lan_blocked_now())   # no network at all
        with mock.patch.object(discovery, "MAC", False):
            self.assertFalse(discovery.lan_blocked_now())

    async def test_a_mac_kept_off_the_network_says_so_until_it_is_let_on(self):
        outcome = [{"lan": True, "sent": 0, "error": OSError(errno.EHOSTUNREACH, "No route to host")}]

        def search(tag, timeout, port, seen):
            seen.update(outcome[0])
            time.sleep(0.05)

        client = Client(generate_code(), name="mac", backend=FakeBackend(), discovery_port=free_port(socket.SOCK_DGRAM))
        with mock.patch("omnipointer.client.discover", search), mock.patch("omnipointer.discovery.MAC", True):
            task = asyncio.create_task(client.run())
            try:
                await wait_for(lambda: client.lan_blocked)
                outcome[0] = {"lan": True, "sent": 3}   # Allow: the packets go out, and no hub answers yet
                await wait_for(lambda: not client.lan_blocked, 5)
            finally:
                client.stop()
                await asyncio.wait_for(task, 2)


class TargetSafetyTests(unittest.IsolatedAsyncioTestCase):
    """The pointer must never get stranded on a phone that can't show it."""

    async def asyncSetUp(self):
        self.hub_b = FakeBackend([(0, 0, 1920, 1080)])
        self.hub_b.platform = "windows"
        self.phone_b = FakeBackend([(0, 0, 1080, 2400)])
        self.phone_b.platform = "android"
        self.phone_b.capture_kind = "none"
        code = generate_code()
        self.hub = Hub(code, name="pc", port=free_port(), ui_port=free_port(), backend=self.hub_b,
                       discovery=False, web_ui=False, state_file="hub-safety.json")
        self.hub.local_id = "pc"
        await self.hub.start()
        self.client = Client(code, host="127.0.0.1", port=self.hub.port, name="phone", backend=self.phone_b)
        self.client.dev_id = "phone"
        self.task = asyncio.create_task(self.client.run())
        await asyncio.wait_for(self.client.connected.wait(), 10)
        await wait_for(lambda: "phone" in self.hub.router.devices)
        self.hub.router.set_placement("phone", 1920, 0)
        self.hub_b.emit({"t": "edge", "side": "right", "x": 1919, "y": 100})
        await wait_for(lambda: self.hub.router.active == "phone")

    async def asyncTearDown(self):
        self.client.stop()
        self.task.cancel()
        try:
            await self.task
        except asyncio.CancelledError:
            pass
        await self.hub.stop()

    async def test_pointer_updates_are_coalesced(self):
        for _ in range(400):
            self.hub_b.emit({"t": "move", "dx": 1, "dy": 1})
        await wait_for(lambda: ("pos", 400, 500) in self.phone_b.calls)
        sent = [c for c in self.phone_b.calls if c[0] == "pos"]
        self.assertLess(len(sent), 40)              # 400 raw moves, a handful of updates
        self.hub_b.emit({"t": "move", "dx": 5, "dy": 0})
        self.hub_b.physical_button("left", True)    # a click flushes the latest position first
        await wait_for(lambda: ("btn", "left", True) in self.phone_b.calls)
        calls = self.phone_b.calls
        self.assertEqual(calls[calls.index(("btn", "left", True)) - 1], ("pos", 405, 500))

    async def test_phone_reporting_screen_off_returns_pointer(self):
        self.client.agent.emit({"t": "status", "accepting": False, "reason": "screen off"})
        await wait_for(lambda: self.hub.router.active == "pc" and not self.hub_b.grabbed)
        self.assertEqual(self.hub.router.devices["phone"].status, "screen off")
        self.hub_b.emit({"t": "edge", "side": "right", "x": 1919, "y": 100})
        await asyncio.sleep(0.2)
        self.assertEqual(self.hub.router.active, "pc")   # can't enter until the screen is back on
        self.client.agent.emit({"t": "status", "accepting": True})
        await wait_for(lambda: self.hub.router.devices["phone"].accepting)
        self.hub_b.emit({"t": "edge", "side": "right", "x": 1919, "y": 100})
        await wait_for(lambda: self.hub.router.active == "phone")

    async def test_silent_phone_releases_pointer(self):
        import omnipointer.hub as hub_mod
        with mock.patch.object(hub_mod, "TARGET_SILENCE", 0.5):
            self.hub._last_seen["phone"] -= 5   # as if the phone stopped answering pings
            await wait_for(lambda: self.hub.router.active == "pc" and not self.hub_b.grabbed, timeout=4)


if __name__ == "__main__":
    unittest.main()
