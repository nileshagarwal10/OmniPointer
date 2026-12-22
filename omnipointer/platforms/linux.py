"""Linux (X11) backend: injection via pynput. Linux machines join as targets only."""
from __future__ import annotations

from .base import Backend

_SPECIAL = {
    "enter": "enter", "tab": "tab", "space": "space", "backspace": "backspace", "escape": "esc",
    "caps_lock": "caps_lock", "shift_l": "shift_l", "shift_r": "shift_r", "ctrl_l": "ctrl_l",
    "ctrl_r": "ctrl_r", "alt_l": "alt_l", "alt_r": "alt_gr", "cmd_l": "cmd_l", "cmd_r": "cmd_r",
    "menu": "menu", "insert": "insert", "delete": "delete", "home": "home", "end": "end",
    "page_up": "page_up", "page_down": "page_down", "left": "left", "right": "right", "up": "up",
    "down": "down", "print_screen": "print_screen", "scroll_lock": "scroll_lock", "pause": "pause",
    "num_lock": "num_lock", "mute": "media_volume_mute", "vol_down": "media_volume_down",
    "vol_up": "media_volume_up", "media_next": "media_next", "media_prev": "media_previous",
    "media_play": "media_play_pause", "kp_enter": "enter",
    **{f"f{i}": f"f{i}" for i in range(1, 21)},
}
_CHARS = {"minus": "-", "equal": "=", "bracket_l": "[", "bracket_r": "]", "backslash": "\\",
          "semicolon": ";", "quote": "'", "grave": "`", "comma": ",", "period": ".", "slash": "/",
          "kp_decimal": ".", "kp_multiply": "*", "kp_add": "+", "kp_subtract": "-", "kp_divide": "/",
          "kp_equal": "=", **{f"kp_{i}": str(i) for i in range(10)}}


class LinuxBackend(Backend):
    platform = "linux"
    capture_kind = "none"

    def __init__(self):
        super().__init__()
        from pynput import keyboard, mouse  # optional dependency: pip install pynput
        self._kb = keyboard
        self._mouse = mouse
        self._m = mouse.Controller()
        self._k = keyboard.Controller()
        self._acc = [0.0, 0.0]

    def monitors(self):
        try:
            import tkinter
            root = tkinter.Tk()
            root.withdraw()
            w, h = root.winfo_screenwidth(), root.winfo_screenheight()
            root.destroy()
            return [(0, 0, w, h)]
        except Exception:
            return [(0, 0, 1920, 1080)]

    def move_to(self, x, y):
        self._m.position = (int(x), int(y))

    def _button(self, b, down):
        btn = {"left": self._mouse.Button.left, "right": self._mouse.Button.right,
               "middle": self._mouse.Button.middle}.get(b)
        if btn:
            (self._m.press if down else self._m.release)(btn)

    def scroll(self, dx, dy):
        self._acc[0] += dx
        self._acc[1] += dy
        sx, sy = int(self._acc[0]), int(self._acc[1])
        if sx or sy:
            self._acc[0] -= sx
            self._acc[1] -= sy
            self._m.scroll(sx, sy)

    def _key(self, name, down):
        if name in _SPECIAL:
            key = getattr(self._kb.Key, _SPECIAL[name], None)
        elif name in _CHARS or len(name) == 1:
            key = self._kb.KeyCode.from_char(_CHARS.get(name, name))
        else:
            key = None
        if key is not None:
            (self._k.press if down else self._k.release)(key)

    def write_clipboard_text(self, text):
        """Paste works here; copying on Linux isn't watched yet."""
        import os
        import shutil
        import subprocess
        tools = [["wl-copy"]] if os.environ.get("WAYLAND_DISPLAY") else []
        tools += [["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]]
        for cmd in tools:
            if shutil.which(cmd[0]):
                subprocess.run(cmd, input=text.encode(), check=True, timeout=5)
                return None
        raise NotImplementedError("install xclip, xsel or wl-clipboard to paste text copied on other devices")
