import tempfile
import unittest
from pathlib import Path

from control.route_map_voice import RouteMapVoice
from journal.game_state import GameState
from navigation import galaxy_map as gm
from navigation.route import RouteFollower
from navigation.spansh import Spansh
from ui import route_overlay as ro


class Settings:
    def __init__(self, **values):
        self.values = values

    def get(self, key, default=None):
        return self.values.get(key, default)


def follower_with(steps, index=0):
    folder = tempfile.mkdtemp()
    f = RouteFollower(None, Settings(), None, lambda: None, save_path=Path(folder) / "r.json", copier=lambda t: True)
    f.set_route(steps, "Colonia")
    f.index = index
    return f


class Pure(unittest.TestCase):
    def test_scene_for_test_route(self):
        steps = gm.test_route()
        scene = gm.build_scene(steps, 1, (0, 0, 0), "Colonia", 10, 6, 300)
        self.assertTrue(scene["has_route"])
        self.assertEqual(len(scene["background"]), 300)
        self.assertEqual(len(scene["background"][0]), 300)
        self.assertTrue(scene["lines"] and scene["dots"] and scene["text"])
        self.assertTrue(any("straight" in t for t, _ in scene["text"]))

    def test_no_positions_is_no_route(self):
        steps = [{"system": "A", "neutron": True, "jumps": 2}, {"system": "B", "neutron": False, "jumps": 1}]
        self.assertFalse(gm.build_scene(steps, 0, None, "B", 3, 1, 240)["has_route"])

    def test_straight_route_is_good_and_winding_is_not(self):
        straight = gm.route_points([{"system": str(i), "x": i * 1000, "y": 0, "z": 0, "neutron": True, "jumps": 1} for i in range(5)])
        self.assertEqual(gm.route_stats(straight)["verdict"], "Good route")
        bendy = gm.route_points([{"system": "a", "x": 0, "y": 0, "z": 0}, {"system": "b", "x": 5000, "y": 0, "z": 0},
                                 {"system": "c", "x": 0, "y": 0, "z": 100}])
        self.assertNotEqual(gm.route_stats(bendy)["verdict"], "Good route")

    def test_placement_and_text(self):
        x, y = ro.placement(1920, 1080, 300, 400, 2, 10)
        self.assertEqual((x, y), (1581, 108))
        self.assertEqual(ro.fit_text("abcdefghij", 5), "abcd…")
        self.assertEqual(ro.map_size("nope"), 300)


class Gating(unittest.TestCase):
    def setUp(self):
        self.state = GameState()
        self.active = follower_with(gm.test_route())

    def test_hidden_while_void_compass_runs(self):
        s = Settings(**{"overlay.route_map": "route"})
        self.assertIsNone(ro.wanted_mode(s, self.state, self.active, void_compass=True))
        self.assertEqual(ro.wanted_mode(s, self.state, self.active, void_compass=False), "route")
        self.assertEqual(ro.wanted_mode(s, self.state, self.active, test_until=1e12, void_compass=True), "test")   # the test button still works
        s = Settings(**{"overlay.route_map": "route", "overlay.route_hide_with_voidcompass": False})
        self.assertEqual(ro.wanted_mode(s, self.state, self.active, void_compass=True), "route")
        self.assertIsNone(ro.route_scene(Settings(**{"overlay.route_map": "route"}), self.state, self.active, void_compass=True))

    def test_modes(self):
        s = Settings(**{"overlay.route_map": "route"})
        self.assertEqual(ro.wanted_mode(s, self.state, self.active), "route")
        self.assertIsNone(ro.wanted_mode(s, self.state, follower_with([])))
        self.assertEqual(ro.wanted_mode(Settings(**{"overlay.route_map": "always"}), self.state, follower_with([])), "empty")
        self.assertIsNone(ro.wanted_mode(Settings(**{"overlay.route_map": "off"}), self.state, self.active))

    def test_hidden_quit_and_screens(self):
        s = Settings()
        self.state.route_map_hidden = True
        self.assertIsNone(ro.wanted_mode(s, self.state, self.active))
        self.state.route_map_hidden = False
        self.state.game_quit = True
        self.assertIsNone(ro.wanted_mode(s, self.state, self.active))
        self.state.game_quit = False
        self.state.gui_focus = 6
        self.assertIsNone(ro.wanted_mode(s, self.state, self.active))
        self.assertEqual(ro.wanted_mode(Settings(**{"overlay.route_cockpit_only": False}), self.state, self.active), "route")

    def test_test_mode_wins(self):
        self.assertEqual(ro.wanted_mode(Settings(**{"overlay.route_map": "off"}), self.state, None, test_until=100.0, now=50.0), "test")
        self.assertIsNone(ro.wanted_mode(Settings(**{"overlay.route_map": "off"}), self.state, None, test_until=100.0, now=150.0))

    def test_scene_real_and_test(self):
        self.state.star_pos = (0.0, 0.0, 0.0)
        scene = ro.route_scene(Settings(), self.state, self.active)
        self.assertTrue(scene["has_route"])
        self.assertTrue(ro.route_scene(Settings(), self.state, None, test_until=100.0, now=1.0)["has_route"])

    def test_route_without_positions_says_so(self):
        steps = [{"system": "A", "neutron": True, "jumps": 2}, {"system": "B", "neutron": False, "jumps": 1}]
        scene = ro.route_scene(Settings(), self.state, follower_with(steps))
        self.assertIn("plot the route again", scene["text"][1][0])


class Positions(unittest.TestCase):
    def test_spansh_rows_keep_xyz(self):
        out = Spansh._waypoints({"system_jumps": [
            {"system": "Sol", "x": 0, "y": 0, "z": 0, "jumps": 0, "neutron_star": False},
            {"system": "B", "x": "10.5", "y": 2, "z": 3, "jumps": 4, "neutron_star": True},
            {"system": "C", "jumps": 1}]})
        self.assertEqual((out[1]["x"], out[1]["z"]), (10.5, 3.0))
        self.assertNotIn("x", out[2])

    def test_backfill(self):
        steps = [{"system": "A", "neutron": True, "jumps": 2}, {"system": "B", "neutron": False, "jumps": 1, "x": 1, "y": 1, "z": 1}]
        f = follower_with(steps)
        asked = []

        def lookup(name):
            asked.append(name)
            return (5.0, 6.0, 7.0)
        self.assertEqual(ro.backfill_positions(f, lookup, sleep=lambda s: None), 1)
        self.assertEqual(asked, ["A"])
        self.assertEqual(f.waypoints[0]["z"], 7.0)


class Voice(unittest.TestCase):
    def test_hide_and_show(self):
        state = GameState()
        said = []

        class N:
            def say(self, key, fields=None):
                said.append(key)
        v = RouteMapVoice(lambda: state, N())
        self.assertTrue(v.try_handle("hide the route map"))
        self.assertTrue(state.route_map_hidden)
        self.assertTrue(v.try_handle("show the route map"))
        self.assertFalse(state.route_map_hidden)
        self.assertEqual(said, ["RouteMap_Hidden", "RouteMap_Shown"])

    def test_leaves_game_commands_alone(self):
        v = RouteMapVoice(lambda: GameState())
        for text in ("open the galaxy map", "show me the route on the galaxy map", "plot a neutron route", "clear the route", "hide the bio overlay"):
            self.assertIsNone(v.try_handle(text), text)

    def test_the_games_navigation_panel_is_not_the_overlay(self):
        """0.96.289: a real run showed 'open the navigation panel' answered with 'Route map up' and nothing pressed. That is the game's own
        Navigation tab on the left panel (the command panel_navigation), so the overlay helper must leave it alone."""
        state = GameState()
        v = RouteMapVoice(lambda: state, None)
        for text in ("open the navigation panel", "open navigation panel", "open the nav panel", "open the navigation tab", "show the navigation page",
                     "close the navigation panel", "navigation panel"):
            self.assertIsNone(v.try_handle(text), text)
        self.assertFalse(state.route_map_hidden)
        # the overlay words still work
        for text in ("hide the route map", "hide the navigation overlay", "show the nav map"):
            self.assertTrue(v.try_handle(text), text)

    def test_the_command_matcher_gets_the_navigation_panel(self):
        from control.matcher import Matcher
        found = Matcher().match("open the navigation panel")
        self.assertEqual(found.command.id, "panel_navigation")

    def test_lines_exist(self):
        import json
        data = json.load(open("voicepacks/default/routemap.json", encoding="utf-8"))
        self.assertEqual(sorted(data), ["RouteMap_Hidden", "RouteMap_Shown"])


if __name__ == "__main__":
    unittest.main()


class RouteMapLook(unittest.TestCase):
    def test_see_through_with_orange_regions_yellow_waypoints_cyan_route(self):
        steps = gm.test_route()
        scene = gm.build_scene(steps, 1, (steps[0]["x"], steps[0]["y"], steps[0]["z"]), "Colonia", 3, 5, 300)
        pixels = {c for row in scene["background"] for c in row}
        self.assertEqual(pixels, {gm.KEY, gm.ORANGE})          # nothing coloured per region any more
        self.assertNotIn("inset", scene)                                       # no small whole-galaxy picture in the corner
        colours = {line[4] for line in scene["lines"]}
        self.assertIn(gm.AHEAD, colours)
        self.assertTrue(colours <= {gm.AHEAD, gm.BEHIND})
        self.assertEqual(gm.AHEAD, "#35e0ff")
        yellow = {dot[3] or dot[4] for dot in scene["dots"]}
        self.assertIn(gm.WAYPOINT, yellow)
        self.assertTrue(all(colour for colour in {t[1] for t in scene["text"]}) and {t[1] for t in scene["text"]} == {gm.ORANGE, gm.FUEL})
        self.assertIn(gm.FUEL, yellow)                                          # the test route's fuel star is green

    def test_fuel_stops_are_green_and_counted(self):
        steps = [{"system": n, "x": x, "y": 0.0, "z": z, "neutron": nt, "jumps": 2, **extra}
                 for n, x, z, nt, extra in (("A", 0, 0, True, {}), ("F1", 0, 300, False, {"scoop": True}),
                                            ("N", 0, 600, True, {"scoop_ls": 40}), ("Z", 0, 900, True, {}))]
        scene = gm.build_scene(steps, 1, (0.0, 0.0, 0.0), "Z", 6, 3, 300)
        green = [d for d in scene["dots"] if d[3] == gm.FUEL]
        self.assertEqual(len(green), 2)                                         # the scoop star and the neutron with a companion
        self.assertIn(("2 fuel stops ahead (green)", gm.FUEL), scene["text"])
        plain = gm.build_scene([dict(w) for w in steps[:1] + steps[3:]], 1, (0.0, 0.0, 0.0), "Z", 2, 1, 300)
        self.assertFalse([d for d in plain["dots"] if d[3] == gm.FUEL])
        self.assertFalse([t for t in plain["text"] if "fuel stop" in t[0]])


class PossibleFuelStops(unittest.TestCase):
    def steps(self):
        return [{"system": n, "x": x, "y": 0.0, "z": z, "neutron": True, "jumps": 2, **extra}
                for n, x, z, extra in (("A", 0, 0, {}), ("N1", 0, 300, {"scoop_near": 80}), ("N2", 0, 600, {}),
                                       ("N3", 0, 900, {"scoop_near": 400}), ("Z", 0, 1200, {}))]

    def test_neutron_stars_with_a_scoopable_star_close_are_small_green_dots(self):
        scene = gm.build_scene(self.steps(), 1, (0.0, 0.0, 0.0), "Z", 8, 4, 300)
        big = [d for d in scene["dots"] if d[3] == gm.FUEL and d[2] > 4.0]
        small = [d for d in scene["dots"] if d[3] == gm.FUEL and d[2] <= 4.0]
        self.assertEqual((len(big), len(small)), (0, 2))
        self.assertIn(("2 more with a scoopable star in the system (small green)", gm.FUEL), scene["text"])
        self.assertFalse([t for t in scene["text"] if "fuel stop" in t[0]])           # nothing was PLANNED as a stop

    def test_a_planned_stop_is_still_the_big_one_and_not_counted_twice(self):
        steps = self.steps()
        steps[1]["scoop_ls"] = 80
        scene = gm.build_scene(steps, 1, (0.0, 0.0, 0.0), "Z", 8, 4, 300)
        self.assertEqual(len([d for d in scene["dots"] if d[3] == gm.FUEL and d[2] > 4.0]), 1)
        self.assertIn(("1 fuel stop ahead (green)", gm.FUEL), scene["text"])
        self.assertIn(("1 more with a scoopable star in the system (small green)", gm.FUEL), scene["text"])

    def test_passed_ones_are_dimmer_and_a_route_without_any_is_unchanged(self):
        scene = gm.build_scene(self.steps(), 3, (0.0, 0.0, 0.0), "Z", 8, 4, 300)
        self.assertTrue([d for d in scene["dots"] if d[3] == gm.FUEL_DONE])
        plain = [dict(w) for w in self.steps()]
        for w in plain:
            w.pop("scoop_near", None)
        scene = gm.build_scene(plain, 1, (0.0, 0.0, 0.0), "Z", 8, 4, 300)
        self.assertFalse([d for d in scene["dots"] if d[3] in (gm.FUEL, gm.FUEL_DONE)])
        self.assertFalse([t for t in scene["text"] if "scoopable" in t[0]])


class RouteZoom(unittest.TestCase):
    def points(self):
        return [{"system": "S%d" % i, "x": float(x), "y": 0.0, "z": float(z), "neutron": True, "index": i}
                for i, (x, z) in enumerate([(0, 0), (2000, 500), (4000, 0), (6000, 800), (8000, 0)])]

    def where(self, view, p):
        px, py = gm.to_pixel(view, 100, p["x"], p["z"])
        return px, py

    def test_start_and_destination_sit_near_opposite_edges(self):
        pts = self.points()
        view = gm.route_view(pts, 0)
        (x1, _), (x2, _) = self.where(view, pts[0]), self.where(view, pts[-1])
        self.assertLess(x1, 12)
        self.assertGreater(x2, 88)

    def test_the_view_stays_on_the_whole_route(self):
        pts = self.points()
        spans = [gm.route_view(pts, i).span for i in range(0, 5)]
        self.assertEqual(len(set(spans)), 1)                      # no zooming in as waypoints are passed
        view = gm.route_view(pts, 3)
        (x1, _), (x2, _) = self.where(view, pts[0]), self.where(view, pts[-1])
        self.assertLess(x1, 12)
        self.assertGreater(x2, 88)

    def test_never_zooms_in_past_the_limit_and_never_past_the_galaxy(self):
        pts = self.points()
        self.assertGreaterEqual(gm.route_view(pts, 4).span, gm.MIN_SPAN_LY)
        far = [dict(p, x=p["x"] * 20) for p in pts]
        self.assertLessEqual(gm.route_view(far, 0).span, gm.GALAXY_SPAN)


class FrameAndText(unittest.TestCase):
    """The orange frame must be drawn after the map picture (it covered the frame's right side), and text must fit the frame."""

    def test_text_is_cut_by_pixels_not_letters(self):
        measure = lambda text: len(text) * 7
        self.assertEqual(ro.fit_pixels("short", 100, measure), "short")
        cut = ro.fit_pixels("Via Temple > Inner Scutum Centaurus Arm > Norma Arm", 282, measure)
        self.assertLessEqual(measure(cut), 282)
        self.assertTrue(cut.endswith("…"))
        self.assertEqual(ro.fit_pixels("", 10, measure), "")

    def test_the_frame_is_drawn_last(self):
        calls = []

        class Canvas:
            def delete(self, *a): pass
            def configure(self, **k): pass
            def create_rectangle(self, *a, **k): calls.append("frame")
            def create_image(self, *a, **k): calls.append("picture")
            def create_line(self, *a, **k): calls.append("line")
            def create_oval(self, *a, **k): calls.append("dot")
            def create_text(self, *a, **k): calls.append("text")

        class Window:
            def geometry(self, *a): pass
            def deiconify(self): pass
            def attributes(self, *a): pass
            def lift(self): pass

        overlay = ro.RouteOverlay.__new__(ro.RouteOverlay)
        overlay.window, overlay.canvas, overlay.settings = Window(), Canvas(), Settings()
        overlay._rect = (0, 0, 1920, 1080)
        overlay._picture = lambda tk, rows: object()
        overlay._measurer = lambda tk: (lambda text: len(text) * 7)
        scene = gm.build_scene(gm.test_route(), 1, (0, 0, 0), "Colonia", 3, 5, 300)
        import sys, types
        from unittest import mock
        with mock.patch.dict(sys.modules, {"tkinter": types.ModuleType("tkinter")}):       # no real window is needed for the drawing order
            overlay._draw(scene)
        self.assertEqual(calls[-1], "frame")
        self.assertEqual(calls.count("frame"), 1)
        self.assertLess(calls.index("picture"), calls.index("frame"))
