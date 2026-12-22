"""Command line entry point: `omnipointer host | join | info | new-code | permissions`."""
from __future__ import annotations

import argparse
import asyncio
import logging
import platform
import sys
import threading
import webbrowser
from logging.handlers import RotatingFileHandler

from . import __version__, config
from .crypto import derive_master, generate_code, normalize_code

LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
FILE_LOG_FORMAT = "%(asctime)s.%(msecs)03d %(levelname)-7s %(name)s: %(message)s"


def _setup_logging(verbose: bool, to_file: bool, console: bool = True):
    """Console logging, plus a rotating log file for host/join (shared when reporting problems)."""
    handlers = [logging.StreamHandler()] if console else []
    path = None
    if to_file:
        try:
            folder = config.config_dir() / "logs"
            folder.mkdir(exist_ok=True)
            path = folder / "omnipointer.log"
            fh = RotatingFileHandler(path, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
            fh.setFormatter(logging.Formatter(FILE_LOG_FORMAT, "%Y-%m-%d %H:%M:%S"))
            handlers.append(fh)
        except OSError:
            path = None
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, format=LOG_FORMAT,
                        datefmt="%H:%M:%S", handlers=handlers)
    if to_file:
        logging.getLogger("omnipointer").info(
            "OmniPointer %s starting on %s, Python %s%s; log file %s", __version__, platform.platform(),
            platform.python_version(), " (packaged)" if getattr(sys, "frozen", False) else "", path)
    return path


def _set_name(name):
    if name:
        config.device_identity()
        data = config.load("device.json")
        data["name"] = name
        config.save("device.json", data)


def _format_code(code: str) -> str:
    norm = normalize_code(code)
    return f"{norm[:5]}-{norm[5:]}" if len(norm) == 10 else norm


def _mac_permissions_ok() -> bool:
    """Ask macOS for the permissions OmniPointer needs and explain how to grant any that are missing."""
    from .platforms.macos import missing_permissions, permissions_help

    try:
        missing = missing_permissions(request=True)
    except Exception as e:  # never let the check itself stop host/join from starting
        print(f"⚠️  Couldn't check the macOS permissions ({e!r}).\n"
              + permissions_help(["Accessibility", "Input Monitoring"]) + "\n", flush=True)
        return False
    if missing:
        print(permissions_help(missing) + "\n", flush=True)
    return not missing


def _uses_mac_input(args) -> bool:
    return sys.platform == "darwin" and args.backend in (None, "macos")


async def _host(args):
    from .hub import Hub
    from .platforms import get_backend

    state = config.load("hub.json")
    code = args.code or state.get("code") or generate_code()
    derive_master(code)  # validate early
    if _uses_mac_input(args):
        _mac_permissions_ok()
    hub = Hub(code, port=args.port, ui_port=args.ui_port, ui_bind=args.ui_bind,
              backend=get_backend(args.backend) if args.backend else None)
    await hub.start()
    print(f"""
  OmniPointer hub is running
  Group ID : {code}
  Layout UI: {hub.ui_url}
  Join from other devices:  omnipointer join {code}
  Bring the pointer back: Ctrl+Alt+F1 or Ctrl+Alt+Shift+Q   (Mac: Control+Option+F1)
  Jump to screen #N:      Ctrl+Alt+F2 ... F9 (numbers shown in the layout page)
  Log file:  {args.log_path or "(not available)"}
  Stop: Ctrl+C
""", flush=True)
    if not args.no_browser:
        webbrowser.open(hub.ui_url)
    try:
        await asyncio.Event().wait()
    finally:
        await hub.stop()


async def _join(args):
    from .client import Client
    from .platforms import get_backend

    saved = config.load("client.json")
    code = args.code or saved.get("code")
    if not code:
        sys.exit("Give the Group ID shown by the hub:  omnipointer join ABCDE-FGHJK")
    derive_master(code)
    saved["code"] = code
    if args.host:
        saved["host"] = args.host
    config.save("client.json", saved)
    if _uses_mac_input(args):
        _mac_permissions_ok()
    client = Client(code, host=args.host or saved.get("host"), port=args.port,
                    backend=get_backend(args.backend) if args.backend else None,
                    want_controller=args.controller)
    loop = asyncio.get_running_loop()

    def on_key(ch):
        if ch == "d" and client.paused:
            print("Connecting again...", flush=True)
            client.resume()
        elif ch == "d":
            print("Disconnected. Press D to connect again, or Q to quit.", flush=True)
            client.pause()
        elif ch == "q":
            client.stop()

    if _console_keys(loop, on_key):
        client.paused_hint = "Press D to connect again, or Q to quit."
        controls = "Press D to disconnect (and D again to reconnect), Q to quit."
    else:
        client.exit_when_kicked = True
        controls = "Ctrl+C to stop."
    print(f"Joining group {code} ... {controls}\nLog file: {args.log_path or '(not available)'}", flush=True)
    try:
        await client.run()
    finally:
        client.stop()


def _console_keys(loop, on_key) -> bool:
    """Deliver single key presses typed in this console window to on_key (on the event loop)."""
    if not (sys.stdin and sys.stdin.isatty()):
        return False
    try:
        if sys.platform == "win32":
            import msvcrt
            read = msvcrt.getwch
        else:
            import atexit
            import termios
            import tty
            fd = sys.stdin.fileno()
            saved = termios.tcgetattr(fd)
            tty.setcbreak(fd)   # keys arrive without Enter; Ctrl+C still works
            atexit.register(termios.tcsetattr, fd, termios.TCSADRAIN, saved)

            def read():
                return sys.stdin.read(1)
    except (ImportError, OSError):
        return False

    def run():
        while True:
            try:
                ch = read()
            except (OSError, ValueError, EOFError):
                return
            if not ch:
                return
            loop.call_soon_threadsafe(on_key, ch.lower())

    threading.Thread(target=run, name="omp-keys", daemon=True).start()
    return True


def _info(_args):
    from .platforms import get_backend

    dev_id, name = config.device_identity()
    b = get_backend()
    print(f"OmniPointer {__version__}")
    print(f"Device : {name} ({dev_id})  platform={b.platform}  capture={b.capture_kind}")
    for i, m in enumerate(b.monitors()):
        print(f"Display {i}: origin=({m[0]},{m[1]}) size={m[2]}x{m[3]}{'  (primary)' if i == 0 else ''}")
    print(f"Config : {config.config_dir()}")


def _permissions():
    if sys.platform != "darwin":
        print("No extra permissions are needed on this platform.")
    elif _mac_permissions_ok():
        print("✅ Accessibility and Input Monitoring are allowed.")
    else:
        sys.exit(1)


def _interactive() -> list[str]:
    """Double-click friendly menu used when no arguments are given."""
    saved = config.load("client.json").get("code")
    print(f"OmniPointer {__version__} - share one mouse & keyboard over Wi-Fi\n")
    print("  1) Host  - make THIS machine the hub (shows a Group ID + layout page)")
    print("  2) Join  - connect this machine to an existing group" + (f" (saved: {saved})" if saved else ""))
    print("  3) Join and use THIS machine's mouse & keyboard as the controller\n")
    choice = input("Choose 1, 2 or 3 [1]: ").strip() or "1"
    if choice == "1":
        return ["host"]
    code = input(f"Group ID{f' [{saved}]' if saved else ''}: ").strip() or saved or ""
    args = ["join", code]
    host = input("Hub IP (blank = auto-discover): ").strip()
    if host:
        args += ["--host", host]
    if choice == "3":
        args.append("--controller")
    return args


def _launched_as_app() -> bool:
    """Opened like an app (Start menu, Dock, double-click) rather than from a terminal."""
    if not getattr(sys, "frozen", False):
        return False
    if sys.platform == "darwin":
        return ".app/Contents/MacOS/" in sys.executable
    return sys.stdout is None   # Windows: the windowed OmniPointer.exe (OmniPointer.com is the console one)


def _gui(argv) -> int:
    """The desktop app's window. `host` / `join [GROUP-ID]` start it in that mode (old shortcuts use them)."""
    from . import gui

    app_like = _launched_as_app()
    _setup_logging("-v" in argv or "--verbose" in argv, to_file=True, console=not app_like and sys.stderr is not None)
    if argv[:1] in (["host"], ["join"]):
        settings = config.load(gui.SETTINGS)
        settings.update(mode=argv[0], running=True)
        if argv[0] == "join" and len(argv) > 1 and not argv[1].startswith("-"):
            settings["code"] = _format_code(argv[1])
        config.save(gui.SETTINGS, settings)
    return gui.main(background="--background" in argv)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    argv = [a for a in argv if not a.startswith("-psn_")]   # older macOS adds a process serial number
    if argv[:1] == ["--omp-overlay"]:
        from .overlay import _main
        return _main(argv[1] if len(argv) > 1 else "OmniPointer", float(argv[2]) if len(argv) > 2 else 2.5,
                     argv[3:4] == ["small"])
    if argv[:1] == ["gui"]:
        return _gui(argv[1:])
    if _launched_as_app() and (not argv or argv[0] in ("--background", "host", "join")):
        return _gui(argv)
    if not argv and sys.stdin and sys.stdin.isatty():
        try:
            argv = _interactive()
        except (EOFError, KeyboardInterrupt):
            return
    try:
        _run(argv)
    except SystemExit as e:
        # Keeps a double-clicked console window open on errors; scripts have no Enter to press.
        if getattr(sys, "frozen", False) and e.code not in (0, None) and sys.stdin and sys.stdin.isatty():
            try:
                input("\nPress Enter to close...")
            except (EOFError, KeyboardInterrupt):
                pass
        raise


def _run(argv):
    p = argparse.ArgumentParser(prog="omnipointer", description="Share one mouse & keyboard across devices over Wi-Fi.")
    p.add_argument("--version", action="version", version=f"OmniPointer {__version__}")
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--name", help="display name for this device")
    sub = p.add_subparsers(dest="cmd", required=True)

    h = sub.add_parser("host", help="run the hub (server) on this machine and open the layout UI")
    h.add_argument("--code", help="use a specific Group ID (default: saved or newly generated)")
    h.add_argument("--port", type=int, default=47811)
    h.add_argument("--ui-port", type=int, default=47812)
    h.add_argument("--ui-bind", default="127.0.0.1", help="address for the layout UI (default: localhost only)")
    h.add_argument("--no-browser", action="store_true")
    h.add_argument("--backend", choices=["windows", "macos", "linux", "fake"])

    j = sub.add_parser("join", help="join a hub's group with its Group ID")
    j.add_argument("code", nargs="?", help="Group ID shown by the hub (saved for next time)")
    j.add_argument("--host", help="hub IP address (skip LAN discovery)")
    j.add_argument("--port", type=int, default=47811)
    j.add_argument("--controller", action="store_true", help="make this device's mouse & keyboard the shared ones")
    j.add_argument("--backend", choices=["windows", "macos", "linux", "fake"])

    sub.add_parser("info", help="show this device's id and displays")
    sub.add_parser("new-code", help="print a fresh random Group ID")
    sub.add_parser("permissions", help="macOS: check and ask for the Accessibility and Input Monitoring permissions")
    sub.add_parser("gui", help="open the OmniPointer app window (Host / Join, devices, add a phone or TV)")

    args = p.parse_args(argv)
    args.log_path = _setup_logging(args.verbose, to_file=args.cmd in ("host", "join"))
    _set_name(args.name)
    if args.cmd == "info":
        return _info(args)
    if args.cmd == "new-code":
        print(generate_code())
        return
    if args.cmd == "permissions":
        return _permissions()
    if getattr(args, "code", None):
        args.code = _format_code(args.code)
    try:
        asyncio.run(_host(args) if args.cmd == "host" else _join(args))
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
