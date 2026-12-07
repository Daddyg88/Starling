import json
import tempfile
import unittest
from pathlib import Path

from navigation.known_positions import KnownPositions
from navigation.visited_stars import VisitedStars


def line(**kw):
    return json.dumps(kw, separators=(",", ":")) + "\n"


class VisitedStarsTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.file = self.dir / "visited.json"

    def test_learn_scoop_and_save(self):
        v = VisitedStars(self.file)
        self.assertTrue(v.learn("Sol", (0, 0, 0)))
        self.assertFalse(v.learn("sol", (0, 0, 0)))
        self.assertTrue(v.scooped("SOL"))
        self.assertFalse(v.scooped("Nowhere"))
        v.save()
        again = VisitedStars(self.file)
        self.assertTrue(again.been_here("Sol"))
        self.assertEqual(again.scoop_count(), 1)
        self.assertEqual(again.get("sol"), (0.0, 0.0, 0.0))

    def test_scoop_stars_near_only_scooped_and_in_range(self):
        v = VisitedStars(self.file)
        v.learn("Near", (10, 0, 0)); v.scooped("Near")
        v.learn("NotScooped", (5, 0, 0))
        v.learn("Far", (500, 0, 0)); v.scooped("Far")
        got = v.scoop_stars_near((0, 0, 0), 100)
        self.assertEqual([c["system"] for c in got], ["Near"])
        self.assertTrue(got[0]["visited"] and not got[0]["neutron"])

    def test_backfill_reads_journals_once(self):
        folder = self.dir / "j"
        folder.mkdir()
        (folder / "Journal.2026-01-01T000000.01.log").write_text(
            line(event="FSDJump", StarSystem="A", StarPos=[1, 2, 3])
            + line(event="FuelScoop", Scooped=5.0, Total=20.0)
            + line(event="FuelScoop", Scooped=0.0, Total=32.0)
            + line(event="FSDJump", StarSystem="B", StarPos=[4, 5, 6])
            + "not json {\"event\":\"FSDJump\"\n", encoding="utf-8")
        (folder / "Journal.2026-01-02T000000.01.log").write_text(
            line(event="FuelScoop", Scooped=3.0) + line(event="Location", StarSystem="C", StarPos=[7, 8, 9]), encoding="utf-8")
        v = VisitedStars(self.file)
        self.assertEqual(v.backfill(folder, pause=0), 3)
        self.assertEqual(v.scoop_count(), 1)              # only A: the empty scoop and the scoop with no system known are ignored
        self.assertEqual(v.backfill(folder, pause=0), 0)
        self.assertTrue(VisitedStars(self.file).backfilled)

    def test_backfill_stops_and_tries_again(self):
        folder = self.dir / "j"
        folder.mkdir()
        (folder / "Journal.1.log").write_text(line(event="FSDJump", StarSystem="A", StarPos=[1, 2, 3]), encoding="utf-8")
        v = VisitedStars(self.file)
        v.backfill(folder, stop=lambda: True, pause=0)
        self.assertFalse(v.backfilled)

    def test_known_positions_fall_back_to_visited(self):
        v = VisitedStars(self.file)
        v.learn("Hand Named", (9, 8, 7))
        k = KnownPositions(self.dir / "known.json")
        self.assertIsNone(k.get("Hand Named"))
        k.fallback = v.get
        self.assertEqual(k.get("Hand Named"), (9.0, 8.0, 7.0))

    def test_damaged_file_starts_fresh(self):
        self.file.write_text("{oops", encoding="utf-8")
        self.assertEqual(len(VisitedStars(self.file)), 0)


if __name__ == "__main__":
    unittest.main()
