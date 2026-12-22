"""Sending files between devices through the hub: copied files that follow the pointer, files dropped on a
device in the layout page, and files shared from a phone.

A transfer runs source -> hub -> target over the same encrypted connections as the pointer:
  hub -> target           xfer_start {id, files: [{name, size}], total, from, clipboard}
  hub -> source           xfer_get {id, offer, to}
  source -> hub -> target xfer_file {id, i, name, size}, xfer_data {id, seq, data (base64)}..., xfer_end {id}
                          or xfer_error {id, error}
  target -> hub -> source xfer_ack {id, seq, n}: the source keeps at most WINDOW chunks unacknowledged
  target -> hub           xfer_done {id, ok, error}; the hub then tells the source xfer_done {id, ok, error}
  hub -> either side      xfer_cancel {id, error}
"""
from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

log = logging.getLogger("omnipointer.files")

CHUNK = 64 * 1024
WINDOW = 12
CLIPBOARD_FILES_MAX = 100 * 1024 * 1024   # copied files follow the pointer up to this size, like Mouse Without Borders
SEND_MAX = 4 * 1024 ** 3
MAX_FILES = 1000
SUPERSEDED = "something newer was copied"   # why the hub stops sending copied files nobody can paste any more

_BAD = re.compile(r'[<>:"|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def downloads_dir() -> Path:
    """Where received files go: an OmniPointer folder in the user's Downloads."""
    base = None
    if sys.platform == "win32":
        try:
            base = _windows_downloads()
        except Exception:
            base = None
    elif sys.platform.startswith("linux"):
        base = os.environ.get("XDG_DOWNLOAD_DIR")
    return Path(base or Path.home() / "Downloads") / "OmniPointer"


def _windows_downloads() -> str:
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

    folder = GUID(0x374DE290, 0x123F, 0x4565, (ctypes.c_ubyte * 8)(0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7B))
    ptr = ctypes.c_void_p()
    if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(folder), 0, None, ctypes.byref(ptr)):
        raise OSError("no Downloads folder")
    try:
        return ctypes.wstring_at(ptr.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(ptr)


def safe_parts(name: str) -> list[str]:
    """A received relative path as safe folder/file names: never absolute, never above the target folder."""
    parts = []
    for p in re.split(r"[\\/]+", str(name)):
        p = _BAD.sub("_", p).strip().rstrip(". ")
        if p in ("", ".", ".."):
            continue
        if p.split(".")[0].upper() in _RESERVED:
            p = "_" + p
        parts.append(p[:200])
    if not parts:
        raise ValueError(f"bad file name {name!r}")
    return parts


def unique_path(path: Path) -> Path:
    """`path`, or "name (2).ext" and so on when it's taken."""
    if not path.exists():
        return path
    for i in range(2, 10_000):
        p = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not p.exists():
            return p
    raise OSError(f"too many files named {path.name}")


def claim(path: Path, folder: bool = False) -> Path:
    """Creates `path`, or "name (2).ext" and so on when it's taken, so no other transfer can pick the same
    name: an empty file stands in for one that's still arriving, as browsers do."""
    path.parent.mkdir(parents=True, exist_ok=True)
    for i in range(1, 10_000):
        p = path if i == 1 else path.with_name(f"{path.stem} ({i}){path.suffix}")
        try:
            if folder:
                p.mkdir()
            else:
                open(p, "xb").close()
            return p
        except FileExistsError:
            continue
        except PermissionError:
            if p.exists():   # Windows says this when a folder already has the name
                continue
            raise
    raise OSError(f"too many files named {path.name}")


def collect(paths) -> list[tuple[Path, str, int]]:
    """(file, name to send, size) for each file; folders are sent with everything in them."""
    out = []
    for p in map(Path, paths):
        if p.is_dir():
            for root, dirs, files in os.walk(p):
                dirs.sort()
                for f in sorted(files):
                    fp = Path(root) / f
                    out.append((fp, fp.relative_to(p.parent).as_posix(), fp.stat().st_size))
        elif p.is_file():
            out.append((p, p.name, p.stat().st_size))
        if len(out) > MAX_FILES:
            raise ValueError(f"more than {MAX_FILES} files")
    return out


def listing(entries) -> tuple[list[dict], int]:
    return [{"name": n, "size": s} for _, n, s in entries], sum(s for _, _, s in entries)


def describe(count: int, total: int) -> str:
    size = (f"{total / 1024 ** 3:.1f} GB" if total >= 1024 ** 3 else f"{total / 1024 ** 2:.1f} MB"
            if total >= 1024 ** 2 else f"{max(1, total // 1024)} KB")
    return f"{count} file{'s' if count != 1 else ''} ({size})"


class Outgoing:
    """Sends the files of one transfer, at most WINDOW chunks ahead of the target's acknowledgements."""

    def __init__(self, xid: str, entries, emit):
        self.xid = xid
        self._entries = entries
        self._emit = emit
        self._window = asyncio.Semaphore(WINDOW)
        self.task = asyncio.get_running_loop().create_task(self._run())

    def ack(self):
        self._window.release()

    def cancel(self):
        self.task.cancel()

    async def _run(self):
        loop = asyncio.get_running_loop()
        seq = 0
        name = ""
        try:
            for i, (path, name, size) in enumerate(self._entries):
                self._emit({"t": "xfer_file", "id": self.xid, "i": i, "name": name, "size": size})
                f = await loop.run_in_executor(None, open, path, "rb")
                try:
                    while chunk := await loop.run_in_executor(None, f.read, CHUNK):
                        await self._window.acquire()
                        self._emit({"t": "xfer_data", "id": self.xid, "seq": seq,
                                    "data": base64.b64encode(chunk).decode()})
                        seq += 1
                finally:
                    f.close()
            self._emit({"t": "xfer_end", "id": self.xid})
        except OSError as e:
            self._emit({"t": "xfer_error", "id": self.xid, "error": f"can't read {name}: {e.strerror or e}"})


class Incoming:
    """Receives one transfer into the folder `dest`. Disk writes run in order on one worker thread, and each
    chunk is acknowledged once it's written, so a slow disk slows the sender down."""

    def __init__(self, xid: str, dest: Path, emit, on_done):
        self.xid = xid
        self.dest = dest
        self.roots: list[Path] = []      # what was received: top-level files and folders
        self.received = 0
        self._emit = emit
        self._on_done = on_done          # on_done(incoming, ok, error)
        self._loop = asyncio.get_running_loop()
        self._pool = ThreadPoolExecutor(1, thread_name_prefix="omp-recv")
        self._folders: dict[str, Path] = {}
        self._f = None
        self._part = None
        self._finished = False

    def file(self, name: str):
        self._then(self._submit(self._open, name), lambda _: None)

    def data(self, seq: int, data: str):
        try:
            raw = base64.b64decode(data, validate=True)
        except (TypeError, ValueError):
            self.fail("bad data")
            return
        self._then(self._submit(self._write, raw), lambda n: self._ack(seq, n))

    def end(self):
        self._then(self._submit(self._close_file), lambda _: self._finish(True, ""))

    def fail(self, error: str):
        """The source gave up, or this side can't go on. Files that arrived whole are kept."""
        self._finish(False, error)

    def _finish(self, ok: bool, error: str):
        if self._finished:
            return
        self._finished = True
        if not ok:
            self._pool.submit(self._discard_part)
        self._pool.shutdown(wait=False)
        self._on_done(self, ok, error)

    def _ack(self, seq, n):
        self.received += n
        self._emit({"t": "xfer_ack", "id": self.xid, "seq": seq, "n": self.received})

    def _submit(self, fn, *args):
        return None if self._finished else self._pool.submit(fn, *args)

    def _then(self, fut, ok):
        """Back on the event loop once the worker is done: `ok(result)`, or fail the transfer."""
        def done(f):
            if self._finished:
                return
            e = f.exception()
            if e is None:
                ok(f.result())
            else:
                self.fail(f"can't save {getattr(e, 'filename', None) or 'the file'}: {getattr(e, 'strerror', None) or e}")

        def back(f):
            try:
                self._loop.call_soon_threadsafe(done, f)
            except RuntimeError:
                pass   # the event loop has closed: the app is quitting
        if fut is not None:
            fut.add_done_callback(back)

    # --- worker thread
    def _open(self, name):
        self._close_file()
        parts = safe_parts(name)
        if len(parts) == 1:
            path = claim(self.dest / parts[0])
            self.roots.append(path)
        else:
            folder = self._folders.get(parts[0])
            if folder is None:
                folder = self._folders[parts[0]] = claim(self.dest / parts[0], folder=True)
                self.roots.append(folder)
            path = claim(folder.joinpath(*parts[1:]))
        self._part = (path.with_name(path.name + ".part"), path)
        self._f = open(self._part[0], "wb")

    def _write(self, raw: bytes) -> int:
        if self._finished:
            return 0   # given up: chunks still queued aren't worth saving
        if self._f is None:
            raise OSError("data before a file")
        self._f.write(raw)
        return len(raw)

    def _close_file(self):
        if self._f is not None:
            self._f.close()
            self._f = None
            os.replace(*self._part)
            self._part = None

    def _discard_part(self):
        """Removes the file that was still arriving, and the empty file holding its name."""
        if self._f is not None:
            try:
                self._f.close()
            except OSError:
                pass
            self._f = None
        if self._part is not None:
            for p in self._part:
                try:
                    os.remove(p)
                except OSError:
                    pass
            self._part = None
