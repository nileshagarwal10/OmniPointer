"""Global OmniPointer shortcuts, recognised from raw key events on the controller.

  Ctrl+Alt+Shift+Q  or  Ctrl+Alt+F1   -> bring the pointer back to the controller ("home")
  Ctrl+Alt+F2 ... Ctrl+Alt+F9        -> jump to device #2..#9 (numbers shown in the layout page)

On a Mac keyboard Alt is the Option key. The matcher runs on the input-hook thread so the
backend can swallow the shortcut keystroke before any application (local or remote) sees it.
"""
from __future__ import annotations

_CTRL = frozenset({"ctrl_l", "ctrl_r"})
_ALT = frozenset({"alt_l", "alt_r"})
_SHIFT = frozenset({"shift_l", "shift_r"})
_GOTO = {f"f{i}": i for i in range(2, 10)}

HOME = "home"
GOTO = "goto"


class HotkeyMatcher:
    def __init__(self):
        self.held: set[str] = set()
        self._eaten: set[str] = set()

    def feed(self, key: str, down: bool):
        """Process one physical key event.

        Returns (action, swallow): action is None, ("home",) or ("goto", n); swallow tells the
        caller to hide this event from everyone (the shortcut key itself, its repeats and release).
        """
        if not down:
            self.held.discard(key)
            if key in self._eaten:
                self._eaten.discard(key)
                return None, True
            return None, False
        if key in self._eaten:
            return None, True  # auto-repeat of a shortcut key
        action = None
        if self.held & _CTRL and self.held & _ALT:
            if key == "f1" or (key == "q" and self.held & _SHIFT):
                action = (HOME,)
            elif key in _GOTO:
                action = (GOTO, _GOTO[key])
        if action:
            self._eaten.add(key)
            return action, True
        self.held.add(key)
        return None, False

    def reset(self):
        self.held.clear()
        self._eaten.clear()


def to_message(action) -> dict:
    if action[0] == GOTO:
        return {"t": "hotkey", "name": GOTO, "n": action[1]}
    return {"t": "hotkey", "name": HOME}
