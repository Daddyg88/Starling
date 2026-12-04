import gzip
import csv
import json
import os
import tempfile
import unittest
from pathlib import Path

import numpy as np

from navigation import neutron_router as nr
from navigation.known_positions import KnownPositions
from navigation.neutron_router import NeutronRouter
from tools import build_neutron_list as build


def write_list(path, rows):
    with gzip.open(path, "wt", encoding="utf-8", newline="") as handle:
        for row in rows:
            handle.write(",".join(str(v) for v in row) + "\n")


class FastCache(unittest.TestCase):
    def test_second_load_comes_from_the_ready_made_copy(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "n.csv.gz")
            write_list(path, [("A", 0, 0, 0, 1, 100), ("B", 150, 0, 0, 2, 200)])
            first = NeutronRouter(path=path)
            self.assertTrue(os.path.exists(os.path.join(d, "n.cache.npz")))
            os.remove(path + ".nothing") if os.path.exists(path + ".nothing") else None
            second = NeutronRouter(path=path)
            self.assertEqual(len(second), 2)
            self.assertEqual(second.find("B"), first.find("B"))
            self.assertEqual(list(second._arrival), [100.0, 200.0])

    def test_changed_list_is_read_again(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "n.csv.gz")
            write_list(path, [("A", 0, 0, 0, 1)])
            self.assertEqual(len(NeutronRouter(path=path)), 1)
            write_list(path, [("A", 0, 0, 0, 1), ("B", 5, 5, 5, 2), ("C", 9, 9, 9, 3)])
            self.assertEqual(len(NeutronRouter(path=path)), 3)

    def test_damaged_cache_is_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "n.csv.gz")
            write_list(path, [("A", 0, 0, 0, 1)])
            NeutronRouter(path=path)
            with open(os.path.join(d, "n.cache.npz"), "wb") as handle:
                handle.write(b"not a real file")
            self.assertEqual(len(NeutronRouter(path=path)), 1)

    def test_old_list_without_arrival_column(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "n.csv.gz")
            write_list(path, [("A", 0, 0, 0, 1)])
            self.assertTrue(np.isnan(NeutronRouter(path=path)._arrival[0]))


class SectorTable(unittest.TestCase):
    def test_sector_table_is_saved_and_reused(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "n.csv.gz")
            write_list(path, [("Eorgh Prooe CQ-Y f0", -10922.34375, -1762.6875, 19756.34375, 1, 100)])
            first = NeutronRouter(path=path)
            table = dict(first.sectors())
            self.assertTrue(os.path.exists(os.path.join(d, "n.sectors.json")))
            again = NeutronRouter(path=path)
            again.name_of = None                      # proves it did not have to re-read the names
            self.assertEqual(dict(again.sectors()), table)
            self.assertIsNotNone(again.sectors().folded("EORGH PROOE"))


class Builder(unittest.TestCase):
    def test_arrival_distance_is_the_nearest_neutron(self):
        bodies = [{"subType": "Neutron Star", "distanceToArrival": 900.5}, {"subType": "Neutron Star", "distanceToArrival": 0},
                  {"subType": "K (Yellow-Orange) Star", "distanceToArrival": 5}]
        line = (json.dumps({"name": "X", "id64": 7, "coords": {"x": 1, "y": 2, "z": 3}, "bodies": bodies}) + ",\n").encode()
        row = list(build.neutron_systems([b"[\n", line]))[0]
        self.assertEqual(row, ("X", 1, 2, 3, 7, 0, 5))       # the K star is 5 ls away: that is the nearest scoopable star

    def test_missing_arrival_is_blank(self):
        line = (json.dumps({"name": "X", "id64": 7, "coords": {"x": 1, "y": 2, "z": 3}, "bodies": [{"subType": "Neutron Star"}]}) + ",\n").encode()
        self.assertEqual(list(build.neutron_systems([b"[\n", line]))[0][5], "")


class ScoopColumn(unittest.TestCase):
    def system(self, bodies):
        line = (json.dumps({"name": "X", "id64": 7, "coords": {"x": 1, "y": 2, "z": 3}, "bodies": bodies}) + ",\n").encode()
        return list(build.neutron_systems([b"[\n", line]))[0]

    def test_only_scoopable_star_types_count(self):
        n = {"subType": "Neutron Star", "type": "Star", "distanceToArrival": 0}
        def star(kind, ls):
            return {"type": "Star", "subType": kind, "distanceToArrival": ls}
        self.assertEqual(self.system([n, star("M (Red dwarf) Star", 800)])[6], 800)
        self.assertEqual(self.system([n, star("B (Blue-White super giant) Star", 90), star("K (Yellow-Orange) Star", 400)])[6], 90)
        for kind in ("White Dwarf (DA) Star", "Black Hole", "L (Brown dwarf) Star", "T Tauri Star", "Herbig Ae/Be Star", "MS-type Star",
                     "Wolf-Rayet Star", "C Star", "Y (Brown dwarf) Star", "Neutron Star"):
            self.assertEqual(self.system([n, star(kind, 50)])[6], "", kind)

    def test_planets_are_ignored(self):
        n = {"subType": "Neutron Star", "type": "Star", "distanceToArrival": 0}
        planet = {"type": "Planet", "subType": "K (Yellow-Orange) Star", "distanceToArrival": 3}
        self.assertEqual(self.system([n, planet])[6], "")

    def test_router_reads_the_column(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "n.csv.gz")
            with gzip.open(path, "wt", encoding="utf-8", newline="") as handle:
                w = csv.writer(handle)
                w.writerow(("A Neutron", 0, 0, 0, 1, 10, 450))
                w.writerow(("B Neutron", 100, 0, 0, 2, 10, ""))
            r = NeutronRouter(path=path)
            self.assertTrue(r.has_scoop_data)
            self.assertEqual(r.scoop_ls(0), 450)
            self.assertIsNone(r.scoop_ls(1))
            again = NeutronRouter(path=path)            # from the ready-made copy this time
            self.assertEqual(again.scoop_ls(0), 450)

    def test_old_list_has_no_scoop_data(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "n.csv.gz")
            write_list(path, [("A", 0, 0, 0, 1, 10)])
            self.assertFalse(NeutronRouter(path=path).has_scoop_data)


class Route(unittest.TestCase):
    def test_prefers_the_neutron_star_that_is_close_to_arrival(self):
        stars = [("Near", (150.0, 10.0, 0.0), 100.0), ("Far", (150.0, -10.0, 0.0), 60000.0),
                 ("Next", (300.0, 0.0, 0.0), 100.0)]
        names = [w["system"] for w in NeutronRouter(stars).route("Home", (0, 0, 0), "Dest", (450, 0, 0), 50, 4, refine=False)]
        self.assertIn("Near", names)
        self.assertNotIn("Far", names)

    def test_refine_never_makes_it_worse_and_reports(self):
        stars = [("N%d" % i, (150.0 * i, float((i * 37) % 60 - 30), 0.0)) for i in range(1, 12)]
        router = NeutronRouter(stars)
        quick = router.route("Home", (0, 0, 0), "Far", (1800, 0, 0), 50, 4, refine=False)
        refined = router.route("Home", (0, 0, 0), "Far", (1800, 0, 0), 50, 4, refine=True)
        self.assertLessEqual(sum(w["jumps"] for w in refined), sum(w["jumps"] for w in quick))
        self.assertIn("jumps", router.last_stats)
        self.assertTrue(router.last_stats["refined"])

    def test_wide_gap_hop_still_works(self):
        west = [("W%d" % i, (150.0 * i, 0.0, 0.0)) for i in range(0, 5)]
        east = [("E%d" % i, (3000.0 + 150.0 * i, 0.0, 0.0)) for i in range(0, 5)]
        names = [w["system"] for w in NeutronRouter(west + east).route("Home", (0, 0, 0), "Far", (3900, 0, 0), 50, 4)]
        self.assertTrue(any(n.startswith("E") for n in names))


class Known(unittest.TestCase):
    def test_learn_save_and_reload(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "k.json"
            known = KnownPositions(path)
            self.assertTrue(known.learn("Colonia", (-9530.5, -910.28, 19808.125)))
            self.assertFalse(known.learn("colonia", (-9530.5, -910.28, 19808.125)))      # same place, any capitals
            known.save()
            again = KnownPositions(path)
            self.assertEqual(again.get("COLONIA"), (-9530.5, -910.28, 19808.125))
            self.assertIsNone(again.get("Nowhere Special"))

    def test_learn_route_takes_every_stop_with_a_position(self):
        with tempfile.TemporaryDirectory() as d:
            known = KnownPositions(Path(d) / "k.json")
            added = known.learn_route([{"system": "A", "x": 1, "y": 2, "z": 3}, {"system": "B"}, {"system": "C", "x": 4, "y": 5, "z": 6}])
            self.assertEqual(added, 2)
            self.assertEqual(known.get("C"), (4.0, 5.0, 6.0))

    def test_damaged_file_starts_fresh(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "k.json"
            path.write_text("{ not json")
            self.assertEqual(len(KnownPositions(path)), 0)

    def test_bad_positions_are_refused(self):
        with tempfile.TemporaryDirectory() as d:
            known = KnownPositions(Path(d) / "k.json")
            self.assertFalse(known.learn("X", ("a", "b", "c")))
            self.assertFalse(known.learn("", (1, 2, 3)))


if __name__ == "__main__":
    unittest.main()
