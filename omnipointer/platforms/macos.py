"""macOS backend: Quartz event tap for capture, CGEventPost for injection.

Requires `pyobjc-framework-Quartz` and the Accessibility + Input Monitoring permissions
for the terminal / Python / bundled app running OmniPointer.
"""
from __future__ import annotations

import ctypes
import logging
import math
import threading
import time

import objc
import Quartz as Q
from Foundation import NSBundle

from .. import keys as K
from .base import Backend, EdgeThrottle, edge_side

log = logging.getLogger("omnipointer.macos")

_MOVE_TYPES = {Q.kCGEventMouseMoved, Q.kCGEventLeftMouseDragged,
               Q.kCGEventRightMouseDragged, Q.kCGEventOtherMouseDragged}
_BTN_TYPES = {Q.kCGEventLeftMouseDown: ("left", True), Q.kCGEventLeftMouseUp: ("left", False),
              Q.kCGEventRightMouseDown: ("right", True), Q.kCGEventRightMouseUp: ("right", False)}
_OTHER_BTN = {2: "middle", 3: "x1", 4: "x2"}
_TAP_DISABLED = {0xFFFFFFFE, 0xFFFFFFFF}

# Device-dependent modifier bits (left/right aware) + generic mask bit.
_MOD_BITS = {
    "ctrl_l": (0x00001, 0x40000), "ctrl_r": (0x02000, 0x40000),
    "shift_l": (0x00002, 0x20000), "shift_r": (0x00004, 0x20000),
    "cmd_l": (0x00008, 0x100000), "cmd_r": (0x00010, 0x100000),
    "alt_l": (0x00020, 0x80000), "alt_r": (0x00040, 0x80000),
}

_DOWN = {"left": Q.kCGEventLeftMouseDown, "right": Q.kCGEventRightMouseDown}
_UP = {"left": Q.kCGEventLeftMouseUp, "right": Q.kCGEventRightMouseUp}
_DRAG = {"left": Q.kCGEventLeftMouseDragged, "right": Q.kCGEventRightMouseDragged}
_BTN_NUM = {"left": 0, "right": 1, "middle": 2, "x1": 3, "x2": 4}

# macOS shows the cursor again whenever an app comes to the front, even while another app hides it, so while the
# pointer is on another device the cursor is checked this often and hidden again, up to this many times per visit.
_CURSOR_CHECK_EVERY = 0.1
_MAX_CURSOR_HIDES = 50


def _monitors():
    err, ids, count = Q.CGGetActiveDisplayList(16, None, None)
    main = Q.CGMainDisplayID()
    out = []
    for d in sorted(ids[:count] if ids else [main], key=lambda d: d != main):
        b = Q.CGDisplayBounds(d)
        out.append((int(b.origin.x), int(b.origin.y), int(b.size.width), int(b.size.height)))
    return out


def _allow_cursor_changes_in_background() -> bool:
    """Lets this app hide the cursor while another app is in front (OmniPointer never is).

    Without the "SetsCursorInBackground" connection property macOS ignores CGDisplayHideCursor from a background
    app, which is how Synergy and Barrier hide it too. The call is private but long-standing; if it is missing
    the cursor just stays visible, as it did before.
    """
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cg._CGSDefaultConnection.restype = ctypes.c_int
        cg.CGSSetConnectionProperty.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p]
        cg.CGSSetConnectionProperty.restype = ctypes.c_int
        key = cf.CFStringCreateWithCString(None, b"SetsCursorInBackground", 0x08000100)  # kCFStringEncodingUTF8
        conn = cg._CGSDefaultConnection()
        return cg.CGSSetConnectionProperty(conn, conn, key, ctypes.c_void_p.in_dll(cf, "kCFBooleanTrue")) == 0
    except Exception:
        log.debug("can't allow cursor changes in the background", exc_info=True)
        return False


def _ax_trusted(prompt: bool) -> bool:
    # AXIsProcessTrustedWithOptions isn't wrapped by pyobjc's Quartz package, so load it directly.
    fn = {}
    objc.loadBundleFunctions(NSBundle.bundleWithPath_("/System/Library/Frameworks/ApplicationServices.framework"),
                             fn, [("AXIsProcessTrustedWithOptions", b"Z@")])
    return bool(fn["AXIsProcessTrustedWithOptions"]({"AXTrustedCheckOptionPrompt": prompt}))


def missing_permissions(request: bool = False) -> list[str]:
    """Names of the privacy permissions that the app running OmniPointer (usually Terminal) still lacks.

    With request=True macOS is asked for each missing one. That shows a system prompt and adds the app to
    the permission's list in System Settings, which doesn't show an app until it has asked.
    """
    missing = []
    if not _ax_trusted(prompt=request):
        missing.append("Accessibility")
    if not Q.CGPreflightListenEventAccess():
        if request:
            Q.CGRequestListenEventAccess()
        missing.append("Input Monitoring")
    return missing


def permissions_help(missing) -> str:
    where = {"Accessibility": "Accessibility (named “Device Control and Data Access” on newer macOS)",
             "Input Monitoring": "Input Monitoring"}
    lists = "\n".join(f"        • {where[name]}" for name in missing)
    return (f"⚠️  macOS hasn't allowed OmniPointer to use this Mac's mouse and keyboard yet "
            f"(missing: {', '.join(missing)}).\n"
            "   1. Click Open System Settings on the macOS prompt, or go to System Settings → Privacy & Security.\n"
            "      Turn on Terminal (or the app you run OmniPointer from) in:\n"
            f"{lists}\n"
            "      If it isn't listed, click + and add it. Terminal is in Applications → Utilities.\n"
            "   2. Quit Terminal (⌘Q), reopen it and run omnipointer.")


class MacBackend(Backend):
    platform = "macos"
    capture_kind = "desktop"

    def __init__(self):
        super().__init__()
        self._thread = None
        self._runloop = None
        self._tap = None
        self._mons = _monitors()
        self._mons_at = time.monotonic()
        self._edge = EdgeThrottle()
        self._pos = (0.0, 0.0)
        self._cursor_hidden = False
        self._cursor_hides = 0        # macOS counts hide calls: each one needs a show
        self._cursor_lock = threading.Lock()
        self._cursor_watch = None     # set to stop the thread that hides the cursor again
        self._mods = set()
        self._last_click = (None, 0.0, (0, 0), 0)
        self._scroll_acc = [0.0, 0.0]

    def monitors(self):
        self._mons, self._mons_at = _monitors(), time.monotonic()
        return list(self._mons)

    def snapshot(self, max_w):
        # Only if Screen Recording is already allowed: a preview must never trigger a permission prompt.
        if not getattr(Q, "CGPreflightScreenCaptureAccess", lambda: False)():
            return []
        import Foundation
        from ..snapshot import thumb_size

        err, ids, count = Q.CGGetActiveDisplayList(16, None, None)
        main = Q.CGMainDisplayID()
        out = []
        for d in sorted(ids[:count] if ids else [main], key=lambda d: d != main):
            img = Q.CGDisplayCreateImage(d)
            if img is None:
                return []
            b = Q.CGDisplayBounds(d)
            tw, th = thumb_size(int(b.size.width), int(b.size.height), max_w)
            ctx = Q.CGBitmapContextCreate(None, tw, th, 8, tw * 4, Q.CGColorSpaceCreateDeviceRGB(),
                                          Q.kCGImageAlphaNoneSkipLast)
            Q.CGContextSetInterpolationQuality(ctx, Q.kCGInterpolationHigh)
            Q.CGContextDrawImage(ctx, Q.CGRectMake(0, 0, tw, th), img)
            data = Foundation.NSMutableData.data()
            dest = Q.CGImageDestinationCreateWithData(data, "public.png", 1, None)
            Q.CGImageDestinationAddImage(dest, Q.CGBitmapContextCreateImage(ctx), None)
            if not Q.CGImageDestinationFinalize(dest):
                return []
            out.append(bytes(data))
        return out

    # ---------------------------------------------------------- clipboard
    # Password managers mark what they copy as concealed or transient (nspasteboard.org): never shared.
    _PRIVATE = ("org.nspasteboard.ConcealedType", "org.nspasteboard.TransientType")

    @staticmethod
    def _pasteboard():
        from AppKit import NSPasteboard
        return NSPasteboard.generalPasteboard()

    def clipboard_seq(self):
        try:
            return int(self._pasteboard().changeCount())
        except Exception:
            return None

    def read_clipboard(self):
        from AppKit import NSPasteboardTypeString, NSPasteboardURLReadingFileURLsOnlyKey, NSURL
        pb = self._pasteboard()
        if any(t in self._PRIVATE for t in (pb.types() or [])):
            return None
        urls = pb.readObjectsForClasses_options_([NSURL], {NSPasteboardURLReadingFileURLsOnlyKey: True}) or []
        files = [str(u.path()) for u in urls if u.path()]
        if files:
            return {"files": files}
        text = pb.stringForType_(NSPasteboardTypeString)
        return {"text": str(text)} if text else None

    def write_clipboard_text(self, text):
        from AppKit import NSPasteboardTypeString
        pb = self._pasteboard()
        pb.clearContents()
        pb.setString_forType_(text, NSPasteboardTypeString)
        return int(pb.changeCount())

    def write_clipboard_files(self, paths):
        from AppKit import NSURL
        pb = self._pasteboard()
        pb.clearContents()
        pb.writeObjects_([NSURL.fileURLWithPath_(str(p)) for p in paths])
        return int(pb.changeCount())

    # ------------------------------------------------------------ capture
    def start_capture(self, callback):
        self._cb = callback
        if self._thread and self._thread.is_alive():
            return
        _allow_cursor_changes_in_background()
        self._reset_capture_state()
        ready = threading.Event()
        self._thread = threading.Thread(target=self._tap_thread, args=(ready,), name="omp-tap", daemon=True)
        self._thread.start()
        if self._cursor_watch is None:
            self._cursor_watch = threading.Event()
            threading.Thread(target=self._watch_cursor, args=(self._cursor_watch,), name="omp-cursor",
                             daemon=True).start()
        ready.wait(5)

    def stop_capture(self):
        self.set_grab(False)
        if self._cursor_watch is not None:
            self._cursor_watch.set()
            self._cursor_watch = None
        self._cb = None
        if self._runloop is not None:
            Q.CFRunLoopStop(self._runloop)
        if self._thread:
            self._thread.join(2)
        self._thread = None
        self._reset_capture_state()

    def set_grab(self, on, warp=None):
        if on and not self._grabbed:
            self._grabbed = True
            self._park_cursor()
            Q.CGAssociateMouseAndMouseCursorPosition(False)
            self._hide_cursor(True)   # frozen, it would still show beside the other device's
        elif not on:
            was = self._grabbed
            self._grabbed = False
            if was:
                Q.CGAssociateMouseAndMouseCursorPosition(True)
            if warp:
                Q.CGWarpMouseCursorPosition((float(warp[0]), float(warp[1])))
                Q.CGAssociateMouseAndMouseCursorPosition(True)
                self._edge_hold = True   # don't bounce straight back across the same edge
            self._hide_cursor(False)     # after the warp, so it never flashes at the old edge

    @staticmethod
    def _park_cursor():
        """Moves the cursor to the middle of the main display while the pointer is on another device.

        It leaves by an edge, and macOS won't let a background app hide it over the menu bar or the Dock there.
        The release warps it to where the pointer comes back.
        """
        try:
            b = Q.CGDisplayBounds(Q.CGMainDisplayID())
            Q.CGWarpMouseCursorPosition((b.origin.x + b.size.width / 2, b.origin.y + b.size.height / 2))
            Q.CGAssociateMouseAndMouseCursorPosition(True)   # ends the pause in local input a warp starts
        except Exception:
            log.exception("cursor park")

    def _hide_cursor(self, hide):
        with self._cursor_lock:
            if hide == self._cursor_hidden:
                return
            self._cursor_hidden = hide
            try:
                if hide:
                    Q.CGDisplayHideCursor(Q.CGMainDisplayID())
                    self._cursor_hides = 1
                else:
                    # One show per hide; macOS ignores shows beyond its count, so a hide it already undid is harmless.
                    for _ in range(self._cursor_hides):
                        Q.CGDisplayShowCursor(Q.CGMainDisplayID())
                    self._cursor_hides = 0
            except Exception:
                log.exception("cursor %s", "hide" if hide else "show")

    def _rehide_cursor(self) -> bool:
        """Hides the cursor again if macOS showed it while the pointer is away (another app came to the front)."""
        with self._cursor_lock:
            if not self._cursor_hidden or self._cursor_hides >= _MAX_CURSOR_HIDES:
                return False
            try:
                if not Q.CGCursorIsVisible():
                    return False
                Q.CGDisplayHideCursor(Q.CGMainDisplayID())
            except Exception:
                log.exception("cursor hide again")
                return False
            self._cursor_hides += 1
            if self._cursor_hides == 2:
                log.info("macOS showed this Mac's cursor while the pointer is on another device; hid it again")
            elif self._cursor_hides == _MAX_CURSOR_HIDES:
                log.warning("macOS keeps showing this Mac's cursor; it stays visible until the pointer is back")
            return True

    def _watch_cursor(self, stop):
        while not stop.wait(_CURSOR_CHECK_EVERY):
            if self._cursor_hidden:
                self._rehide_cursor()

    def _tap_thread(self, ready):
        types = list(_MOVE_TYPES) + list(_BTN_TYPES) + [
            Q.kCGEventOtherMouseDown, Q.kCGEventOtherMouseUp, Q.kCGEventScrollWheel,
            Q.kCGEventKeyDown, Q.kCGEventKeyUp, Q.kCGEventFlagsChanged]
        mask = 0
        for t in types:
            mask |= 1 << t
        self._tap = Q.CGEventTapCreate(Q.kCGSessionEventTap, Q.kCGHeadInsertEventTap,
                                       Q.kCGEventTapOptionDefault, mask, self._on_event, None)
        if not self._tap:
            log.error("Cannot create event tap: macOS hasn't given this app/terminal the Accessibility and Input "
                      "Monitoring permissions. Run `omnipointer permissions` for the steps, then restart it.")
            ready.set()
            return
        src = Q.CFMachPortCreateRunLoopSource(None, self._tap, 0)
        self._runloop = Q.CFRunLoopGetCurrent()
        Q.CFRunLoopAddSource(self._runloop, src, Q.kCFRunLoopCommonModes)
        Q.CGEventTapEnable(self._tap, True)
        ready.set()
        Q.CFRunLoopRun()
        self._runloop = None

    def _on_event(self, proxy, etype, event, refcon):
        try:
            if etype in _TAP_DISABLED:
                Q.CGEventTapEnable(self._tap, True)
                return event
            if not self._cb:
                return event
            key = self._key_event(etype, event)
            if key:
                name, down = key
                if name == "caps_lock" and etype == Q.kCGEventFlagsChanged:
                    if not self._grabbed:
                        return event
                    self._emit({"t": "key", "k": name, "down": True})
                    self._emit({"t": "key", "k": name, "down": False})
                    return None
                return None if self._route_key(name, down) else event
            btn = self._button_event(etype, event)
            if btn:
                return None if self._route_button(*btn) else event
            if not self._grabbed:
                if etype in _MOVE_TYPES and not self._local_buttons:
                    loc = Q.CGEventGetLocation(event)
                    self._check_edge(math.floor(loc.x), math.floor(loc.y))
                return event
            self._grabbed_motion(etype, event)
            return None
        except Exception:
            log.exception("event tap")
            return event

    def _check_edge(self, x, y):
        if time.monotonic() - self._mons_at > 3:
            self._mons, self._mons_at = _monitors(), time.monotonic()
        side = edge_side(self._mons, x, y)
        if self._edge_hold:
            if side is None:
                self._edge_hold = False  # left the edge: crossing is armed again
            return
        if side and self._edge.ready(side):
            self._emit({"t": "edge", "side": side, "x": x, "y": y})

    @staticmethod
    def _key_event(etype, event):
        if etype in (Q.kCGEventKeyDown, Q.kCGEventKeyUp):
            name = K.from_mac(Q.CGEventGetIntegerValueField(event, Q.kCGKeyboardEventKeycode))
            return (name, etype == Q.kCGEventKeyDown) if name else None
        if etype == Q.kCGEventFlagsChanged:
            name = K.from_mac(Q.CGEventGetIntegerValueField(event, Q.kCGKeyboardEventKeycode))
            if name == "caps_lock":
                return name, True
            if name in _MOD_BITS:
                return name, bool(Q.CGEventGetFlags(event) & _MOD_BITS[name][0])
        return None

    @staticmethod
    def _button_event(etype, event):
        if etype in _BTN_TYPES:
            return _BTN_TYPES[etype]
        if etype in (Q.kCGEventOtherMouseDown, Q.kCGEventOtherMouseUp):
            b = _OTHER_BTN.get(Q.CGEventGetIntegerValueField(event, Q.kCGMouseEventButtonNumber))
            return (b, etype == Q.kCGEventOtherMouseDown) if b else None
        return None

    def _grabbed_motion(self, etype, event):
        if etype in _MOVE_TYPES:
            dx = Q.CGEventGetIntegerValueField(event, Q.kCGMouseEventDeltaX)
            dy = Q.CGEventGetIntegerValueField(event, Q.kCGMouseEventDeltaY)
            if dx or dy:
                self._emit({"t": "move", "dx": dx, "dy": dy})
        elif etype == Q.kCGEventScrollWheel:
            dy = Q.CGEventGetDoubleValueField(event, Q.kCGScrollWheelEventFixedPtDeltaAxis1)
            dx = Q.CGEventGetDoubleValueField(event, Q.kCGScrollWheelEventFixedPtDeltaAxis2)
            if dx or dy:
                self._emit({"t": "wheel", "dx": dx, "dy": dy})

    # ---------------------------------------------------------- injection
    def _flags(self):
        f = 0
        for m in self._mods:
            dev, gen = _MOD_BITS[m]
            f |= dev | gen
        return f

    def _post(self, ev):
        Q.CGEventSetFlags(ev, self._flags())
        Q.CGEventPost(Q.kCGHIDEventTap, ev)

    def move_to(self, x, y):
        self._pos = (float(x), float(y))
        held = [b for b in ("left", "right", "middle", "x1", "x2") if b in self._held_buttons]
        if held:
            b = held[0]
            etype = _DRAG.get(b, Q.kCGEventOtherMouseDragged)
            ev = Q.CGEventCreateMouseEvent(None, etype, self._pos, _BTN_NUM[b])
        else:
            ev = Q.CGEventCreateMouseEvent(None, Q.kCGEventMouseMoved, self._pos, 0)
        self._post(ev)

    def _button(self, b, down):
        if b not in _BTN_NUM:
            return
        if b in _DOWN:
            etype = _DOWN[b] if down else _UP[b]
        else:
            etype = Q.kCGEventOtherMouseDown if down else Q.kCGEventOtherMouseUp
        ev = Q.CGEventCreateMouseEvent(None, etype, self._pos, _BTN_NUM[b])
        if down:
            last_b, last_t, last_p, count = self._last_click
            now = time.monotonic()
            near = abs(last_p[0] - self._pos[0]) < 5 and abs(last_p[1] - self._pos[1]) < 5
            count = count + 1 if (last_b == b and now - last_t < 0.45 and near) else 1
            self._last_click = (b, now, self._pos, count)
        Q.CGEventSetIntegerValueField(ev, Q.kCGMouseEventClickState, self._last_click[3])
        self._post(ev)

    def scroll(self, dx, dy):
        self._scroll_acc[0] += float(dy) * 40
        self._scroll_acc[1] += float(dx) * 40
        py, px = int(self._scroll_acc[0]), int(self._scroll_acc[1])
        if not (px or py):
            return
        self._scroll_acc[0] -= py
        self._scroll_acc[1] -= px
        ev = Q.CGEventCreateScrollWheelEvent(None, Q.kCGScrollEventUnitPixel, 2, py, px)
        self._post(ev)

    def _key(self, name, down):
        code = K.to_mac(name)
        if code is None:
            return
        if name in _MOD_BITS:
            (self._mods.add if down else self._mods.discard)(name)
        ev = Q.CGEventCreateKeyboardEvent(None, code, bool(down))
        if name in _MOD_BITS:
            Q.CGEventSetType(ev, Q.kCGEventFlagsChanged)
        self._post(ev)
