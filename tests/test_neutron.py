"""Neutron route plotter: Spansh client, route following, and the voice commands (all with pretend network)."""

import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path

from control.runner import CommandRunner
from core.event_bus import EventBus
from journal.game_state import GameState
from navigation.route import RouteFollower
from navigation.spansh import Spansh, SpanshError
from navigation.voice import Narrator, RouteVoice, clean
from tests.test_commands import FakeBook, FakeSender, FakeSpeech
from tests.test_phase6b import dialogue, make_settings

ROUTE = [
    {"system": "Sol", "neutron": False, "jumps": 0, "distance_left": 100},
    {"system": "Neutron A", "neutron": True, "jumps": 3, "distance_left": 70},
    {"system": "Neutron B", "neutron": True, "jumps": 2, "distance_left": 30},
    {"system": "Colonia", "neutron": False, "jumps": 4, "distance_left": 0},
]


class Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeNet:
    """Answers like Spansh: a job, two 'queued' polls, then the result."""
    def __init__(self, systems=("Colonia",), polls=2, fail=None):
        self.calls, self.systems, self.polls, self.fail = [], systems, polls, fail

    def __call__(self, request, timeout=None):
        url, data = request.full_url, request.data
        self.calls.append((url, data))
        if self.fail:
            raise self.fail
        if "/search/systems" in url:
            return Reply(json.dumps({"results": [{"name": n} for n in self.systems]}).encode())
        if url.endswith("/route"):
            return Reply(b'{"job": "abc-123", "status": "queued"}')
        if "/results/" in url:
            if self.polls > 0:
                self.polls -= 1
                return Reply(b'{"status": "queued"}')
            rows = [{"system": w["system"], "neutron_star": w["neutron"], "jumps": w["jumps"],
                     "distance_left": w["distance_left"]} for w in ROUTE]
            return Reply(json.dumps({"status": "ok", "result": {"system_jumps": rows}}).encode())
        raise AssertionError(url)


class SpanshTests(unittest.TestCase):
    def test_route_steps_and_form(self):
        net = FakeNet()
        route = Spansh(opener=net, sleep=lambda s: None).neutron_route("Sol", "Colonia", 55.5, 60, 4)
        self.assertEqual([w["system"] for w in route], ["Sol", "Neutron A", "Neutron B", "Colonia"])
        self.assertTrue(route[1]["neutron"] and not route[0]["neutron"])
        sent = net.calls[0][1].decode()
        for part in ("from=Sol", "to=Colonia", "range=55.50", "efficiency=60", "supercharge_multiplier=4"):
            self.assertIn(part, sent)
        self.assertEqual(sum("/results/" in c[0] for c in net.calls), 3)      # two queued, then ok

    def test_supercharge_six(self):
        net = FakeNet()
        Spansh(opener=net, sleep=lambda s: None).neutron_route("Sol", "Colonia", 50, 60, 6)
        self.assertIn("supercharge_multiplier=6", net.calls[0][1].decode())

    def test_find_system_exact_and_closest(self):
        self.assertEqual(Spansh(opener=FakeNet(("Colonial", "Colonia"))).find_system("colonia"), "Colonia")
        self.assertEqual(Spansh(opener=FakeNet(("Beagle Point",))).find_system("beagle pint"), "Beagle Point")

    def test_find_system_nothing_close(self):
        with self.assertRaises(SpanshError):
            Spansh(opener=FakeNet(("Zzzzzz",))).find_system("colonia")
        with self.assertRaises(SpanshError):
            Spansh(opener=FakeNet(())).find_system("colonia")

    def test_offline_and_http_errors(self):
        with self.assertRaises(SpanshError) as caught:
            Spansh(opener=FakeNet(fail=urllib.error.URLError("down"))).find_system("Sol")
        self.assertIn("internet", str(caught.exception))
        body = io.BytesIO(b'{"error": "Range too short"}')
        error = urllib.error.HTTPError("u", 400, "bad", {}, body)
        with self.assertRaises(SpanshError) as caught:
            Spansh(opener=FakeNet(fail=error)).neutron_route("Sol", "X", 5)
        self.assertIn("Range too short", str(caught.exception))

    def test_timeout(self):
        net = FakeNet(polls=999)
        now = [0.0]

        def clock():
            now[0] += 5
            return now[0]
        with self.assertRaises(SpanshError):
            Spansh(opener=net, sleep=lambda s: None, clock=clock).neutron_route("Sol", "X", 50, max_wait=20)


class Narr:
    def __init__(self):
        self.said = []

    def say(self, key, fields=None):
        self.said.append((key, fields or {}))


class FollowerTests(unittest.TestCase):
    def build(self, **values):
        self.tmp = Path(tempfile.mkdtemp()) / "route.json"
        self.settings = make_settings(**values)
        self.copied, self.later = [], []
        self.narr = Narr()
        self.bus = EventBus()
        self.f = RouteFollower(self.bus, self.settings, self.narr, save_path=self.tmp,
                               copier=lambda t: self.copied.append(t) or True,
                               schedule=lambda s, fn: self.later.append(fn))
        self.f.attach()
        return self.f

    def jump(self, system):
        self.bus.publish("FSDJump", {"StarSystem": system})

    def test_start_skips_current_system(self):
        f = self.build()
        f.set_route(ROUTE, "Colonia", here="Sol")
        self.assertEqual(f.next_waypoint()["system"], "Neutron A")
        self.assertEqual(f.jumps_left, 3)
        self.assertEqual((f.stops_left(), f.total_jumps_left()), (2, 9))

    def test_following_the_route(self):
        f = self.build()
        f.set_route(ROUTE, "Colonia", here="Sol")
        self.jump("Random 1")
        self.jump("Random 2")
        self.assertEqual((f.jumps_left, self.copied), (1, []))
        self.jump("Neutron A")
        self.assertEqual(self.copied, ["Neutron B"])
        self.assertEqual(f.jumps_left, 2)
        self.later[-1]()
        self.assertEqual(self.narr.said[-1][0], "RouteNeutronNext")
        self.assertEqual(self.narr.said[-1][1]["next"], "Neutron B")
        self.jump("Neutron B")
        self.assertEqual(self.copied[-1], "Colonia")
        self.jump("Colonia")
        self.assertFalse(f.active)
        self.assertEqual(self.narr.said[-1][0], "RouteArrived")

    def test_skipping_a_waypoint_still_works(self):
        f = self.build()
        f.set_route(ROUTE, "Colonia", here="Sol")
        self.jump("Neutron B")
        self.assertEqual(f.next_waypoint()["system"], "Colonia")

    def test_clipboard_and_announce_switches(self):
        f = self.build(neutron__clipboard=False, neutron__announce=False)
        f.set_route(ROUTE, "Colonia", here="Sol")
        self.jump("Neutron A")
        self.later[-1]()
        self.assertEqual((self.copied, self.narr.said), ([], []))

    def test_remembered_after_restart(self):
        f = self.build()
        f.set_route(ROUTE, "Colonia", here="Sol")
        self.jump("Neutron A")
        again = RouteFollower(EventBus(), self.settings, None, save_path=self.tmp, copier=lambda t: True)
        self.assertEqual((again.destination, again.next_waypoint()["system"]), ("Colonia", "Neutron B"))

    def test_clear(self):
        f = self.build()
        f.set_route(ROUTE, "Colonia", here="Sol")
        f.clear()
        self.assertFalse(f.active)
        self.assertEqual(RouteFollower(EventBus(), self.settings, None, save_path=self.tmp).waypoints, [])

    def test_ignores_jumps_with_no_route(self):
        self.build()
        self.jump("Anywhere")
        self.assertEqual(self.narr.said, [])


class FakeSpansh:
    def __init__(self, error=None):
        self.error, self.asked = error, []

    def find_system(self, name):
        self.asked.append(("find", name))
        if self.error:
            raise self.error
        return {"Sagittarius A*": "Sagittarius A*"}.get(name, name)

    def neutron_route(self, start, dest, rng, eff, sc):
        self.asked.append(("route", start, dest, rng, eff, sc))
        return [dict(w) for w in ROUTE]


class VoiceTests(unittest.TestCase):
    def build(self, range_ly=60.0, system="Sol", spansh=None, **values):
        self.settings = make_settings(**values)
        self.state = GameState()
        self.state.system, self.state.max_jump_range = system, range_ly
        self.narr = Narr()
        self.copied = []
        self.f = RouteFollower(EventBus(), self.settings, self.narr, save_path=Path(tempfile.mkdtemp()) / "r.json",
                               copier=lambda t: self.copied.append(t) or True, schedule=lambda s, fn: None)
        self.spansh = spansh or FakeSpansh()
        self.v = RouteVoice(self.f, self.spansh, self.narr, self.settings, lambda: self.state, spawn=lambda fn: fn())
        return self.v

    def keys(self):
        return [k for k, _ in self.narr.said]

    def test_low_fuel_mid_route_puts_a_scoop_star_into_what_is_left(self):
        v = self.build(neutron__fuel_stops=True)
        self.state.fuel_capacity = 32.0
        wps = [{"system": "Start", "neutron": True, "jumps": 0, "x": 0.0, "y": 0.0, "z": 0.0},
               {"system": "N1", "neutron": True, "jumps": 3, "x": 300.0, "y": 0.0, "z": 0.0},
               {"system": "N2", "neutron": True, "jumps": 3, "x": 600.0, "y": 0.0, "z": 0.0},
               {"system": "N3", "neutron": True, "jumps": 3, "x": 900.0, "y": 0.0, "z": 0.0}]
        self.f.set_route(wps, "Far", here="Start")
        from types import SimpleNamespace
        self.f.on_jump(SimpleNamespace(data={"StarSystem": "N1"}))     # we have just arrived at N1
        asked = []

        def fake(pos, radius):
            asked.append((pos, radius))
            return [{"system": "Fuelly", "x": 585.0, "y": 0.0, "z": 0.0, "star": "K"}]
        v._edsm.scoopable_near = fake
        v.fuel.used = [2.0]
        data = {"StarSystem": "N1", "StarPos": [300.0, 0.0, 0.0], "StarClass": "N", "FuelLevel": 12.0}
        v._replan_fuel(data)
        names = [w["system"] for w in self.f.waypoints]
        self.assertIn("Fuelly", names)
        self.assertLess(names.index("Fuelly"), names.index("N3"))
        self.assertEqual(names[:2], ["Start", "N1"])                 # what was already passed is kept
        self.assertIn("RouteFuelStops", self.keys())
        self.assertTrue(asked)

    def _mid_route(self, v):
        self.state.fuel_capacity = 32.0
        wps = [{"system": "Start", "neutron": True, "jumps": 0, "x": 0.0, "y": 0.0, "z": 0.0},
               {"system": "N1", "neutron": True, "jumps": 3, "x": 300.0, "y": 0.0, "z": 0.0},
               {"system": "N2", "neutron": True, "jumps": 3, "x": 600.0, "y": 0.0, "z": 0.0},
               {"system": "N3", "neutron": True, "jumps": 3, "x": 900.0, "y": 0.0, "z": 0.0}]
        self.f.set_route(wps, "Far", here="Start")
        from types import SimpleNamespace
        self.f.on_jump(SimpleNamespace(data={"StarSystem": "N1"}))
        v.fuel.used = [2.0]

    def test_replan_works_with_the_real_jump_event_which_has_no_position(self):
        v = self.build(neutron__fuel_stops=True)
        self._mid_route(v)
        self.state.star_pos = (300.0, 0.0, 0.0)                       # the journal state has it; the FSDJump data does not
        v._edsm.scoopable_near = lambda pos, radius: [{"system": "Fuelly", "x": 585.0, "y": 0.0, "z": 0.0, "star": "K"}]
        v._replan_fuel({"StarSystem": "N1", "StarClass": "N", "FuelLevel": 12.0, "JumpDist": 80.0, "FuelUsed": 2.0})   # what FSDJump keeps
        self.assertIn("Fuelly", [w["system"] for w in self.f.waypoints])

    def test_replan_uses_her_own_list_when_edsm_is_down(self):
        from navigation.fuel_stops import EdsmError
        v = self.build(neutron__fuel_stops=True)
        self._mid_route(v)
        self.state.star_pos = (300.0, 0.0, 0.0)
        self._list_with([("N2", (600.0, 0.0, 0.0), 5.0, 800)])         # N2 has a scoopable star 800 light seconds away

        def down(pos, radius):
            raise EdsmError("HTTP Error 503: Service Unavailable")
        v._edsm.scoopable_near = down
        v._replan_fuel({"StarSystem": "N1", "StarClass": "N", "FuelLevel": 12.0})
        n2 = [w for w in self.f.waypoints if w["system"] == "N2"][0]
        self.assertEqual(n2["scoop_ls"], 800)

    def test_edsm_gets_a_rest_after_it_fails(self):
        from navigation.fuel_stops import EdsmError
        v = self.build()
        now, asked = [1000.0], []
        v.clock = lambda: now[0]

        def down(pos, radius):
            asked.append(pos)
            raise EdsmError("503")
        v._edsm.scoopable_near = down
        self._list_with([("Some", (0.0, 0.0, 0.0), 5.0, 100)])
        self.assertEqual(len(v._fuel_finder((5.0, 0.0, 0.0), 30)), 1)   # her own list still answers
        self.assertEqual(len(asked), 1)
        v._fuel_finder((5.0, 0.0, 0.0), 30)
        self.assertEqual(len(asked), 1)                                  # no second try while EDSM is resting
        now[0] += 121
        v._fuel_finder((5.0, 0.0, 0.0), 30)
        self.assertEqual(len(asked), 2)

    def test_replan_leaves_the_route_alone_when_edsm_fails(self):
        from navigation.fuel_stops import EdsmError
        v = self.build(neutron__fuel_stops=True)
        self.state.fuel_capacity = 32.0
        wps = [{"system": "Start", "neutron": True, "jumps": 0, "x": 0.0, "y": 0.0, "z": 0.0},
               {"system": "N1", "neutron": True, "jumps": 3, "x": 600.0, "y": 0.0, "z": 0.0}]
        self.f.set_route(wps, "Far", here="Start")

        def broken(pos, radius):
            raise EdsmError("timed out")
        v._edsm.scoopable_near = broken
        v._replan_fuel({"StarSystem": "Start", "StarPos": [0.0, 0.0, 0.0], "StarClass": "N", "FuelLevel": 4.0})
        self.assertEqual([w["system"] for w in self.f.waypoints], ["Start", "N1"])
        self.assertNotIn("RouteFuelStops", self.keys())

    def _list_with(self, rows):
        import navigation.neutron_router as nr
        router = nr.NeutronRouter(stars=rows)
        old = nr.shared_router
        nr.shared_router = lambda: router
        self.addCleanup(setattr, nr, "shared_router", old)

    def test_she_says_there_is_a_scoopable_star_in_range_when_low_on_fuel_at_a_neutron_star(self):
        v = self.build()
        self.state.fuel_capacity = 32.0
        self._list_with([("Boeph YF-N d7-14", (0.0, 0.0, 0.0), 5.0, 7)])
        v._companion_say({"StarSystem": "Boeph YF-N d7-14", "StarClass": "N", "FuelLevel": 5.0})
        self.assertEqual(self.keys(), ["FuelWatchCompanion"])
        self.assertEqual(self.narr.said[0][1]["ls"], 7)
        v._companion_say({"StarSystem": "Boeph YF-N d7-14", "StarClass": "N", "FuelLevel": 5.0})
        self.assertEqual(len(self.keys()), 1)                        # once per system

    def test_neutron_stops_with_a_scoopable_star_close_are_marked_for_the_map(self):
        v = self.build()
        self._list_with([("Close", (0.0, 0.0, 0.0), 5.0, 90), ("Edge", (1.0, 0.0, 0.0), 5.0, 30000), ("Far", (2.0, 0.0, 0.0), 5.0, 31000),
                         ("Bare", (3.0, 0.0, 0.0), 5.0, 0), ("Planned", (4.0, 0.0, 0.0), 5.0, 40)])
        wps = [{"system": n, "neutron": True, "jumps": 2, "x": 0.0, "y": 0.0, "z": 0.0} for n in ("Close", "Edge", "Far", "Bare", "Missing")]
        wps.append({"system": "Planned", "neutron": True, "jumps": 2, "scoop_ls": 40})
        wps.append({"system": "Close", "neutron": False, "jumps": 2})                  # not a neutron stop: left alone
        v._mark_scoops(wps)
        self.assertEqual([w.get("scoop_near") for w in wps], [90, 30000, None, None, None, None, None])

    def test_marking_never_breaks_the_route_when_the_list_is_missing(self):
        v = self.build()
        import navigation.neutron_router as nr
        old = nr.shared_router
        nr.shared_router = lambda: (_ for _ in ()).throw(RuntimeError("no list"))
        self.addCleanup(setattr, nr, "shared_router", old)
        wps = [{"system": "A", "neutron": True, "jumps": 1}]
        v._mark_scoops(wps)
        self.assertNotIn("scoop_near", wps[0])

    def test_no_call_out_when_the_tank_is_fine_the_star_is_scoopable_or_the_companion_is_far(self):
        v = self.build()
        self.state.fuel_capacity = 32.0
        self._list_with([("Near", (0.0, 0.0, 0.0), 5.0, 7), ("Far", (1.0, 0.0, 0.0), 5.0, 40000)])
        v._companion_say({"StarSystem": "Near", "StarClass": "N", "FuelLevel": 30.0})      # 94%
        v._companion_say({"StarSystem": "Near", "StarClass": "G", "FuelLevel": 5.0})       # she can scoop the main star anyway
        v._companion_say({"StarSystem": "Far", "StarClass": "N", "FuelLevel": 5.0})        # 40000 ls is too far to bother
        self.assertEqual(self.keys(), [])

    def test_when_edsm_fails_her_own_list_still_finds_a_fuel_star(self):
        from navigation.fuel_stops import EdsmError
        v = self.build()
        self._list_with([("Neutron Fuel", (10.0, 0.0, 0.0), 5.0, 200)])

        def broken(pos, radius):
            raise EdsmError("timed out")
        v._edsm.scoopable_near = broken
        found = v._fuel_finder((0.0, 0.0, 0.0), 50)
        self.assertEqual([f["system"] for f in found], ["Neutron Fuel"])

    def test_with_neither_edsm_nor_a_list_it_still_fails_politely(self):
        from navigation.fuel_stops import EdsmError
        v = self.build()
        self._list_with([("Plain", (10.0, 0.0, 0.0), 5.0, 0)])

        def broken(pos, radius):
            raise EdsmError("timed out")
        v._edsm.scoopable_near = broken
        with self.assertRaises(EdsmError):
            v._fuel_finder((0.0, 0.0, 0.0), 50)

    def test_a_star_where_you_scooped_before_is_a_fuel_stop_even_with_edsm_down(self):
        from navigation.fuel_stops import EdsmError
        from navigation.visited_stars import VisitedStars
        v = self.build()
        self._list_with([("Plain", (10.0, 0.0, 0.0), 5.0, 0)])
        v.visited = VisitedStars(Path(tempfile.mkdtemp()) / "v.json")
        v.visited.learn("My Fuel Star", (20.0, 0.0, 0.0))
        v.visited.scooped("My Fuel Star")

        def broken(pos, radius):
            raise EdsmError("timed out")
        v._edsm.scoopable_near = broken
        self.assertEqual([f["system"] for f in v._fuel_finder((0.0, 0.0, 0.0), 50)], ["My Fuel Star"])

    def test_the_scoop_event_is_remembered_for_the_system_you_are_in(self):
        from navigation.visited_stars import VisitedStars
        v = self.build()
        v.visited = VisitedStars(Path(tempfile.mkdtemp()) / "v.json")
        v.visited.learn("Here", (1.0, 2.0, 3.0))
        self.state.system = "Here"
        class E:
            data = {"Scooped": 4.0, "Total": 20.0}
        v.on_scoop(E())
        self.assertEqual(v.visited.scoop_count(), 1)

    def test_the_clipboard_note_is_said_now_and_then_not_every_time(self):
        self.build(neutron__auto_plot=False)
        notes = [self.f.fields()["clip"] for _ in range(17)]
        self.assertEqual([i for i, n in enumerate(notes) if n], [0, 8, 16])

    def test_no_clipboard_note_when_she_plots_the_waypoint_herself(self):
        self.build(neutron__auto_plot=True)
        self.assertEqual({self.f.fields()["clip"] for _ in range(10)}, {""})

    def test_she_counts_as_working_only_while_a_route_is_being_plotted(self):
        v = self.build()
        seen = []
        v._plot_now_inner = lambda name, rule=False: seen.append(v.working)
        self.assertEqual(v.working, 0)
        v._plot_now("Colonia")
        self.assertEqual(seen, [1])
        self.assertEqual(v.working, 0)

        def boom(name, rule=False):
            raise RuntimeError("x")
        v._plot_now_inner = boom
        with self.assertRaises(RuntimeError):
            v._plot_now("Colonia")
        self.assertEqual(v.working, 0)                          # never stuck on amber after a crash

    def test_plot_phrases(self):
        for text, dest in [
            ("plot a neutron route to Colonia", "Colonia"),
            ("Starling, plot me a neutron route to Beagle Point please", "Beagle Point"),
            ("work out a route to Sagittarius A star", "Sagittarius A*"),
            ("set a neutron course to the bubble", "Sol"),
            ("find a neutron route to colonia using neutron stars", "Colonia"),
            ("plot neutron route to HIP 12345", "HIP 12345"),
        ]:
            self.build()
            self.assertIsNotNone(self.v.try_handle(text), text)
            self.assertIn(("find", dest), self.spansh.asked, text)

    def test_full_plot_uses_range_margin_and_copies_first_waypoint(self):
        self.build(60.0)
        self.v.try_handle("plot a neutron route to colonia")
        route_call = [c for c in self.spansh.asked if c[0] == "route"][0]
        self.assertEqual(route_call[1:4], ("Sol", "Colonia", 54.0))     # 60 x 0.9
        self.assertEqual(self.copied, ["Neutron A"])
        self.assertEqual(self.keys(), ["RoutePlotting", "RouteReady"])
        self.assertEqual(self.narr.said[-1][1]["stops"], 2)

    def test_manual_range_wins(self):
        self.build(60.0, neutron__jump_range="48.5")
        self.v.try_handle("plot a neutron route to colonia")
        self.assertEqual([c for c in self.spansh.asked if c[0] == "route"][0][3], 48.5)

    def test_my_destination(self):
        self.build(neutron__destination="Colonia")
        self.v.try_handle("plot a neutron route to my destination")
        self.assertIn(("find", "Colonia"), self.spansh.asked)
        self.build()
        self.v.try_handle("plot a neutron route to my destination")
        self.assertEqual(self.keys(), ["RouteNoDestination"])

    def test_own_favourites(self):
        self.build(neutron__favourites={"home": "Shinrarta Dezhra"})
        self.v.try_handle("plot a neutron route to home")
        self.assertIn(("find", "Shinrarta Dezhra"), self.spansh.asked)

    def test_missing_pieces_are_explained(self):
        self.build(range_ly=None)
        self.v.try_handle("plot a neutron route to colonia")
        self.assertEqual(self.keys(), ["RoutePlotting", "RouteNoRange"])
        self.build(system=None)
        self.v.try_handle("plot a neutron route to colonia")
        self.assertEqual(self.keys(), ["RoutePlotting", "RouteNoLocation"])

    def test_spansh_trouble_is_spoken(self):
        self.build(spansh=FakeSpansh(SpanshError("I can't reach Spansh.")))
        self.v.try_handle("plot a neutron route to colonia")
        self.assertEqual(self.keys()[-1], "RouteFailed")
        self.assertIn("Spansh", self.narr.said[-1][1]["reason"])
        self.assertFalse(self.v._busy)

    def test_unknown_to_spansh_uses_our_own_plotter(self):
        self.build(spansh=FakeSpansh(SpanshError("Spansh doesn't know a system called X.")), neutron__local_first=False)
        asked = []
        self.v._local_route = lambda here, target, rng: asked.append((here, target, rng)) or [dict(w) for w in ROUTE]
        self.v.try_handle("plot a neutron route to Greou Eorg KX-U e2-0")
        self.assertEqual(len(asked), 1)
        self.assertEqual(asked[0][0], "Sol")
        self.assertEqual(self.keys()[-1], "RouteReady")

    def test_unknown_to_spansh_and_no_local_answer_still_fails_politely(self):
        self.build(spansh=FakeSpansh(SpanshError("Spansh doesn't know a system called X.")))
        self.v._local_route = lambda here, target, rng: None
        self.v.try_handle("plot a neutron route to Nowhere Land AB-C d1")
        self.assertNotIn("RouteReady", self.keys())          # the old failure handling (including the emergency protocol) still runs
        self.assertFalse(self.v._busy)

    # ---- her own plotter: first choice, learning positions, comparing ----
    def _fresh_known(self):
        from navigation.known_positions import KnownPositions
        self.v.known = KnownPositions(Path(tempfile.mkdtemp()) / "known.json")
        return self.v.known

    def test_local_first_skips_spansh_when_her_own_list_can_do_it(self):
        self.build(neutron__local_first=True)
        self._fresh_known()
        self.v._warm_list = lambda: None
        self.v._local_route = lambda here, target, rng, why="": [dict(w) for w in ROUTE]
        self.v.try_handle("plot a neutron route to colonia")
        self.assertEqual([c for c in self.spansh.asked if c[0] == "route"], [])
        self.assertEqual(self.keys()[-1], "RouteReady")

    def test_local_first_falls_back_to_spansh(self):
        self.build(neutron__local_first=True)
        self._fresh_known()
        self.v._warm_list = lambda: None
        self.v._local_route = lambda here, target, rng, why="": None
        self.v.try_handle("plot a neutron route to colonia")
        self.assertEqual(len([c for c in self.spansh.asked if c[0] == "route"]), 1)
        self.assertEqual(self.keys()[-1], "RouteReady")

    def test_default_is_her_own_plotter_first_with_spansh_as_the_fallback(self):
        self.build()
        self._fresh_known()
        self.v._warm_list = lambda: None
        calls = []
        self.v._local_route = lambda *a, **k: calls.append(a) or None          # her list cannot do it
        self.v.try_handle("plot a neutron route to colonia")
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.keys()[-1], "RouteReady")                       # Spansh answered instead

    def test_switched_off_spansh_goes_first(self):
        self.build(neutron__local_first=False)
        self._fresh_known()
        self.v._warm_list = lambda: None
        calls = []
        self.v._local_route = lambda *a, **k: calls.append(a) or None
        self.v.try_handle("plot a neutron route to colonia")
        self.assertEqual(calls, [])

    def test_positions_from_a_spansh_route_are_remembered_and_compared(self):
        self.build()
        known = self._fresh_known()
        self.v._warm_list = lambda: None
        self.state.star_pos = (1.0, 2.0, 3.0)
        route = [dict(w, x=float(i), y=0.0, z=0.0) for i, w in enumerate(ROUTE)]
        self.spansh.neutron_route = lambda *a, **k: [dict(w) for w in route]
        compared = []
        self.v._compare_later = lambda *args: compared.append(args)
        self.v.try_handle("plot a neutron route to colonia")
        self.assertEqual(known.get("Colonia"), (3.0, 0.0, 0.0))
        self.assertEqual(known.get("Sol"), (1.0, 2.0, 3.0))          # where she was when she plotted
        self.assertEqual(len(compared), 1)

    def test_compare_writes_both_counts_and_never_raises(self):
        self.build()
        self.v._compare_later("Sol", None, ROUTE, "Colonia", 60.0)            # no position: does nothing
        self.v._compare_later("Sol", (0, 0, 0), ROUTE, "Colonia", 60.0)       # route has no coordinates: does nothing
        self.build(neutron__compare_log=False)
        self.v._compare_later("Sol", (0, 0, 0), [dict(w, x=0.0, y=0.0, z=0.0) for w in ROUTE], "Colonia", 60.0)

    def test_the_destination_she_speaks_is_left_as_it_was(self):
        self.build(neutron__local_first=True)
        self._fresh_known()
        self.v._warm_list = lambda: None
        route = [dict(w) for w in ROUTE]
        route[-1]["system"] = "Eorgh Prooe CQ-Y f9"           # the game's spelling, used only for the clipboard
        self.v._local_route = lambda here, target, rng, why="": route
        self.v.try_handle("plot a neutron route to eorgh prooe cq y f9")
        self.assertEqual(self.narr.said[-1][1]["destination"], "Eorgh Prooe Cq Y F9")      # spoken exactly as before

    def test_arrivals_are_remembered(self):
        self.build()
        known = self._fresh_known()

        class Event:
            data = {"StarSystem": "Hand Named", "StarPos": [10.5, -2.0, 99.0]}
        self.v.on_arrival(Event())
        self.assertEqual(known.get("hand named"), (10.5, -2.0, 99.0))

    def test_her_own_plotter_finds_remembered_destinations(self):
        import types
        self.build()
        known = self._fresh_known()
        known.learn("Hand Named", (4000.0, 0.0, 0.0))
        self.state.star_pos = (0.0, 0.0, 0.0)
        stars = [("N%d" % i, (200.0 * i, 0.0, 0.0)) for i in range(1, 20)]
        from navigation import neutron_router
        router = neutron_router.NeutronRouter(stars)
        original = neutron_router.shared_router
        neutron_router.shared_router = lambda path=None: router
        try:
            route = self.v._local_route("Sol", "Hand Named", 50.0)
        finally:
            neutron_router.shared_router = original
        self.assertIsNotNone(route)
        self.assertEqual(route[-1]["system"], "Hand Named")

    # ---- the 1500 light year rule and the simple phrases ----
    def _rule(self, miles, **values):
        """A voice with a known destination `miles` away and a galaxy map macro that records what it was asked."""
        self.build(**values)
        self._fresh_known()
        self.v._warm_list = lambda: None
        self.state.star_pos = (0.0, 0.0, 0.0)
        self.v.known.learn("Far Star", (float(miles), 0.0, 0.0))
        self.macro = []
        self.v.plot_macro = lambda system: self.macro.append(system) or (True, "")
        return self.v

    def test_close_by_gets_a_normal_route(self):
        v = self._rule(500)
        v.follower.set_route([dict(w) for w in ROUTE], "Colonia", "Sol")            # an old neutron route is dropped
        v.try_handle("plot a route to far star")
        self.assertEqual(self.macro, ["Far Star"])
        self.assertEqual(self.keys(), ["RoutePlotted"])
        self.assertEqual([c for c in self.spansh.asked if c[0] == "route"], [])
        self.assertFalse(self.f.active)
        self.assertEqual(self.narr.said[-1][1]["distance"], 500)

    def test_far_away_gets_a_neutron_route(self):
        v = self._rule(3000)
        v.try_handle("plot a route to far star")
        self.assertEqual(self.macro, [])
        self.assertEqual(self.keys(), ["RoutePlotting", "RouteReady"])
        self.assertEqual(len([c for c in self.spansh.asked if c[0] == "route"]), 1)

    def test_exactly_at_the_limit_is_a_neutron_route(self):
        self._rule(1500).try_handle("plot a route to far star")
        self.assertEqual(self.keys(), ["RoutePlotting", "RouteReady"])
        self._rule(1499).try_handle("plot a route to far star")
        self.assertEqual(self.keys(), ["RoutePlotted"])

    def test_saying_neutron_always_plots_a_neutron_route(self):
        self._rule(200).try_handle("plot a neutron route to far star")
        self.assertEqual(self.macro, [])
        self.assertEqual(self.keys(), ["RoutePlotting", "RouteReady"])

    def test_distance_unknown_means_neutron(self):
        v = self._rule(100)
        v.known = type(v.known)(Path(tempfile.mkdtemp()) / "other.json")          # forget where Far Star is
        v.try_handle("plot a route to far star")
        self.assertEqual(self.macro, [])
        self.assertEqual(self.keys(), ["RoutePlotting", "RouteReady"])

    def test_the_limit_is_a_setting(self):
        self._rule(600, neutron__normal_under_ly=500).try_handle("plot a route to far star")
        self.assertEqual(self.keys(), ["RoutePlotting", "RouteReady"])
        self._rule(600, neutron__normal_under_ly=0).try_handle("plot a route to far star")
        self.assertEqual(self.keys(), ["RoutePlotting", "RouteReady"])

    def test_no_galaxy_map_macro_falls_back_to_neutron(self):
        v = self._rule(100)
        v.plot_macro = None
        v.try_handle("plot a route to far star")
        self.assertEqual(self.keys(), ["RoutePlotting", "RouteReady"])

    def test_macro_trouble_is_spoken(self):
        v = self._rule(100)
        v.plot_macro = lambda system: (False, "this is not a safe moment to open the galaxy map")
        v.try_handle("plot a route to far star")
        self.assertEqual(self.keys(), ["RouteFailed"])
        self.assertIn("safe moment", self.narr.said[-1][1]["reason"])
        self.assertFalse(v._busy)

    def test_simple_phrases_use_the_star_picked_in_the_game(self):
        for phrase in ("take me here", "take me there", "go there", "go here", "head there", "fly me there", "take me to the target",
                       "take me to my target", "bring me to my destination", "plot it", "plot that", "navigate there", "take us there",
                       "let's go there", "take me to the star I selected", "plot a route to my target", "plot me a course to the target",
                       "set a course for that star", "lead me there"):
            v = self._rule(400)
            v.game_target = lambda: "Far Star"
            self.assertIsNotNone(v.try_handle(phrase), phrase)
            self.assertEqual(self.macro, ["Far Star"], phrase)
            self.assertEqual(self.keys(), ["RoutePlotted"], phrase)

    def test_simple_phrases_far_away_are_neutron(self):
        v = self._rule(5000)
        v.game_target = lambda: "Far Star"
        v.try_handle("take me there")
        self.assertEqual(self.keys(), ["RoutePlotting", "RouteReady"])

    def test_take_us_home_uses_the_home_bookmark_and_the_rule(self):
        for phrase in ("take us home", "take me home", "go home", "head home", "plot a route home", "fly us home", "get us home",
                       "let's go home", "take us back home", "set a course for home", "take us to my home system"):
            v = self._rule(400)
            v.known.learn("Home Star", (400.0, 0.0, 0.0))
            v.settings.set("bookmarks.home", "Home Star")
            self.assertIsNotNone(v.try_handle(phrase), phrase)
            self.assertEqual(self.macro, ["Home Star"], phrase)
            self.assertEqual(self.keys(), ["RoutePlotted"], phrase)

    def test_take_us_home_far_away_is_a_neutron_route(self):
        v = self._rule(5000)
        v.known.learn("Home Star", (5000.0, 0.0, 0.0))
        v.settings.set("bookmarks.home", "Home Star")
        v.try_handle("take us home")
        self.assertEqual(self.macro, [])
        self.assertEqual(self.keys(), ["RoutePlotting", "RouteReady"])

    def test_take_us_home_with_no_home_set(self):
        v = self._rule(400)
        v.settings.set("bookmarks.home", "")
        v.try_handle("take us home")
        self.assertEqual(self.keys(), ["RouteBookmarkEmpty"])

    def test_selected_star_position_comes_from_the_game_number(self):
        """'Take me here' used to guess a small-size system's position from its name (wrongly) and plot a neutron route to a star next door."""
        v = self._rule(400)
        self.state.fsd_target = "Dryao Chroa RZ-O e6-0"
        self.state.fsd_target_address = 1558243964          # the real number for that system
        self.state.star_pos = (9456.0 + 300.0, 1147.0, 29571.0)
        v.game_target = lambda: "Dryao Chroa RZ-O e6-0"
        v.try_handle("take me here")
        self.assertEqual(self.macro, ["Dryao Chroa RZ-O e6-0"])
        self.assertEqual(self.keys(), ["RoutePlotted"])

    def test_hand_named_target_ignores_the_game_number(self):
        v = self._rule(400)
        self.state.fsd_target = "Colonia"
        self.state.fsd_target_address = 1558243964
        v._learn_target_position("Colonia")
        self.assertEqual(v.known.get("Colonia"), (-9530.5, -910.28125, 19808.125))      # the built-in true position, not a guess from the number

    def test_fuel_watch_speaks_while_a_route_is_active(self):
        self.build()
        self.state.fuel_capacity = 32.0
        self.f.set_route([dict(w) for w in ROUTE], "Colonia", "Sol")
        class Ev:
            data = {"StarSystem": "Somewhere", "FuelUsed": 2.0, "FuelLevel": 10.0, "StarClass": "K"}
        self.v.on_arrival(Ev())
        self.assertIn("FuelWatchScoop", self.keys())

    def test_fuel_watch_takes_the_star_class_from_the_start_jump(self):
        self.build()
        self.state.fuel_capacity = 32.0
        self.state.jump_star = ("Somewhere", "K")
        self.f.set_route([dict(w) for w in ROUTE], "Colonia", "Sol")
        class Ev:
            data = {"StarSystem": "Somewhere", "FuelUsed": 2.0, "FuelLevel": 10.0}      # the real FSDJump has no StarClass
        self.v.on_arrival(Ev())
        self.assertIn("FuelWatchScoop", self.keys())

    def test_fuel_watch_is_quiet_without_a_route(self):
        self.build()
        class Ev:
            data = {"StarSystem": "Somewhere", "FuelUsed": 2.0, "FuelLevel": 2.0, "StarClass": "N"}
        self.v.on_arrival(Ev())
        self.assertEqual(self.keys(), [])

    def test_fuel_watch_can_be_switched_off(self):
        self.build(**{"neutron__fuel_watch": False})
        self.state.fuel_capacity = 32.0
        self.f.set_route([dict(w) for w in ROUTE], "Colonia", "Sol")
        class Ev:
            data = {"StarSystem": "Somewhere", "FuelUsed": 2.0, "FuelLevel": 10.0, "StarClass": "K"}
        self.v.on_arrival(Ev())
        self.assertEqual(self.keys(), [])

    def test_nothing_picked_in_the_game(self):
        v = self._rule(400)
        v.game_target = lambda: ""
        v.try_handle("take me there")
        self.assertEqual(self.keys(), ["RouteNoDestination"])

    def test_other_sentences_still_go_elsewhere(self):
        v = self._rule(400)
        for phrase in ("take me to the galaxy map", "go to the system map", "take it", "go home on the panel", "plot a route", "fly the ship",
                       "take me to the station", "head to the bar"):
            self.assertIsNone(v.try_handle(phrase), phrase)

    def test_route_already_plotted_in_the_game_is_not_plotted_again(self):
        v = self._rule(400)
        folder = Path(tempfile.mkdtemp())
        (folder / "NavRoute.json").write_text(json.dumps({"Route": [{"StarSystem": "Near", "StarPos": [1, 2, 3]},
                                                                    {"StarSystem": "Far Star", "StarPos": [400, 0, 0]}]}))
        v.journal_folder_provider = lambda: folder
        v.try_handle("plot a route to far star")
        self.assertEqual(self.macro, [])
        self.assertEqual(self.keys(), ["RoutePlotted"])

    def test_distance_comes_from_the_route_plotted_in_the_game(self):
        v = self._rule(400)
        v.known = type(v.known)(Path(tempfile.mkdtemp()) / "other.json")
        folder = Path(tempfile.mkdtemp())
        (folder / "NavRoute.json").write_text(json.dumps({"Route": [{"StarSystem": "Far Star", "StarPos": [800.0, 0.0, 0.0]}]}))
        v.journal_folder_provider = lambda: folder
        self.assertEqual(round(v._distance_to("far star")), 800)

    def test_how_far_is_it(self):
        v = self._rule(2300)
        v.game_target = lambda: "Far Star"
        self.assertIn("2300", v.try_handle("how far is it"))
        key, fields = self.narr.said[-1]
        self.assertEqual((key, fields["distance"]), ("RouteDistance", 2300))
        self.assertIn("neutron", fields["kind"])
        self._rule(300)
        self.v.game_target = lambda: "Far Star"
        self.v.try_handle("how far is my target")
        self.assertIn("normal", self.narr.said[-1][1]["kind"])

    def test_how_far_with_an_unknown_place(self):
        v = self._rule(300)
        v.known = type(v.known)(Path(tempfile.mkdtemp()) / "other.json")
        v.game_target = lambda: "Nowhere"
        v.try_handle("how far is it")
        self.assertEqual(self.keys(), ["RouteFailed"])

    def test_how_far_while_following_a_route_is_still_the_route_status(self):
        v = self._rule(300)
        v.follower.set_route([dict(w) for w in ROUTE], "Colonia", "Sol")
        v.try_handle("how far is it")
        self.assertEqual(self.keys(), ["RouteStatus"])

    def test_next_status_cancel_replot(self):
        self.build()
        self.v.try_handle("plot a neutron route to colonia")
        self.copied.clear()
        self.assertIn("Neutron A", self.v.try_handle("where's the next waypoint"))
        self.assertEqual(self.copied, ["Neutron A"])
        self.assertIn("jumps", self.v.try_handle("how far is left on the route"))
        self.v.try_handle("replot the route")
        self.assertEqual(self.spansh.asked[-1][0], "route")
        self.assertEqual(self.v.try_handle("cancel the route"), "Route cancelled.")
        self.assertFalse(self.f.active)
        self.assertEqual(self.v.try_handle("cancel the route"), "There was no route.")

    def test_other_sentences_are_not_taken(self):
        self.build()
        for text in ("lower the landing gear", "open the galaxy map", "plot a route", "show the cargo overlay",
                     "what's next on the menu", "how far is the star"):
            self.assertIsNone(self.v.try_handle(text), text)

    def test_switched_off(self):
        self.build(neutron__enabled=False)
        self.assertIsNone(self.v.try_handle("plot a neutron route to colonia"))

    def test_clean(self):
        self.assertEqual(clean("Sagittarius A*, please!"), "sagittarius a star")


class RunnerHookTests(unittest.TestCase):
    def test_runner_hands_route_sentences_to_the_plotter(self):
        v = VoiceTests()
        v.build()
        speech = FakeSpeech()
        runner = CommandRunner(EventBus(), speech, dialogue(), v.settings, book=FakeBook(), sender=FakeSender(),
                               sleep=lambda s: None, route=v.v)
        outcome = runner.run_text("plot a neutron route to colonia")[0]
        self.assertEqual(outcome.status, "route")
        self.assertEqual(v.f.next_waypoint()["system"], "Neutron A")
        self.assertEqual(speech.said, [])                                   # the narrator (fake) spoke, not the runner
        self.assertEqual(runner.run_text("lower the landing gear")[0].command.id, "gear")


class NarratorTests(unittest.TestCase):
    def test_every_route_line_exists_for_every_mood_and_formats(self):
        pool = dialogue()
        keys = ["RoutePlotted", "RouteDistance", "RoutePlotting", "RouteReady", "RouteNeutronNext", "RouteNext", "RouteNextAgain", "RouteStatus",
                "RouteArrived", "RouteCancelled", "RouteNone", "RouteNoDestination", "RouteNoLocation",
                "RouteNoRange", "RouteFailed"]
        fields = dict(destination="Colonia", next="Neutron A", jumps=3, stops=2, left=9, clip=" On clipboard.", reason="why", count="3 waypoints to go.",
                      distance=500, kind="That's a normal route.")
        for key in keys:
            for mood in ("Close", "Friendly", "Neutral", "Sarcastic", "Frustrated"):
                self.assertTrue(pool.pool(key, mood, False, False), (key, mood))
                for line in pool.pool(key, mood, False, False):
                    line.text.format(**fields)

    def test_narrator_speaks_with_facts(self):
        speech = FakeSpeech()
        settings = make_settings()
        Narrator(lambda: speech, dialogue(), settings).say("RouteNextAgain", {"next": "Neutron A", "jumps": 3, "clip": ""})
        self.assertIn("Neutron A", speech.said[0]["text"])
        self.assertEqual(speech.said[0]["event_name"], "personality.route")

    def test_loadout_records_jump_range(self):
        from events.loadout import Loadout
        state = GameState()
        Loadout().update_state({"Ship": "anaconda", "MaxJumpRange": 61.25}, state)
        self.assertEqual(state.max_jump_range, 61.25)


if __name__ == "__main__":
    unittest.main()
