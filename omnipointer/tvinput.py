"""Every keyboard key on a Fire TV, sent by the hub through the TV's ADB debugging.

Before Android 13 an accessibility service can't press arrows, OK or Back in other apps, so the TV app has
a helper that runs as the "shell" user and injects real key events (android/.../InputHelper.kt). The app
starts it through the TV's own ADB where it can, but Fire OS 7.6.6.9+ and 8.1.0.3+ close ADB connections
that come from the TV itself. The hub is another machine, which adbd still accepts: it starts the helper
over Wi-Fi and sends it keys, the mouse wheel and preview requests directly.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import re

from . import config
from .adb import AdbConnection, AdbError, AdbKey, NotAllowed

log = logging.getLogger("omnipointer.tvinput")

ADB_PORT = 5555
PACKAGE = "com.omnipointer.app"
HELPER = "com.omnipointer.app.InputHelper"
KEY_FILE = "adbkey"
PROMPT = 'On the TV, tick "Always allow from this computer" and choose OK.'

# Android key codes, as the TV app's Keys.KEYCODES: each key the way a USB keyboard sends it, Esc = Back.
KEYCODES = {
    **{chr(ord("a") + i): 29 + i for i in range(26)},
    **{str(i): 7 + i for i in range(10)},
    **{f"kp_{i}": 144 + i for i in range(10)},
    **{f"f{i}": 130 + i for i in range(1, 13)},
    "enter": 66, "kp_enter": 160, "backspace": 67, "delete": 112, "tab": 61, "escape": 4,
    "left": 21, "right": 22, "up": 19, "down": 20, "home": 122, "end": 123, "page_up": 92, "page_down": 93,
    "media_play": 85, "media_next": 87, "media_prev": 88, "media_stop": 86,
    "minus": 69, "equal": 70, "bracket_l": 71, "bracket_r": 72, "backslash": 73, "semicolon": 74,
    "quote": 75, "grave": 68, "comma": 55, "period": 56, "slash": 76, "space": 62, "insert": 124, "menu": 82,
    "shift_l": 59, "shift_r": 60, "ctrl_l": 113, "ctrl_r": 114, "alt_l": 57, "alt_r": 58,
    "cmd_l": 117, "cmd_r": 118, "caps_lock": 115, "num_lock": 143, "scroll_lock": 116,
    "print_screen": 120, "pause": 121, "kp_decimal": 158, "kp_multiply": 155, "kp_add": 157,
    "kp_subtract": 156, "kp_divide": 154, "kp_equal": 161, "mute": 164, "vol_down": 25, "vol_up": 24,
}
META = {   # KeyEvent.META_*_ON flags of each held modifier
    "shift_l": 0x41, "shift_r": 0x81, "alt_l": 0x12, "alt_r": 0x22,
    "ctrl_l": 0x3000, "ctrl_r": 0x5000, "cmd_l": 0x30000, "cmd_r": 0x50000,
}
META_CAPS_LOCK_ON = 0x100000


def _apk_path(pm_output: str) -> str:
    paths = [line[8:].strip() for line in pm_output.splitlines() if line.startswith("package:")]
    for p in sorted(paths, key=lambda p: not p.endswith("/base.apk")):
        if re.fullmatch(r"/[\w.+=/-]+\.apk", p):   # it goes into a shell command
            return p
    raise AdbError("OmniPointer isn't installed on the TV")


def _explain(e: BaseException, host: str, port: int) -> str:
    if isinstance(e, NotAllowed):
        return ("Not allowed on the TV. Select \"Enable all keyboard keys\" again and choose OK on the TV "
                "(tick \"Always allow\").")
    if isinstance(e, ConnectionRefusedError):
        return "ADB debugging is off on the TV: Settings > My Fire TV > Developer options > ADB debugging."
    if isinstance(e, (asyncio.TimeoutError, OSError)):
        return f"Can't reach the TV's ADB debugging at {host}:{port}."
    return str(e) or type(e).__name__


class TvInput:
    """The hub's ADB link to one TV: starts the TV app's input helper and feeds it."""

    RETRIES = 5

    def __init__(self, host: str, port: int = ADB_PORT, *, name: str, on_state, on_shot):
        self.host = host
        self.port = port
        self.name = name              # stored with the hub's key on the TV
        self._on_state = on_state     # on_state(state, text); state: off|connecting|asking|ready|failed
        self._on_shot = on_shot       # on_shot(jpeg bytes)
        self.state = "off"
        self.text = ""
        self._conn = None
        self._stream = None
        self._task = None
        self._started = None
        self._buf = bytearray()
        self._held: set[str] = set()
        self._caps = False
        self._pos = (0, 0)
        self._retries = 0
        self._ready_at = 0.0
        self._stopped = False

    @property
    def ready(self) -> bool:
        return self.state == "ready"

    def start(self, may_ask: bool):
        """Connects unless it already is. `may_ask`: the user asked, so the TV may show its prompt."""
        if self.ready or (self._task and not self._task.done()):
            return
        self._stopped = False
        if may_ask:
            self._retries = 0
        self._task = asyncio.get_running_loop().create_task(self._run(may_ask))

    def stop(self):
        self._stopped = True
        if self._task and not self._task.done():
            self._task.cancel()
        self._drop()
        self.state, self.text = "off", ""

    def handle(self, msg: dict) -> bool:
        """Takes the messages the helper does better than the TV app: keys, wheel, previews."""
        t = msg.get("t")
        if t == "pos":
            self._pos = (msg.get("x", 0), msg.get("y", 0))
            return False
        if not self.ready:
            return False
        if t == "key":
            return self._key(str(msg.get("k")), bool(msg.get("down")))
        if t == "wheel":
            x, y = self._pos
            self._write(f"w {x} {y} {float(msg.get('dy', 0))} {float(msg.get('dx', 0))}")
            return True
        if t == "snap":
            self._write(f"s {int(msg.get('w') or 320)}")
            return True
        return False

    def _key(self, k: str, down: bool) -> bool:
        code = KEYCODES.get(k)
        if code is None:
            return False
        if down:
            self._held.add(k)
        else:
            self._held.discard(k)
        if down and k == "caps_lock":
            self._caps = not self._caps
        meta = META_CAPS_LOCK_ON if self._caps else 0
        for h in self._held:
            meta |= META.get(h, 0)
        self._write(f"k {int(down)} {code} {meta}")
        return True

    async def _run(self, may_ask: bool):
        loop = asyncio.get_running_loop()
        self._set("connecting", "")
        try:
            key = await loop.run_in_executor(None, AdbKey.load_or_create, config.config_dir() / KEY_FILE)
            self._conn = await AdbConnection.connect(self.host, self.port, key, self.name, may_ask=may_ask,
                                                     on_prompt=lambda: self._set("asking", PROMPT))
            apk = _apk_path(await self._conn.shell(f"pm path {PACKAGE}"))
            # Fire OS 7 / Android 9: lets the app save received files in Download/OmniPointer. It needs both:
            # without READ, Android 9 gives the app no access to shared storage even with WRITE.
            for perm in ("READ_EXTERNAL_STORAGE", "WRITE_EXTERNAL_STORAGE"):
                try:
                    await self._conn.shell(f"pm grant {PACKAGE} android.permission.{perm}")
                except AdbError:
                    pass
            self._started = loop.create_future()
            self._stream = await self._conn.open(
                f"shell:CLASSPATH={apk} exec app_process /system/bin --nice-name=omnipointer-input {HELPER}",
                self._on_data, self._on_closed)
            try:
                problem = await asyncio.wait_for(self._started, 15)
            except asyncio.TimeoutError:
                problem = "the keyboard helper didn't start"
            if problem:
                raise AdbError(problem)
        except asyncio.CancelledError:
            self._drop()
            raise
        except NotAllowed as e:
            self._drop()
            if may_ask:
                self._set("failed", _explain(e, self.host, self.port))
            else:
                self._set("off", "")   # started by itself: this TV never allowed the hub, so stay quiet
            return
        except (AdbError, OSError, asyncio.TimeoutError) as e:
            self._drop()
            self._set("failed", _explain(e, self.host, self.port))
            if not may_ask:
                self._retry()
            return
        self._ready_at = loop.time()
        self._set("ready", "")

    def _on_data(self, data: bytes):
        self._buf += data
        if len(self._buf) > 8 << 20:
            self._buf.clear()
        while (i := self._buf.find(b"\n")) >= 0:
            line = self._buf[:i].decode("utf-8", "replace").rstrip("\r")
            del self._buf[:i + 1]
            if line == "ready":
                if self._started and not self._started.done():
                    self._started.set_result(None)
            elif line.startswith("shot "):
                try:
                    self._on_shot(base64.b64decode(line[5:], validate=True))
                except ValueError:
                    pass
            elif line.startswith("error"):
                if self._started and not self._started.done():
                    self._started.set_result(f"the keyboard helper failed: {line[6:]}")
                else:
                    log.warning("TV keyboard helper: %s", line)

    def _on_closed(self):
        if self._started and not self._started.done():
            self._started.set_result("the keyboard helper stopped")
        if not self.ready:
            return
        self._drop()
        self._set("off", "")
        if asyncio.get_running_loop().time() - self._ready_at > 60:
            self._retries = 0   # it ran fine for a while
        self._retry()

    def _retry(self):
        """Connects again a little later, quietly (e.g. after a Wi-Fi hiccup): the TV already allowed it."""
        if self._stopped or self._retries >= self.RETRIES:
            return
        self._retries += 1
        asyncio.get_running_loop().call_later(2 * self._retries,
                                              lambda: self._stopped or self.start(may_ask=False))

    def _write(self, line: str):
        if self._stream:
            self._stream.write(line.encode() + b"\n")

    def _drop(self):
        stream, conn = self._stream, self._conn
        self._stream = self._conn = None
        self._buf.clear()
        self._held.clear()
        self._caps = False
        if stream:
            stream.close()
        if conn:
            conn.close()

    def _set(self, state: str, text: str):
        self.state, self.text = state, text
        try:
            self._on_state(state, text)
        except Exception:
            log.exception("TV keyboard state")
