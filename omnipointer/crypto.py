"""Group-code key derivation and the encrypted, framed channel used over TCP.

Wire format (language neutral, mirrored by the Android app):
  1. client -> server: b"OMP1" + 16 random bytes (client nonce)
  2. server -> client: b"OMP1" + 16 random bytes (server nonce)
  3. keys: c2s = HMAC-SHA256(master, b"c2s" + cn + sn), s2c likewise with b"s2c"
     master = PBKDF2-HMAC-SHA256(normalized group code, b"omnipointer/v1", 200000, 32)
  4. frames: 4-byte big-endian length + AES-256-GCM(JSON), nonce = 4 zero bytes + 8-byte
     big-endian per-direction counter starting at 0 (gives replay/reorder protection).
"""
import asyncio
import hashlib
import hmac
import json
import os
import secrets
import struct

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"OMP1"
SALT = b"omnipointer/v1"
ITERATIONS = 200_000
MAX_FRAME = 1 << 20
CLOSE_GRACE = 3.0   # seconds a closed connection may still spend sending what's queued
_ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"


class AuthError(Exception):
    pass


def normalize_code(code: str) -> str:
    return "".join(c for c in code.upper() if c.isalnum())


def generate_code() -> str:
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(10))
    return f"{raw[:5]}-{raw[5:]}"


def derive_master(code: str) -> bytes:
    norm = normalize_code(code)
    if len(norm) < 6:
        raise ValueError("Group ID must contain at least 6 letters/digits")
    return hashlib.pbkdf2_hmac("sha256", norm.encode(), SALT, ITERATIONS, 32)


def group_tag(master: bytes) -> str:
    """Public identifier used for LAN discovery; does not reveal the code."""
    return hmac.new(master, b"discovery", hashlib.sha256).hexdigest()[:16]


def session_keys(master: bytes, cn: bytes, sn: bytes):
    c2s = hmac.new(master, b"c2s" + cn + sn, hashlib.sha256).digest()
    s2c = hmac.new(master, b"s2c" + cn + sn, hashlib.sha256).digest()
    return c2s, s2c


class SecureChannel:
    def __init__(self, reader, writer, send_key: bytes, recv_key: bytes):
        self.reader = reader
        self.writer = writer
        self._send = AESGCM(send_key)
        self._recv = AESGCM(recv_key)
        self._send_ctr = 0
        self._recv_ctr = 0
        self.closed = False

    @staticmethod
    def _nonce(ctr: int) -> bytes:
        return b"\0\0\0\0" + struct.pack(">Q", ctr)

    def send(self, obj) -> None:
        """Queue a message (non-blocking; safe to call from the event loop)."""
        if self.closed:
            return
        data = json.dumps(obj, separators=(",", ":")).encode()
        ct = self._send.encrypt(self._nonce(self._send_ctr), data, None)
        self._send_ctr += 1
        try:
            self.writer.write(struct.pack(">I", len(ct)) + ct)
            if self.writer.transport.get_write_buffer_size() > 4 * MAX_FRAME:
                self.close()  # peer is not reading; drop rather than buffer forever
        except Exception:
            self.close()

    async def recv(self):
        hdr = await self._read(4)
        (n,) = struct.unpack(">I", hdr)
        if n > MAX_FRAME:
            raise AuthError("frame too large")
        ct = await self._read(n)
        try:
            pt = self._recv.decrypt(self._nonce(self._recv_ctr), ct, None)
        except InvalidTag as e:
            raise AuthError("bad frame (wrong Group ID?)") from e
        self._recv_ctr += 1
        return json.loads(pt)

    async def _read(self, n: int) -> bytes:
        """n bytes. Not StreamReader.readexactly(): when the connection is reset right after part of a frame
        arrives, that misses the error and waits for the rest of the frame forever."""
        data = bytearray()
        while len(data) < n:
            chunk = await self.reader.read(n - len(data))
            if not chunk:
                raise asyncio.IncompleteReadError(bytes(data), n)
            data += chunk
        return bytes(data)

    def close(self):
        if not self.closed:
            self.closed = True
            try:
                self.writer.close()
                # Closing sends what's still queued (a file transfer, say) and stops reading. If the other end
                # has stopped reading too, that never ends: cut the connection off after a moment.
                asyncio.get_running_loop().call_later(CLOSE_GRACE, _abort, self.writer.transport)
            except Exception:
                pass


def _abort(transport):
    try:
        transport.abort()
    except Exception:
        pass   # it finished closing by itself meanwhile (older Pythons can raise for that)


async def _read_hello(reader) -> bytes:
    data = await reader.readexactly(len(MAGIC) + 16)
    if data[:4] != MAGIC:
        raise AuthError("not an OmniPointer peer")
    return data[4:]


async def client_handshake(reader, writer, master: bytes) -> SecureChannel:
    cn = os.urandom(16)
    writer.write(MAGIC + cn)
    await writer.drain()
    sn = await _read_hello(reader)
    c2s, s2c = session_keys(master, cn, sn)
    return SecureChannel(reader, writer, c2s, s2c)


async def server_handshake(reader, writer, master: bytes) -> SecureChannel:
    cn = await _read_hello(reader)
    sn = os.urandom(16)
    writer.write(MAGIC + sn)
    await writer.drain()
    c2s, s2c = session_keys(master, cn, sn)
    return SecureChannel(reader, writer, s2c, c2s)


__all__ = [
    "AuthError", "SecureChannel", "client_handshake", "server_handshake",
    "derive_master", "generate_code", "group_tag", "normalize_code",
]
