import asyncio
import base64
import os
import shutil
import socket
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

os.environ.setdefault("OMNIPOINTER_HOME", tempfile.mkdtemp(prefix="omp-test-"))

from omnipointer import agent as agent_mod  # noqa: E402
from omnipointer import files as F  # noqa: E402
from omnipointer import overlay  # noqa: E402
from omnipointer.client import Client  # noqa: E402
from omnipointer.crypto import generate_code  # noqa: E402
from omnipointer.hub import Hub  # noqa: E402
from omnipointer.layout import Router  # noqa: E402
from omnipointer.platforms.fake import FakeBackend  # noqa: E402


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


async def wait_for(pred, timeout=5.0):
    end = asyncio.get_running_loop().time() + timeout
    while not pred():
        if asyncio.get_running_loop().time() > end:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.02)


class SafeNameTests(unittest.TestCase):
    def test_received_names_stay_inside_the_folder(self):
        self.assertEqual(F.safe_parts("../../Windows/evil.dll"), ["Windows", "evil.dll"])
        self.assertEqual(F.safe_parts("C:\\Users\\x\\a.txt"), ["C_", "Users", "x", "a.txt"])
        self.assertEqual(F.safe_parts("/etc/passwd"), ["etc", "passwd"])
        self.assertEqual(F.safe_parts("con.txt"), ["_con.txt"])
        self.assertEqual(F.safe_parts('a<b>:"c?.txt'), ["a_b___c_.txt"])
        with self.assertRaises(ValueError):
            F.safe_parts("../..")


class IncomingTests(unittest.IsolatedAsyncioTestCase):
    async def test_two_transfers_of_the_same_name_at_once_keep_both_files(self):
        dest = Path(tempfile.mkdtemp(prefix="omp-in-"))
        self.addCleanup(shutil.rmtree, dest, True)
        done = {}
        a, b = (F.Incoming(xid, dest, lambda m: None, lambda inc, ok, error: done.update({inc.xid: (ok, error)}))
                for xid in "ab")
        a.file("IMG_0001.jpg")
        b.file("IMG_0001.jpg")   # the same photo shared twice, say
        for seq in range(3):
            a.data(seq, base64.b64encode(b"A" * 100_000).decode())
            b.data(seq, base64.b64encode(b"B" * 100_000).decode())
        a.end()
        b.end()
        await wait_for(lambda: len(done) == 2)
        self.assertEqual(done, {"a": (True, ""), "b": (True, "")})
        got = {p.name: p.read_bytes() for p in dest.iterdir()}
        self.assertEqual(sorted(got), ["IMG_0001 (2).jpg", "IMG_0001.jpg"])
        self.assertEqual(sorted(got.values()), [b"A" * 300_000, b"B" * 300_000])

    async def test_a_file_that_cant_be_saved_leaves_nothing_behind(self):
        dest = Path(tempfile.mkdtemp(prefix="omp-in-"))
        self.addCleanup(shutil.rmtree, dest, True)
        (dest / "report.pdf.part").mkdir()   # in the way, as a path too long for Windows would be
        done = []
        inc = F.Incoming("x", dest, lambda m: None, lambda inc, ok, error: done.append(ok))
        inc.file("report.pdf")
        await wait_for(lambda: done)
        self.assertEqual(done, [False])
        await wait_for(lambda: [p.name for p in dest.iterdir()] == ["report.pdf.part"])   # no empty report.pdf


class ShareTests(unittest.IsolatedAsyncioTestCase):
    """A PC hub and a Mac (both computers) and a phone: the clipboard follows the pointer, files move."""

    async def asyncSetUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="omp-share-"))
        self.notices = []
        for p in (mock.patch.object(agent_mod, "CLIP_POLL", 0.02), mock.patch.object(Router, "SETTLE", 0),
                  mock.patch.object(F, "downloads_dir", lambda: self.tmp / "Downloads"),
                  mock.patch.object(overlay, "notify", lambda text, *a: self.notices.append(text))):
            p.start()
            self.addCleanup(p.stop)
        self.pc = FakeBackend([(0, 0, 1920, 1080)])
        self.pc.platform = "windows"
        code = generate_code()
        self.hub = Hub(code, name="pc", port=free_port(), backend=self.pc, discovery=False, web_ui=False,
                       state_file=f"hub-{self._testMethodName}.json")
        self.hub.local_id = "pc"
        await self.hub.start()
        self.clients, self.tasks = [], []
        self.mac = await self._join(code, "mac", "macos", "desktop")
        self.phone = await self._join(code, "phone", "android", "none")
        self.hub.router.set_placement("mac", 1920, 0, 1.0)
        self.hub.router.set_placement("phone", -1080, 0, 1.0)

    async def _join(self, code, dev_id, platform, capture):
        b = FakeBackend([(0, 0, 1080, 1920)] if platform == "android" else [(0, 0, 1440, 900)])
        b.platform, b.capture_kind = platform, capture
        c = Client(code, host="127.0.0.1", port=self.hub.port, name=dev_id, backend=b)
        c.dev_id = dev_id
        self.clients.append(c)
        self.tasks.append(asyncio.create_task(c.run()))
        await asyncio.wait_for(c.connected.wait(), 10)
        await wait_for(lambda: dev_id in self.hub.router.devices and c.agent and c.agent.share_clipboard)
        return b

    async def asyncTearDown(self):
        for c in self.clients:
            c.stop()
        for t in self.tasks:
            await asyncio.wait_for(t, 5)
        await self.hub.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    async def go(self, where):
        """Moves the pointer the way a hand would: PC <-> Mac on the right, PC <-> phone on the left."""
        r = self.hub.router
        if r.active == "mac":
            self.pc.emit({"t": "move", "dx": -300, "dy": 0})
        elif r.active == "phone":
            self.pc.emit({"t": "move", "dx": 300, "dy": 0})
        await wait_for(lambda: r.active == "pc")
        if where != "pc":
            self.pc.emit({"t": "edge", "side": "right" if where == "mac" else "left",
                          "x": 1919 if where == "mac" else 0, "y": 100})
            await wait_for(lambda: r.active == where)

    @staticmethod
    def slow_receiving():
        """Files arrive slowly (each 64 KB chunk takes 20 ms to save), as over a busy Wi-Fi."""
        write = F.Incoming._write

        def slow(inc, raw):
            time.sleep(0.02)
            return write(inc, raw)
        return mock.patch.object(F.Incoming, "_write", slow)

    async def reconnect_mac(self):
        """The Mac's link drops (Wi-Fi blip) and its client reconnects by itself: a new session."""
        old = self.hub.clients["mac"]
        old.close()
        await wait_for(lambda: self.hub.clients.get("mac") not in (None, old) and self.clients[0].agent
                       and self.clients[0].agent.share_clipboard, timeout=10)

    async def copy_big_file_on_the_pc_and_go_to_the_mac(self, chunks=40):
        big = self.tmp / "video.bin"
        big.write_bytes(bytes(chunks * F.CHUNK))
        self.pc.copy({"files": [str(big)]})
        await wait_for(lambda: self.hub.clip and self.hub.clip["kind"] == "files")
        await self.go("mac")
        await wait_for(lambda: self.hub.xfers and next(iter(self.hub.xfers.values()))["done"] > 0)
        return next(iter(self.hub.xfers.values()))

    async def test_text_follows_the_pointer_both_ways_without_echoes(self):
        self.pc.copy({"text": "copied on the PC"})
        await wait_for(lambda: self.hub.clip and self.hub.clip["text"] == "copied on the PC")
        self.assertIsNone(self.mac.clip)           # nothing goes anywhere until the pointer does
        await self.go("mac")
        await wait_for(lambda: self.mac.clip == {"text": "copied on the PC"})
        self.mac.copy({"text": "copied on the Mac"})
        await wait_for(lambda: self.hub.clip["text"] == "copied on the Mac")
        await self.go("pc")
        await wait_for(lambda: self.pc.clip == {"text": "copied on the Mac"})
        seq = self.hub.clip["seq"]
        await asyncio.sleep(0.2)
        self.assertEqual((self.hub.clip["seq"], self.hub.clip["origin"]), (seq, "mac"))   # no echo back

    async def test_private_copies_and_sharing_off_stay_on_the_device(self):
        self.pc.copy({"text": "hunter2"}, private=True)   # a password manager marked it
        await asyncio.sleep(0.2)
        self.assertIsNone(self.hub.clip)
        self.hub.ui_options({"share_clipboard": False})
        await wait_for(lambda: not self.clients[0].agent.share_clipboard)
        self.mac.copy({"text": "not shared"})
        self.pc.copy({"text": "not shared either"})
        await asyncio.sleep(0.2)
        await self.go("mac")
        await asyncio.sleep(0.2)
        self.assertIsNone(self.hub.clip)
        self.assertEqual(self.mac.clip, {"text": "not shared"})

    async def test_copies_too_big_for_one_message_stay_on_the_device_and_the_link_stays_up(self):
        link = self.hub.clients["mac"]
        self.mac.copy({"text": "é" * 200_000})   # 200k characters, but 1.2 MB as JSON: over the 1 MB message limit
        await asyncio.sleep(0.3)
        self.assertIsNone(self.hub.clip)
        self.mac.copy({"text": "small"})
        await wait_for(lambda: self.hub.clip and self.hub.clip["text"] == "small")
        self.assertIs(self.hub.clients["mac"], link)

    async def test_copying_the_same_text_again_shares_it_again(self):
        self.mac.copy({"text": "https://example.com"})
        await wait_for(lambda: self.pc.clip == {"text": "https://example.com"})   # the pointer is on the PC
        self.pc.copy({"image": "screenshot.png"})   # not shared, so the hub doesn't hear of it
        self.mac.copy({"text": "https://example.com"})
        await wait_for(lambda: self.pc.clip == {"text": "https://example.com"})

    async def test_copying_something_else_stops_copied_files_on_their_way(self):
        with self.slow_receiving():
            x = await self.copy_big_file_on_the_pc_and_go_to_the_mac(chunks=400)   # 8 s at least
            self.mac.copy({"text": "copied on the Mac meanwhile"})
            await wait_for(lambda: x["state"] != "sending")
            await asyncio.sleep(0.2)
        self.assertEqual((x["state"], x["error"]), ("failed", F.SUPERSEDED))
        self.assertEqual(self.mac.clip, {"text": "copied on the Mac meanwhile"})
        self.assertFalse(any("Couldn't" in n for n in self.notices))   # nothing went wrong, as far as anyone cares

    async def test_copied_files_arriving_late_leave_a_newer_copy_there_alone(self):
        with self.slow_receiving():
            x = await self.copy_big_file_on_the_pc_and_go_to_the_mac()
            self.mac.copy({"text": "hunter2"}, private=True)   # from a password manager: the hub never hears of it
            await wait_for(lambda: x["state"] == "done", timeout=10)
            await asyncio.sleep(0.2)
        self.assertEqual(self.mac.clip, {"text": "hunter2"})

    async def test_a_device_that_reconnects_isnt_handed_back_its_own_copies(self):
        self.mac.copy({"text": "copied before the Wi-Fi blip"})
        await wait_for(lambda: self.hub.clip and self.hub.clip["origin"] == "mac")
        await self.reconnect_mac()
        self.mac.copy({"text": "hunter2"}, private=True)
        await self.go("mac")
        await asyncio.sleep(0.2)
        self.assertEqual(self.mac.clip, {"text": "hunter2"})

        src = self.tmp / "a.txt"
        src.write_text("only the old session could send this")
        self.mac.copy({"files": [str(src)]})
        await wait_for(lambda: self.hub.clip["kind"] == "files")
        await self.reconnect_mac()
        await self.go("pc")
        await asyncio.sleep(0.2)
        self.assertIsNone(self.hub.clip)
        self.assertEqual(self.hub.xfers, {})
        self.assertFalse(any("Couldn't" in n for n in self.notices))

    async def test_a_device_reconnecting_before_its_old_link_timed_out_doesnt_leave_transfers_hanging(self):
        batch = "big123"
        upload = self.hub.upload_path(batch, "video.bin")
        upload.write_bytes(bytes(400 * F.CHUNK))   # 8 s at least: still arriving when the Mac reconnects
        with self.slow_receiving():
            self.hub.ui_send("mac", batch)
            x = next(iter(self.hub.xfers.values()))
            await wait_for(lambda: x["done"] > 0)
            self.clients[0]._stop = True   # the old client gives way instead of reconnecting
            b = FakeBackend([(0, 0, 1440, 900)])
            b.platform, b.capture_kind = "macos", "desktop"
            again = Client(self.hub.code, host="127.0.0.1", port=self.hub.port, name="mac", backend=b)
            again.dev_id = "mac"
            self.clients.append(again)
            self.tasks.append(asyncio.create_task(again.run()))
            await wait_for(lambda: x["state"] != "sending", timeout=10)
        self.assertEqual(x["state"], "failed")
        await wait_for(lambda: not upload.parent.exists() and not self.hub.agent._out)

    async def test_copied_files_and_folders_follow_the_pointer_to_computers_only(self):
        src = self.tmp / "src"
        (src / "photos" / "2026").mkdir(parents=True)
        (src / "report.txt").write_text("hello")
        big = os.urandom(F.CHUNK * F.WINDOW * 2 + 5)   # several windows of chunks
        (src / "photos" / "2026" / "beach.jpg").write_bytes(big)
        self.pc.copy({"files": [str(src / "report.txt"), str(src / "photos")]})
        await wait_for(lambda: self.hub.clip and self.hub.clip["kind"] == "files")
        await self.go("mac")
        await wait_for(lambda: self.mac.clip and "files" in self.mac.clip, timeout=10)
        got = [Path(p) for p in self.mac.clip["files"]]
        self.assertEqual([p.name for p in got], ["report.txt", "photos"])
        self.assertEqual(got[0].read_text(), "hello")
        self.assertEqual((got[1] / "2026" / "beach.jpg").read_bytes(), big)
        self.assertNotIn(self.tmp / "Downloads", got[0].parents)   # a cache, not the user's Downloads
        self.assertTrue(any("paste them here" in n for n in self.notices))
        x = next(iter(self.hub.xfers.values()))
        await wait_for(lambda: x["state"] == "done")
        self.assertEqual((x["done"], x["total"]), (len(big) + 5, len(big) + 5))
        await asyncio.sleep(0.2)
        self.assertEqual(self.hub.clip["origin"], "pc")   # the Mac doesn't offer them back

        await self.go("phone")   # it can't paste files, so none are sent
        await asyncio.sleep(0.2)
        self.assertEqual(len(self.hub.xfers), 1)

        with mock.patch.object(F, "CLIPBOARD_FILES_MAX", 10):   # too big to follow the pointer
            await self.go("pc")
            self.pc.copy({"files": [str(src / "report.txt"), str(src / "photos")]})
            await wait_for(lambda: self.hub.clip["seq"] == 2)
            await self.go("mac")
            await wait_for(lambda: any("too big" in n for n in self.notices))
            self.assertEqual(len(self.hub.xfers), 1)

    async def test_layout_page_drops_reach_a_phone_and_phone_shares_reach_the_last_computer(self):
        batch = "abc123"
        self.hub.upload_path(batch, "trip/notes.txt").write_text("from the layout page")
        self.hub.ui_send("phone", batch)
        received = self.tmp / "Downloads" / "trip" / "notes.txt"
        await wait_for(lambda: received.exists() and all(x["state"] == "done" for x in self.hub.xfers.values()))
        self.assertEqual(received.read_text(), "from the layout page")
        self.assertFalse(self.hub.upload_path(batch, "x").parent.joinpath("trip").exists())   # cleaned up

        await self.go("mac")   # the computer used last
        shared = self.tmp / "IMG_0001.jpg"
        shared.write_bytes(b"\xff\xd8 photo")
        phone_agent = self.clients[1].agent
        told = []   # what the phone hears about its shares: its Share screen says "Sent" or "Not sent"
        handle = phone_agent.handle
        phone_agent.handle = lambda m: (told.append(m) if m.get("t") == "xfer_done" else None, handle(m))

        def offer(entries):
            names, total = F.listing(entries)
            phone_agent.emit({"t": "xfer_offer", "offer": phone_agent.add_offer(entries), "files": names,
                              "total": total})

        offer(F.collect([shared]))
        await wait_for(lambda: (self.tmp / "Downloads" / "IMG_0001.jpg").exists() and told)
        x = [x for x in self.hub.xfers.values() if x["src"] == "phone"][0]
        self.assertEqual(x["dst"], "mac")
        self.assertEqual((told[0]["ok"], told[0]["error"]), (True, ""))
        gone = self.tmp / "deleted.jpg"
        gone.write_bytes(b"x")
        entries = F.collect([gone])
        gone.unlink()   # shared, then deleted before it could be sent
        offer(entries)
        await wait_for(lambda: len(told) == 2)
        self.assertFalse(told[1]["ok"])
        self.assertIn("can't read deleted.jpg", told[1]["error"])


class UploadTests(unittest.IsolatedAsyncioTestCase):
    async def test_files_dropped_in_the_layout_page_are_uploaded_then_sent(self):
        tmp = Path(tempfile.mkdtemp(prefix="omp-upload-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        for p in (mock.patch.object(F, "downloads_dir", lambda: tmp / "Downloads"),
                  mock.patch.object(overlay, "notify", lambda *a: None)):
            p.start()
            self.addCleanup(p.stop)
        hub = Hub(generate_code(), name="pc", port=free_port(), ui_port=free_port(), backend=FakeBackend(),
                  discovery=False, state_file="hub-upload.json")
        hub.local_id = "pc"
        await hub.start()
        try:
            def post(path, data, token=hub.ui_token):
                req = urllib.request.Request(f"http://127.0.0.1:{hub.ui_port}{path}", data=data, method="POST",
                                             headers={"X-OMP-Token": token})
                try:
                    with urllib.request.urlopen(req, timeout=5) as r:
                        return r.status
                except urllib.error.HTTPError as e:
                    return e.code

            name = urllib.parse.quote("../../evil/notes.txt")
            video = b"x" * (32 << 20)   # refused uploads are read anyway, or Windows resets the link and the reply is lost
            self.assertEqual(await asyncio.to_thread(post, f"/api/upload?b=batch1&name={name}", video, "wrong"), 401)
            self.assertEqual(await asyncio.to_thread(post, "/api/upload?b=..&name=x", video), 400)
            self.assertEqual(await asyncio.to_thread(post, f"/api/upload?b=batch1&name={name}", b"hi"), 200)
            self.assertEqual(await asyncio.to_thread(post, "/api/send", b'{"id": "pc", "batch": "batch1"}'), 200)
            self.assertEqual((tmp / "Downloads" / "evil" / "notes.txt").read_bytes(), b"hi")   # dropped on the hub itself
        finally:
            await hub.stop()


if __name__ == "__main__":
    unittest.main()
