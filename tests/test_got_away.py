import json
import tempfile
import unittest
from pathlib import Path

from core.event_bus import EventBus
from core.settings import Settings
from journal.crime_watch import CrimeWatch
from personality.dialogue import DialogueManager
from core import paths
from tests.helpers import make_processor


class FakeTimer:
    made = []

    def __init__(self, seconds, fn):
        self.seconds, self.fn, self.cancelled, self.daemon = seconds, fn, False, False
        FakeTimer.made.append(self)

    def start(self):
        pass

    def cancel(self):
        self.cancelled = True

    def fire(self):
        if not self.cancelled:
            self.fn()


class CrimeWatchTests(unittest.TestCase):
    def setUp(self):
        FakeTimer.made = []
        self.tmp = tempfile.TemporaryDirectory()
        self.bus = EventBus()
        self.got = []
        self.bus.subscribe("CrimeGotAway", self.got.append)
        settings = Settings(Path(self.tmp.name) / "s.json").load()
        self.watch = CrimeWatch(self.bus, settings, timer_factory=FakeTimer)
        self.watch.attach()

    def tearDown(self):
        self.tmp.cleanup()

    def test_unconfirmed_crime_becomes_got_away(self):
        self.bus.publish("CommitCrime", {"confirmed": False})
        self.assertEqual(len(FakeTimer.made), 1)
        self.assertEqual(FakeTimer.made[0].seconds, 120)
        FakeTimer.made[0].fire()
        self.assertEqual(len(self.got), 1)
        self.assertEqual(self.got[0].data["count"], 1)

    def test_confirmed_crime_starts_no_wait(self):
        self.bus.publish("CommitCrime", {"confirmed": True})
        self.assertEqual(FakeTimer.made, [])

    def test_caught_death_or_paying_cancels(self):
        for name in ("CrimeConfirm", "Died", "PayFines", "PayBounties", "CrimeBountyPayoff"):
            FakeTimer.made = []
            self.bus.publish("CommitCrime", {"confirmed": False})
            self.bus.publish(name, {})
            FakeTimer.made[0].fire()
            self.assertEqual(self.got, [], name)

    def test_new_crime_restarts_and_counts(self):
        self.bus.publish("CommitCrime", {"confirmed": False})
        self.bus.publish("CommitCrime", {"confirmed": False})
        self.assertTrue(FakeTimer.made[0].cancelled)
        FakeTimer.made[0].fire()
        self.assertEqual(self.got, [])
        FakeTimer.made[1].fire()
        self.assertEqual(self.got[0].data["count"], 2)

    def test_a_confirmed_crime_after_an_unconfirmed_one_cancels(self):
        self.bus.publish("CommitCrime", {"confirmed": False})
        self.bus.publish("CommitCrime", {"confirmed": True})
        FakeTimer.made[0].fire()
        self.assertEqual(self.got, [])


class JournalFlagTests(unittest.TestCase):
    def crime(self, confirmed):
        processor, bus, heard = make_processor()
        entry = {"timestamp": "2026-12-09T00:00:00Z", "event": "CommitCrime", "CrimeType": "assault", "Victim": "x",
                 "Jurisdictions": [{"Type": "Fine", "Name": "A", "FactionID": 1, "Fine": 100, "Confirmed": confirmed, "Hostile": False}]}
        processor.handle_line(json.dumps(entry))
        return processor, [e for e in heard if e.name == "CommitCrime"]

    def test_unconfirmed_flag_and_no_wanted_state(self):
        processor, events = self.crime(False)
        self.assertIs(events[0].data["confirmed"], False)
        self.assertFalse(getattr(processor.state, "wanted", False))

    def test_confirmed_flag(self):
        processor, events = self.crime(True)
        self.assertIs(events[0].data["confirmed"], True)


class PoolsTests(unittest.TestCase):
    def test_new_pools_and_hologram(self):
        d = DialogueManager(paths.VOICEPACKS_DIR / "default").load()
        raw = json.loads((paths.VOICEPACKS_DIR / "default" / "personality.json").read_text(encoding="utf-8"))
        for base in ("React_GotAway", "React_Smuggled", "React_Caught"):
            for suffix in ("", "_Neutral", "_Close", "_Sarcastic", "_Frustrated"):
                self.assertTrue(raw.get(base + suffix), base + suffix)
        from ui.hologram import REACTIONS
        self.assertIn("CrimeGotAway", REACTIONS)


class ScanWatchTests(unittest.TestCase):
    def setUp(self):
        from journal.crime_watch import ScanWatch
        FakeTimer.made = []
        self.bus = EventBus()
        self.seen = []
        for n in ("CargoScanTense", "CargoScanPassed"):
            self.bus.subscribe(n, self.seen.append)
        self.modules = ["hpt_manifestscanneutraliser"]
        self.watch = ScanWatch(self.bus, None, modules_provider=lambda: self.modules, timer_factory=FakeTimer)
        self.watch.attach()

    def scan(self):
        self.bus.publish("Scanned", {"ScanType": "Cargo"})

    def test_no_contraband_no_reaction(self):
        self.scan()
        self.assertEqual(self.seen, [])

    def test_contraband_scan_is_tense_then_passed(self):
        self.bus.publish("MarketBuy", {"IllegalGoods": True})
        self.scan()
        self.assertEqual([e.name for e in self.seen], ["CargoScanTense"])
        FakeTimer.made[0].fire()
        self.assertEqual([e.name for e in self.seen], ["CargoScanTense", "CargoScanPassed"])
        self.assertTrue(self.seen[1].data["neutraliser"])

    def test_without_the_module(self):
        self.modules = ["hpt_scanjammer"]
        self.bus.publish("MarketBuy", {"IllegalGoods": True})
        self.scan()
        FakeTimer.made[0].fire()
        self.assertFalse(self.seen[1].data["neutraliser"])

    def test_crime_after_scan_cancels_pass(self):
        self.bus.publish("MarketBuy", {"IllegalGoods": True})
        self.scan()
        self.bus.publish("CrimeConfirm", {})
        FakeTimer.made[0].fire()
        self.assertEqual([e.name for e in self.seen], ["CargoScanTense"])

    def test_selling_or_dying_clears_the_note(self):
        for name, data in (("MarketSell", {"BlackMarket": True}), ("Died", {})):
            self.bus.publish("MarketBuy", {"IllegalGoods": True})
            self.bus.publish(name, data)
            self.assertFalse(self.watch.illegal_aboard)


class MoodForNewEventsTests(unittest.TestCase):
    def setUp(self):
        from tests.test_mood import MoodBase
        self.m = MoodBase("setUp")
        self.m.setUp()

    def tearDown(self):
        self.m.tearDown()

    def test_scores_and_lines(self):
        m = self.m
        b = m.engine.score
        m.send("CargoScanTense", {"neutraliser": True}, "low")
        self.assertEqual(m.engine.score, b)
        self.assertEqual(m.said, [])                     # silent: the payoff line (passed or caught) must not hit the speaking gap
        m.send("CargoScanPassed", {"neutraliser": False}, "low")
        self.assertGreater(m.engine.score, b)
        self.assertEqual(len(m.said), 1)
        m.clock.wait(10)
        mid = m.engine.score
        m.send("CargoScanPassed", {"neutraliser": True}, "low")
        self.assertGreater(m.engine.score, mid)
        before = m.engine.score
        m.send("ShipCleaned", {}, "low")
        self.assertGreater(m.engine.score, before)

    def test_slider_and_events_exist(self):
        from ui.settings_model import GOT_AWAY
        from core.settings import DEFAULTS
        self.assertIn(120, [v for _, v in GOT_AWAY])
        self.assertEqual(DEFAULTS["personality"]["got_away_seconds"], 120)
        from ui.hologram import REACTIONS
        for n in ("CargoScanPassed", "ShipCleaned"):
            self.assertIn(n, REACTIONS)
        raw = json.loads((__import__("core.paths", fromlist=["x"]).VOICEPACKS_DIR / "default" / "personality.json").read_text(encoding="utf-8"))
        for base in ("React_ScanPassed", "React_ScanFooled"):
            for suf in ("", "_Neutral", "_Close", "_Sarcastic", "_Frustrated"):
                self.assertTrue(raw.get(base + suf))
