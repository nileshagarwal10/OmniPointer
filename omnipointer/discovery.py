"""LAN discovery over UDP broadcast. Only peers that know the Group ID can match the tag."""
from __future__ import annotations

import asyncio
import json
import logging
import socket
import time

log = logging.getLogger("omnipointer.discovery")

DISCOVERY_PORT = 47810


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


def _broadcast_addresses():
    addrs = {"255.255.255.255"}
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                parts = ip.split(".")
                addrs.add(".".join(parts[:3] + ["255"]))  # assume /24, the common home-LAN case
    except OSError:
        pass
    return addrs


def discover(tag: str, timeout: float = 2.5, port: int = DISCOVERY_PORT):
    """Blocking: return (ip, info) of the hub for this group, or None."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    if hasattr(socket, "SIO_UDP_CONNRESET"):
        sock.ioctl(socket.SIO_UDP_CONNRESET, False)  # Windows: ignore ICMP "port unreachable"
    sock.settimeout(0.5)
    payload = json.dumps({"t": "discover", "g": tag}).encode()
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            for addr in _broadcast_addresses() | {"127.0.0.1"}:
                try:
                    sock.sendto(payload, (addr, port))
                except OSError:
                    pass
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
