import unittest

from omnipointer import keys as K
from omnipointer.layout import CAPTURE_DESKTOP, CAPTURE_NONE, CAPTURE_TRACKPAD, Device, Router
from omnipointer.platforms.base import edge_side


class Recorder:
    def __init__(self):
        self.msgs = []

    def __call__(self, dev, msg):
        self.msgs.append((dev, msg))

    def to(self, dev, t=None):
        return [m for d, m in self.msgs if d == dev and (t is None or m["t"] == t)]

    def clear(self):
        self.msgs.clear()


def make(layout="right"):
    rec = Recorder()
    r = Router(rec, home_id="pc")
    r.add_device(Device("pc", "PC", "windows", CAPTURE_DESKTOP, [(0, 0, 1920, 1080)]))
    r.add_device(Device("mac", "Mac", "macos", CAPTURE_DESKTOP, [(0, 0, 1440, 900)]))
    if layout == "left":
        r.set_placement("mac", -1440, 0)
    elif layout == "top":
        r.set_placement("mac", 200, -900)
    r.set_controller("pc")
    rec.clear()
    return r, rec


def later(r, seconds=1.0):
    """Let time pass: right after a crossing the router won't send the pointer straight back."""
    now = r._clock() + seconds
    r._clock = lambda: now


class RouterTests(unittest.TestCase):
    def test_auto_place_to_the_right(self):
        r, _ = make()
        self.assertEqual((r.placements["mac"].x, r.placements["mac"].y), (1920, 0))

    def test_edge_crossing_grabs_and_enters_target(self):
        r, rec = make()
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 500})
        self.assertEqual(r.active, "mac")
        self.assertEqual(rec.to("pc", "grab"), [{"t": "grab", "on": True}])
        self.assertEqual(rec.to("mac", "enter"), [{"t": "enter"}])
        self.assertEqual(rec.to("mac", "pos")[-1], {"t": "pos", "x": 0, "y": 500})

    def test_edge_without_neighbour_is_ignored(self):
        r, rec = make()
        r.handle("pc", {"t": "edge", "side": "left", "x": 0, "y": 500})
        self.assertEqual(r.active, "pc")
        self.assertEqual(rec.msgs, [])

    def test_edge_outside_neighbour_span_enters_at_nearest_point(self):
        r, rec = make()
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 1000})  # mac is only 900 tall
        self.assertEqual(r.active, "mac")
        self.assertEqual(rec.to("mac", "pos")[-1], {"t": "pos", "x": 0, "y": 899})

    def test_tall_phone_has_no_dead_zone_back_to_pc(self):
        r, rec = make()
        r.add_device(Device("phone", "Phone", "android", CAPTURE_NONE, [(0, 0, 1080, 2400)]))
        r.set_placement("mac", 5000, 5000)  # out of the way
        r.set_placement("phone", 1920, 0)
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 500})
        self.assertEqual(r.active, "phone")
        r.handle("pc", {"t": "move", "dx": 0, "dy": 1500})   # far below the PC's 1080 px
        self.assertEqual(r.active, "phone")
        later(r)
        r.handle("pc", {"t": "move", "dx": -300, "dy": 0})   # push left: lands on the PC's bottom edge
        self.assertEqual(r.active, "pc")
        self.assertEqual(rec.to("pc", "grab")[-1], {"t": "grab", "on": False, "warp": [1919, 1079]})

    def test_far_away_screens_are_not_neighbours(self):
        r, _ = make()
        r.set_placement("mac", 1920 + 500, 0)
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 10})
        self.assertEqual(r.active, "pc")

    def test_top_layout(self):
        r, rec = make("top")
        r.handle("pc", {"t": "edge", "side": "top", "x": 500, "y": 0})
        self.assertEqual(r.active, "mac")
        self.assertEqual(rec.to("mac", "pos")[-1], {"t": "pos", "x": 300, "y": 899})

    def test_moves_clamp_at_outer_edges_and_return_home(self):
        r, rec = make()
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 500})
        r.handle("pc", {"t": "move", "dx": 5000, "dy": 0})
        self.assertEqual(rec.to("mac", "pos")[-1], {"t": "pos", "x": 1439, "y": 500})
        r.handle("pc", {"t": "move", "dx": 0, "dy": -2000})
        self.assertEqual(rec.to("mac", "pos")[-1]["y"], 0)
        later(r)
        rec.clear()
        r.handle("pc", {"t": "move", "dx": -1500, "dy": 300})
        self.assertEqual(r.active, "pc")
        self.assertTrue(r.local_mode)
        self.assertEqual(rec.to("pc", "grab"), [{"t": "grab", "on": False, "warp": [1859, 300]}])
        self.assertEqual(rec.to("mac", "leave"), [{"t": "leave"}])

    def test_input_forwarded_only_when_remote(self):
        r, rec = make()
        r.handle("pc", {"t": "key", "k": "a", "down": True})
        r.handle("pc", {"t": "btn", "b": "left", "down": True})
        self.assertEqual(rec.msgs, [])
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 10})
        r.handle("pc", {"t": "key", "k": "a", "down": True})
        r.handle("pc", {"t": "wheel", "dx": 0, "dy": -1.5})
        self.assertIn({"t": "key", "k": "a", "down": True}, rec.to("mac"))
        self.assertIn({"t": "wheel", "dx": 0, "dy": -1.5}, rec.to("mac"))

    def test_events_from_non_controller_ignored(self):
        r, rec = make()
        r.handle("mac", {"t": "edge", "side": "left", "x": 0, "y": 10})
        self.assertEqual(r.active, "pc")
        self.assertEqual(rec.msgs, [])

    def test_ctrl_cmd_swap_auto_and_override(self):
        r, rec = make()
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 10})
        r.handle("pc", {"t": "key", "k": "ctrl_l", "down": True})
        self.assertEqual(rec.to("mac", "key")[-1]["k"], "cmd_l")
        r.settings["mac"]["modifier_map"] = "none"
        r.handle("pc", {"t": "key", "k": "ctrl_r", "down": True})
        self.assertEqual(rec.to("mac", "key")[-1]["k"], "ctrl_r")

    def test_held_keys_released_on_leave(self):
        r, rec = make()
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 10})
        r.handle("pc", {"t": "key", "k": "shift_l", "down": True})
        r.handle("pc", {"t": "btn", "b": "left", "down": True})
        rec.clear()
        r.handle("pc", {"t": "hotkey", "name": "home"})
        self.assertEqual(r.active, "pc")
        self.assertIn({"t": "key", "k": "shift_l", "down": False}, rec.to("mac"))
        self.assertIn({"t": "btn", "b": "left", "down": False}, rec.to("mac"))

    def test_release_of_key_never_pressed_on_target_is_dropped(self):
        r, rec = make()
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 10})
        rec.clear()
        r.handle("pc", {"t": "key", "k": "alt_l", "down": False})  # Alt was held before crossing
        self.assertEqual(rec.to("mac", "key"), [])

    def test_goto_shortcuts_number_devices_left_to_right(self):
        r, rec = make()
        r.add_device(Device("tv", "TV", "firetv", CAPTURE_NONE, [(0, 0, 1920, 1080)]))
        r.set_placement("tv", -1920, 0)
        self.assertEqual(r.numbered(), ["pc", "tv", "mac"])
        self.assertEqual({d["id"]: d["number"] for d in r.state()["devices"]}, {"pc": 1, "tv": 2, "mac": 3})
        rec.clear()
        r.handle("pc", {"t": "hotkey", "name": "goto", "n": 3})
        self.assertEqual(r.active, "mac")
        self.assertEqual(rec.to("mac", "pos")[-1], {"t": "pos", "x": 720, "y": 450})
        r.handle("pc", {"t": "hotkey", "name": "goto", "n": 2})
        self.assertEqual(r.active, "tv")
        self.assertIn({"t": "leave"}, rec.to("mac"))
        r.handle("pc", {"t": "hotkey", "name": "goto", "n": 9})  # no such device: ignored
        self.assertEqual(r.active, "tv")
        r.handle("pc", {"t": "hotkey", "name": "goto", "n": 1})
        self.assertEqual(r.active, "pc")
        self.assertTrue(r.local_mode)

    def test_unavailable_device_is_skipped_and_returns_pointer(self):
        r, rec = make()
        r.set_accepting("mac", False, "screen off")
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 10})
        self.assertEqual(r.active, "pc")
        self.assertEqual(r.state()["devices"][1]["status"], "screen off")
        r.set_accepting("mac", True)
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 10})
        self.assertEqual(r.active, "mac")
        rec.clear()
        r.set_accepting("mac", False, "screen off")
        self.assertEqual(r.active, "pc")
        self.assertIn({"t": "leave"}, rec.to("mac"))
        self.assertFalse(rec.to("pc", "grab")[-1]["on"])

    def test_rotation_reclamps_pointer_on_active_device(self):
        r, rec = make()
        r.add_device(Device("phone", "Phone", "android", CAPTURE_NONE, [(0, 0, 1080, 2400)]))
        r.set_placement("mac", 5000, 5000)
        r.set_placement("phone", 1920, 0)
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 10})
        r.handle("pc", {"t": "move", "dx": 0, "dy": 1900})
        r.update_monitors("phone", [(0, 0, 2400, 1080)])   # rotated to landscape
        self.assertEqual(rec.to("phone", "pos")[-1], {"t": "pos", "x": 0, "y": 1079})

    def test_scale_hint_used_for_new_devices(self):
        r, _ = make()
        r.add_device(Device("phone", "Phone", "android", CAPTURE_NONE, [(0, 0, 1080, 2400)]), scale_hint=0.4)
        self.assertEqual(r.placements["phone"].scale, 0.4)

    def test_scaled_target_mapping(self):
        r, rec = make()
        r.set_placement("mac", 1920, 0, scale=0.5)  # mac occupies 720x450 global units
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 200})
        self.assertEqual(rec.to("mac", "pos")[-1], {"t": "pos", "x": 0, "y": 400})
        r.handle("pc", {"t": "move", "dx": 100, "dy": 0})
        self.assertEqual(rec.to("mac", "pos")[-1], {"t": "pos", "x": 200, "y": 400})

    def test_gap_between_screens_is_tolerated(self):
        r, _ = make()
        r.set_placement("mac", 1950, 0)
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 10})
        self.assertEqual(r.active, "mac")

    def test_screen_set_back_inside_its_outline_still_reaches_the_device_beyond(self):
        # A real layout: the laptop's 4K screen starts 500 px below the top of the laptop's outline,
        # and the Fire TV (at size x2) sits on that outline, which is how the layout page snaps it.
        rec = Recorder()
        r = Router(rec, home_id="pc")
        r.add_device(Device("pc", "Laptop", "windows", CAPTURE_DESKTOP, [
            (0, 0, 2560, 1440), (-6400, 882, 2560, 1440), (0, 1440, 2560, 1440), (-3840, 500, 3840, 2160)]))
        r.add_device(Device("tv", "Fire TV", "firetv", CAPTURE_NONE, [(0, 0, 1920, 1080)]))
        r.set_placement("pc", 3901, -695)
        r.set_placement("tv", 6499, -2855, scale=2)
        r.set_controller("pc")
        r.handle("pc", {"t": "edge", "side": "top", "x": -2000, "y": 500})
        self.assertEqual(r.active, "tv")
        self.assertEqual(rec.to("tv", "pos")[-1], {"t": "pos", "x": 901, "y": 1079})
        self.assertEqual({s[1] for s in r.links()}, {-695, -195})   # no line between the laptop's own screens
        later(r)
        r.handle("pc", {"t": "move", "dx": 0, "dy": 80})   # and back down onto the same screen
        self.assertEqual(r.active, "pc")
        self.assertEqual(rec.to("pc", "grab")[-1], {"t": "grab", "on": False, "warp": [-2000, 500]})

    def test_small_twitch_after_crossing_does_not_bounce_back(self):
        r, rec = make()
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 500})
        r.handle("pc", {"t": "move", "dx": -12, "dy": 3})
        self.assertEqual(r.active, "mac")
        self.assertEqual(rec.to("mac", "pos")[-1], {"t": "pos", "x": 0, "y": 503})
        later(r)
        r.handle("pc", {"t": "move", "dx": -25, "dy": 0})   # keeps pushing: now it goes back
        self.assertEqual(r.active, "pc")

    def test_wobble_right_after_crossing_does_not_bounce_back(self):
        # From a real log: the hand curved down-left right after pushing up into the Fire TV, and 141 ms
        # later the pointer was back on the laptop.
        rec = Recorder()
        r = Router(rec, home_id="pc")
        r.add_device(Device("pc", "Laptop", "windows", CAPTURE_DESKTOP, [
            (0, 0, 2560, 1440), (-6400, 882, 2560, 1440), (0, 1440, 2560, 1440), (-3840, 500, 3840, 2160)]))
        r.add_device(Device("tv", "Fire TV", "firetv", CAPTURE_NONE, [(0, 0, 1920, 1080)]))
        r.set_placement("pc", 3901, -695)
        r.set_placement("tv", 6457, -2361, scale=2)
        r.set_controller("pc")
        r.handle("pc", {"t": "edge", "side": "top", "x": -1206, "y": 500})
        self.assertEqual(rec.to("tv", "pos")[-1], {"t": "pos", "x": 1319, "y": 1079})
        r.handle("pc", {"t": "move", "dx": -845, "dy": 78})
        self.assertEqual(r.active, "tv")
        self.assertEqual(rec.to("tv", "pos")[-1]["y"], 1079)   # held on the TV's bottom row
        later(r, Router.SETTLE)
        r.handle("pc", {"t": "move", "dx": 0, "dy": 20})       # it takes a fresh push to go back
        self.assertEqual(r.active, "tv")
        r.handle("pc", {"t": "move", "dx": 0, "dy": 20})
        self.assertEqual(r.active, "pc")

    def test_coming_home_does_not_bounce_straight_back_out(self):
        r, _ = make()
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 500})
        later(r)
        r.handle("pc", {"t": "move", "dx": -100, "dy": 0})
        self.assertEqual(r.active, "pc")
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 500})
        self.assertEqual(r.active, "pc")
        later(r, Router.SETTLE)
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 500})
        self.assertEqual(r.active, "mac")

    def test_other_devices_stay_reachable_right_after_crossing(self):
        r, _ = make()
        r.add_device(Device("phone", "Phone", "android", CAPTURE_NONE, [(0, 0, 1080, 2400)]))
        r.set_placement("phone", 1920, 0, scale=0.3)   # 324 px wide, between the PC and the Mac
        r.set_placement("mac", 1920 + 324, 0)
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 500})
        self.assertEqual(r.active, "phone")
        r.handle("pc", {"t": "move", "dx": 400, "dy": 0})   # a quick swipe straight across the phone
        self.assertEqual(r.active, "mac")

    def test_links_show_where_screens_connect(self):
        r, _ = make()
        self.assertEqual(r.links(), [[1920, 0, 1920, 900]])
        r.set_placement("mac", 1920 + 500, 0)
        self.assertEqual(r.links(), [])

    def test_switch_controller_to_trackpad_device(self):
        r, rec = make()
        r.add_device(Device("phone", "Phone", "android", CAPTURE_TRACKPAD, [(0, 0, 1080, 2400)]))
        rec.clear()
        r.set_controller("phone")
        self.assertIn({"t": "capture", "on": False}, rec.to("pc"))
        self.assertIn({"t": "capture", "on": True}, rec.to("phone"))
        self.assertFalse(r.local_mode)
        # pointer stays on the PC, which is now driven by the phone
        r.handle("phone", {"t": "move", "dx": 10, "dy": 0})
        self.assertEqual(rec.to("pc", "pos")[-1]["t"], "pos")
        r.handle("phone", {"t": "move", "dx": 1000, "dy": 0})
        r.handle("phone", {"t": "move", "dx": 0, "dy": 0})
        self.assertEqual(r.active, "mac")

    def test_cannot_make_injection_only_device_controller(self):
        r, _ = make()
        r.add_device(Device("tv", "TV", "firetv", CAPTURE_NONE, [(0, 0, 1920, 1080)]))
        with self.assertRaises(ValueError):
            r.set_controller("tv")

    def test_controller_disconnect_falls_back_to_home(self):
        r, rec = make()
        r.set_controller("mac")
        rec.clear()
        r.remove_device("mac")
        self.assertEqual(r.controller, "pc")
        self.assertIn({"t": "capture", "on": True}, rec.to("pc"))

    def test_active_target_disconnect_returns_pointer(self):
        r, rec = make()
        r.handle("pc", {"t": "edge", "side": "right", "x": 1919, "y": 10})
        rec.clear()
        r.remove_device("mac")
        self.assertEqual(r.active, "pc")
        self.assertEqual(rec.to("pc", "grab")[0]["on"], False)
        self.assertIsNone(r.device_at(2000, 10))


class EdgeAndKeyTests(unittest.TestCase):
    def test_edge_side_ignores_internal_monitor_borders(self):
        mons = [(0, 0, 1920, 1080), (1920, 0, 1920, 1080)]
        self.assertIsNone(edge_side(mons, 1919, 500))
        self.assertEqual(edge_side(mons, 3839, 500), "right")
        self.assertEqual(edge_side(mons, 0, 500), "left")
        self.assertEqual(edge_side(mons, 100, 0), "top")
        self.assertEqual(edge_side(mons, 100, 1079), "bottom")
        self.assertIsNone(edge_side(mons, 500, 500))

    def test_key_tables_round_trip(self):
        for name in K.ALL_KEYS:
            win = K.to_windows(name)
            if win and name not in ("kp_enter",):
                self.assertEqual(K.from_windows(*win), name, name)
            mac = K.to_mac(name)
            if mac is not None:
                self.assertEqual(K.from_mac(mac), name, name)
        self.assertEqual(K.from_windows(0x0D, True), "kp_enter")
        self.assertEqual(K.from_windows(0x24, False), "home")  # numpad Home with NumLock off


if __name__ == "__main__":
    unittest.main()
