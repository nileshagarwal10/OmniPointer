import asyncio
import json
import os
import socket
import tempfile
import unittest
import urllib.error
import urllib.request

os.environ["OMNIPOINTER_HOME"] = tempfile.mkdtemp(prefix="omp-test-")

from omnipointer.client import Client  # noqa: E402
from omnipointer.crypto import AuthError, client_handshake, derive_master, generate_code, server_handshake  # noqa: E402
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
            hub_b.emit({"t": "key", "k": "ctrl_l", "down": True})
            hub_b.emit({"t": "key", "k": "c", "down": True})
            hub_b.emit({"t": "btn", "b": "left", "down": True})
            await wait_for(lambda: ("btn", "left", True) in mac_b.calls)
            self.assertIn(("pos", 25, 400), mac_b.calls)
            self.assertIn(("key", "cmd_l", True), mac_b.calls)  # Ctrl -> Cmd on the Mac

            # Ctrl+Alt+Shift+Q on the controller brings the pointer home and releases held input.
            for k in ("alt_l", "shift_l", "q"):
                hub_b.emit({"t": "key", "k": k, "down": True})
            await wait_for(lambda: not hub_b.grabbed)
            await wait_for(lambda: ("btn", "left", False) in mac_b.calls)
            self.assertIn(("key", "cmd_l", False), mac_b.calls)
            self.assertNotIn(("key", "q", True), mac_b.calls)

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


if __name__ == "__main__":
    unittest.main()
