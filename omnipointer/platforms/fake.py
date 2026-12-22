"""In-memory backend used by tests and `--backend fake` dry runs."""
from .base import Backend


class FakeBackend(Backend):
    platform = "fake"
    capture_kind = "desktop"

    def __init__(self, monitors=None):
        super().__init__()
        self._monitors = monitors or [(0, 0, 1920, 1080)]
        self.calls = []
        self.callback = None
        self.grabbed = False

    def monitors(self):
        return list(self._monitors)

    def start_capture(self, callback):
        self.callback = callback
        self.calls.append(("capture", True))

    def stop_capture(self):
        self.callback = None
        self.calls.append(("capture", False))

    def set_grab(self, on, warp=None):
        self.grabbed = on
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
        """Simulate a captured physical input event."""
        if self.callback:
            self.callback(ev)
