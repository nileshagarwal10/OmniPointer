"""Just enough of the ADB protocol to run commands on, and install apps onto, an Android device over the
network.

Fire OS 7.6.6.9+ and 8.1.0.3+ close ADB connections that come from the TV itself, so the TV app can't
start its keyboard helper any more. The hub is another machine on the network, which adbd still
accepts (see tvinput.py). The desktop app's "Add a phone or TV" uses it too (android_setup.py).
"""
from __future__ import annotations

import asyncio
import base64
import logging
import os
import struct
import threading
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa, utils

log = logging.getLogger("omnipointer.adb")

CNXN, AUTH, OPEN, OKAY, CLSE, WRTE = (int.from_bytes(n, "little")
                                      for n in (b"CNXN", b"AUTH", b"OPEN", b"OKAY", b"CLSE", b"WRTE"))
VERSION = 0x01000000
MAX_DATA = 256 * 1024
AUTH_TOKEN, AUTH_SIGNATURE, AUTH_RSAPUBLICKEY = 1, 2, 3
_HEADER = struct.Struct("<6I")
_MAX_PACKET = 1 << 20
_KEY_LOCK = threading.Lock()   # the hub and "Add a phone or TV" may load the key at the same time


class AdbError(Exception):
    pass


class NotAllowed(AdbError):
    """The device doesn't accept this key: it was never allowed there, or nobody answered the prompt."""


class AdbKey:
    """An RSA key for ADB. The first connection with it makes the device ask "Allow USB debugging?"."""

    def __init__(self, private_key):
        self._key = private_key

    @classmethod
    def load_or_create(cls, path) -> "AdbKey":
        with _KEY_LOCK:
            return cls._load_or_create(Path(path))

    @classmethod
    def _load_or_create(cls, path: Path) -> "AdbKey":
        try:
            key = serialization.load_pem_private_key(path.read_bytes(), password=None)
            if isinstance(key, rsa.RSAPrivateKey) and key.key_size == 2048:
                return cls(key)
        except (OSError, ValueError, TypeError):
            pass
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
        tmp = path.with_name(path.name + ".tmp")
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
            f.write(pem)
        os.replace(tmp, path)
        return cls(key)

    def sign(self, token: bytes) -> bytes:
        """adbd checks the token as a SHA-1 digest: a PKCS#1 v1.5 signature over DigestInfo + token."""
        return self._key.sign(token, padding.PKCS1v15(), utils.Prehashed(hashes.SHA1()))

    def public_key(self, name: str) -> bytes:
        """adb's format: base64 of mincrypt's RSAPublicKey struct (little endian), a space and a name."""
        nums = self._key.public_key().public_numbers()
        words = self._key.key_size // 32
        r32 = 1 << 32
        n0inv = -pow(nums.n, -1, r32) % r32       # -1 / n mod 2^32
        rr = pow(2, 64 * words, nums.n)           # R^2 mod n, R = 2^(32 * words)
        raw = (struct.pack("<II", words, n0inv) + nums.n.to_bytes(4 * words, "little")
               + rr.to_bytes(4 * words, "little") + struct.pack("<I", nums.e))
        return base64.b64encode(raw) + b" " + name.encode("utf-8", "replace") + b"\x00"


class AdbConnection:
    """An authenticated connection to a device's adbd. open() starts a service such as "shell:command"."""

    def __init__(self, reader, writer):
        self._reader = reader
        self._writer = writer
        self._streams: dict[int, AdbStream] = {}
        self._next_id = 1
        self._task = None
        self.max_data = 4096
        self.closed = False

    @classmethod
    async def connect(cls, host, port, key: AdbKey, name: str, *, may_ask=False, on_prompt=None,
                      approval_timeout=120.0, timeout=5.0) -> "AdbConnection":
        """Connects and authenticates with `key`.

        If the device doesn't know the key, its user has to allow it. Only with `may_ask` (the user asked
        for this) is the key offered: then `on_prompt` runs and the answer is awaited for `approval_timeout`.
        """
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
        conn = cls(reader, writer)
        try:
            await conn._handshake(key, name, may_ask, on_prompt, approval_timeout, timeout)
        except BaseException:
            conn.close()
            raise
        conn._task = asyncio.get_running_loop().create_task(conn._read_loop())
        return conn

    async def open(self, service: str, on_data=None, on_close=None, timeout=10.0) -> "AdbStream":
        if self.closed:
            raise AdbError("not connected")
        s = AdbStream(self, self._next_id, on_data, on_close)
        self._next_id += 1
        self._streams[s.local_id] = s
        self._send(OPEN, s.local_id, 0, service.encode() + b"\x00")
        try:
            ok = await asyncio.wait_for(s._opened, timeout)
        except asyncio.TimeoutError:
            ok = False
        if not ok:
            self._streams.pop(s.local_id, None)
            raise AdbError(f"the device refused to start {service.split(':', 1)[0]}")
        return s

    async def shell(self, command: str, timeout=10.0) -> str:
        """Runs a command and returns what it printed."""
        out = bytearray()
        done = asyncio.get_running_loop().create_future()
        s = await self.open("shell:" + command, out.extend, lambda: done.done() or done.set_result(None), timeout)
        try:
            await asyncio.wait_for(done, timeout)
        except asyncio.TimeoutError:
            s.close()
            raise AdbError(f"no answer to: {command}") from None
        return out.decode("utf-8", "replace")

    async def install(self, apk: bytes, options: str = "-r -d", timeout=300.0) -> str:
        """Installs an app by streaming the APK to the package manager (Android 7+). Returns its answer:
        "Success", or "Failure [REASON]"."""
        out = bytearray()
        done = asyncio.get_running_loop().create_future()
        s = await self.open(f"exec:cmd package install {options} -S {len(apk)}", out.extend,
                            lambda: done.done() or done.set_result(None))
        s.write(apk)
        try:
            await asyncio.wait_for(done, timeout)
        except asyncio.TimeoutError:
            s.close()
            raise AdbError("the device didn't finish installing the app") from None
        return out.decode("utf-8", "replace").strip()

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self._writer.close()
        except Exception:
            pass
        for s in list(self._streams.values()):
            s._closed()
        self._streams.clear()
        if self._task and self._task is not asyncio.current_task():
            self._task.cancel()

    def _send(self, cmd, arg0, arg1, data=b""):
        if not self.closed:
            self._writer.write(_HEADER.pack(cmd, arg0, arg1, len(data), sum(data) & 0xFFFFFFFF,
                                            cmd ^ 0xFFFFFFFF) + data)

    async def _recv(self):
        cmd, arg0, arg1, n, _, magic = _HEADER.unpack(await self._reader.readexactly(_HEADER.size))
        if magic != cmd ^ 0xFFFFFFFF or n > _MAX_PACKET:
            raise AdbError("bad ADB packet")
        return cmd, arg0, arg1, (await self._reader.readexactly(n) if n else b"")

    async def _handshake(self, key, name, may_ask, on_prompt, approval_timeout, timeout):
        self._send(CNXN, VERSION, MAX_DATA, b"host::\x00")
        signed = asked = False
        while True:
            try:
                cmd, arg0, arg1, data = await asyncio.wait_for(self._recv(),
                                                               approval_timeout if asked else timeout)
            except asyncio.TimeoutError:
                if asked:
                    raise NotAllowed("nobody allowed it on the device") from None
                raise AdbError("the device didn't answer") from None
            except (asyncio.IncompleteReadError, OSError) as e:
                raise AdbError("the device closed the connection") from e
            if cmd == CNXN:
                self.max_data = max(256, min(arg1, MAX_DATA))
                return
            if cmd != AUTH or arg0 != AUTH_TOKEN or asked or len(data) != 20:
                raise AdbError("unexpected reply from the device")
            if not signed:
                signed = True
                self._send(AUTH, AUTH_SIGNATURE, 0, key.sign(data))
            elif may_ask:
                asked = True
                self._send(AUTH, AUTH_RSAPUBLICKEY, 0, key.public_key(name))
                if on_prompt:
                    on_prompt()
            else:
                raise NotAllowed("the device doesn't know this key")

    async def _read_loop(self):
        try:
            while True:
                cmd, arg0, arg1, data = await self._recv()
                s = self._streams.get(arg1)
                if s is None:
                    continue
                if cmd == OKAY:
                    s._okay(arg0)
                elif cmd == WRTE:
                    self._send(OKAY, s.local_id, s.remote_id)
                    s._data(data)
                elif cmd == CLSE:
                    self._streams.pop(arg1, None)
                    s._closed()
        except (asyncio.IncompleteReadError, OSError, AdbError):
            pass
        finally:
            self.close()


class AdbStream:
    """One open service. Writes are queued: the device takes one packet at a time."""

    def __init__(self, conn: AdbConnection, local_id: int, on_data=None, on_close=None):
        self._conn = conn
        self.local_id = local_id
        self.remote_id = 0
        self.closed = False
        self._on_data = on_data
        self._on_close = on_close
        self._opened = asyncio.get_running_loop().create_future()
        self._pending = bytearray()
        self._can_write = False

    def write(self, data: bytes) -> bool:
        if self.closed:
            return False
        self._pending += data
        self._flush()
        return True

    def close(self):
        if not self.closed and self.remote_id:
            self._conn._send(CLSE, self.local_id, self.remote_id)
        self._conn._streams.pop(self.local_id, None)
        self._closed()

    def _flush(self):
        if self._can_write and self._pending and not self.closed:
            chunk = bytes(self._pending[:self._conn.max_data])
            del self._pending[:len(chunk)]
            self._can_write = False
            self._conn._send(WRTE, self.local_id, self.remote_id, chunk)

    def _okay(self, remote_id):
        if not self.remote_id:
            self.remote_id = remote_id
            if not self._opened.done():
                self._opened.set_result(True)
        self._can_write = True
        self._flush()

    def _data(self, data):
        if self._on_data:
            try:
                self._on_data(data)
            except Exception:
                log.exception("ADB stream reader")

    def _closed(self):
        if self.closed:
            return
        self.closed = True
        if not self._opened.done():
            self._opened.set_result(False)
        if self._on_close:
            try:
                self._on_close()
            except Exception:
                log.exception("ADB stream close")
