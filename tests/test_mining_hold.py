"""0.96.295: what she says is in the hold follows what you sell, jettison and lose, and the game's own hold total."""
import random
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

from core import diagnostics
from events.died import Died
from events.eject_cargo import EjectCargo
from events.market_sell import MarketSell
from events.mining_events import MiningRefined
from mining.hold import Hold, hold


def refine(event, kind, times, state=None):
    out = None
    for _ in range(times):
        entry = {"event": "MiningRefined", "Type": kind, "Type_Localised": kind.title()}
        event.update_state(entry, state or SimpleNamespace(mining_until=0, cargo_tons=None))
        out = event.handle(entry)
    return out


class HoldTests(unittest.TestCase):
    def setUp(self):
        self.event = MiningRefined()
        self.event.rng = random.Random(1)

    def test_refined_tonnes_add_up_as_before(self):
        out = refine(self.event, "platinum", 7)
        self.assertEqual((out["Count"], out["Total"]), (7, 7))

    def test_selling_and_jettisoning_take_tonnes_off(self):
        refine(self.event, "platinum", 40)
        refine(self.event, "painite", 10)
        MarketSell().update_state({"Type": "platinum", "Count": 30}, SimpleNamespace())
        EjectCargo().update_state({"Type": "painite", "Count": 4}, SimpleNamespace())
        out = refine(self.event, "platinum", 1)
        self.assertEqual((out["Count"], out["Total"]), (11, 17))        # 40-30+1 platinum, 10-4 painite

    def test_you_cannot_sell_more_than_she_counted(self):
        refine(self.event, "platinum", 3)
        MarketSell().update_state({"Type": "platinum", "Count": 500}, SimpleNamespace())
        MarketSell().update_state({"Type": "gold", "Count": 5}, SimpleNamespace())
        self.assertEqual(hold.total, 0)
        self.assertEqual(hold.counts, {})

    def test_dying_empties_the_hold(self):
        refine(self.event, "platinum", 12)
        state = SimpleNamespace(exobiology=SimpleNamespace(on_death=lambda entry: None))
        Died().update_state({}, state)
        self.assertEqual(hold.total, 0)

    def test_the_games_hold_total_has_the_last_word(self):
        refine(self.event, "platinum", 150)
        refine(self.event, "painite", 50)                               # she thinks 200 tonnes
        out = refine(self.event, "platinum", 1, SimpleNamespace(mining_until=0, cargo_tons=100.0))
        self.assertLessEqual(out["Total"], 103)
        self.assertGreater(out["Count"], out["Total"] // 2)             # platinum is still the bigger share

    def test_other_cargo_in_the_hold_is_never_taken_off(self):
        refine(self.event, "platinum", 20)
        out = refine(self.event, "platinum", 1, SimpleNamespace(mining_until=0, cargo_tons=400.0))
        self.assertEqual(out["Count"], 21)

    def test_unknown_or_one_tonne_behind_totals_change_nothing(self):
        h = Hold()
        h.add("platinum", 10)
        for real in (None, "x", -1, 9.0, 10.0, 12.0, 1000):
            h.reconcile(real)
        self.assertEqual(h.total, 10)

    def test_an_empty_hold_clears_everything(self):
        h = Hold()
        h.add("platinum", 10)
        h.reconcile(0.0)
        self.assertEqual((h.total, h.counts), (0, {}))

    def test_bad_sell_entries_do_not_crash(self):
        for entry in ({}, {"Type": None, "Count": None}, {"Type": "platinum", "Count": "x"}):
            MarketSell().update_state(entry, SimpleNamespace())
            EjectCargo().update_state(entry, SimpleNamespace())


class UpdateStateTests(unittest.TestCase):
    def test_diagnostics_say_why_restart_now_may_not_work_and_carry_the_launcher_log(self):
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw)
            (home / "app" / "logs").mkdir(parents=True)
            (home / "app" / "data").mkdir()
            (home / "updates").mkdir()
            (home / "updates" / "READY.json").write_text('{"version": "9.9.9"}', encoding="utf-8")
            (home / "launcher.log").write_text("2026-12-28 Update problem: Couldn't prepare the update\n", encoding="utf-8")
            (home / "app" / "settings.json").write_text("{}", encoding="utf-8")
            out = diagnostics.make_bundle(home / "app" / "settings.json", home / "app" / "logs", home / "app" / "data", "9.9.9", home / "out")
            with zipfile.ZipFile(out) as bundle:
                names = bundle.namelist()
                self.assertIn("logs/launcher.log", names)
                self.assertIn("Update problem", bundle.read("logs/launcher.log").decode())
                text = bundle.read("update_state.txt").decode()
        self.assertIn("9.9.9", text)
        self.assertIn("pending folder present: False", text)


if __name__ == "__main__":
    unittest.main()
