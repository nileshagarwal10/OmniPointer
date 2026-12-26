import asyncio
import json
import os
import shutil
import socket
import sys
import tempfile
import textwrap
import time
import types
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("OMNIPOINTER_HOME", tempfile.mkdtemp(prefix="omp-test-"))

from omnipointer import android_setup as A  # noqa: E402
from omnipointer import autostart, cli, config, runtime  # noqa: E402
from omnipointer.client import Client  # noqa: E402
from omnipointer.crypto import generate_code  # noqa: E402
from omnipointer.platforms.fake import FakeBackend  # noqa: E402

# Google's adb as far as the setup uses it. It keeps its state in a file next to it and logs every call.
FAKE_ADB = textwrap.dedent(r'''
    import json, sys, pathlib
    path = pathlib.Path(__file__).with_name("state.json")
    st = json.loads(path.read_text())
    args = sys.argv[1:]
    st["log"].append(args)
    out = ""
    if args[0] == "pair":
        st["paired"] = args[2] == "123456"
        out = f"Successfully paired to {args[1]} [guid=adb-R5CT1]" if st["paired"] else "Failed: Wrong password"
    elif args[0] == "connect":
        out = f"connected to {args[1]}" if st["paired"] else f"failed to connect to '{args[1]}': Connection refused"
    elif args[0] == "devices":
        st["listings"] += 1   # a server that has just started lists the USB phone after a moment
        usb = "R5CT12345\tunauthorized\n" if st["listings"] > st["usb_after"] else ""
        out = "List of devices attached\n" + usb + "10.0.0.9:5555\tdevice"
    elif args[2:3] == ["get-state"]:
        st["polls"] += 1
        out = "device" if st["polls"] > st["unauthorized_polls"] else "error: device unauthorized"
    elif args[2:3] == ["install"]:
        out = "Performing Streamed Install\nSuccess"
    elif args[2:3] == ["shell"]:
        cmd = args[3]
        if cmd.startswith("settings get"):
            out = st["services"]
        elif cmd.startswith("settings put secure enabled_accessibility_services"):
            st["services"] = cmd.split(" ", 4)[4].strip("'")
        elif cmd == "pm list features":
            out = "feature:android.hardware.touchscreen"
        elif cmd.startswith("am start"):
            out = "Starting: Intent { cmp=com.omnipointer.app/.SetupActivity }"
    path.write_text(json.dumps(st))
    print("* daemon not running; starting now at tcp:5037")
    print(out)
''')


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class AddressTests(unittest.TestCase):
    def test_addresses_are_read_the_way_devices_show_them(self):
        self.assertEqual(A.parse_address(" 10.0.0.87 "), ("10.0.0.87", 5555))
        self.assertEqual(A.parse_address("10.0.0.87:37099", default_port=None), ("10.0.0.87", 37099))
        with self.assertRaisesRegex(A.SetupError, "Add the port"):
            A.parse_address("10.0.0.87", default_port=None)
        for bad in ("", "10.0.0.87:99999", "http://10.0.0.87", "10.0.0.87 5555"):
            with self.assertRaises(A.SetupError):
                A.parse_address(bad)
        self.assertEqual(A.sh_quote("Mom's TV"), "'Mom'\\''s TV'")


class GoogleAdbTests(unittest.IsolatedAsyncioTestCase):
    """Phones: Wireless debugging (pair, then connect) and USB, through Google's adb."""

    async def asyncSetUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="omp-fake-adb-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        (self.dir / "adb.py").write_text(FAKE_ADB, encoding="utf-8")
        self.state(paired=False, polls=0, unauthorized_polls=0, listings=0, usb_after=0, log=[], services="null")
        p = mock.patch.object(A.ToolAdb, "find", staticmethod(lambda: [sys.executable, str(self.dir / "adb.py")]))
        p.start()
        self.addCleanup(p.stop)
        self.steps = []

    def state(self, **values):
        path = self.dir / "state.json"
        st = json.loads(path.read_text()) if path.exists() else {}
        st.update(values)
        path.write_text(json.dumps(st))
        return st

    def report(self, step, state, detail=""):
        self.steps.append((step, state))

    async def test_a_phone_pairs_over_wifi_and_gets_set_up(self):
        req = A.Request("wireless", "10.0.0.9:41234", "10.0.0.9:37099", "123 456", "Pixel")
        dev = await A.connect(req, self.report, "OmniPointer@pc")
        await A.install(dev, Path(__file__), self.report)
        tv = await A.switch_on(dev, self.report)
        await A.join(dev, "K7QX2-MZP9A", "10.0.0.5", "Pixel", tv)
        log = self.state()["log"]
        self.assertEqual(log[0], ["start-server"])
        self.assertEqual(log[1], ["pair", "10.0.0.9:37099", "123456"])
        self.assertEqual(log[2], ["connect", "10.0.0.9:41234"])
        self.assertIn(["-s", "10.0.0.9:41234", "install", "-r", "-d", str(Path(__file__))], log)
        self.assertEqual(self.state()["services"], A.SERVICE)
        self.assertFalse(tv)
        self.assertEqual(log[-1][3], "am start --activity-clear-task -n com.omnipointer.app/.SetupActivity "
                                     "--es code 'K7QX2-MZP9A' --es host '10.0.0.5' --es name 'Pixel'")
        self.assertEqual(self.steps[:3], [("tools", "skipped"), ("connect", "running"), ("connect", "done")])
        self.assertIn(("allow", "skipped"), self.steps)   # pairing already made the phone trust this computer

    async def test_a_wrong_pairing_code_is_explained(self):
        req = A.Request("wireless", "10.0.0.9:41234", "10.0.0.9:37099", "654321")
        with self.assertRaisesRegex(A.SetupError, "Pairing didn't work"):
            await A.connect(req, self.report, "OmniPointer@pc")
        with self.assertRaisesRegex(A.SetupError, "6 digits"):
            await A.connect(A.Request("wireless", "10.0.0.9:41234", "10.0.0.9:37099", "12345"), self.report, "pc")

    async def test_a_usb_phone_is_used_once_it_allows_this_computer(self):
        self.state(unauthorized_polls=1, usb_after=2)
        dev = await A.connect(A.Request("usb"), self.report, "OmniPointer@pc")
        self.assertEqual(dev.serial, "R5CT12345")   # the Wi-Fi device in the list isn't the USB phone
        self.assertEqual(self.steps[-2:], [("allow", "running"), ("allow", "done")])

    async def test_no_usb_phone_is_explained(self):
        self.state(usb_after=1000)
        with mock.patch.object(A, "USB_WAIT", 0.5), self.assertRaisesRegex(A.SetupError, "No phone found on USB"):
            await A.connect(A.Request("usb"), self.report, "OmniPointer@pc")


class AddDeviceTests(unittest.TestCase):
    """The hub sets up a device and waits for it to join: by itself on the Wi-Fi first, else at this address."""

    def test_a_device_that_cant_find_the_hub_is_given_its_address(self):
        code = generate_code()
        rt = runtime.Runtime(backend_factory=lambda: FakeBackend([(0, 0, 1920, 1080)]),
                             hub_options={"port": free_port(), "discovery": False, "web_ui": False,
                                          "state_file": "hub-add-device.json"})
        self.addCleanup(rt.close)
        rt.submit(rt.start_host(code)).result(10)
        started = []

        class Tv:
            host = "127.0.0.1"

            async def shell(self, cmd):
                if cmd.startswith("am start") and "--es host '127.0.0.1'" in cmd:   # not with host '' (no discovery)
                    b = FakeBackend([(0, 0, 1920, 1080)])
                    b.platform, b.capture_kind = "firetv", "none"
                    c = Client(code, host="127.0.0.1", port=rt.hub.port, name="Living room TV", backend=b)
                    c.dev_id = "tv"
                    started.append((c, asyncio.get_running_loop().create_task(c.run())))
                return ("feature:android.software.leanback" if cmd == "pm list features" else
                        A.SERVICE if cmd.startswith("settings get") else "")

            async def install(self, apk):
                return "Success"

            async def close(self):
                pass

        steps = []
        connect = mock.AsyncMock(return_value=Tv())
        with mock.patch.object(A, "connect", connect), mock.patch.object(A, "bundled_apk", lambda: Path(__file__)), \
                mock.patch.object(runtime, "JOIN_WAIT", 1.5):
            message = rt.submit(rt.add_device(A.Request("network", "127.0.0.1"),
                                              lambda step, state, detail="": steps.append((step, state)))).result(20)
        self.assertEqual(message, "Living room TV joined your group. Drag its screen into place in Arrange screens.")
        self.assertEqual(steps[-1], ("join", "done"))
        self.assertEqual(connect.call_args.args[2], f"OmniPointer@{rt.hub.name}")   # the hub's own ADB name
        for c, task in started:
            c.stop()
            rt.submit(asyncio.wait_for(task, 5)).result(10)


class WindowTests(unittest.TestCase):
    """The app window, run for real against a hub with a fake mouse and keyboard."""

    def setUp(self):
        try:
            import tkinter as tk
            self.root = tk.Tk()
        except Exception as e:   # no screen (CI)
            self.skipTest(f"no display: {e}")
        self.home = Path(tempfile.mkdtemp(prefix="omp-gui-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        p = mock.patch.dict(os.environ, {"OMNIPOINTER_HOME": str(self.home)})
        p.start()
        self.addCleanup(p.stop)
        # The window refreshes the "start at sign-in" entry; never touch the real one from a test run.
        for name, fake in (("is_enabled", lambda: False), ("set_enabled", lambda on: None), ("refresh", lambda: None)):
            p = mock.patch.object(autostart, name, fake)
            p.start()
            self.addCleanup(p.stop)

    def pump(self, until, seconds=10):
        end = time.monotonic() + seconds
        while not until():
            if time.monotonic() > end:
                raise AssertionError("the window didn't get there in time")
            self.root.update()
            time.sleep(0.02)

    def test_host_add_a_tv_page_stop_and_quit(self):
        from omnipointer import gui

        rt = runtime.Runtime(backend_factory=lambda: FakeBackend([(0, 0, 1920, 1080)]),
                             hub_options={"port": free_port(), "ui_port": free_port(), "discovery": False})
        app = gui.App(self.root, rt)
        self.assertEqual(app._view, "setup")
        app.mode_var.set("host")
        app.start()
        self.pump(lambda: app.status.cget("text") == "Sharing: this computer is the hub")
        self.pump(lambda: len(app.tree.get_children()) == 1)
        self.assertRegex(app.code_label.cget("text"), r"^[A-Z0-9]{5}-[A-Z0-9]{5}$")
        self.assertTrue(json.loads((self.home / "app.json").read_text())["running"])

        app.add_device()
        wizard = app.wizard
        wizard.page_tv()
        wizard.address.set("my tv")
        wizard.run(A.Request("network", wizard.address.get()))
        self.assertIn("isn't an address", wizard.error.cget("text"))
        wizard.close()

        app.stop()
        self.pump(lambda: app._view == "setup")
        self.assertFalse(json.loads((self.home / "app.json").read_text())["running"])
        app.quit()
        self.assertFalse(rt._thread.is_alive())

    def test_a_second_launch_shows_the_running_window(self):
        from omnipointer import gui

        shown = []
        port = free_port()
        with mock.patch.object(gui, "CONTROL_PORT", port):
            control = gui.Control(shown.append, port=port)
            try:
                self.assertTrue(gui.ask_running_app("show"))
                self.pump(lambda: shown == ["show"], 5)
            finally:
                control.close()
            self.assertFalse(gui.ask_running_app("show"))
        self.root.destroy()

    def test_a_mac_kept_off_the_network_shows_where_to_allow_it(self):
        from omnipointer import gui

        mac = types.ModuleType("omnipointer.platforms.macos")
        mac.missing_permissions = lambda request=False: []   # Accessibility and Input Monitoring are allowed
        rt = runtime.Runtime(backend_factory=lambda: FakeBackend([(0, 0, 1920, 1080)]),
                             hub_options={"port": free_port(), "ui_port": free_port(), "discovery": False})
        with mock.patch.object(gui, "MAC", True), mock.patch.dict(sys.modules, {"omnipointer.platforms.macos": mac}):
            app = gui.App(self.root, rt)
            snap = {"mode": "join", "code": "K7QX2-MZP9A", "connected": False, "paused": False, "hub_name": "",
                    "lan_blocked": True}
            app._render(snap)
            self.assertEqual(app.perm.winfo_manager(), "pack")
            self.assertEqual(app._perm_frames["Local Network"].winfo_manager(), "pack")
            self.assertEqual(app.perm_rows["Local Network"].cget("text"), "\u2717")
            self.assertIn("Local Network", app.detail.cget("text"))
            app._render(dict(snap, lan_blocked=False))
            self.assertEqual(app.perm.winfo_manager(), "")
            self.assertEqual(app._perm_frames["Local Network"].winfo_manager(), "")
            self.assertIn("running as the hub", app.detail.cget("text"))
            app.quit()


@unittest.skipUnless(sys.platform == "win32", "Windows sign-in entry")
class AutostartTests(unittest.TestCase):
    def test_the_sign_in_entry_starts_this_app_in_the_background(self):
        import winreg

        key = r"Software\OmniPointerTests\Run"
        self.addCleanup(lambda: winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key))
        with mock.patch.object(autostart, "_RUN_KEY", key):
            self.assertFalse(autostart.is_enabled())
            autostart.set_enabled(True)
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                value = winreg.QueryValueEx(k, "OmniPointer")[0]
            self.assertTrue(autostart.is_enabled())
            self.assertTrue(value.endswith("-m omnipointer gui --background"))
            autostart.set_enabled(False)
            self.assertFalse(autostart.is_enabled())


class LaunchTests(unittest.TestCase):
    def test_the_app_opens_its_window_and_old_shortcuts_still_work(self):
        from omnipointer import gui

        home = tempfile.mkdtemp(prefix="omp-launch-")
        self.addCleanup(shutil.rmtree, home, True)
        with mock.patch.dict(os.environ, {"OMNIPOINTER_HOME": home}), \
                mock.patch.object(gui, "main", return_value=0) as window:
            cli.main(["gui", "--background"])
            window.assert_called_with(background=True)
            with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(sys, "stdout", None):
                cli.main(["join", "k7qx2mzp9a"])   # the windowed OmniPointer.exe, from an old "Join" shortcut
            window.assert_called_with(background=False)
            self.assertEqual(config.load("app.json"), {"mode": "join", "running": True, "code": "K7QX2-MZP9A"})


if __name__ == "__main__":
    unittest.main()
