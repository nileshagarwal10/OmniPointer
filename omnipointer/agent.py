"""Device-side message handling shared by the hub's own device and every joined device."""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import secrets
import shutil
import sys
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from . import config, overlay
from . import files as F
from . import snapshot as snap

log = logging.getLogger("omnipointer.agent")

CLIP_POLL = 0.4            # seconds between clipboard checks (only a sequence number is read)
CLIP_JSON_MAX = 900_000    # bigger copies aren't shared: a message is at most 1 MB once encoded
OFFERS_KEPT = 8
CLIPBOARD_DIRS_KEPT = 5


def fits(value) -> bool:
    """Whether `value` fits in one message, JSON-encoded the way the channel sends it."""
    return len(json.dumps(value, separators=(",", ":"))) <= CLIP_JSON_MAX


class Agent:
    def __init__(self, backend, loop, emit, identify=overlay.show, notify=None):
        self.backend = backend
        self.loop = loop
        self.emit = emit          # emit(msg): deliver a captured event to the router
        self.identify = identify
        self.notify = notify or overlay.notify
        self.capturing = False
        self.share_clipboard = False   # the hub turns it on: until then nothing copied here leaves the device
        self._snapping = False
        self._snap_warned = False
        self._closed = False
        self._clip_pool = ThreadPoolExecutor(1, thread_name_prefix="omp-clip")   # one clipboard call at a time
        self._own_clip = None     # clipboard_seq() after this agent changed the clipboard: not news
        self._writing_clip = 0
        self._clip_seen = None    # the clipboard_seq() the watcher saw last
        self._clip_gen = 0        # counts changes here: copies the watcher saw, and this agent's own writes
        self._offers: OrderedDict[str, list] = OrderedDict()   # files the hub may ask this device for
        self._out: dict[str, F.Outgoing] = {}
        self._in: dict[str, F.Incoming] = {}
        self._clip_task = None
        try:
            if backend.clipboard_seq() is not None:
                self._clip_task = loop.create_task(self._watch_clipboard())
        except Exception:
            log.exception("clipboard unavailable")

    def handle(self, msg: dict) -> None:
        if self._closed:
            return
        t = msg.get("t")
        b = self.backend
        try:
            if t == "pos":
                b.move_to(int(msg["x"]), int(msg["y"]))
            elif t == "btn":
                b.button(msg["b"], bool(msg["down"]))
            elif t == "key":
                b.key(msg["k"], bool(msg["down"]))
            elif t == "wheel":
                b.scroll(float(msg.get("dx", 0)), float(msg.get("dy", 0)))
            elif t == "leave":
                b.release_all()
            elif t == "grab":
                b.set_grab(bool(msg.get("on")), msg.get("warp"))
            elif t == "capture":
                self._set_capture(bool(msg.get("on")))
            elif t == "identify":
                self.identify(msg.get("label", "OmniPointer"))
            elif t == "snap":
                self._snapshot(int(msg.get("w") or snap.WIDTH))
            elif t == "clip":
                self._set_clipboard(msg)
            elif t == "options":
                self.share_clipboard = bool(msg.get("clipboard"))
            elif t == "notice":
                self.notify(str(msg.get("text") or "")[:300])
            elif t and t.startswith("xfer_"):
                self._transfer(t, msg)
        except Exception:
            log.exception("failed to handle %s", t)

    # ------------------------------------------------------------ clipboard
    async def _watch_clipboard(self):
        """Reports what's copied on this device (the hub hands it to the next device the pointer visits)."""
        b = self.backend
        last = self._clip_seen = b.clipboard_seq()
        while True:
            await asyncio.sleep(CLIP_POLL)
            if self._writing_clip:
                continue   # this agent is changing it: wait for the new sequence number
            try:
                seq = b.clipboard_seq()
            except Exception:
                continue
            if seq == last:
                continue
            last = self._clip_seen = seq
            if seq == self._own_clip:
                continue
            self._clip_gen += 1
            if not self.share_clipboard:
                continue
            try:
                clip = await self.loop.run_in_executor(self._clip_pool, b.read_clipboard)
            except Exception as e:
                log.debug("can't read the clipboard: %r", e)
                continue
            if clip:
                await self._report(clip)

    async def _report(self, clip):
        if "text" in clip:
            if not fits(clip["text"]):
                log.info("copied text not shared: %d characters is too long", len(clip["text"]))
            else:
                self.emit({"t": "clip", "text": clip["text"]})
            return
        try:
            entries = await self.loop.run_in_executor(None, F.collect, clip.get("files") or [])
        except (OSError, ValueError) as e:
            log.info("copied files not shared: %s", e)
            return
        if entries:
            names, total = F.listing(entries)
            if fits(names):
                self.emit({"t": "clip", "files": names, "total": total, "offer": self.add_offer(entries)})
            else:
                log.info("copied files not shared: the list of %d names is too long", len(names))

    def add_offer(self, entries) -> str:
        """Files the hub may ask this device to send; returns their offer id."""
        offer = secrets.token_hex(6)
        self._offers[offer] = entries
        while len(self._offers) > OFFERS_KEPT:
            self._offers.popitem(last=False)
        return offer

    def _set_clipboard(self, msg):
        text = msg.get("text")
        if isinstance(text, str) and text:
            self._write_clipboard(self.backend.write_clipboard_text, text)

    def _write_clipboard(self, fn, arg):
        self._clip_gen += 1
        self._writing_clip += 1
        fut = self.loop.run_in_executor(self._clip_pool, fn, arg)
        fut.add_done_callback(self._clipboard_written)

    def _clipboard_written(self, fut):
        self._writing_clip -= 1
        try:
            self._own_clip = fut.result()
        except NotImplementedError as e:
            log.info("%s", e)
        except Exception:
            log.exception("can't set the clipboard")

    def _clipboard_changed_since(self, gen) -> bool:
        """Whether something reached this device's clipboard after `_clip_gen` was `gen`, including a copy
        the watcher hasn't seen yet."""
        if gen != self._clip_gen:
            return True
        try:
            seq = self.backend.clipboard_seq()
        except Exception:
            return False
        return seq is not None and seq not in (self._clip_seen, self._own_clip)

    # ------------------------------------------------------------ files
    def _transfer(self, t, msg):
        xid = str(msg.get("id") or "")
        if t == "xfer_get":
            entries = self._offers.get(msg.get("offer"))
            if entries is None:
                self.emit({"t": "xfer_error", "id": xid, "error": "those files aren't available any more"})
            else:
                self._out[xid] = F.Outgoing(xid, entries, self.emit)
        elif t == "xfer_ack":
            if xid in self._out:
                self._out[xid].ack()
        elif t == "xfer_start":
            self._receive(xid, msg)
        elif t in ("xfer_done", "xfer_cancel") and xid in self._out:
            self._out.pop(xid).cancel()
        elif xid in self._in:
            inc = self._in[xid]
            if t == "xfer_file":
                inc.file(str(msg.get("name") or ""))
            elif t == "xfer_data":
                inc.data(int(msg.get("seq") or 0), str(msg.get("data") or ""))
            elif t == "xfer_end":
                inc.end()
            elif t in ("xfer_error", "xfer_cancel"):
                inc.fail(str(msg.get("error") or "cancelled"))

    def _receive(self, xid, msg):
        clipboard = bool(msg.get("clipboard"))
        if clipboard:
            root = config.config_dir() / "clipboard"
            self.loop.run_in_executor(None, _prune, root, CLIPBOARD_DIRS_KEPT)
            dest = root / xid
        else:
            dest = F.downloads_dir()
        files = msg.get("files") or []
        about = {"from": str(msg.get("from") or "another device")[:64], "clipboard": clipboard,
                 "what": F.describe(len(files), int(msg.get("total") or 0)), "dest": dest, "gen": self._clip_gen}
        self._in[xid] = F.Incoming(xid, dest, self.emit, lambda inc, ok, error: self._received(inc, ok, error, about))

    def _received(self, inc, ok, error, about):
        self._in.pop(inc.xid, None)
        self.emit({"t": "xfer_done", "id": inc.xid, "ok": ok, "error": error})
        if not ok:
            if error == F.SUPERSEDED:
                log.info("stopped receiving %s from %s: %s", about["what"], about["from"], error)
                return
            log.warning("receiving files from %s failed: %s", about["from"], error)
            if not self._closed:
                self.notify(f"Couldn't receive {about['what']} from {about['from']}: {error}")
            return
        log.info("received %s from %s into %s", about["what"], about["from"], about["dest"])
        if about["clipboard"]:
            if self._clipboard_changed_since(about["gen"]):
                log.info("not pasting them: something newer is on the clipboard here")
                return
            self._write_clipboard(self.backend.write_clipboard_files, [str(p) for p in inc.roots])
            paste = "⌘V" if sys.platform == "darwin" else "Ctrl+V"
            self.notify(f"{about['what']} copied on {about['from']}: paste them here with {paste}")
        else:
            self.notify(f"Received {about['what']} from {about['from']}\n{about['dest']}")

    def _snapshot(self, max_w):
        """Capture screen previews off the event loop and send one message per screen."""
        if self._snapping:
            return
        self._snapping = True
        fut = self.loop.run_in_executor(None, self._capture, max(16, min(max_w, 640)))
        fut.add_done_callback(self._snapshot_done)

    def _capture(self, max_w):
        try:
            return self.backend.snapshot(max_w)
        except Exception as e:
            if not self._snap_warned:
                self._snap_warned = True
                log.warning("screen previews aren't available on this device: %r", e)
            return []

    def _snapshot_done(self, fut):
        self._snapping = False
        if self._closed or fut.cancelled() or fut.exception():
            return
        images = fut.result()
        for i, data in enumerate(images):
            if len(data) <= snap.MAX_BYTES:
                self.emit({"t": "snapshot", "i": i, "n": len(images), "type": "image/png",
                           "image": base64.b64encode(data).decode()})

    def _set_capture(self, on: bool):
        if on == self.capturing:
            return
        if on:
            self.backend.start_capture(self._from_backend)
            self.capturing = True
        else:
            self.capturing = False
            self.backend.set_grab(False)
            self.backend.stop_capture()

    def _from_backend(self, ev):
        # Called on the backend's hook thread; shortcuts are already recognised there.
        self.loop.call_soon_threadsafe(self._dispatch, ev)

    def _dispatch(self, ev):
        if self.capturing:
            self.emit(ev)

    def shutdown(self):
        self._closed = True
        if self._clip_task:
            self._clip_task.cancel()
        for out in self._out.values():
            out.cancel()
        self._out.clear()
        for inc in list(self._in.values()):
            inc.fail("disconnected")
        self._clip_pool.shutdown(wait=False)
        try:
            self._set_capture(False)
        finally:
            try:
                self.backend.release_all()
            except Exception:
                log.exception("release_all")


def _prune(root, keep):
    """Removes all but the newest `keep` folders of files that came through the clipboard."""
    try:
        dirs = sorted((d for d in root.iterdir() if d.is_dir()), key=lambda d: d.stat().st_mtime, reverse=True)
    except OSError:
        return
    for d in dirs[keep:]:
        shutil.rmtree(d, ignore_errors=True)
