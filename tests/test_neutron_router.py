import gzip
import json
import os
import tempfile
import unittest

from navigation.neutron_router import NeutronRouter, load_list, jumps_for, LocalRouteError
from tools import build_neutron_list as build


def line(name, x, y, z, neutron):
    bodies = [{"subType": "Neutron Star" if neutron else "K (Yellow-Orange) Star"}]
    return (json.dumps({"name": name, "id64": 1, "coords": {"x": x, "y": y, "z": z}, "bodies": bodies}) + ",\n").encode()


class Tool(unittest.TestCase):
    def test_only_neutron_systems_kept(self):
        lines = [b"[\n", line("A", 0, 0, 0, False), line("B", 1, 2, 3, True), b"]\n"]
        self.assertEqual([r[0] for r in build.neutron_systems(lines)], ["B"])

    def test_build_and_load(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = os.path.join(d, "g.json.gz"), os.path.join(d, "n.csv.gz")
            with gzip.open(src, "wb") as f:
                f.write(b"[\n" + line("N1", 100, 0, 0, True) + line("X", 5, 5, 5, False) + b"]\n")
            self.assertEqual(build.build(src, out), 1)
            self.assertEqual(load_list(out), [("N1", (100.0, 0.0, 0.0))])

    def test_missing_file_is_empty(self):
        self.assertEqual(load_list("/nonexistent/x.gz"), [])


class Route(unittest.TestCase):
    def test_jumps(self):
        self.assertEqual(jumps_for(50, 50), 1)
        self.assertEqual(jumps_for(200, 50, 200), 1)
        self.assertEqual(jumps_for(300, 50, 200), 3)

    def test_chain_of_neutrons_beats_walking(self):
        stars = [("N%d" % i, (150.0 * i, 0.0, 0.0)) for i in range(1, 7)]
        r = NeutronRouter(stars)
        wps = r.route("Home", (0, 0, 0), "Far", (1000, 0, 0), 50, 4)
        self.assertEqual(wps[0]["system"], "Home")
        self.assertEqual(wps[-1]["system"], "Far")
        self.assertTrue(any(w["neutron"] for w in wps))
        self.assertLess(sum(w["jumps"] for w in wps), 20)       # walking would be 20 jumps
        self.assertTrue(all(set(w) >= {"system", "neutron", "jumps", "distance_left"} for w in wps))

    def test_no_list_raises(self):
        with self.assertRaises(LocalRouteError):
            NeutronRouter([]).route("a", (0, 0, 0), "b", (10, 0, 0), 50)

    def test_no_stars_goes_direct(self):
        wps = NeutronRouter([("Z", (0, 5000, 0))]).route("a", (0, 0, 0), "b", (100, 0, 0), 50)
        self.assertEqual([w["system"] for w in wps], ["a", "b"])
        self.assertEqual(wps[-1]["jumps"], 2)

    def test_crosses_an_empty_gap_and_uses_neutrons_on_both_sides(self):
        # stars every 150 ly, then 900 ly of nothing, then stars again: she must hop the gap and carry on boosting
        west = [("W%d" % i, (150.0 * i, 0.0, 0.0)) for i in range(0, 8)]
        east = [("E%d" % i, (1950.0 + 150.0 * i, 0.0, 0.0)) for i in range(0, 8)]
        wps = NeutronRouter(west + east).route("Home", (0, 0, 0), "Far", (3000, 0, 0), 50, 4)
        names = [w["system"] for w in wps]
        self.assertEqual(names[0], "Home")
        self.assertEqual(names[-1], "Far")
        self.assertTrue(any(n.startswith("W") for n in names))
        self.assertTrue(any(n.startswith("E") for n in names))
        self.assertLess(sum(w["jumps"] for w in wps), 40)       # walking 3000 ly would be 60 jumps

    def test_start_far_from_any_star_still_finds_the_list(self):
        east = [("E%d" % i, (2000.0 + 150.0 * i, 0.0, 0.0)) for i in range(0, 8)]
        wps = NeutronRouter(east).route("Home", (0, 0, 0), "Far", (3200, 0, 0), 50, 4)
        self.assertTrue(any(w["neutron"] for w in wps))

    def test_find_by_name(self):
        r = NeutronRouter([("Alpha One", (1.0, 2.0, 3.0)), ("Beta Two", (4.0, 5.0, 6.0))])
        self.assertEqual(r.find("beta two"), (4.0, 5.0, 6.0))
        self.assertEqual(r.find("Alpha One"), (1.0, 2.0, 3.0))
        self.assertIsNone(r.find("Gamma"))

    def test_compact_load_matches_the_old_loader(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "n.csv.gz")
            with gzip.open(out, "wt", encoding="utf-8", newline="") as f:
                f.write("name,x,y,z,id64\nStar A,10.5,0,-3,1\nStar B,100,200,300,2\nbroken,row\n")
            r = NeutronRouter(path=out)
            self.assertEqual(len(r), 2)
            self.assertEqual(r.find("Star B"), (100.0, 200.0, 300.0))


if __name__ == "__main__":
    unittest.main()
