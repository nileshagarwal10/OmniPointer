"""Start OmniPointer when the user signs in: a Run entry on Windows, a LaunchAgent on macOS, an XDG autostart
entry on Linux. It starts in the background and picks up where it left off (Host or Join)."""
from __future__ import annotations

import os
import plistlib
import shlex
import subprocess
import sys
from pathlib import Path

NAME = "OmniPointer"
LABEL = "com.omnipointer.desktop"
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def command() -> list[str]:
    """How the app starts itself in the background."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--background"]
    exe = Path(sys.executable)
    if sys.platform == "win32" and exe.with_name("pythonw.exe").exists():
        exe = exe.with_name("pythonw.exe")   # no console window
    return [str(exe), "-m", "omnipointer", "gui", "--background"]


def _mac_plist() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def _xdg_entry() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart" / "omnipointer.desktop"


def is_enabled() -> bool:
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
                winreg.QueryValueEx(k, NAME)
            return True
        except OSError:
            return False
    return (_mac_plist() if sys.platform == "darwin" else _xdg_entry()).exists()


def set_enabled(on: bool) -> None:
    if sys.platform == "win32":
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            if on:
                winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(command()))
            else:
                try:
                    winreg.DeleteValue(k, NAME)
                except FileNotFoundError:
                    pass
        return
    path = _mac_plist() if sys.platform == "darwin" else _xdg_entry()
    if not on:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        # Takes effect at the next sign-in (loading it now would start a second copy).
        data = plistlib.dumps({"Label": LABEL, "ProgramArguments": command(), "RunAtLoad": True,
                               "ProcessType": "Interactive"})
        path.write_bytes(data)
    else:
        path.write_text("[Desktop Entry]\nType=Application\nName=OmniPointer\n"
                        f"Exec={shlex.join(command())}\nX-GNOME-Autostart-enabled=true\n", encoding="utf-8")


def refresh() -> None:
    """Points an enabled entry at this copy of the app (it may have been moved or updated)."""
    if is_enabled():
        set_enabled(True)
