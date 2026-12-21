"""She notices a Record Cleaner herself (0.96.267)."""
import tempfile
import unittest
from pathlib import Path

from core.event_bus import Event
from core.settings import Settings
from journal.clean_watch import CleanWatch
from journal.game_state import GameState
from journal.notoriety import NotoriousShips
from tests.test_brain import Base
from tests.test_dialogue import FakeSpeech, real_dialogue


class FakeTimer:
    def __init__(self, delay, fn):
        self.delay, self.fn, self.daemon = delay, fn, False

    def start(self):
        pass


class Watch(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.state = GameState()
        self.state.ship, self.state.ship_id, self.state.docked = "python", 7, True
        self.state.notoriety = NotoriousShips()
        self.state.notoriety.mark(7, 60000)
        self.state.balance = 5_000_000
        self.sent = []
        self.enabled = True
        self.watch = CleanWatch(lambda: self.state, lambda name, data: self.sent.append((name, data)), clock=lambda: self.now,
                                timer_factory=FakeTimer, enabled=lambda: self.enabled)
        self.watch.on_status(self.state)                    # the first look: remembers the balance

    def spend(self, amount):
        self.state.balance -= amount
        self.watch.on_status(self.state)

    def finish(self, seconds=5.0):
        self.now += seconds
        return self.watch.check()

    def test_a_silent_spend_at_a_cleaner_cleans_the_ship(self):
        self.state.cleaner_here = True
        self.spend(2000)
        self.assertTrue(self.finish())
        self.assertEqual(self.state.notoriety.level(7), 0)
        self.assertEqual([n for n, _ in self.sent], ["ShipCleaned", "CleanGuess"])
        self.assertEqual(self.sent[1][1]["CostText"], "2,000")
        self.assertEqual(self.state.notoriety.how_sure(7), "guess")      # 0.96.283: her own guess is remembered as a guess

    def test_a_journal_line_explains_it_away(self):
        self.state.cleaner_here = True
        self.watch.on_entry({"event": "RefuelAll", "Cost": 2000})
        self.now += 0.5
        self.spend(2000)
        self.assertFalse(self.finish())
        self.assertGreater(self.state.notoriety.level(7), 0)
        self.assertEqual(self.sent, [])

    def test_a_line_just_after_also_explains_it(self):
        self.state.cleaner_here = True
        self.spend(2000)
        self.now += 1.0
        self.watch.on_entry({"event": "BuyAmmo"})
        self.assertFalse(self.finish())

    def test_a_small_drop_elsewhere_is_ignored_a_big_one_is_not(self):
        self.state.cleaner_here = False
        self.spend(1000)
        self.assertFalse(self.finish())
        self.spend(9000)
        self.assertTrue(self.finish())

    def test_the_thresholds_are_lower_since_0_96_277(self):
        self.state.cleaner_here = True
        self.spend(600)
        self.assertTrue(self.finish())
        self.state.notoriety.mark(7, 60000)
        self.state.cleaner_here = False
        self.spend(1600)
        self.assertTrue(self.finish())

    def test_a_harmless_line_does_not_hide_a_record_cleaner(self):
        """A tester's clean was never guessed: any known journal line used to explain the spend away. Only purchases do now."""
        self.state.cleaner_here = True
        for name in ("Market", "Loadout", "Cargo", "Statistics", "Music", "Docked", "Reputation"):
            self.watch.on_line(name, "{}")
        self.now += 0.5
        self.spend(3000)
        self.assertTrue(self.finish())

    def test_purchase_lines_still_explain_a_spend_and_crew_wages_too(self):
        self.state.cleaner_here = True
        for name in ("RefuelAll", "RepairAll", "BuyAmmo", "ModuleBuy", "ShipyardBuy", "PayFines", "NpcCrewPaidWage", "MarketBuy", "RestockVehicle", "BuyDrones"):
            self.state.notoriety.mark(7, 60000)
            self.watch._lines.clear()
            self.watch.on_line(name, "{}")
            self.spend(3000)
            self.assertFalse(self.finish(), name)
            self.assertGreater(self.state.notoriety.level(7), 0, name)

    def test_every_credit_drop_is_noted_for_the_diagnostics(self):
        notes = []
        self.watch.note = notes.append
        self.state.cleaner_here = False
        self.watch.on_line("Music", "{}")
        self.spend(100)                                   # too small
        self.spend(5000)                                  # a guess
        self.finish()
        self.assertEqual([n["decision"][:9] for n in notes], ["too small", "no purcha"])
        self.assertEqual(notes[1]["drop"], 5000)
        self.assertIn("Music", notes[1]["lines_around"])

    def test_not_docked_or_a_clean_ship_or_switched_off_does_nothing(self):
        self.state.cleaner_here = True
        self.state.docked = False
        self.spend(5000)
        self.assertIsNone(self.watch._pending)
        self.state.docked = True
        self.state.notoriety.clear(7)
        self.spend(5000)
        self.assertIsNone(self.watch._pending)
        self.state.notoriety.mark(7, 60000)
        self.enabled = False
        self.spend(5000)
        self.assertIsNone(self.watch._pending)

    def test_earning_credits_is_not_a_spend(self):
        self.state.cleaner_here = True
        self.spend(-50000)
        self.assertIsNone(self.watch._pending)

    def test_swapping_ship_before_the_wait_ends_cancels_it(self):
        self.state.cleaner_here = True
        self.spend(3000)
        self.state.ship_id = 9
        self.assertFalse(self.finish())

    def test_silent_replay_lines_do_not_count(self):
        self.state.cleaner_here = True
        self.watch.on_entry({"event": "RefuelAll"}, silent=True)
        self.spend(3000)
        self.assertTrue(self.finish())

    def test_a_missing_balance_is_harmless(self):
        self.state.balance = None
        self.watch.on_status(self.state)
        self.assertIsNone(self.watch._pending)


class UndoTests(Base):
    def setUp(self):
        super().setUp()
        self.state = GameState()
        self.state.ship, self.state.ship_id = "python", 7
        self.state.notoriety = NotoriousShips()
        self.state.notoriety.mark(7, 60000)
        self.brain.state_provider = lambda: self.state

    def test_not_clean_puts_the_old_mark_back(self):
        before = self.state.notoriety.points[7]
        self.state.notoriety.clear(7)
        self.assertEqual(self.state.notoriety.level(7), 0)
        for text in ("my ship is not clean", "the ship isn't clean", "it's still notorious"):
            self.state.notoriety.clear(7) if self.state.notoriety.level(7) else None
            self.ask(text)
            self.assertEqual(self.state.notoriety.points.get(7), before, text)

    def test_with_nothing_remembered_it_marks_level_one(self):
        self.state.notoriety.points.clear()
        self.ask("my ship is not clean")
        self.assertEqual(self.state.notoriety.level(7), 1)

    def test_an_old_clean_is_not_restored(self):
        self.state.notoriety.clear(7, now=0.0)
        self.ask("my ship is not clean")
        self.assertEqual(self.state.notoriety.level(7), 1)       # too long ago: marked at level 1, not the old number

    def test_cleaned_still_works_and_is_not_confused(self):
        self.ask("I've cleaned my ship")
        self.assertEqual(self.state.notoriety.level(7), 0)


class SpeakerTests(unittest.TestCase):
    def test_she_says_it_and_the_switch_silences_it(self):
        from personality.speaker import EventSpeaker
        settings = Settings(Path(tempfile.gettempdir()) / "nope-clean.json").load()
        speech = FakeSpeech()
        speaker = EventSpeaker(None, speech, real_dialogue(), settings, {"default_cooldown_seconds": 0, "cooldown_seconds": {}, "max_age_seconds": {}}, clock=lambda: 5.0)
        speaker.on_event(Event(name="CleanGuess", data={"Cost": 2000, "CostText": "2,000"}, priority="normal"))
        self.assertEqual(len(speech.said), 1)
        self.assertIn("2,000", str(speech.said[0]))
        settings.set("personality.clean_guess", False)
        speaker.on_event(Event(name="CleanGuess", data={"Cost": 2000, "CostText": "2,000"}, priority="normal"))
        self.assertEqual(len(speech.said), 1)


class DockedTests(unittest.TestCase):
    def test_docking_sets_cleaner_here(self):
        from tests.test_bgs import play
        state, _ = play([{"event": "Docked", "StationName": "X", "StationType": "Coriolis", "StarSystem": "Sol", "MarketID": 1,
                          "StationServices": ["dock", "refuel"]}])
        self.assertFalse(state.cleaner_here)


if __name__ == "__main__":
    unittest.main()


class BountyPayoffIsNotACleaner(unittest.TestCase):
    """0.96.279: paying a bounty (CrimeBountyPayoff) explains the credits leaving. Tonight's stream: three payoffs were guessed as a Record Cleaner."""

    def test_payoff_line_counts_as_a_purchase(self):
        from journal.clean_watch import PURCHASE
        for name in ("CrimeBountyPayoff", "PayBounties", "PayFines"):
            self.assertTrue(PURCHASE.match(name), name)


class Gav18Dec(Watch):
    """0.96.280: Gav's stream (18 Dec)."""

    def test_a_payoff_arriving_in_steps_is_not_a_cleaner(self):
        self.state.cleaner_here = True
        self.watch.on_line("CrimeBountyPayoff", '{"event":"CrimeBountyPayoff","Jurisdictions":[{"Bounty":635000,"Fine":0},{"Bounty":415000,"Fine":0}]}')
        self.now += 1
        self.spend(502_498)
        self.now += 5
        self.assertFalse(self.watch.check())
        self.now += 7
        self.spend(500_000)                  # the rest of the same payment, 12 s later: still the payoff
        self.assertFalse(self.finish())
        self.assertGreater(self.state.notoriety.level(7), 0)

    def test_a_cleaner_after_a_payoff_is_still_caught(self):
        """The real case: the payoff paid 1,050,000; 12 s later 979,199 more left, and that was the Record Cleaner."""
        self.state.cleaner_here = True
        self.watch.on_line("CrimeBountyPayoff", '{"event":"CrimeBountyPayoff","Jurisdictions":[{"Bounty":635000,"Fine":0},{"Bounty":415000,"Fine":0}]}')
        self.now += 1
        self.spend(502_498)
        self.now += 5
        self.assertFalse(self.watch.check())
        self.now += 7
        self.spend(979_199)
        self.assertTrue(self.finish())
        self.assertEqual(self.state.notoriety.level(7), 0)

    def test_a_donation_mission_is_not_a_cleaner(self):
        self.watch.on_line("MissionCompleted")
        self.now += 1
        self.spend(1_075_000)
        self.assertFalse(self.finish())

    def test_a_silent_spend_with_no_payoff_is_still_a_cleaner(self):
        self.state.cleaner_here = True
        self.spend(900_000)
        self.assertTrue(self.finish())


class OnFootCrimes(unittest.TestCase):
    def test_on_foot_crime_does_not_mark_the_ship(self):
        from tests.test_law_calls import run
        foot = {"event": "CommitCrime", "CrimeType": "onFoot_murder", "Jurisdictions": [{"Type": "Faction", "Name": "A", "Bounty": 50000, "Confirmed": True}]}
        ship = dict(foot, CrimeType="murder")
        from journal.notoriety import NotoriousShips
        def go(entry):
            from core.event_bus import EventBus
            from events.registry import load_registry
            from journal.processor import EventProcessor
            state = GameState(); state.ship_id = 9; state.notoriety = NotoriousShips()
            EventProcessor(EventBus(), {}, state, load_registry()).handle_entry(entry)
            return state
        on = go(foot)
        self.assertFalse(on.notoriety.has(9))
        self.assertTrue(on.wanted)               # the bounty itself is real
        self.assertTrue(go(ship).notoriety.has(9))
