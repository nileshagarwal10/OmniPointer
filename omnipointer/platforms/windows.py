"""Windows backend: low-level hooks for capture, SendInput for injection (no extra deps)."""
from __future__ import annotations

import ctypes
import logging
import threading
import time
from ctypes import wintypes

from .. import keys as K
from ..snapshot import bgra_to_rgb, png, thumb_size
from . import winclip
from .base import Backend, EdgeThrottle, edge_push

log = logging.getLogger("omnipointer.windows")

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


def _enable_dpi_awareness():
    try:
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # PER_MONITOR_AWARE_V2
            return
    except (AttributeError, OSError):
        pass
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        user32.SetProcessDPIAware()


_enable_dpi_awareness()

ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t

WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
WM_QUIT = 0x0012
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105
WM_MOUSEMOVE = 0x200
WM_MOUSEWHEEL, WM_MOUSEHWHEEL = 0x20A, 0x20E
WM_XBUTTONDOWN, WM_XBUTTONUP = 0x20B, 0x20C
_BTN_MSGS = {0x201: ("left", True), 0x202: ("left", False), 0x204: ("right", True),
             0x205: ("right", False), 0x207: ("middle", True), 0x208: ("middle", False)}
LLMHF_INJECTED = 0x1
LLKHF_EXTENDED, LLKHF_INJECTED = 0x1, 0x10

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_MOVE, MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_VIRTUALDESK = 0x1, 0x8000, 0x4000
MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x800, 0x1000
_BTN_FLAGS = {"left": (0x2, 0x4, 0), "right": (0x8, 0x10, 0), "middle": (0x20, 0x40, 0),
              "x1": (0x80, 0x100, 1), "x2": (0x80, 0x100, 2)}
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP = 0x1, 0x2
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                     ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p, MONITORENUMPROC, wintypes.LPARAM]
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
gdi32.SetBrushOrgEx.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
gdi32.StretchBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                             wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                            ctypes.POINTER(BITMAPINFOHEADER), wintypes.UINT]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
HALFTONE, SRCCOPY = 4, 0x00CC0020


def _capture(rect, max_w) -> bytes:
    """PNG of one monitor (virtual-screen rect), scaled down by GDI to at most max_w pixels wide."""
    x, y, w, h = rect
    tw, th = thumb_size(w, h, max_w)
    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(screen)
    bmp = gdi32.CreateCompatibleBitmap(screen, tw, th)
    try:
        old = gdi32.SelectObject(mem, bmp)
        gdi32.SetStretchBltMode(mem, HALFTONE)
        gdi32.SetBrushOrgEx(mem, 0, 0, None)
        ok = gdi32.StretchBlt(mem, 0, 0, tw, th, screen, x, y, w, h, SRCCOPY)
        gdi32.SelectObject(mem, old)   # GetDIBits needs the bitmap deselected
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())
        info = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=tw, biHeight=-th,
                                biPlanes=1, biBitCount=32, biCompression=0)
        buf = ctypes.create_string_buffer(tw * th * 4)
        if not gdi32.GetDIBits(mem, bmp, 0, th, buf, ctypes.byref(info), 0):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)
    return png(tw, th, bgra_to_rgb(buf.raw, tw * th))


def _monitors():
    mons = []

    def cb(hmon, _hdc, _rect, _data):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcMonitor
            mons.append(((r.left, r.top, r.right - r.left, r.bottom - r.top), bool(info.dwFlags & 1)))
        return True

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(cb), 0)
    mons.sort(key=lambda m: not m[1])  # primary first
    return [m[0] for m in mons] or [(0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))]


def _button_event(msg, info):
    """(button, down) for a low-level mouse button message, else None."""
    if msg in _BTN_MSGS:
        return _BTN_MSGS[msg]
    if msg in (WM_XBUTTONDOWN, WM_XBUTTONUP):
        return ("x1" if (info.mouseData >> 16) == 1 else "x2"), msg == WM_XBUTTONDOWN
    return None


def _cursor_pos():
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def _set_cursor_pos(x, y):
    user32.SetCursorPos(int(x), int(y))


# Hiding the cursor while the pointer is on another device: a 1x1 invisible topmost window sits under the
# parked cursor and sets no cursor shape (the approach Synergy/Barrier use). It only affects that one pixel,
# so the cursor can never stay hidden anywhere else, even if OmniPointer stops.
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HANDLE),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HANDLE),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]


user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.RegisterClassW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, wintypes.UINT]
user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.DWORD, wintypes.BYTE, wintypes.DWORD]
user32.SetCursor.argtypes = [wintypes.HANDLE]
user32.SetCursor.restype = wintypes.HANDLE
WM_SETCURSOR, WM_MOUSEACTIVATE, MA_NOACTIVATE = 0x20, 0x21, 3
WS_POPUP = 0x80000000
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_LAYERED, WS_EX_NOACTIVATE = 0x8, 0x80, 0x80000, 0x08000000
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_SHOWWINDOW, SWP_HIDEWINDOW = 1, 2, 4, 0x10, 0x40, 0x80
HWND_TOPMOST = wintypes.HWND(-1)
LWA_ALPHA = 2
_HIDER_CLASS = "OmniPointerCursorHider"
_hider_class_ready = False


@WNDPROC
def _hider_proc(hwnd, msg, wparam, lparam):
    if msg == WM_SETCURSOR:
        user32.SetCursor(None)
        return 1
    if msg == WM_MOUSEACTIVATE:
        return MA_NOACTIVATE
    return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


def _create_hider():
    """The hidden window, created on the hook thread so its messages are handled there; None on failure."""
    global _hider_class_ready
    hinst = kernel32.GetModuleHandleW(None)
    if not _hider_class_ready:
        wc = WNDCLASSW(0, _hider_proc, 0, 0, hinst, None, None, None, None, _HIDER_CLASS)
        if not user32.RegisterClassW(ctypes.byref(wc)) and ctypes.get_last_error() != 1410:  # already exists
            return None
        _hider_class_ready = True
    hwnd = user32.CreateWindowExW(WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_NOACTIVATE,
                                  _HIDER_CLASS, "OmniPointer", WS_POPUP, 0, 0, 1, 1, None, None, hinst, None)
    if hwnd:
        user32.SetLayeredWindowAttributes(hwnd, 0, 1, LWA_ALPHA)   # invisible, yet still under the cursor
    return hwnd or None


class WindowsBackend(Backend):
    platform = "windows"
    capture_kind = "desktop"

    def __init__(self):
        super().__init__()
        self._thread = None
        self._tid = None
        self._pin = (0, 0)
        self._pin_slack = 200
        self._pending_warp = None
        self._get_cursor = _cursor_pos        # replaceable in tests, so they never move the real cursor
        self._set_cursor = _set_cursor_pos
        self._hider = None
        self._hider_shown = False
        self._big_move_logged = 0.0
        self._mons = _monitors()
        self._mons_at = time.monotonic()
        self._edge = EdgeThrottle()
        self._wheel_acc = [0.0, 0.0]
        self._mproc = HOOKPROC(self._mouse_proc)
        self._kproc = HOOKPROC(self._key_proc)

    def monitors(self):
        self._mons = _monitors()
        self._mons_at = time.monotonic()
        return list(self._mons)

    def snapshot(self, max_w):
        return [_capture(m, max_w) for m in _monitors()]

    # ---------------------------------------------------------- clipboard
    def clipboard_seq(self):
        return winclip.sequence()

    def read_clipboard(self):
        return winclip.read()

    def write_clipboard_text(self, text):
        return winclip.write_text(text)

    def write_clipboard_files(self, paths):
        return winclip.write_files(paths)

    # ------------------------------------------------------------ capture
    def start_capture(self, callback):
        self._cb = callback
        if self._thread and self._thread.is_alive():
            return
        self._reset_capture_state()
        ready = threading.Event()
        self._thread = threading.Thread(target=self._hook_thread, args=(ready,), name="omp-hooks", daemon=True)
        self._thread.start()
        ready.wait(5)

    def stop_capture(self):
        self.set_grab(False)
        self._cb = None
        if self._tid:
            user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
        if self._thread:
            self._thread.join(2)
        self._thread = None
        self._tid = None
        self._reset_capture_state()

    def set_grab(self, on, warp=None):
        # Only the routing flag changes here. The cursor itself is moved on the hook thread, inside the
        # hook callback, where no mouse event can be in flight. Moving it from this thread raced with
        # events Windows had already computed from the old position: Windows then put the cursor back,
        # every later move was measured from the wrong place, and the remote pointer drifted into a
        # corner and stuck there.
        if on:
            m = self._mons[0]
            self._pin = (m[0] + m[2] // 2, m[1] + m[3] // 2)
            self._pin_slack = max(16, min(m[2], m[3]) // 4)
            self._pending_warp = None
            self._grabbed = True
            self._show_hider(*self._pin)   # the cursor is parked there next, and disappears
            log.debug("grab on (cursor parks at %s on the next mouse event)", self._pin)
        else:
            self._grabbed = False
            self._hide_hider()
            if warp:
                target = (int(warp[0]), int(warp[1]))
                if self._thread and self._thread.is_alive():
                    self._pending_warp = target
                else:
                    self._set_cursor(*target)
            log.debug("grab off, warp to %s", warp)

    def _show_hider(self, x, y):
        if self._hider and not self._hider_shown:
            self._hider_shown = True
            user32.SetWindowPos(self._hider, HWND_TOPMOST, int(x), int(y), 1, 1, SWP_NOACTIVATE | SWP_SHOWWINDOW)

    def _hide_hider(self):
        if self._hider and self._hider_shown:
            self._hider_shown = False
            user32.SetWindowPos(self._hider, None, 0, 0, 0, 0,
                                SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_HIDEWINDOW)

    def _hook_thread(self, ready):
        self._tid = kernel32.GetCurrentThreadId()
        hmod = kernel32.GetModuleHandleW(None)
        mh = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mproc, hmod, 0)
        kh = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kproc, hmod, 0)
        if not mh or not kh:
            log.error("Failed to install input hooks (error %s)", ctypes.get_last_error())
        try:
            self._hider = _create_hider()
        except Exception:
            log.exception("cursor hiding unavailable")
        ready.set()
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if mh:
                user32.UnhookWindowsHookEx(mh)
            if kh:
                user32.UnhookWindowsHookEx(kh)
            if self._hider:
                user32.DestroyWindow(self._hider)
                self._hider, self._hider_shown = None, False

    def _mouse_proc(self, n, wparam, lparam):
        if n == 0 and self._cb:
            try:
                info = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                if not info.flags & LLMHF_INJECTED:
                    if not self._grabbed and self._pending_warp is not None:
                        # Pointer came home: place the cursor where it re-entered this screen.
                        target, self._pending_warp = self._pending_warp, None
                        self._set_cursor(*target)
                        self._edge_hold = True   # don't bounce straight back across the same edge
                        if wparam == WM_MOUSEMOVE:
                            return 1  # this move was computed from the parked cursor; drop it
                    btn = _button_event(wparam, info)
                    if btn:
                        if self._route_button(*btn):
                            return 1
                    elif self._grabbed:
                        self._grabbed_motion(wparam, info)
                        return 1
                    elif wparam == WM_MOUSEMOVE and not self._local_buttons:
                        # no crossing while a button is held (e.g. dragging a window)
                        self._check_edge(info.pt.x, info.pt.y)
            except Exception:
                log.exception("mouse hook")
        return user32.CallNextHookEx(None, n, wparam, lparam)

    def _check_edge(self, x, y):
        if time.monotonic() - self._mons_at > 3:
            self._mons, self._mons_at = _monitors(), time.monotonic()
        # Only a push past the edge crosses. Landing exactly on the last pixel row isn't one: that also
        # happens when the hand slides along the edge or turns back, and crossing then made the pointer
        # come straight back.
        push = edge_push(self._mons, (x, y), self._get_cursor)
        if self._edge_hold:
            if push is None:
                self._edge_hold = False  # moved without pushing past the edge: crossing is armed again
            return
        if push and self._edge.ready(push[0]):
            side, ex, ey = push
            self._emit({"t": "edge", "side": side, "x": ex, "y": ey})

    def _grabbed_motion(self, msg, info):
        if msg == WM_MOUSEMOVE:
            # Windows computed pt from the cursor's current position, so measure the move from there,
            # not from where we believe we parked it: exact even if something moved the cursor.
            cx, cy = self._get_cursor()
            dx, dy = info.pt.x - cx, info.pt.y - cy
            if abs(dx) + abs(dy) > 1000:
                # No mouse moves that far in one step: it's a stale or absolute reading. Passing it on
                # threw the pointer across the other screen, once all the way back home.
                if time.monotonic() - self._big_move_logged > 5:
                    self._big_move_logged = time.monotonic()
                    log.warning("ignored an impossible mouse move (%d, %d) at %s", dx, dy, (cx, cy))
            elif dx or dy:
                self._emit({"t": "move", "dx": dx, "dy": dy})
            px, py = self._pin
            if abs(cx - px) > self._pin_slack or abs(cy - py) > self._pin_slack:
                self._set_cursor(px, py)  # park it centrally so moves are never clipped by a screen edge
        elif msg in (WM_MOUSEWHEEL, WM_MOUSEHWHEEL):
            delta = ctypes.c_short((info.mouseData >> 16) & 0xFFFF).value / 120.0
            if msg == WM_MOUSEWHEEL:
                self._emit({"t": "wheel", "dx": 0, "dy": delta})
            else:
                self._emit({"t": "wheel", "dx": delta, "dy": 0})

    def _key_proc(self, n, wparam, lparam):
        if n == 0 and self._cb:
            try:
                info = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if not info.flags & LLKHF_INJECTED:
                    name = K.from_windows(info.vkCode, bool(info.flags & LLKHF_EXTENDED))
                    if name:
                        if self._route_key(name, wparam in (WM_KEYDOWN, WM_SYSKEYDOWN)):
                            return 1
                    elif self._grabbed:
                        return 1  # unmapped key while remote: never leak it to local apps
            except Exception:
                log.exception("keyboard hook")
        return user32.CallNextHookEx(None, n, wparam, lparam)

    # ---------------------------------------------------------- injection
    @staticmethod
    def _send(*inputs):
        arr = (INPUT * len(inputs))(*inputs)
        user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))

    @staticmethod
    def _mouse_input(dx=0, dy=0, data=0, flags=0):
        inp = INPUT(type=INPUT_MOUSE)
        inp.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)
        return inp

    def move_to(self, x, y):
        vx, vy = user32.GetSystemMetrics(SM_XVIRTUALSCREEN), user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        vw, vh = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN), user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
        nx = int(round((x - vx) * 65535 / max(vw - 1, 1)))
        ny = int(round((y - vy) * 65535 / max(vh - 1, 1)))
        self._send(self._mouse_input(nx, ny, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK))

    def _button(self, b, down):
        if b not in _BTN_FLAGS:
            return
        dn, up, data = _BTN_FLAGS[b]
        self._send(self._mouse_input(0, 0, data, dn if down else up))

    def scroll(self, dx, dy):
        out = []
        for i, (val, flag) in enumerate(((dy, MOUSEEVENTF_WHEEL), (dx, MOUSEEVENTF_HWHEEL))):
            self._wheel_acc[i] += float(val) * 120
            amount = int(self._wheel_acc[i])
            if amount:
                self._wheel_acc[i] -= amount
                out.append(self._mouse_input(0, 0, amount, flag))
        if out:
            self._send(*out)

    def _key(self, name, down):
        code = K.to_windows(name)
        if not code:
            return
        vk, ext = code
        inp = INPUT(type=INPUT_KEYBOARD)
        flags = (KEYEVENTF_EXTENDEDKEY if ext else 0) | (0 if down else KEYEVENTF_KEYUP)
        inp.ki = KEYBDINPUT(vk, user32.MapVirtualKeyW(vk, 0), flags, 0, 0)
        self._send(inp)
