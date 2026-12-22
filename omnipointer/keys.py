"""Platform-neutral key names and their native codes.

Keys travel over the wire as neutral *physical* key names (US layout positions),
so a key pressed on Windows lands on the same physical key on macOS/Linux/Android.
"""

# name: (windows_vk, windows_extended, mac_keycode)
_TABLE = {
    "a": (0x41, False, 0x00), "b": (0x42, False, 0x0B), "c": (0x43, False, 0x08),
    "d": (0x44, False, 0x02), "e": (0x45, False, 0x0E), "f": (0x46, False, 0x03),
    "g": (0x47, False, 0x05), "h": (0x48, False, 0x04), "i": (0x49, False, 0x22),
    "j": (0x4A, False, 0x26), "k": (0x4B, False, 0x28), "l": (0x4C, False, 0x25),
    "m": (0x4D, False, 0x2E), "n": (0x4E, False, 0x2D), "o": (0x4F, False, 0x1F),
    "p": (0x50, False, 0x23), "q": (0x51, False, 0x0C), "r": (0x52, False, 0x0F),
    "s": (0x53, False, 0x01), "t": (0x54, False, 0x11), "u": (0x55, False, 0x20),
    "v": (0x56, False, 0x09), "w": (0x57, False, 0x0D), "x": (0x58, False, 0x07),
    "y": (0x59, False, 0x10), "z": (0x5A, False, 0x06),
    "0": (0x30, False, 0x1D), "1": (0x31, False, 0x12), "2": (0x32, False, 0x13),
    "3": (0x33, False, 0x14), "4": (0x34, False, 0x15), "5": (0x35, False, 0x17),
    "6": (0x36, False, 0x16), "7": (0x37, False, 0x1A), "8": (0x38, False, 0x1C),
    "9": (0x39, False, 0x19),
    "minus": (0xBD, False, 0x1B), "equal": (0xBB, False, 0x18),
    "bracket_l": (0xDB, False, 0x21), "bracket_r": (0xDD, False, 0x1E),
    "backslash": (0xDC, False, 0x2A), "semicolon": (0xBA, False, 0x29),
    "quote": (0xDE, False, 0x27), "grave": (0xC0, False, 0x32),
    "comma": (0xBC, False, 0x2B), "period": (0xBE, False, 0x2F),
    "slash": (0xBF, False, 0x2C),
    "enter": (0x0D, False, 0x24), "tab": (0x09, False, 0x30),
    "space": (0x20, False, 0x31), "backspace": (0x08, False, 0x33),
    "escape": (0x1B, False, 0x35), "caps_lock": (0x14, False, 0x39),
    "shift_l": (0xA0, False, 0x38), "shift_r": (0xA1, False, 0x3C),
    "ctrl_l": (0xA2, False, 0x3B), "ctrl_r": (0xA3, True, 0x3E),
    "alt_l": (0xA4, False, 0x3A), "alt_r": (0xA5, True, 0x3D),
    "cmd_l": (0x5B, True, 0x37), "cmd_r": (0x5C, True, 0x36),
    "menu": (0x5D, True, None),
    "insert": (0x2D, True, 0x72), "delete": (0x2E, True, 0x75),
    "home": (0x24, True, 0x73), "end": (0x23, True, 0x77),
    "page_up": (0x21, True, 0x74), "page_down": (0x22, True, 0x79),
    "left": (0x25, True, 0x7B), "right": (0x27, True, 0x7C),
    "up": (0x26, True, 0x7E), "down": (0x28, True, 0x7D),
    "print_screen": (0x2C, True, None), "scroll_lock": (0x91, False, None),
    "pause": (0x13, False, None), "num_lock": (0x90, True, 0x47),
    "kp_0": (0x60, False, 0x52), "kp_1": (0x61, False, 0x53), "kp_2": (0x62, False, 0x54),
    "kp_3": (0x63, False, 0x55), "kp_4": (0x64, False, 0x56), "kp_5": (0x65, False, 0x57),
    "kp_6": (0x66, False, 0x58), "kp_7": (0x67, False, 0x59), "kp_8": (0x68, False, 0x5B),
    "kp_9": (0x69, False, 0x5C),
    "kp_decimal": (0x6E, False, 0x41), "kp_multiply": (0x6A, False, 0x43),
    "kp_add": (0x6B, False, 0x45), "kp_subtract": (0x6D, False, 0x4E),
    "kp_divide": (0x6F, True, 0x4B), "kp_enter": (0x0D, True, 0x4C),
    "kp_equal": (None, False, 0x51),
    "f1": (0x70, False, 0x7A), "f2": (0x71, False, 0x78), "f3": (0x72, False, 0x63),
    "f4": (0x73, False, 0x76), "f5": (0x74, False, 0x60), "f6": (0x75, False, 0x61),
    "f7": (0x76, False, 0x62), "f8": (0x77, False, 0x64), "f9": (0x78, False, 0x65),
    "f10": (0x79, False, 0x6D), "f11": (0x7A, False, 0x67), "f12": (0x7B, False, 0x6F),
    "f13": (0x7C, False, 0x69), "f14": (0x7D, False, 0x6B), "f15": (0x7E, False, 0x71),
    "f16": (0x7F, False, 0x6A), "f17": (0x80, False, 0x40), "f18": (0x81, False, 0x4F),
    "f19": (0x82, False, 0x50), "f20": (0x83, False, 0x5A),
    "mute": (0xAD, False, 0x4A), "vol_down": (0xAE, False, 0x49), "vol_up": (0xAF, False, 0x48),
    "media_next": (0xB0, False, None), "media_prev": (0xB1, False, None),
    "media_stop": (0xB2, False, None), "media_play": (0xB3, False, None),
}

ALL_KEYS = frozenset(_TABLE)
MODIFIERS = frozenset({"shift_l", "shift_r", "ctrl_l", "ctrl_r", "alt_l", "alt_r", "cmd_l", "cmd_r"})

_FROM_WIN = {}
for _name, (_vk, _ext, _mac) in _TABLE.items():
    if _vk is not None:
        _FROM_WIN.setdefault((_vk, _ext), _name)
# Generic / non-extended variants the low-level hook may report.
_FROM_WIN_ANY = {(_vk): _name for (_vk, _ext), _name in reversed(list(_FROM_WIN.items()))}
_FROM_WIN_ANY.update({0x10: "shift_l", 0x11: "ctrl_l", 0x12: "alt_l"})

_FROM_MAC = {}
for _name, (_vk, _ext, _mac) in _TABLE.items():
    if _mac is not None:
        _FROM_MAC.setdefault(_mac, _name)


def from_windows(vk: int, extended: bool = False):
    if vk == 0x0D:
        return "kp_enter" if extended else "enter"
    return _FROM_WIN.get((vk, extended)) or _FROM_WIN_ANY.get(vk)


def to_windows(name: str):
    """Return (vk, extended) or None."""
    entry = _TABLE.get(name)
    if not entry or entry[0] is None:
        return None
    return entry[0], entry[1]


def from_mac(keycode: int):
    return _FROM_MAC.get(keycode)


def to_mac(name: str):
    entry = _TABLE.get(name)
    return None if not entry else entry[2]


_SWAP = {"ctrl_l": "cmd_l", "cmd_l": "ctrl_l", "ctrl_r": "cmd_r", "cmd_r": "ctrl_r"}


def swap_ctrl_cmd(name: str) -> str:
    return _SWAP.get(name, name)
