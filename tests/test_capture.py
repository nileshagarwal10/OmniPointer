import ctypes
import sys
import types
import unittest
from types import SimpleNamespace
from unittest import mock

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


@unittest.skipUnless(sys.platform == "win32", "Windows hooks")
class WindowsGrabRaceTests(unittest.TestCase):
    """Replays how Windows feeds moves to the hook, with a simulated cursor (the real one never moves)."""

    def setUp(self):
        from omnipointer.platforms import windows as W
        self.W = W
        b = self.b = W.WindowsBackend()
        b._mons, b._mons_at = [(0, 0, 2560, 1440), (0, 1440, 2560, 1440)], float("inf")
        b._thread = SimpleNamespace(is_alive=lambda: True)   # as if the hook thread were running
        self.cursor = [2559, 1800]
        self.parked = []
        b._get_cursor = lambda: tuple(self.cursor)
        b._set_cursor = lambda x, y: (self.cursor.__setitem__(slice(None), [x, y]), self.parked.append((x, y)))
        self.events = []
        b._cb = self.events.append

    def move(self, dx, dy):
        """Windows computes where the move would put the cursor, even off every screen, asks the hook,
        then applies it while keeping the cursor on a screen."""
        W = self.W
        pt = (self.cursor[0] + dx, self.cursor[1] + dy)
        info = W.MSLLHOOKSTRUCT(W.wintypes.POINT(*pt), 0, 0, 0, 0)
        if self.b._mouse_proc(0, W.WM_MOUSEMOVE, ctypes.addressof(info)) != 1:
            mons = self.b._mons
            if not any(m[0] <= pt[0] < m[0] + m[2] and m[1] <= pt[1] < m[1] + m[3] for m in mons):
                m = next(m for m in mons if m[0] <= self.cursor[0] < m[0] + m[2] and m[1] <= self.cursor[1] < m[1] + m[3])
                pt = (min(max(pt[0], m[0]), m[0] + m[2] - 1), min(max(pt[1], m[1]), m[1] + m[3] - 1))
            self.cursor[:] = pt

    def moves(self):
        return [(e["dx"], e["dy"]) for e in self.events if e["t"] == "move"]

    def edges(self):
        return [(e["side"], e["x"], e["y"]) for e in self.events if e["t"] == "edge"]

    def use_laptop_screens(self):
        # The user's laptop: the 4K screen's top is 500 px below the main screen's, so nothing is above it.
        self.b._mons = [(0, 0, 2560, 1440), (-6400, 882, 2560, 1440), (0, 1440, 2560, 1440), (-3840, 500, 3840, 2160)]

    def test_pushing_into_an_edge_crosses_even_with_empty_space_beyond(self):
        # Measured on Windows 11: pushing up at the 4K screen's top reported y=485..499 while the cursor stayed
        # at 500, and at the top of the desktop y=-10 while it stayed at 0. Neither crossed before 0.2.3.
        self.use_laptop_screens()
        for start, step, edge in (([-2000, 540], (0, -14), ("top", -2000, 500)),
                                  ([1500, 25], (0, -10), ("top", 1500, 0)),
                                  ([40, 300], (-10, 0), ("left", 0, 300)),
                                  ([-6360, 1600], (-10, 0), ("left", -6400, 1600))):
            self.events.clear()
            self.b._edge = self.W.EdgeThrottle()
            self.cursor[:] = start
            for _ in range(6):
                self.move(*step)
            self.assertEqual(self.edges()[:1], [edge])

    def test_sliding_along_an_edge_or_turning_back_does_not_cross(self):
        # These used to cross just as the hand turned back, so the pointer came straight home again.
        self.use_laptop_screens()
        self.cursor[:] = [1500, 0]
        self.move(25, 0)
        self.move(10, 3)
        self.cursor[:] = [-2000, 500]
        self.move(-30, 0)
        self.assertEqual(self.edges(), [])
        self.move(0, -5)
        self.assertEqual(self.edges(), [("top", -2030, 500)])

    def test_move_applied_after_the_switch_does_not_bias_later_moves(self):
        # The pointer crosses the right edge of the lower screen while the mouse is still moving. Windows
        # applies one last in-flight move after the switch, leaving the cursor at the edge, not parked.
        self.b.set_grab(True)
        self.cursor[:] = [2559, 1800]
        for _ in range(5):
            self.move(-10, 0)            # the user moves left
        self.assertEqual(self.moves(), [(-10, 0)] * 5)   # was (+1269, +1080) each: stuck in a corner
        self.assertEqual(self.parked, [(1280, 720)])     # parked once, from inside the hook

    def test_impossible_jump_while_away_is_ignored(self):
        # Seen twice in an hour of real use: one reading 1,000+ px from the cursor, which threw the
        # pointer across the other screen (once all the way back home).
        self.b.set_grab(True)
        self.move(3, 0)
        self.move(607, -4145)
        self.move(-4, 2)
        self.assertEqual(self.moves(), [(3, 0), (-4, 2)])

    def test_coming_home_lands_on_the_edge_without_bouncing_back(self):
        self.b.set_grab(True)
        self.move(3, 0)
        self.b.set_grab(False, warp=(2559, 1000))        # pointer came back from the phone on the right
        self.move(-2, 0)                                 # computed from the parked cursor: dropped
        self.assertEqual(self.cursor, [2559, 1000])
        self.move(2, 1)                                  # the hand twitches back right away: no bounce
        self.assertEqual(self.edges(), [])
        self.move(-1, 0)                                 # a move without pushing arms crossing again
        self.move(4, 0)                                  # a real push right crosses
        self.assertEqual(self.edges(), [("right", 2559, 1001)])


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
    q.cursor_calls = []
    q.CGAssociateMouseAndMouseCursorPosition = lambda on: q.cursor_calls.append(("associate", bool(on)))
    q.CGWarpMouseCursorPosition = lambda p: q.cursor_calls.append(("warp", tuple(p)))
    q.CGDisplayHideCursor = lambda d: q.cursor_calls.append("hide")
    q.CGDisplayShowCursor = lambda d: q.cursor_calls.append("show")
    q.cursor_visible = False
    q.CGCursorIsVisible = lambda: q.cursor_visible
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

    def test_the_mac_cursor_is_hidden_while_the_pointer_is_on_another_device(self):
        calls = self.q.cursor_calls
        self.b.set_grab(True)
        self.b.set_grab(True)                       # a repeated grab must not stack another hide
        # parked mid-screen first: macOS won't hide it over the menu bar or the Dock, the edges it leaves by
        self.assertEqual(calls, [("warp", (720.0, 450.0)), ("associate", True), ("associate", False), "hide"])
        calls.clear()
        self.b.set_grab(False, warp=(1439, 300))    # shown only after the warp, so it never flashes at the old edge
        self.b.set_grab(False)                      # a repeated release must not over-show
        self.assertEqual(calls, [("associate", True), ("warp", (1439.0, 300.0)), ("associate", True), "show"])
        calls.clear()
        self.b.set_grab(False)                      # never grabbed: nothing to show
        self.assertEqual(calls, [])

    def test_a_cursor_macos_shows_again_while_away_is_hidden_again_and_shown_once_back(self):
        q, calls = self.q, self.q.cursor_calls
        q.cursor_visible = True
        self.assertFalse(self.b._rehide_cursor())   # the pointer is on the Mac: its cursor should show
        self.b.set_grab(True)
        q.cursor_visible = False
        self.assertFalse(self.b._rehide_cursor())   # still hidden: nothing to do
        q.cursor_visible = True                     # another app came to the front, and macOS showed it
        self.assertTrue(self.b._rehide_cursor())
        self.assertTrue(self.b._rehide_cursor())
        calls.clear()
        self.b.set_grab(False)
        self.assertEqual(calls.count("show"), 3)    # macOS counts the hides: one show each, or it stays hidden
        limit = sys.modules["omnipointer.platforms.macos"]._MAX_CURSOR_HIDES
        self.b.set_grab(True)
        while self.b._rehide_cursor():              # macOS keeps showing it: the hides stop at the limit
            pass
        calls.clear()
        self.b.set_grab(False)
        self.assertEqual(calls.count("show"), limit)

    def test_edge_only_without_held_button(self):
        q = self.q
        self.tap(q.kCGEventLeftMouseDown, x=10, y=10)
        self.tap(q.kCGEventLeftMouseDragged, x=1439, y=10)
        self.assertEqual(self.events, [])
        self.tap(q.kCGEventLeftMouseUp, x=1439, y=10)
        self.tap(q.kCGEventMouseMoved, x=1439, y=10)
        self.assertEqual(self.events, [{"t": "edge", "side": "right", "x": 1439, "y": 10}])

    def test_clipboard_text_files_and_password_manager_copies(self):
        pb = _FakePasteboard()
        appkit = types.ModuleType("AppKit")
        appkit.NSPasteboard = SimpleNamespace(generalPasteboard=lambda: pb)
        appkit.NSPasteboardTypeString = "public.utf8-plain-text"
        appkit.NSPasteboardURLReadingFileURLsOnlyKey = "NSPasteboardURLReadingFileURLsOnlyKey"
        appkit.NSURL = _FakeURL
        with mock.patch.dict(sys.modules, {"AppKit": appkit}):
            self.assertEqual(self.b.write_clipboard_text("hello"), self.b.clipboard_seq())
            self.assertEqual(self.b.read_clipboard(), {"text": "hello"})
            seq = self.b.write_clipboard_files(["/Users/me/Downloads/a.pdf"])
            self.assertEqual((seq, self.b.read_clipboard()), (2, {"files": ["/Users/me/Downloads/a.pdf"]}))
            pb.clearContents()
            pb.setString_forType_("hunter2", "public.utf8-plain-text")
            pb.setString_forType_("", "org.nspasteboard.ConcealedType")   # how password managers mark it
            self.assertIsNone(self.b.read_clipboard())


class _FakeURL:
    def __init__(self, path):
        self._path = path

    @classmethod
    def fileURLWithPath_(cls, path):
        return cls(path)

    def path(self):
        return self._path


class _FakePasteboard:
    """NSPasteboard as the backend uses it: clearContents() bumps changeCount, like the real one."""

    def __init__(self):
        self.items, self.urls, self.count = {}, [], 0

    def changeCount(self):
        return self.count

    def types(self):
        return list(self.items) + (["public.file-url"] if self.urls else [])

    def clearContents(self):
        self.items, self.urls = {}, []
        self.count += 1
        return self.count

    def setString_forType_(self, s, t):
        self.items[t] = s
        return True

    def writeObjects_(self, objs):
        self.urls = list(objs)
        return True

    def stringForType_(self, t):
        return self.items.get(t)

    def readObjectsForClasses_options_(self, classes, options):
        return list(self.urls)


if __name__ == "__main__":
    unittest.main()
