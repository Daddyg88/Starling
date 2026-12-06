import io
import json
import unittest
import urllib.error

from navigation.fuel_stops import Edsm, EdsmError, plan_stops


def wp(name, x, jumps, neutron=True):
    return {"system": name, "neutron": neutron, "jumps": jumps, "distance_left": 0, "x": float(x), "y": 0.0, "z": 0.0}


def star(name, x, y=0.0):
    return {"system": name, "x": float(x), "y": y, "z": 0.0, "star": "K"}


ROUTE = [wp("Here", 0, 0), wp("A", 400, 4), wp("B", 800, 4), wp("C", 1200, 4)]


class PlanStopsTests(unittest.TestCase):
    def test_a_full_tank_needs_nothing(self):
        new, added, why = plan_stops(ROUTE, 128, 128, 1.0, 100, 4, lambda p, r: self.fail("EDSM should not be asked"))
        self.assertEqual(added, [])
        self.assertEqual([w["system"] for w in new], ["Here", "A", "B", "C"])

    def test_inserts_a_fuel_star_before_the_neutron_star_the_tank_cannot_reach(self):
        asked = []

        def finder(pos, radius):
            asked.append((pos, radius))
            return [star("Fuelly", 770), star("TooFar", 600)]

        new, added, why = plan_stops(ROUTE, 20, 32, 2.0, 100, 4, finder)       # 8 t reserve: A (cost 8) fits, B does not
        self.assertEqual(added, ["Fuelly"])
        names = [w["system"] for w in new]
        self.assertEqual(names, ["Here", "A", "Fuelly", "B", "C"])
        fuel = new[2]
        self.assertTrue(fuel["scoop"])
        self.assertFalse(fuel["neutron"])
        self.assertEqual(fuel["jumps"], 1)                       # 370 ly from A, one boosted jump (400)
        self.assertEqual(new[3]["jumps"], 1)                     # 30 ly to B
        self.assertEqual(asked[0][0], (800.0, 0.0, 0.0))         # asked around B
        self.assertLessEqual(asked[0][1], 100)

    def test_tank_counts_as_full_after_the_stop(self):
        new, added, _ = plan_stops(ROUTE, 20, 32, 2.0, 100, 4, lambda p, r: [star("F1", 790)])
        self.assertEqual(added, ["F1"])                          # later stops fit in a full tank, so only one is needed

    def test_a_second_stop_when_it_is_needed_again(self):
        long_route = [wp("Here", 0, 0)] + [wp("N%d" % i, 400 * i, 6) for i in range(1, 7)]
        calls = []

        def finder(pos, radius):
            calls.append(pos)
            return [star("F%d" % len(calls), pos[0] - 20)]

        new, added, _ = plan_stops(long_route, 32, 32, 2.0, 100, 4, finder)
        self.assertGreaterEqual(len(added), 2)
        self.assertEqual(len(new), len(long_route) + len(added))

    def test_ignores_stars_out_of_reach(self):
        _, added, why = plan_stops(ROUTE, 20, 32, 2.0, 100, 4, lambda p, r: [star("Far", 400, 150)])   # 150 ly from B
        self.assertEqual(added, [])
        self.assertIn("no scoopable", why)

    def test_edsm_trouble_leaves_the_route_alone(self):
        def broken(pos, radius):
            raise EdsmError("offline")
        new, added, why = plan_stops(ROUTE, 20, 32, 2.0, 100, 4, broken)
        self.assertEqual(added, [])
        self.assertEqual(len(new), 4)
        self.assertIn("offline", why)

    def test_guesses_the_cost_when_she_has_not_seen_a_jump(self):
        _, added, _ = plan_stops(ROUTE, 10, 32, None, 100, 4, lambda p, r: [star("G", 380)])   # 5% of 32 = 1.6 t a jump
        self.assertEqual(added, ["G"])

    def test_does_not_change_the_input(self):
        before = json.dumps(ROUTE)
        plan_stops(ROUTE, 20, 32, 2.0, 100, 4, lambda p, r: [star("Fuelly", 770)])
        self.assertEqual(json.dumps(ROUTE), before)


class FreeStopTests(unittest.TestCase):
    def test_a_close_companion_is_a_free_stop_with_no_extra_jump(self):
        route = [wp("Here", 0, 0), wp("A", 400, 4), wp("B", 800, 4), wp("C", 1200, 4)]
        ls = {"A": 300, "B": 300, "C": None}          # A: tank still 62%, too full to bother; B: 37%, scoop here
        new, added, _ = plan_stops(route, 28, 32, 2.0, 100, 4, lambda p, r: self.fail("no EDSM question needed"),
                                   companion=lambda n: ls.get(n))
        self.assertEqual(added, [])
        self.assertEqual([w["system"] for w in new], ["Here", "A", "B", "C"])
        self.assertNotIn("scoop_ls", new[1])
        self.assertEqual(new[2]["scoop_ls"], 300)

    def legs(self, n=6, jumps=2):
        return [wp("Here", 0, 0)] + [wp(chr(65 + i), 400 * (i + 1), jumps) for i in range(n)]

    def test_she_picks_the_nearest_star_among_the_stops_the_tank_can_still_reach(self):
        # 32 t, 2 t a jump, 2 jumps a leg: D is at 50%, E at 37%, F would be at 25% (under the 30% reserve)
        ls = {"D": 2000, "E": 100}
        new, added, _ = plan_stops(self.legs(), 32, 32, 2.0, 100, 4, lambda p, r: self.fail("no EDSM question needed"),
                                   companion=lambda n: ls.get(n))
        self.assertEqual(added, [])
        self.assertEqual({w["system"]: w.get("scoop_ls") for w in new if w.get("scoop_ls")}, {"E": 100})

    def test_a_nearer_star_earlier_wins_too(self):
        ls = {"D": 100, "E": 2000}
        new, _, _ = plan_stops(self.legs(), 32, 32, 2.0, 100, 4, lambda p, r: self.fail("no EDSM question needed"),
                               companion=lambda n: ls.get(n))
        self.assertEqual({w["system"]: w.get("scoop_ls") for w in new if w.get("scoop_ls")}, {"D": 100})

    def test_a_star_up_to_30000_light_seconds_away_still_counts(self):
        new, _, _ = plan_stops(self.legs(), 32, 32, 2.0, 100, 4, lambda p, r: [], companion=lambda n: 30000 if n == "E" else None)
        self.assertEqual(new[5]["scoop_ls"], 30000)

    def test_after_a_free_stop_the_tank_counts_as_full(self):
        new, _, _ = plan_stops(self.legs(n=12), 32, 32, 2.0, 100, 4, lambda p, r: [], companion=lambda n: 500 if n in "EKL" else None)
        self.assertEqual([w["system"] for w in new if w.get("scoop_ls")], ["E", "K"])         # E at 37%, then full again until K

    def test_when_the_finder_fails_a_neutron_stop_with_a_star_is_used_if_the_tank_gets_there(self):
        route = [wp("Here", 0, 0), wp("A", 400, 8)]                     # 16 t leg from 20 t: arrives with 4 t (12%)
        def broken(pos, radius):
            raise EdsmError("503")
        new, added, _ = plan_stops(route, 20, 32, 2.0, 100, 4, broken, companion=lambda n: 700)
        self.assertEqual(added, [])
        self.assertEqual(new[1]["scoop_ls"], 700)

    def test_one_failed_question_no_longer_gives_up_on_the_whole_route(self):
        calls = []
        def broken(pos, radius):
            calls.append(pos)
            raise EdsmError("503")
        route = [wp("Here", 0, 0), wp("A", 400, 2), wp("B", 800, 1)]       # 12 t: A is under the reserve (no star, EDSM down), B has a star
        new, added, why = plan_stops(route, 12, 32, 2.0, 100, 4, broken, companion=lambda n: 900 if n == "B" else None)
        self.assertIn("503", why)
        self.assertEqual(new[2]["scoop_ls"], 900)                    # the later free stop was still found

    def test_far_companions_do_not_count(self):
        route = [wp("Here", 0, 0), wp("A", 400, 4), wp("B", 800, 4)]
        new, added, _ = plan_stops(route, 20, 32, 2.0, 100, 4, lambda p, r: [star("Fuelly", 770)], companion=lambda n: 40000)
        self.assertEqual(added, ["Fuelly"])
        self.assertFalse(any(w.get("scoop_ls") for w in new))


class OfflineTests(unittest.TestCase):
    def router(self):
        from navigation.neutron_router import NeutronRouter
        return NeutronRouter(stars=[("Near Close", (10.0, 0.0, 0.0), 5.0, 300), ("Near Far", (20.0, 0.0, 0.0), 5.0, 9000),
                                    ("Near None", (30.0, 0.0, 0.0), 5.0, 0), ("Far Away", (500.0, 0.0, 0.0), 5.0, 100)])

    def test_companions_near_finds_only_close_companions_in_range(self):
        found = self.router().companions_near((0.0, 0.0, 0.0), 100, 1500)
        self.assertEqual([f["system"] for f in found], ["Near Close"])
        self.assertEqual(found[0]["ls"], 300)
        self.assertTrue(found[0]["neutron"])

    def test_a_neutron_candidate_becomes_a_boosting_fuel_stop(self):
        c = {"system": "Near Close", "x": 785.0, "y": 0.0, "z": 0.0, "ls": 300, "neutron": True, "star": "N"}
        new, added, _ = plan_stops(ROUTE, 20, 32, 2.0, 100, 4, lambda p, r: [c])
        stop = new[2]
        self.assertEqual(added, ["Near Close"])
        self.assertTrue(stop["neutron"])
        self.assertEqual(stop["scoop_ls"], 300)

    def test_a_real_scoopable_star_beats_a_companion_when_equal(self):
        c = {"system": "Companion", "x": 780.0, "y": 0.0, "z": 0.0, "ls": 300, "neutron": True}
        _, added, _ = plan_stops(ROUTE, 20, 32, 2.0, 100, 4, lambda p, r: [c, star("Plain", 780)])
        self.assertEqual(added, ["Plain"])


class FakeAnswer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class EdsmTests(unittest.TestCase):
    def test_keeps_only_scoopable_systems_with_a_position(self):
        rows = [
            {"name": "Good", "coords": {"x": 1, "y": 2, "z": 3}, "primaryStar": {"type": "K (Yellow-Orange) Star", "isScoopable": True}},
            {"name": "Neutron", "coords": {"x": 1, "y": 2, "z": 3}, "primaryStar": {"type": "Neutron Star", "isScoopable": False}},
            {"name": "NoStar", "coords": {"x": 1, "y": 2, "z": 3}},
            {"name": "NoPos", "primaryStar": {"isScoopable": True}},
        ]
        seen = []

        def opener(request, timeout):
            seen.append(request.full_url)
            return FakeAnswer(json.dumps(rows).encode())

        found = Edsm(opener).scoopable_near((10, 20, 30), 250)
        self.assertEqual([f["system"] for f in found], ["Good"])
        self.assertIn("radius=100", seen[0])                     # EDSM's limit
        self.assertIn("showPrimaryStar=1", seen[0])

    def test_network_failure_is_an_edsm_error(self):
        def opener(request, timeout):
            raise urllib.error.URLError("no internet")
        with self.assertRaises(EdsmError):
            Edsm(opener).scoopable_near((0, 0, 0), 50)

    def test_nonsense_answer_is_an_edsm_error(self):
        with self.assertRaises(EdsmError):
            Edsm(lambda r, timeout: FakeAnswer(b"{}")).scoopable_near((0, 0, 0), 50)
        with self.assertRaises(EdsmError):
            Edsm(lambda r, timeout: FakeAnswer(b"not json")).scoopable_near((0, 0, 0), 50)


if __name__ == "__main__":
    unittest.main()
