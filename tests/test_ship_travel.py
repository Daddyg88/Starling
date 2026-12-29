"""0.96.296: how far each ship has travelled (journal/ship_travel.py) and asking her about it."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from journal.ship_travel import ShipTravel, crossed, say_ly
from personality.live_answers import LiveAnswers


def make(tmp, state=None, announce=None):
    return ShipTravel(path=Path(tmp) / "t.json", persist=True, state_provider=lambda: state, announce=announce)


class FakeBus:
    def __init__(self):
        self.callbacks = {}

    def subscribe(self, name, callback):
        self.callbacks.setdefault(name, []).append(callback)

    def publish(self, name, data):
        for callback in self.callbacks.get(name, []):
            callback(SimpleNamespace(name=name, data=data))


class HelperTests(unittest.TestCase):
    def test_saying_distances(self):
        self.assertEqual(say_ly(85000), "85,000 light years")
        self.assertEqual(say_ly(1034512), "about 1.03 million light years")
        self.assertEqual(say_ly(2000000), "about 2 million light years")

    def test_milestones_say_the_biggest_one_passed(self):
        self.assertIsNone(crossed(0, 9_999))
        self.assertEqual(crossed(9_990, 10_010), 10_000)
        self.assertEqual(crossed(999_990, 1_000_010), 1_000_000)
        self.assertEqual(crossed(0, 600_000), 500_000)
        self.assertIsNone(crossed(10_001, 20_000))


class KeepingTests(unittest.TestCase):
    def test_jumps_add_up_and_survive_a_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            travel = make(tmp)
            travel.note(7, "explorer_nx", "Wanderer", "XX-01")
            for _ in range(3):
                travel.add_jump(7, 50.5)
            travel.save()
            again = make(tmp)
            self.assertAlmostEqual(again.ships["7"]["ly"], 151.5)
            self.assertEqual((again.ships["7"]["jumps"], again.ships["7"]["model"], again.ships["7"]["name"]), (3, "Caspian Explorer", "Wanderer"))

    def test_bad_distances_and_a_broken_file_are_harmless(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "t.json").write_text("{nope", encoding="utf-8")
            travel = make(tmp)
            travel.note(1, "python")
            for bad in (None, "x", -5, 0, 1e9):
                self.assertIsNone(travel.add_jump(1, bad))
            self.assertEqual(travel.ships["1"]["ly"], 0)

    def test_raise_to_only_goes_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            travel = make(tmp)
            travel.note(1, "python")
            travel.raise_to(1, 500.0, 10)
            travel.raise_to(1, 300.0, 4)
            self.assertEqual((travel.ships["1"]["ly"], travel.ships["1"]["jumps"]), (500.0, 10))

    def test_live_jumps_go_to_the_ship_you_fly_and_milestones_are_spoken(self):
        said = []
        state = SimpleNamespace(ship_id=4, ship="explorer_nx", ship_name="Wanderer")
        with tempfile.TemporaryDirectory() as tmp:
            travel = make(tmp, state, lambda key, values: said.append((key, values)))
            travel.note(4, "explorer_nx", "Wanderer")
            travel.ships["4"]["ly"] = 99_990.0
            bus = FakeBus()
            travel.attach(bus)
            bus.publish("FSDJump", {"JumpDist": 20.0})
            bus.publish("FSDJump", {"JumpDist": 20.0})
            state.ship_id = 5
            state.ship = "python"
            bus.publish("FSDJump", {"JumpDist": 10.0})
        self.assertEqual(round(travel.ships["4"]["ly"]), 100_030)
        self.assertEqual(round(travel.ships["5"]["ly"]), 10)
        self.assertEqual(len(said), 1)
        self.assertEqual(said[0][0], "Travel_Milestone")
        self.assertEqual(said[0][1]["ly"], "100,000 light years")

    def test_a_suit_or_unknown_ship_is_not_counted(self):
        state = SimpleNamespace(ship_id=9, ship="testbuggy", ship_name=None)
        with tempfile.TemporaryDirectory() as tmp:
            travel = make(tmp, state)
            bus = FakeBus()
            travel.attach(bus)
            bus.publish("FSDJump", {"JumpDist": 10.0})
            self.assertEqual(travel.ships, {})


class ScanTests(unittest.TestCase):
    def journal(self, folder, name, lines):
        (Path(folder) / name).write_text("\n".join(json.dumps(x, separators=(",", ":")) if isinstance(x, dict) else x for x in lines) + "\n", encoding="utf-8")

    def test_old_journals_are_added_up_per_ship_and_rerunning_does_not_double(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as folder:
            self.journal(folder, "Journal.2026-01-01T000000.01.log", [
                {"event": "Fileheader"}, {"event": "LoadGame", "ShipID": 3, "Ship": "explorer_nx", "ShipName": "Wanderer", "ShipIdent": "WN-01"},
                {"event": "FSDJump", "JumpDist": 40.0}, {"event": "FSDJump", "JumpDist": 60.5},
                {"event": "Loadout", "ShipID": 8, "Ship": "python", "ShipName": "", "ShipIdent": "PY-02"},
                {"event": "FSDJump", "JumpDist": 25.0}, "this line is damaged {", {"event": "FSDJump", "JumpDist": "far"}])
            self.journal(folder, "Journal.2026-01-02T000000.01.log", [
                {"event": "LoadGame", "ShipID": 3, "Ship": "explorer_nx", "ShipName": "Wanderer", "ShipIdent": "WN-01"},
                {"event": "FSDJump", "JumpDist": 10.0}])
            travel = make(tmp)
            self.assertEqual(travel.scan_folder(folder, pause=0, sleep=lambda s: None), 2)
            self.assertEqual((round(travel.ships["3"]["ly"], 1), travel.ships["3"]["jumps"]), (110.5, 3))
            self.assertEqual((round(travel.ships["8"]["ly"], 1), travel.ships["8"]["model"]), (25.0, "Python"))
            self.assertTrue(travel.scanned)
            travel.scan_folder(folder, pause=0, sleep=lambda s: None)
            self.assertEqual(round(travel.ships["3"]["ly"], 1), 110.5)
            self.assertTrue(make(tmp).scanned)

    def test_a_jump_before_any_ship_is_known_is_not_guessed_and_missing_folder_is_fine(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as folder:
            self.journal(folder, "Journal.a.log", [{"event": "FSDJump", "JumpDist": 99.0}])
            travel = make(tmp)
            travel.scan_folder(folder, pause=0, sleep=lambda s: None)
            self.assertEqual(travel.ships, {})
            self.assertEqual(travel.scan_folder(None), 0)


class AskingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = SimpleNamespace(ship_id=1, ship="explorer_nx", ship_name="Wanderer")
        self.travel = make(self.tmp.name, self.state)
        self.travel.note(1, "explorer_nx", "Wanderer")
        self.travel.raise_to(1, 1_034_512.0, 9000)
        self.travel.note(2, "python", "Lucky")
        self.travel.raise_to(2, 52_000.0, 800)
        self.live = LiveAnswers()
        self.live.travel = self.travel

    def ask(self, text):
        return self.live.answer(text, self.state)

    def test_a_named_ship(self):
        key, values = self.ask("How far has my Caspian travelled?")
        self.assertEqual(key, "Live_Travel_Ship")
        self.assertIn("1.03 million", values["ly"])
        key, values = self.ask("how many light years has the python done")
        self.assertEqual((key, values["ly"]), ("Live_Travel_Ship", "52,000 light years"))

    def test_a_ship_by_your_own_name_for_it(self):
        key, values = self.ask("how far has Lucky travelled")
        self.assertEqual((key, values["ly"]), ("Live_Travel_Ship", "52,000 light years"))

    def test_this_ship(self):
        key, values = self.ask("how far has this ship travelled")
        self.assertEqual(key, "Live_Travel_Here")
        self.assertIn("1.03 million", values["ly"])

    def test_the_furthest_and_the_total(self):
        self.assertEqual(self.ask("which ship has travelled the furthest")[0], "Live_Travel_Top")
        key, values = self.ask("how far have my ships travelled altogether")
        self.assertEqual((key, values["count"]), ("Live_Travel_All", 2))
        self.assertIn("1.09 million", values["ly"])

    def test_no_data_says_so(self):
        self.live.travel = make(self.tmp.name, self.state)
        self.live.travel.ships.clear()
        self.assertEqual(self.ask("how far has this ship travelled")[0], "Live_Travel_None")

    def test_other_questions_are_left_alone(self):
        for text in ("how far is it to Sol", "how many jumps to go", "how far to the next waypoint", "how many light years is it to Colonia",
                     "what is my fuel level", "how far have I got on the route", "plot a route to Sol", "how far is the carrier"):
            found = self.ask(text)
            self.assertFalse(found and found[0].startswith("Live_Travel"), text)

    def test_every_line_exists_and_fills_its_gaps(self):
        pack = json.loads(Path("voicepacks/default/live.json").read_text(encoding="utf-8"))
        fields = {"ship": "Caspian Explorer", "ly": "1 light year", "jumps": 1, "s": "", "count": 2}
        for key in ("Live_Travel_Ship", "Live_Travel_Here", "Live_Travel_Top", "Live_Travel_All", "Live_Travel_None", "Travel_Milestone"):
            self.assertGreaterEqual(len(pack[key]), 2, key)
            for line in pack[key]:
                line.format(**fields)


if __name__ == "__main__":
    unittest.main()
