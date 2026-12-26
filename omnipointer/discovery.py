"""LAN discovery over UDP broadcast. Only peers that know the Group ID can match the tag."""
from __future__ import annotations

import asyncio
import errno
import json
import logging
import socket
import sys
import threading
import time

log = logging.getLogger("omnipointer.discovery")

DISCOVERY_PORT = 47810
MAC = sys.platform == "darwin"


def keeps_off_lan(err) -> bool:
    """Whether a failed send is macOS keeping this app off the local network. Until the person chooses Allow when
    macOS asks to let it find devices on local networks (and for good after Don't Allow, until they turn it on in
    Privacy & Security → Local Network), every packet to the local network fails with "No route to host"."""
    return MAC and isinstance(err, OSError) and err.errno == errno.EHOSTUNREACH


def lan_blocked_now() -> bool:
    """macOS only: whether it keeps this app off the local network right now. Connecting a UDP socket to an address
    on the network sends nothing, but macOS refuses it while it hasn't let the app on the network, and the first
    time, that brings up its question."""
    if not MAC:
        return False
    ip = local_ip_toward("192.0.2.1")
    if not ip or ip.startswith(("127.", "0.")):
        return False   # no network at all, so nothing to keep it off
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.connect((".".join(ip.split(".")[:3] + ["255"]), DISCOVERY_PORT))
    except OSError as e:
        return keeps_off_lan(e)
    return False


class DiscoveryResponder(asyncio.DatagramProtocol):
    def __init__(self, tag: str, info: dict):
        self.tag = tag
        self.info = info
        self.transport = None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        try:
            msg = json.loads(data)
        except ValueError:
            return
        if msg.get("t") == "discover" and msg.get("g") == self.tag:
            self.transport.sendto(json.dumps({"t": "here", "g": self.tag, **self.info}).encode(), addr)


async def start_responder(tag: str, info: dict, port: int = DISCOVERY_PORT):
    loop = asyncio.get_running_loop()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("0.0.0.0", port))
    transport, _ = await loop.create_datagram_endpoint(lambda: DiscoveryResponder(tag, info), sock=sock)
    return transport


def local_ip_toward(host: str) -> str | None:
    """This computer's address on the network that leads to `host` (no packet is sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((host, 9))
            return s.getsockname()[0]
    except OSError:
        return None


class _NamedAddresses:
    """This computer's IPv4 addresses, looked up by its host name on a side thread. On a Mac the name goes
    through mDNS, which can take many seconds; discovery mustn't wait for that, so it uses the last answer."""

    def __init__(self):
        self.ips: frozenset[str] = frozenset()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def get(self) -> frozenset[str]:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return self.ips
            self._thread = thread = threading.Thread(target=self._lookup, name="omp-hostname", daemon=True)
            thread.start()
        thread.join(0.1)   # Windows answers at once, from its list of network adapters
        return self.ips

    def _lookup(self):
        try:
            infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        except OSError:
            return
        self.ips = frozenset(info[4][0] for info in infos)


_named_addresses = _NamedAddresses()


def _broadcast_addresses():
    addrs = {"255.255.255.255"}
    ips = set(_named_addresses.get())
    route_ip = local_ip_toward("192.0.2.1")   # the address on the default route
    if route_ip:
        ips.add(route_ip)
    for ip in ips:
        if not ip.startswith(("127.", "0.")):
            parts = ip.split(".")
            addrs.add(".".join(parts[:3] + ["255"]))  # assume /24, the common home-LAN case
    return addrs


def discover(tag: str, timeout: float = 2.5, port: int = DISCOVERY_PORT, seen: dict | None = None):
    """Blocking: return (ip, info) of the hub for this group, or None. A `seen` dict gets "lan" (this computer has
    an address on a local network), "sent" (the packets that went out to it) and "error" (the last error sending
    one)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    if hasattr(socket, "SIO_UDP_CONNRESET"):
        sock.ioctl(socket.SIO_UDP_CONNRESET, False)  # Windows: ignore ICMP "port unreachable"
    sock.settimeout(0.5)
    payload = json.dumps({"t": "discover", "g": tag}).encode()
    seen = {} if seen is None else seen
    seen.setdefault("sent", 0)
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            for addr in _broadcast_addresses() | {"127.0.0.1"}:
                if addr not in ("127.0.0.1", "255.255.255.255"):
                    seen["lan"] = True
                try:
                    sock.sendto(payload, (addr, port))
                except OSError as e:
                    if addr != "127.0.0.1":
                        seen["error"] = e
                else:
                    if addr != "127.0.0.1":
                        seen["sent"] += 1
            try:
                while True:
                    data, (ip, _) = sock.recvfrom(4096)
                    msg = json.loads(data)
                    if msg.get("t") == "here" and msg.get("g") == tag:
                        return ip, msg
            except (socket.timeout, ValueError, ConnectionResetError):
                continue
    finally:
        sock.close()
    return None
