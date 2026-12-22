import asyncio
import base64
import os
import re
import shutil
import socket
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("OMNIPOINTER_HOME", tempfile.mkdtemp(prefix="omp-test-"))

from cryptography.exceptions import InvalidSignature  # noqa: E402
from cryptography.hazmat.primitives import hashes  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import padding, rsa, utils  # noqa: E402

from omnipointer import adb  # noqa: E402
from omnipointer import android_setup as A  # noqa: E402
from omnipointer.agent import Agent  # noqa: E402
from omnipointer.client import Client  # noqa: E402
from omnipointer.crypto import generate_code  # noqa: E402
from omnipointer.hub import Hub  # noqa: E402
from omnipointer.platforms.fake import FakeBackend  # noqa: E402
from omnipointer.tvinput import PROMPT  # noqa: E402

APK = "/data/app/com.omnipointer.app-Ab_c9==/base.apk"
JPEG = b"\xff\xd8\xff\xe0fake-preview"


def free_port():
    s = socket.socket()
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


def parse_adb_public_key(data: bytes):
    """Reads a key the way adbd does (mincrypt's RSAPublicKey), checking the precomputed values."""
    raw = base64.b64decode(data.rstrip(b"\x00").split(b" ")[0])
    words, n0inv = struct.unpack_from("<II", raw)
    n = int.from_bytes(raw[8:8 + 4 * words], "little")
    rr = int.from_bytes(raw[8 + 4 * words:8 + 8 * words], "little")
    (e,) = struct.unpack_from("<I", raw, 8 + 8 * words)
    assert words == 64 and (n * n0inv) % (1 << 32) == (1 << 32) - 1 and rr == pow(2, 4096, n)
    return rsa.RSAPublicNumbers(e, n).public_key()


class FakeAdbd:
    """The device side of ADB over TCP: key checks, the "Allow USB debugging?" prompt, `pm path`, the TV
    app's input helper (which records the lines it gets and answers "s" with a preview), installs streamed to
    `cmd package install`, and the pm / settings / am commands the desktop app's setup uses."""

    def __init__(self, approve=True, tv=True):
        self.approve = approve
        self.tv = tv
        self.allowed = []
        self.prompts = 0
        self.lines = []
        self.commands = []        # shell commands run, in order
        self.installs = []        # APKs received
        self.install_answers = []   # what the package manager says, first install first ("Success" after)
        self.settings = {"enabled_accessibility_services": "com.example/.Reader"}
        self.delivered = []       # `am start` commands that reached the app
        self._setup_task = False  # a task started at SetupActivity exists

    def run(self, cmd: str) -> str:
        self.commands.append(cmd)
        if cmd == "pm list features":
            return "feature:android.software.leanback\n" if self.tv else "feature:android.hardware.touchscreen\n"
        m = re.fullmatch(r"settings get secure (\S+)", cmd)
        if m:
            return self.settings.get(m.group(1), "null") + "\n"
        m = re.fullmatch(r"settings put secure (\S+) '?(.*?)'?", cmd)
        if m:
            self.settings[m.group(1)] = m.group(2)
            return ""
        if cmd.startswith("am start"):
            # Like Android: an intent that matches the task an earlier one started (extras don't count) only
            # brings that task back, unless the task is cleared.
            if self._setup_task and "--activity-clear-task" not in cmd:
                return ("Starting: Intent { cmp=com.omnipointer.app/.SetupActivity (has extras) }\n"
                        "Warning: Activity not started, its current task has been brought to the front\n")
            self._setup_task = True
            self.delivered.append(cmd)
            return "Starting: Intent { cmp=com.omnipointer.app/.SetupActivity (has extras) }\n"
        if cmd == "pm uninstall com.omnipointer.app":
            return "Success\n"
        return ""

    async def start(self):
        self.server = await asyncio.start_server(self._conn, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def stop(self):
        self.server.close()
        await self.server.wait_closed()

    async def _conn(self, reader, writer):
        def send(cmd, a0, a1, data=b""):
            writer.write(struct.pack("<6I", cmd, a0, a1, len(data), sum(data), cmd ^ 0xFFFFFFFF) + data)

        async def recv():
            cmd, a0, a1, n, check, magic = struct.unpack("<6I", await reader.readexactly(24))
            data = await reader.readexactly(n) if n else b""
            assert magic == cmd ^ 0xFFFFFFFF and check == sum(data) & 0xFFFFFFFF   # checked below version 1.0.1
            return cmd, a0, a1, data

        def verifies(key, token, sig):
            try:
                key.verify(sig, token, padding.PKCS1v15(), utils.Prehashed(hashes.SHA1()))
                return True
            except InvalidSignature:
                return False

        try:
            cmd, _, _, data = await recv()
            assert cmd == adb.CNXN and data == b"host::\x00"
            token = os.urandom(20)
            send(adb.AUTH, adb.AUTH_TOKEN, 0, token)
            while True:
                cmd, a0, _, data = await recv()
                if a0 == adb.AUTH_SIGNATURE and any(verifies(k, token, data) for k in self.allowed):
                    break
                if a0 == adb.AUTH_SIGNATURE:
                    token = os.urandom(20)
                    send(adb.AUTH, adb.AUTH_TOKEN, 0, token)
                elif a0 == adb.AUTH_RSAPUBLICKEY:
                    self.prompts += 1
                    if self.approve:   # the user chose OK, with "Always allow"
                        self.allowed.append(parse_adb_public_key(data))
                        break
            send(adb.CNXN, 0x01000001, 4096, b"device::ro.product.model=AFTKA;\x00")
            next_id = 100
            installing = {}   # stream id -> [size, bytes so far, peer id]
            while True:
                cmd, a0, a1, data = await recv()
                if cmd == adb.OPEN:
                    service, next_id = data.rstrip(b"\x00").decode(), next_id + 1
                    install = re.fullmatch(r"exec:cmd package install (.*) -S (\d+)", service)
                    if service == "shell:pm path com.omnipointer.app":
                        send(adb.OKAY, next_id, a0)
                        send(adb.WRTE, next_id, a0, f"package:{APK}\n".encode())
                        send(adb.CLSE, next_id, a0)
                    elif service == (f"shell:CLASSPATH={APK} exec app_process /system/bin "
                                     "--nice-name=omnipointer-input com.omnipointer.app.InputHelper"):
                        send(adb.OKAY, next_id, a0)
                        send(adb.WRTE, next_id, a0, b"ready\n")
                    elif install:
                        self.commands.append(f"install {install.group(1)}")
                        installing[next_id] = [int(install.group(2)), bytearray(), a0]
                        send(adb.OKAY, next_id, a0)
                    elif service.startswith("shell:"):
                        out = self.run(service[len("shell:"):])
                        send(adb.OKAY, next_id, a0)
                        if out:
                            send(adb.WRTE, next_id, a0, out.encode())
                        send(adb.CLSE, next_id, a0)
                    else:
                        send(adb.CLSE, 0, a0)
                elif cmd == adb.WRTE and a1 in installing:
                    send(adb.OKAY, a1, a0)
                    size, got, peer = installing[a1]
                    got += data
                    if len(got) >= size:
                        del installing[a1]
                        self.installs.append(bytes(got))
                        answer = self.install_answers.pop(0) if self.install_answers else "Success"
                        send(adb.WRTE, a1, peer, answer.encode() + b"\n")
                        send(adb.CLSE, a1, peer)
                elif cmd == adb.WRTE:
                    send(adb.OKAY, a1, a0)
                    for line in data.decode().splitlines():
                        self.lines.append(line)
                        if line.startswith("s "):
                            send(adb.WRTE, a1, a0, b"shot " + base64.b64encode(JPEG) + b"\n")
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()


class AdbConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_new_key_needs_the_users_ok_once(self):
        tv = await FakeAdbd().start()
        key = adb.AdbKey(rsa.generate_private_key(public_exponent=65537, key_size=2048))
        try:
            with self.assertRaises(adb.NotAllowed):   # never asks unless the user asked for it
                await adb.AdbConnection.connect("127.0.0.1", tv.port, key, "hub")
            self.assertEqual(tv.prompts, 0)
            prompted = []
            conn = await adb.AdbConnection.connect("127.0.0.1", tv.port, key, "hub", may_ask=True,
                                                   on_prompt=lambda: prompted.append(1))
            self.assertEqual(await conn.shell("pm path com.omnipointer.app"), f"package:{APK}\n")
            conn.close()
            conn = await adb.AdbConnection.connect("127.0.0.1", tv.port, key, "hub")   # allowed for good
            conn.close()
            self.assertEqual((prompted, tv.prompts), ([1], 1))
        finally:
            await tv.stop()


class DeviceSetupTests(unittest.IsolatedAsyncioTestCase):
    """The desktop app's "Add a phone or TV", against a TV with ADB debugging on."""

    async def test_the_tv_gets_the_app_switched_on_and_joined_after_one_allow(self):
        tv = await FakeAdbd().start()
        tv.install_answers = ["Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE: signatures do not match]"]
        folder = Path(tempfile.mkdtemp(prefix="omp-apk-"))
        self.addCleanup(shutil.rmtree, folder, True)
        apk = folder / "OmniPointer-Android.apk"
        apk.write_bytes(os.urandom(300_000))   # many ADB packets
        steps = []

        def report(step, state, detail=""):
            steps.append((step, state))
        try:
            dev = await A.connect(A.Request("network", f"127.0.0.1:{tv.port}"), report, "OmniPointer@pc")
            await A.install(dev, apk, report)
            is_tv = await A.switch_on(dev, report)
            await A.join(dev, "K7QX2-MZP9A", "", "Living room's TV", is_tv)
            await dev.close()
            again = await A.connect(A.Request("network", f"127.0.0.1:{tv.port}"), report, "OmniPointer@pc")
            await again.close()
        finally:
            await tv.stop()
        self.assertEqual(tv.prompts, 1)   # the second time, the TV already knows this computer
        self.assertEqual(steps.count(("allow", "running")), 1)
        self.assertEqual(steps[-1], ("allow", "skipped"))
        self.assertEqual(tv.installs, [apk.read_bytes()] * 2)   # a build signed differently was replaced
        self.assertIn("pm uninstall com.omnipointer.app", tv.commands)
        self.assertEqual(tv.settings["enabled_accessibility_services"], "com.example/.Reader:" + A.SERVICE)
        self.assertEqual(tv.settings["accessibility_enabled"], "1")
        self.assertTrue(is_tv)
        self.assertEqual(tv.commands[-1], "am start --activity-clear-task -n com.omnipointer.app/.SetupActivity "
                                          "--es code 'K7QX2-MZP9A' --es host '' --es name 'Living room'\\''s TV' "
                                          "--ez enable_keys true")

    async def test_the_address_given_after_the_wifi_search_reaches_the_app(self):
        tv = await FakeAdbd().start()
        try:
            dev = await A.connect(A.Request("network", f"127.0.0.1:{tv.port}"), lambda *a: None, "OmniPointer@pc")
            await A.join(dev, "K7QX2-MZP9A", "", "", True)          # first: find the hub on the Wi-Fi
            await A.join(dev, "K7QX2-MZP9A", "10.0.0.5", "", True)  # it didn't: here's this computer's address
            await dev.close()
        finally:
            await tv.stop()
        self.assertEqual([re.search(r"--es host '([^']*)'", c).group(1) for c in tv.delivered], ["", "10.0.0.5"])

    async def test_a_tv_nobody_allows_is_explained(self):
        tv = await FakeAdbd(approve=False).start()
        try:
            with mock.patch.object(adb.AdbConnection, "connect", partial_connect(approval_timeout=0.3)):
                with self.assertRaisesRegex(A.SetupError, "choose Allow"):
                    await A.connect(A.Request("network", f"127.0.0.1:{tv.port}"), lambda *a: None, "OmniPointer@pc")
            with self.assertRaisesRegex(A.SetupError, "Couldn't reach"):
                await A.connect(A.Request("network", f"127.0.0.1:{free_port()}"), lambda *a: None, "OmniPointer@pc")
        finally:
            await tv.stop()


def partial_connect(**overrides):
    """AdbConnection.connect with some arguments forced (a short wait for "Allow", say)."""
    real = adb.AdbConnection.connect.__func__

    async def connect(cls, *args, **kw):
        kw.update(overrides)
        return await real(cls, *args, **kw)
    return classmethod(connect)


class TvKeyboardTests(unittest.IsolatedAsyncioTestCase):
    """Fire OS refuses ADB from the TV's own apps, so the hub sends the TV every key over Wi-Fi."""

    async def test_tv_gets_every_key_through_the_hub(self):
        tv = await FakeAdbd().start()
        hub_b = FakeBackend([(0, 0, 1920, 1080)])
        hub_b.platform = "windows"
        tv_b = FakeBackend([(0, 0, 1920, 1080)])
        tv_b.platform, tv_b.capture_kind = "firetv", "none"
        code = generate_code()
        hub = Hub(code, name="pc", port=free_port(), backend=hub_b, discovery=False, web_ui=False,
                  state_file="hub-tvkeys.json", adb_port=tv.port)
        hub.local_id = "pc"
        await hub.start()
        client = Client(code, host="127.0.0.1", port=hub.port, name="tv", backend=tv_b)
        client.dev_id = "tv"
        seen = []
        handle = Agent.handle
        spy = lambda agent, msg: (seen.append(msg), handle(agent, msg))   # noqa: E731
        task = asyncio.create_task(client.run())
        try:
            with mock.patch.object(Agent, "handle", spy):
                await asyncio.wait_for(client.connected.wait(), 10)
                await wait_for(lambda: "tv" in hub.router.devices)
                client.agent.emit({"t": "keys", "on": True})   # "Enable all keyboard keys" on the TV
                await wait_for(lambda: "tv" in hub.tv_inputs and hub.tv_inputs["tv"].ready)
                await wait_for(lambda: {"t": "keys", "state": "ready", "text": ""} in seen)
            self.assertIn({"t": "keys", "state": "asking", "text": PROMPT}, seen)
            self.assertTrue(hub.router.settings["tv"]["tv_keys"])

            hub.router.set_placement("tv", 1920, 0)
            hub_b.emit({"t": "edge", "side": "right", "x": 1919, "y": 100})
            await wait_for(lambda: hub.router.active == "tv")
            for k, down in (("shift_l", True), ("a", True), ("a", False), ("shift_l", False), ("escape", True)):
                hub_b.physical_key(k, down)
            hub_b.emit({"t": "wheel", "dx": 0, "dy": 1})
            await wait_for(lambda: len(tv.lines) == 6)
            self.assertEqual(tv.lines, ["k 1 59 65", "k 1 29 65", "k 0 29 65", "k 0 59 0", "k 1 4 0",
                                        "w 0 100 1.0 0.0"])
            self.assertFalse([c for c in tv_b.calls if c[0] in ("key", "wheel")])   # none went to the app
            hub._send("tv", {"t": "snap", "w": 320})
            await wait_for(lambda: hub.ui_snapshot("tv", 0) == ("image/jpeg", JPEG))

            client.pause()   # e.g. the TV restarted: the hub reconnects by itself, without asking again
            await wait_for(lambda: "tv" not in hub.tv_inputs)
            client.resume()
            await wait_for(lambda: "tv" in hub.tv_inputs and hub.tv_inputs["tv"].ready)
            self.assertEqual(tv.prompts, 1)
        finally:
            client.stop()
            await asyncio.wait_for(task, 5)
            await hub.stop()
            await tv.stop()


if __name__ == "__main__":
    unittest.main()
