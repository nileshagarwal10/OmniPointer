"""In-memory backend used by tests and `--backend fake` dry runs."""
from .base import Backend


class FakeBackend(Backend):
    platform = "fake"
    capture_kind = "desktop"

    def __init__(self, monitors=None):
        super().__init__()
        self._monitors = monitors or [(0, 0, 1920, 1080)]
        self.calls = []
        self.clip = None          # what's on this fake device's clipboard: {"text": ...} or {"files": [...]}
        self.clip_private = False
        self._clip_seq = 0

    def clipboard_seq(self):
        return self._clip_seq

    def read_clipboard(self):
        return None if self.clip_private else self.clip

    def write_clipboard_text(self, text):
        return self.copy({"text": text})

    def write_clipboard_files(self, paths):
        return self.copy({"files": [str(p) for p in paths]})

    def copy(self, clip, private=False) -> int:
        """Simulate the user copying something on this device."""
        self.clip, self.clip_private = clip, private
        self._clip_seq += 1
        return self._clip_seq

    @property
    def callback(self):
        return self._cb

    @property
    def grabbed(self):
        return self._grabbed

    def monitors(self):
        return list(self._monitors)

    def snapshot(self, max_w):
        from ..snapshot import png
        return [png(1, 1, b"\x10\x20\x30") for _ in self._monitors]

    def start_capture(self, callback):
        self._cb = callback
        self.calls.append(("capture", True))

    def stop_capture(self):
        self._cb = None
        self._grabbed = False
        self._reset_capture_state()
        self.calls.append(("capture", False))

    def set_grab(self, on, warp=None):
        self._grabbed = on
        self.calls.append(("grab", on, tuple(warp) if warp else None))

    def move_to(self, x, y):
        self.calls.append(("pos", x, y))

    def scroll(self, dx, dy):
        self.calls.append(("wheel", dx, dy))

    def _button(self, b, down):
        self.calls.append(("btn", b, down))

    def _key(self, name, down):
        self.calls.append(("key", name, down))

    def emit(self, ev):
        """Simulate a captured pointer event (edge / move / wheel)."""
        self._emit(ev)

    def physical_key(self, name, down) -> bool:
        """Simulate a physical key event through the real routing; returns True if swallowed."""
        return self._route_key(name, down)

    def physical_button(self, b, down) -> bool:
        return self._route_button(b, down)
