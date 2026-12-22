"""The Windows clipboard: text (CF_UNICODETEXT) and copied files (CF_HDROP)."""
from __future__ import annotations

import ctypes
import struct
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)

CF_UNICODETEXT = 13
CF_HDROP = 15
GMEM_MOVEABLE = 0x0002
HWND_MESSAGE = wintypes.HWND(-3)
DROPEFFECT_COPY = 1

user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL
user32.CloseClipboard.restype = wintypes.BOOL
user32.EmptyClipboard.restype = wintypes.BOOL
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
user32.RegisterClipboardFormatW.restype = wintypes.UINT
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                   wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DestroyWindow.argtypes = [wintypes.HWND]
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = wintypes.LPVOID
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalFree.restype = wintypes.HGLOBAL
shell32.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
shell32.DragQueryFileW.restype = wintypes.UINT

# Password managers mark what they copy with these, asking clipboard tools to leave it alone.
_PRIVATE = ("ExcludeClipboardContentFromMonitorProcessing", "Clipboard Viewer Ignore")


def sequence() -> int:
    return user32.GetClipboardSequenceNumber()


class _Open:
    """The clipboard, opened by a hidden window of this thread (another app may hold it for a moment)."""

    def __enter__(self):
        self.hwnd = user32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, HWND_MESSAGE, None, None, None)
        for _ in range(25):
            if user32.OpenClipboard(self.hwnd):
                return self
            time.sleep(0.02)
        user32.DestroyWindow(self.hwnd)
        raise OSError("the clipboard is busy")

    def __exit__(self, *exc):
        user32.CloseClipboard()
        user32.DestroyWindow(self.hwnd)


def read() -> dict | None:
    """{"text": ...} or {"files": [...]}; None when empty, something else (an image), or private."""
    with _Open():
        if any(user32.IsClipboardFormatAvailable(user32.RegisterClipboardFormatW(f)) for f in _PRIVATE):
            return None
        if user32.IsClipboardFormatAvailable(CF_HDROP):
            h = user32.GetClipboardData(CF_HDROP)
            if h:
                files = []
                for i in range(shell32.DragQueryFileW(h, 0xFFFFFFFF, None, 0)):
                    n = shell32.DragQueryFileW(h, i, None, 0)
                    buf = ctypes.create_unicode_buffer(n + 1)
                    shell32.DragQueryFileW(h, i, buf, n + 1)
                    files.append(buf.value)
                return {"files": files} if files else None
        if user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            h = user32.GetClipboardData(CF_UNICODETEXT)
            p = kernel32.GlobalLock(h) if h else None
            if p:
                try:
                    text = ctypes.wstring_at(p)
                finally:
                    kernel32.GlobalUnlock(h)
                return {"text": text} if text else None
    return None


def _put(fmt: int, data: bytes):
    h = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not h:
        raise ctypes.WinError(ctypes.get_last_error())
    p = kernel32.GlobalLock(h)
    ctypes.memmove(p, data, len(data))
    kernel32.GlobalUnlock(h)
    if not user32.SetClipboardData(fmt, h):   # on success the clipboard owns the memory
        kernel32.GlobalFree(h)
        raise ctypes.WinError(ctypes.get_last_error())


def write_text(text: str) -> int:
    with _Open():
        user32.EmptyClipboard()
        _put(CF_UNICODETEXT, text.encode("utf-16-le") + b"\0\0")
    return sequence()


def write_files(paths) -> int:
    """Copied files, the way Explorer puts them on the clipboard, so Ctrl+V in a folder pastes them."""
    names = "".join(str(p) + "\0" for p in paths) + "\0"
    with _Open():
        user32.EmptyClipboard()
        _put(CF_HDROP, struct.pack("<IiiII", 20, 0, 0, 0, 1) + names.encode("utf-16-le"))
        _put(user32.RegisterClipboardFormatW("Preferred DropEffect"), struct.pack("<I", DROPEFFECT_COPY))
    return sequence()
