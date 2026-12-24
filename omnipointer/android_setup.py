"""Sets up OmniPointer on an Android phone, tablet, Fire TV or Android TV from this computer, over ADB.

It installs the Android app that ships inside the desktop app, switches on its accessibility service and
joins the device to this group, so nothing has to be typed on the device.

* TVs (Developer options → ADB debugging, port 5555) use OmniPointer's own ADB client with the key the hub
  uses for the TV's full keyboard, so the TV asks "Allow USB debugging?" only once.
* Phones use Android's Wireless debugging, which pairs with a code, or a USB cable. Both need Google's adb
  tool. It's downloaded from Google the first time, because Google's license doesn't let other apps ship it.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import adb, config
from .discovery import local_ip_toward  # noqa: F401  (part of this module's interface; runtime.py uses it)
from .tvinput import ADB_PORT, KEY_FILE

log = logging.getLogger("omnipointer.android")

PKG = "com.omnipointer.app"
SERVICE = f"{PKG}/{PKG}.OmniAccessibilityService"
APK_NAME = "OmniPointer-Android.apk"
GRANTS = ("android.permission.WRITE_SECURE_SETTINGS",   # the app switches its service back on after updates
          "android.permission.READ_EXTERNAL_STORAGE",    # Android 9 (Fire OS 7) saves received files only with
          "android.permission.WRITE_EXTERNAL_STORAGE")   # both of these; newer Android ignores them
TOOLS_URL = "https://dl.google.com/android/repository/platform-tools-latest-{os}.zip"
USB_WAIT = 8   # seconds to look for a phone on USB
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0   # CREATE_NO_WINDOW: no console flashing up


class SetupError(Exception):
    """Something went wrong that the user can fix; the message says how."""


@dataclass
class Request:
    """What the user entered in "Add a phone or TV"."""
    method: str               # "network": ADB on port 5555 (Fire TV, Android TV); "wireless": pair with a code; "usb"
    address: str = ""         # network: IP[:port]. wireless: IP:port shown on the Wireless debugging screen
    pair_address: str = ""    # wireless: IP:port shown under "Pair device with pairing code"
    pair_code: str = ""
    name: str = ""            # what the device is called in the layout page ("" = its model)


def bundled_apk() -> Path | None:
    """The Android app shipped inside this desktop app; when running from source, a local build."""
    here = Path(__file__).resolve().parent
    candidates = (os.environ.get("OMNIPOINTER_APK"), here / "android" / APK_NAME,
                  here.parent / "website" / "downloads" / APK_NAME,
                  here.parent / "android" / "app" / "build" / "outputs" / "apk" / "full" / "debug" / "app-full-debug.apk")
    return next((Path(c) for c in candidates if c and Path(c).is_file()), None)


def parse_address(text: str, default_port: int | None = ADB_PORT) -> tuple[str, int]:
    """'10.0.0.87' or '10.0.0.87:37099' -> (host, port)."""
    text = (text or "").strip()
    m = re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9.\-]*)(?::(\d{1,5}))?", text)
    if not m:
        raise SetupError(f"“{text}” isn't an address like 192.168.1.20" if text else "Enter the IP address.")
    host, port = m.group(1), m.group(2)
    if port is None:
        if default_port is None:
            raise SetupError(f"Add the port too, like {host}:37099 (the number after the colon on the device).")
        return host, default_port
    if not 0 < int(port) < 65536:
        raise SetupError(f"{port} isn't a port number.")
    return host, int(port)


def sh_quote(text: str) -> str:
    """Quotes a value for the device's shell."""
    return "'" + str(text).replace("'", "'\\''") + "'"


# ---------------------------------------------------------------- talking to the device
class BuiltinAdb:
    """OmniPointer's own ADB client, over the network: Fire TV, Android TV, anything with ADB on port 5555."""

    def __init__(self, conn: adb.AdbConnection, host: str):
        self.conn = conn
        self.host = host

    @classmethod
    async def connect(cls, host: str, port: int, name: str, report) -> "BuiltinAdb":
        key = await asyncio.to_thread(adb.AdbKey.load_or_create, config.config_dir() / KEY_FILE)
        prompted = []

        def on_prompt():
            prompted.append(True)
            report("connect", "done", "")
            report("allow", "running", 'On the device, tick "Always allow from this computer" and choose Allow.')
        try:
            conn = await adb.AdbConnection.connect(host, port, key, name, may_ask=True, on_prompt=on_prompt,
                                                   approval_timeout=120)
        except adb.NotAllowed:
            raise SetupError('Nobody chose Allow on the device in time. Run the setup again and choose Allow '
                             'when it asks "Allow USB debugging?".') from None
        except (OSError, asyncio.TimeoutError, adb.AdbError) as e:
            raise SetupError(f"Couldn't reach {host}:{port} ({_why(e)}). Check that ADB debugging is on "
                             "(Settings → My Fire TV → Developer options) and that the device is on the same "
                             "Wi-Fi as this computer.") from None
        report("connect", "done", "")
        report("allow", "done" if prompted else "skipped", "")
        peer = conn._writer.get_extra_info("peername")
        return cls(conn, peer[0] if peer else host)

    async def shell(self, command: str) -> str:
        return await self.conn.shell(command, timeout=30)

    async def install(self, apk: Path) -> str:
        data = await asyncio.to_thread(apk.read_bytes)
        return await self.conn.install(data)

    async def close(self):
        self.conn.close()


class ToolAdb:
    """Google's adb tool: pairs with Wireless debugging, and reaches phones over USB."""

    def __init__(self, cmd: list[str], serial: str, host: str | None):
        self.cmd = cmd
        self.serial = serial
        self.host = host

    @staticmethod
    def find() -> list[str] | None:
        exe = "adb.exe" if sys.platform == "win32" else "adb"
        home = Path.home()
        sdks = [os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT"),
                os.environ.get("LOCALAPPDATA") and Path(os.environ["LOCALAPPDATA"]) / "Android" / "Sdk",
                home / "Library" / "Android" / "sdk", home / "Android" / "Sdk"]
        candidates = [config.config_dir() / "platform-tools" / exe, shutil.which("adb")]
        candidates += [Path(s) / "platform-tools" / exe for s in sdks if s]
        found = next((Path(c) for c in candidates if c and Path(c).is_file()), None)
        return [str(found)] if found else None

    @staticmethod
    async def download(report) -> list[str]:
        name = {"win32": "windows", "darwin": "darwin"}.get(sys.platform, "linux")
        report("tools", "running", "Getting Android's adb tool from Google (one time, about 7 MB)…")

        def fetch() -> Path:
            folder = config.config_dir()
            part = folder / "platform-tools.zip.part"
            with urllib.request.urlopen(TOOLS_URL.format(os=name), timeout=60) as r, open(part, "wb") as f:
                shutil.copyfileobj(r, f)
            with zipfile.ZipFile(part) as z:
                z.extractall(folder)     # a platform-tools folder
            part.unlink()
            exe = folder / "platform-tools" / ("adb.exe" if sys.platform == "win32" else "adb")
            if sys.platform != "win32":
                exe.chmod(0o755)         # zip files don't keep the executable bit
            return exe
        try:
            exe = await asyncio.to_thread(fetch)
        except (OSError, zipfile.BadZipFile) as e:
            raise SetupError(f"Couldn't download adb from Google ({_why(e)}). Check the internet connection.") from None
        return [str(exe)]

    @staticmethod
    async def run(cmd: list[str], *args: str, timeout: float = 60) -> tuple[int, str]:
        def go():
            return subprocess.run([*cmd, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  stdin=subprocess.DEVNULL, timeout=timeout, creationflags=_NO_WINDOW)
        try:
            r = await asyncio.to_thread(go)
        except subprocess.TimeoutExpired:
            raise SetupError(f"adb {args[0] if args else ''} didn't finish.") from None
        except OSError as e:
            raise SetupError(f"Couldn't run adb ({_why(e)}).") from None
        lines = [ln for ln in (r.stdout + r.stderr).splitlines() if not ln.startswith("* daemon")]
        return r.returncode, "\n".join(lines).strip()

    @classmethod
    async def tool(cls, report) -> list[str]:
        found = await asyncio.to_thread(cls.find)
        if found:
            report("tools", "skipped", "")
        else:
            found = await cls.download(report)
            report("tools", "done", "")

        def start_server():
            # Started on its own, with nothing captured: a server started by a command whose output is being
            # read could keep that output open, and the read would never end.
            subprocess.run([*found, "start-server"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=30, creationflags=_NO_WINDOW)
        try:
            await asyncio.to_thread(start_server)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise SetupError(f"Couldn't start adb ({_why(e)}).") from None
        return found

    @classmethod
    async def wireless(cls, req: Request, report) -> "ToolAdb":
        cmd = await cls.tool(report)
        report("connect", "running", "")
        if req.pair_address or req.pair_code:
            host, port = parse_address(req.pair_address, default_port=None)
            code = re.sub(r"\s", "", req.pair_code)
            if not re.fullmatch(r"\d{6}", code):
                raise SetupError("The pairing code is the 6 digits shown under “Pair device with pairing code”.")
            _, out = await cls.run(cmd, "pair", f"{host}:{port}", code)
            if "Successfully paired" not in out:
                raise SetupError(f"Pairing didn't work: {_last_line(out)}. Open “Pair device with pairing code” "
                                 "again and enter the new address and code.")
        if not req.address.strip():
            raise SetupError("Enter the IP address & port shown on the Wireless debugging screen.")
        host, port = parse_address(req.address, default_port=None)
        serial = f"{host}:{port}"
        _, out = await cls.run(cmd, "connect", serial)
        if "connected to" not in out:
            raise SetupError(f"Couldn't connect to {serial}: {_last_line(out)}. Check the address on the Wireless "
                             "debugging screen (the port changes each time it's switched on).")
        report("connect", "done", "")
        dev = cls(cmd, serial, host)
        await dev._wait_allowed(report)
        return dev

    @classmethod
    async def usb(cls, req: Request, report) -> "ToolAdb":
        cmd = await cls.tool(report)
        report("connect", "running", "")
        loop = asyncio.get_running_loop()
        end = loop.time() + USB_WAIT
        while True:
            _, out = await cls.run(cmd, "devices")
            found = [ln.split("\t") for ln in out.splitlines() if re.search(r"\t(device|unauthorized)$", ln)]
            found = [s for s in found if ":" not in s[0] and "._adb" not in s[0]]   # USB only
            if found or loop.time() >= end:
                break
            await asyncio.sleep(1)   # an adb server that has just started takes a moment to list the phone
        if len(found) != 1:
            raise SetupError("No phone found on USB. Connect one phone with its cable and switch on USB debugging "
                             "(Settings → Developer options). On Windows, the phone maker's USB driver may be needed."
                             if not found else "More than one phone is connected by USB: connect just one.")
        report("connect", "done", "")
        dev = cls(cmd, found[0][0], None)
        await dev._wait_allowed(report)
        return dev

    async def _wait_allowed(self, report, timeout: float = 120):
        asked = False
        for _ in range(int(timeout / 2)):
            _, state = await self.run(self.cmd, "-s", self.serial, "get-state", timeout=15)
            if state.strip() == "device":
                report("allow", "done" if asked else "skipped", "")
                return
            if not asked:
                asked = True
                report("allow", "running", 'On the phone, tick "Always allow from this computer" and tap Allow.')
            await asyncio.sleep(2)
        raise SetupError("The phone didn't allow debugging. Unplug it, plug it in again and tap Allow.")

    async def shell(self, command: str) -> str:
        _, out = await self.run(self.cmd, "-s", self.serial, "shell", command)
        return out

    async def install(self, apk: Path) -> str:
        _, out = await self.run(self.cmd, "-s", self.serial, "install", "-r", "-d", str(apk), timeout=300)
        return out

    async def close(self):
        pass


async def connect(req: Request, report, name: str):
    """Reaches the device the way the user chose; `name` is how this computer introduces itself."""
    if req.method == "network":
        host, port = parse_address(req.address)
        report("connect", "running", "")
        return await BuiltinAdb.connect(host, port, name, report)
    if req.method == "wireless":
        return await ToolAdb.wireless(req, report)
    if req.method == "usb":
        return await ToolAdb.usb(req, report)
    raise SetupError(f"unknown method {req.method!r}")


# ---------------------------------------------------------------- setting it up
async def install(dev, apk: Path, report):
    report("install", "running", "")
    out = await dev.install(apk)
    if "INSTALL_FAILED_UPDATE_INCOMPATIBLE" in out or "signatures do not match" in out:
        report("install", "running", "Replacing an OmniPointer build that was signed differently…")
        await dev.shell(f"pm uninstall {PKG}")
        out = await dev.install(apk)
    if "Success" not in out:
        raise SetupError(f"The device didn't install the app: {_last_line(out)}. If it asked whether to install "
                         "or scan the app, allow it and try again.")
    report("install", "done", "")


async def switch_on(dev, report) -> bool:
    """Grants the app its permissions and switches its accessibility service on. Returns whether it's a TV."""
    report("access", "running", "")
    for permission in GRANTS:
        await dev.shell(f"pm grant {PKG} {permission}")   # best effort: older/newer Android refuse some
    current = (await dev.shell("settings get secure enabled_accessibility_services")).strip()
    if SERVICE not in current and f"{PKG}/.OmniAccessibilityService" not in current:
        value = SERVICE if current in ("", "null") else f"{current}:{SERVICE}"
        await dev.shell(f"settings put secure enabled_accessibility_services {sh_quote(value)}")
    await dev.shell("settings put secure accessibility_enabled 1")
    check = await dev.shell("settings get secure enabled_accessibility_services")
    if SERVICE not in check and f"{PKG}/.OmniAccessibilityService" not in check:
        raise SetupError("The device didn't let OmniPointer switch on its accessibility service. Switch it on in "
                         "Settings → Accessibility → OmniPointer.")
    report("access", "done", "")
    return "android.software.leanback" in await dev.shell("pm list features")


async def join(dev, code: str, host: str, name: str = "", tv: bool = False):
    """Opens the app with the group's details: it saves them and connects (no typing on the device)."""
    extras = f"--es code {sh_quote(code)} --es host {sh_quote(host)}"
    if name:
        extras += f" --es name {sh_quote(name)}"
    if tv:
        extras += " --ez enable_keys true"   # the full keyboard: the hub uses the key allowed above
    # Android brings back the task an earlier `am start` made instead of opening the activity again, because the
    # two intents differ only in their extras; clearing that task makes every call reach the app.
    out = await dev.shell(f"am start --activity-clear-task -n {PKG}/.SetupActivity {extras}")
    if re.search(r"Error|Exception|Activity not started", out):
        raise SetupError(f"The app didn't open: {_last_line(out)}")


def _last_line(text: str) -> str:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return lines[-1][:200] if lines else "no answer"


def _why(e: BaseException) -> str:
    return getattr(e, "strerror", None) or str(e) or type(e).__name__
