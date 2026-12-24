"""A stand-in OmniPointer hub that walks one Android device through a short demo of what its accessibility service
does, for the video Google Play's accessibility declaration asks for (and for store screenshots). It sends the device
the same messages the real hub does: the pointer appears and glides in, a click goes Home, a drag opens the app list,
the wheel scrolls it, keys type into its search box, and a right-click goes Back. Nothing on this computer is
captured or moved, so the device's screen recording shows only the demo.

    python scripts/play_demo_hub.py

It prints a Group ID and this computer's addresses. On the device, in OmniPointer: enter that Group ID, put one of
the addresses in "Hub IP", tap Connect and turn on the accessibility service (after the disclosure). Start the
screen recording, then press Enter here to play the demo; press Enter again to replay it, Ctrl+C to stop. Run it
from the repository folder: it uses omnipointer/crypto.py.
"""
import argparse
import asyncio
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from omnipointer import crypto  # noqa: E402

HUB_PORT = 47811   # the hub's port (android Connection.kt HUB_PORT)


class Device:
    def __init__(self, ch: crypto.SecureChannel, hello: dict):
        self.ch = ch
        self.name = hello.get("name", "device")
        self.w, self.h = hello["monitors"][0][2:4]
        self.accepting = bool(hello.get("accepting"))
        self.reason = hello.get("reason", "")

    def send(self, **msg) -> None:
        self.ch.send(msg)

    def pos(self, fx: float, fy: float) -> None:
        self.send(t="pos", x=round(fx * self.w), y=round(fy * self.h))


async def glide(d: Device, a, b, seconds: float = 0.8, steps: int = 40) -> None:
    for i in range(1, steps + 1):
        f = i / steps
        f = f * f * (3 - 2 * f)   # ease in and out
        d.pos(a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
        await asyncio.sleep(seconds / steps)


async def click(d: Device, button: str = "left") -> None:
    d.send(t="btn", b=button, down=True)
    await asyncio.sleep(0.06)
    d.send(t="btn", b=button, down=False)


async def drag(d: Device, a, b, seconds: float = 0.5) -> None:
    d.pos(*a)
    d.send(t="btn", b="left", down=True)
    await glide(d, a, b, seconds, 25)
    d.send(t="btn", b="left", down=False)


async def wheel(d: Device, dy: float, times: int) -> None:
    for _ in range(times):
        d.send(t="wheel", dx=0, dy=dy)
        await asyncio.sleep(0.35)


async def type_text(d: Device, text: str) -> None:
    for ch in text.lower():
        k = "space" if ch == " " else ch
        d.send(t="key", k=k, down=True)
        d.send(t="key", k=k, down=False)
        await asyncio.sleep(0.18)


async def demo(d: Device) -> None:
    print(f"Playing the demo on {d.name} ({d.w}x{d.h})...")
    d.send(t="enter")
    await glide(d, (0.02, 0.45), (0.5, 0.45), 1.2)        # the pointer arrives from the computer's side
    await asyncio.sleep(0.8)
    await click(d, "middle")                               # middle click: Home
    await asyncio.sleep(1.2)
    await glide(d, (0.5, 0.45), (0.5, 0.82), 0.7)
    await drag(d, (0.5, 0.82), (0.5, 0.3), 0.45)          # drag up: the app list
    await asyncio.sleep(1.2)
    await wheel(d, -1, 4)                                  # the wheel scrolls it...
    await asyncio.sleep(0.6)
    await wheel(d, 1, 4)                                   # ...and back
    await asyncio.sleep(0.8)
    await glide(d, (0.5, 0.45), (0.5, 0.11), 0.8)          # the search box at the top of the app list
    await click(d)
    await asyncio.sleep(1.0)
    await type_text(d, "settings")                         # typing with the computer's keyboard
    await asyncio.sleep(1.5)
    await glide(d, (0.5, 0.11), (0.5, 0.5), 0.6)
    await click(d, "right")                                # right click: Back
    await asyncio.sleep(0.6)
    await click(d, "right")
    await asyncio.sleep(1.0)
    await glide(d, (0.5, 0.5), (0.02, 0.45), 1.0)          # and back to the computer
    d.send(t="leave")
    print("Done.")


async def serve(code: str, port: int, bind: str, auto: bool) -> None:
    master = crypto.derive_master(code)
    devices: asyncio.Queue = asyncio.Queue()

    async def handle(reader, writer):
        try:
            ch = await crypto.server_handshake(reader, writer, master)
            hello = await ch.recv()
            if hello.get("t") != "hello":
                ch.close()
                return
            ch.send({"t": "welcome", "hub": "demo", "name": "OmniPointer demo"})
            ch.send({"t": "options", "clipboard": False})
            d = Device(ch, hello)
            await devices.put(d)
            while True:   # the device pings every 2 s and gives up after 10 s of silence
                msg = await ch.recv()
                t = msg.get("t")
                if t == "ping":
                    ch.send({"t": "pong"})
                elif t == "status":
                    d.accepting, d.reason = bool(msg.get("accepting")), msg.get("reason", "")
                    print(f"{d.name}: {'ready' if d.accepting else 'not accepting (' + d.reason + ')'}")
                elif t == "monitors":
                    d.w, d.h = msg["monitors"][0][2:4]
        except (asyncio.IncompleteReadError, ConnectionError, crypto.AuthError) as e:
            print(f"Device disconnected: {e.__class__.__name__}")

    server = await asyncio.start_server(handle, bind, port)
    print(f"Group ID: {code}")
    addresses = sorted({ai[4][0] for ai in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)})
    print("Hub IP (any that the device can reach): " + ", ".join(addresses) + "  (Android emulator: 10.0.2.2)")
    print("Waiting for the device...")
    async with server:
        d = await devices.get()
        print(f"Connected: {d.name} ({d.w}x{d.h}), "
              f"{'ready' if d.accepting else 'accessibility service off or screen off'}")
        if auto:   # play once, as soon as the device accepts the pointer
            while not d.accepting:
                await asyncio.sleep(0.5)
                while not devices.empty():
                    d = devices.get_nowait()
            await asyncio.sleep(1.0)
            await demo(d)
            d.ch.close()   # closing the server waits for its connections
            return
        loop = asyncio.get_running_loop()
        while True:
            await loop.run_in_executor(None, input, "Press Enter to play the demo (Ctrl+C to stop): ")
            while not devices.empty():
                d = devices.get_nowait()   # the device reconnected
            if not d.accepting:
                print(f"{d.name} isn't accepting the pointer: {d.reason or 'accessibility service off'}.")
                continue
            await demo(d)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--code", default=crypto.generate_code(), help="the Group ID to use (default: a new one)")
    p.add_argument("--port", type=int, default=HUB_PORT)
    p.add_argument("--bind", default="0.0.0.0", help="127.0.0.1 for an emulator on this computer")
    p.add_argument("--auto", action="store_true", help="play once, as soon as the device is ready, then exit")
    args = p.parse_args()
    try:
        asyncio.run(serve(args.code, args.port, args.bind, args.auto))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
