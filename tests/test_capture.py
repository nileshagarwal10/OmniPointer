import ctypes
import sys
import types
import unittest
from types import SimpleNamespace

from omnipointer.hotkeys import HotkeyMatcher
from omnipointer.platforms.fake import FakeBackend


class HotkeyMatcherTests(unittest.TestCase):
    def feed(self, m, *events):
        return [m.feed(k, d) for k, d in events]

    def test_home_and_goto_shortcuts(self):
        m = HotkeyMatcher()
        out = self.feed(m, ("ctrl_l", True), ("alt_l", True), ("shift_r", True), ("q", True))
        self.assertEqual(out[-1], (("home",), True))
        self.assertEqual(m.feed("q", True), (None, True))   # auto-repeat swallowed
        self.assertEqual(m.feed("q", False), (None, True))  # release swallowed
        self.assertEqual(m.feed("f1", True), (("home",), True))
        m.feed("f1", False)
        self.assertEqual(m.feed("f3", True), (("goto", 3), True))

    def test_plain_keys_and_partial_chords_pass(self):
        m = HotkeyMatcher()
        self.assertEqual(self.feed(m, ("ctrl_l", True), ("q", True)), [(None, False), (None, False)])
        self.assertEqual(m.feed("f2", True), (None, False))   # Ctrl+F2 without Alt
        m.feed("ctrl_l", False)
        self.assertEqual(self.feed(m, ("alt_r", True), ("f2", True))[-1], (None, False))


class CaptureRoutingTests(unittest.TestCase):
    def setUp(self):
        self.b = FakeBackend()
        self.events = []
        self.b.start_capture(self.events.append)

    def test_local_shortcut_is_swallowed_and_emitted(self):
        b = self.b
        self.assertFalse(b.physical_key("ctrl_l", True))   # the OS still sees Ctrl
        self.assertFalse(b.physical_key("alt_l", True))
        self.assertTrue(b.physical_key("f2", True))
        self.assertEqual(self.events, [{"t": "hotkey", "name": "goto", "n": 2}])

    def test_keys_stay_paired_with_the_side_that_saw_the_press(self):
        b = self.b
        b.physical_key("shift_l", True)        # pressed while local
        b.set_grab(True)
        self.assertTrue(b.physical_key("shift_l", True))    # auto-repeat: dropped, not forwarded
        self.assertFalse(b.physical_key("shift_l", False))  # release goes to the local OS
        self.assertTrue(b.physical_key("a", True))          # forwarded to the remote device
        b.set_grab(False)
        self.assertTrue(b.physical_key("a", False))         # remote key's release never hits the OS
        # (the router already released it on the remote device when the pointer came home)
        self.assertEqual(self.events, [{"t": "key", "k": "a", "down": True}])

    def test_buttons_stay_paired(self):
        b = self.b
        self.assertFalse(b.physical_button("left", True))
        b.set_grab(True)
        self.assertFalse(b.physical_button("left", False))  # local drag ends locally
        self.assertTrue(b.physical_button("right", True))
        b.set_grab(False)
        self.assertTrue(b.physical_button("right", False))
        self.assertEqual(self.events, [{"t": "btn", "b": "right", "down": True}])


@unittest.skipUnless(sys.platform == "win32", "Windows hooks")
class WindowsHookTests(unittest.TestCase):
    def setUp(self):
        from omnipointer.platforms import windows as W
        self.W = W
        self.b = W.WindowsBackend()
        self.events = []
        self.b._cb = self.events.append

    def key(self, vk, down, extended=False):
        W = self.W
        info = W.KBDLLHOOKSTRUCT(vk, 0, W.LLKHF_EXTENDED if extended else 0, 0, 0)
        msg = W.WM_KEYDOWN if down else W.WM_KEYUP
        return self.b._key_proc(0, msg, ctypes.addressof(info))

    def test_ctrl_alt_f1_and_ctrl_alt_shift_q_from_real_hook(self):
        self.key(0xA2, True)    # left Ctrl
        self.key(0xA4, True)    # left Alt
        self.assertEqual(self.key(0x70, True), 1)   # F1 swallowed
        self.key(0x70, False)
        self.key(0xA0, True)    # left Shift
        self.assertEqual(self.key(0x51, True), 1)   # Q swallowed
        self.assertEqual(self.events, [{"t": "hotkey", "name": "home"}] * 2)

    def test_grabbed_keys_are_forwarded(self):
        self.b._grabbed = True
        self.assertEqual(self.key(0x41, True), 1)
        self.assertEqual(self.events, [{"t": "key", "k": "a", "down": True}])

    def test_no_edge_crossing_while_dragging(self):
        W = self.W
        m = self.b._mons[0]
        edge = W.MSLLHOOKSTRUCT(W.wintypes.POINT(m[0] + m[2] - 1, m[1] + 5), 0, 0, 0, 0)
        self.b._local_buttons.add("left")
        self.b._mouse_proc(0, W.WM_MOUSEMOVE, ctypes.addressof(edge))
        self.assertEqual([e for e in self.events if e["t"] == "edge"], [])


def _fake_quartz():
    q = types.ModuleType("Quartz")
    consts = dict(kCGEventLeftMouseDown=1, kCGEventLeftMouseUp=2, kCGEventRightMouseDown=3,
                  kCGEventRightMouseUp=4, kCGEventMouseMoved=5, kCGEventLeftMouseDragged=6,
                  kCGEventRightMouseDragged=7, kCGEventKeyDown=10, kCGEventKeyUp=11,
                  kCGEventFlagsChanged=12, kCGEventScrollWheel=22, kCGEventOtherMouseDown=25,
                  kCGEventOtherMouseUp=26, kCGEventOtherMouseDragged=27, kCGKeyboardEventKeycode=100,
                  kCGMouseEventDeltaX=101, kCGMouseEventDeltaY=102, kCGMouseEventButtonNumber=103,
                  kCGScrollWheelEventFixedPtDeltaAxis1=104, kCGScrollWheelEventFixedPtDeltaAxis2=105)
    for k, v in consts.items():
        setattr(q, k, v)
    q.CGGetActiveDisplayList = lambda n, a, b: (0, [1], 1)
    q.CGMainDisplayID = lambda: 1
    q.CGDisplayBounds = lambda d: SimpleNamespace(origin=SimpleNamespace(x=0, y=0),
                                                  size=SimpleNamespace(width=1440, height=900))
    q.CGEventGetIntegerValueField = lambda ev, f: ev.get(f, 0)
    q.CGEventGetDoubleValueField = lambda ev, f: ev.get(f, 0.0)
    q.CGEventGetFlags = lambda ev: ev.get("flags", 0)
    q.CGEventGetLocation = lambda ev: SimpleNamespace(x=ev["x"], y=ev["y"])
    return q


class MacTapTests(unittest.TestCase):
    """Exercises the macOS event-tap routing with stand-in pyobjc modules."""

    def setUp(self):
        import omnipointer.platforms as plat
        self.q = _fake_quartz()
        foundation = types.ModuleType("Foundation")
        foundation.NSBundle = SimpleNamespace(bundleWithPath_=lambda path: None)
        stubs = {"Quartz": self.q, "objc": types.ModuleType("objc"), "Foundation": foundation}
        self._saved = {name: sys.modules.get(name) for name in stubs}
        # Remember the real backend module (on a Mac) so later tests never see the stubbed one.
        self._saved_backend = (sys.modules.pop("omnipointer.platforms.macos", None), plat.__dict__.get("macos"))
        sys.modules.update(stubs)
        from omnipointer.platforms.macos import MacBackend
        self.b = MacBackend()
        self.events = []
        self.b._cb = self.events.append

    def tearDown(self):
        import omnipointer.platforms as plat
        module, attr = self._saved_backend
        sys.modules.pop("omnipointer.platforms.macos", None)
        if module is not None:
            sys.modules["omnipointer.platforms.macos"] = module
        if attr is not None:
            plat.macos = attr
        else:
            plat.__dict__.pop("macos", None)
        for name, saved in self._saved.items():
            if saved is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = saved

    def tap(self, etype, code=0, fields=None, **kw):
        ev = {self.q.kCGKeyboardEventKeycode: code, **(fields or {}), **kw}
        return ev, self.b._on_event(None, etype, ev, None)

    def test_local_typing_passes_and_option_shortcut_is_swallowed(self):
        q = self.q
        ev, out = self.tap(q.kCGEventKeyDown, code=0x00)            # 'a'
        self.assertIs(out, ev)
        self.tap(q.kCGEventFlagsChanged, code=0x3B, flags=0x40001)  # left Control down
        self.tap(q.kCGEventFlagsChanged, code=0x3A, flags=0xC0021)  # left Option down
        _, out = self.tap(q.kCGEventKeyDown, code=0x78)              # F2
        self.assertIsNone(out)
        self.assertEqual(self.events, [{"t": "hotkey", "name": "goto", "n": 2}])

    def test_grabbed_events_are_forwarded(self):
        q = self.q
        self.b._grabbed = True
        _, out = self.tap(q.kCGEventKeyDown, code=0x00)
        self.assertIsNone(out)
        self.tap(q.kCGEventMouseMoved, fields={q.kCGMouseEventDeltaX: 7, q.kCGMouseEventDeltaY: -3})
        self.assertEqual(self.events, [{"t": "key", "k": "a", "down": True}, {"t": "move", "dx": 7, "dy": -3}])

    def test_edge_only_without_held_button(self):
        q = self.q
        self.tap(q.kCGEventLeftMouseDown, x=10, y=10)
        self.tap(q.kCGEventLeftMouseDragged, x=1439, y=10)
        self.assertEqual(self.events, [])
        self.tap(q.kCGEventLeftMouseUp, x=1439, y=10)
        self.tap(q.kCGEventMouseMoved, x=1439, y=10)
        self.assertEqual(self.events, [{"t": "edge", "side": "right", "x": 1439, "y": 10}])


if __name__ == "__main__":
    unittest.main()
