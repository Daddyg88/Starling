"""Powerplay: merits, rank, goods, whose space this is, and her answers (0.96.265)."""
import tempfile
import unittest
from pathlib import Path

from core.event_bus import Event
from core.settings import Settings
from journal import power_here
from journal.game_state import GameState
from personality.line_keys import keys_for
from tests.test_bgs import faction, jump, play
from tests.test_brain import Base
from tests.test_dialogue import FakeSpeech, real_dialogue
from tests.test_tastes import MoodBase


def said(heard, name):
    return [e for e in heard if e.name == name]


class MeritTests(unittest.TestCase):
    def test_merits_keep_a_session_total(self):
        state, heard = play([{"event": "Powerplay", "Power": "Aisling Duval", "Rank": 12, "Merits": 5000},
                             {"event": "PowerplayMerits", "Power": "Aisling Duval", "MeritsGained": 30, "TotalMerits": 5030},
                             {"event": "PowerplayMerits", "Power": "Aisling Duval", "MeritsGained": 70, "TotalMerits": 5100}])
        self.assertEqual(state.power_merits, 5100)
        self.assertEqual(state.merits_session, 100)
        self.assertEqual(state.power_rank, 12)
        last = said(heard, "PowerplayMerits")[-1]
        self.assertEqual(last.data["SessionMerits"], 100)
        self.assertEqual(last.data["TotalMerits"], 5100)

    def test_nothing_gained_is_not_announced(self):
        _, heard = play([{"event": "PowerplayMerits", "Power": "X", "MeritsGained": 0, "TotalMerits": 5}])
        self.assertEqual(said(heard, "PowerplayMerits"), [])

    def test_a_missing_total_still_makes_a_line(self):
        _, heard = play([{"event": "PowerplayMerits", "Power": "X", "MeritsGained": 12}])
        event = said(heard, "PowerplayMerits")[0]
        self.assertEqual(keys_for(event)[-1], "PowerplayMerits_NoTotal")
        dialogue = real_dialogue()
        for line in dialogue.pool("PowerplayMerits_NoTotal", "", True, False):
            line.text.format(**event.data)

    def test_a_big_haul_has_its_own_lines(self):
        _, heard = play([{"event": "PowerplayMerits", "Power": "X", "MeritsGained": 250, "TotalMerits": 900}])
        self.assertEqual(keys_for(said(heard, "PowerplayMerits")[0])[0], "PowerplayMerits_Big")

    def test_rank_join_defect_leave(self):
        state, heard = play([{"event": "PowerplayJoin", "Power": "A"}, {"event": "PowerplayRank", "Power": "A", "Rank": 3},
                             {"event": "PowerplayDefect", "FromPower": "A", "ToPower": "B"}])
        self.assertEqual(state.power, "B")
        self.assertEqual(state.power_merits, 0)
        for name in ("PowerplayJoin", "PowerplayRank", "PowerplayDefect"):
            self.assertEqual(len(said(heard, name)), 1, name)
        state, _ = play([{"event": "PowerplayJoin", "Power": "A"}, {"event": "PowerplayLeave"}])
        self.assertIsNone(state.power)

    def test_collect_and_deliver_read_the_goods(self):
        _, heard = play([{"event": "PowerplayCollect", "Power": "A", "Type": "powerbomb", "Type_Localised": "Hostile Intel", "Count": 5},
                         {"event": "PowerplayDeliver", "Power": "A", "Type": "x"}])
        self.assertEqual(said(heard, "PowerplayCollect")[0].data["Type"], "Hostile Intel")
        self.assertEqual(said(heard, "PowerplayDeliver")[0].data["Count"], "some")

    def test_every_powerplay_line_fills_in_with_odd_data(self):
        dialogue = real_dialogue()
        samples = [{"event": "PowerplayJoin"}, {"event": "PowerplayDefect"}, {"event": "PowerplayLeave"}, {"event": "PowerplayRank"},
                   {"event": "PowerplayCollect"}, {"event": "PowerplayDeliver"}, {"event": "PowerplayMerits", "MeritsGained": 5}]
        for entry in samples:
            _, heard = play([entry])
            event = heard[0] if heard else None
            self.assertIsNotNone(event, entry)
            for key in keys_for(event):
                for line in dialogue.pool(key, "", True, False) or []:
                    line.text.format(**event.data)


class SystemTests(unittest.TestCase):
    def test_your_own_powers_space_and_pressure(self):
        _, heard = play([{"event": "Powerplay", "Power": "Aisling Duval", "Rank": 1, "Merits": 1},
                         jump("Sol", [faction("A", 0.5)], ControllingPower="Aisling Duval", Powers=["Aisling Duval"], PowerplayState="Fortified")])
        self.assertEqual(said(heard, "PowerSystem")[0].data["Kind"], "Home")
        _, heard = play([{"event": "Powerplay", "Power": "Aisling Duval"},
                         jump("Sol", [faction("A", 0.5)], ControllingPower="aisling duval", PowerplayState="Fortified",
                              PowerplayStateReinforcement=100, PowerplayStateUndermining=900)])
        self.assertEqual(said(heard, "PowerSystem")[0].data["Kind"], "Home_Pressure")

    def test_a_rivals_space_and_a_contested_one(self):
        _, heard = play([{"event": "Powerplay", "Power": "Aisling Duval"}, jump("Sol", [], ControllingPower="Yuri Grom", PowerplayState="Stronghold")])
        self.assertEqual(said(heard, "PowerSystem")[0].data["Kind"], "Hostile")
        _, heard = play([{"event": "Powerplay", "Power": "Aisling Duval"}, jump("Sol", [], Powers=["Aisling Duval", "Yuri Grom"], PowerplayState="Contested")])
        self.assertEqual(said(heard, "PowerSystem")[0].data["Kind"], "Contested")

    def test_unpledged_or_unpowered_is_silent(self):
        _, heard = play([jump("Sol", [], ControllingPower="Yuri Grom", PowerplayState="Stronghold")])
        self.assertEqual(said(heard, "PowerSystem"), [])
        _, heard = play([{"event": "Powerplay", "Power": "Aisling Duval"}, jump("Sol", [faction("A", 0.5)])])
        self.assertEqual(said(heard, "PowerSystem"), [])

    def test_once_per_system(self):
        state, heard = play([{"event": "Powerplay", "Power": "A"}, jump("Sol", [], ControllingPower="B", PowerplayState="Stronghold"),
                             jump("Sol", [], ControllingPower="B", PowerplayState="Stronghold")])
        self.assertEqual(len(said(heard, "PowerSystem")), 1)
        self.assertIsNotNone(power_here.arrival_event(state, now=10 ** 12))

    def test_strange_values_are_harmless(self):
        state, _ = play([{"event": "Powerplay", "Power": "A"}, jump("Sol", [], ControllingPower=5, Powers="x", PowerplayStateUndermining="lots")])
        self.assertIsNone(state.system_power)

    def test_lines_fill_in(self):
        dialogue = real_dialogue()
        data = {"StarSystem": "Sol", "ControllingPower": "B", "Power": "A", "PowerState": "fortified"}
        for kind in ("Home", "Home_Pressure", "Hostile", "Contested"):
            for line in dialogue.pool("PowerSystem_" + kind, "", True, False):
                line.text.format(**data)


class SpeakerTests(unittest.TestCase):
    def test_the_switch_silences_all_of_it(self):
        from personality.speaker import EventSpeaker
        settings = Settings(Path(tempfile.gettempdir()) / "nope-pp.json").load()
        speech = FakeSpeech()
        speaker = EventSpeaker(None, speech, real_dialogue(), settings, {"default_cooldown_seconds": 0, "cooldown_seconds": {}, "max_age_seconds": {}}, clock=lambda: 5.0)
        data = {"MeritsGained": 10, "Power": "A", "SessionMerits": 10, "TotalMerits": 50}
        speaker.on_event(Event(name="PowerplayMerits", data=data, priority="low"))
        self.assertEqual(len(speech.said), 1)
        settings.set("personality.powerplay_calls", False)
        speaker.on_event(Event(name="PowerplayMerits", data=data, priority="low"))
        speaker.on_event(Event(name="PowerSystem", data={"Kind": "Home", "StarSystem": "S", "ControllingPower": "A", "Power": "A"}, priority="normal"))
        self.assertEqual(len(speech.said), 1)


class MoodTests(MoodBase):
    def test_merits_and_promotions_please_her(self):
        self.send("PowerplayMerits", {"MeritsGained": 300}, "low")
        first = self.engine.score
        self.assertGreater(first, 0)
        self.send("PowerplayRank", {"Rank": 4})
        self.assertGreater(self.engine.score, first)

    def test_she_has_a_powerplay_taste(self):
        from personality.tastes import Tastes
        self.assertIn("powerplay", Tastes(persist=False).themes)


class AnswerTests(Base):
    def setUp(self):
        super().setUp()
        self.state = GameState()
        self.state.system = "Sol"
        self.brain.state_provider = lambda: self.state

    def test_not_pledged(self):
        for text in ("which power am I pledged to", "how many merits do I have"):
            self.assertIn("not pledged", self.ask(text), text)

    def test_which_power_merits_and_rank(self):
        self.state.power, self.state.power_rank, self.state.power_merits, self.state.merits_session = "Aisling Duval", 12, 12345, 80
        self.assertIn("Aisling Duval", self.ask("which power am I pledged to"))
        reply = self.ask("how many merits do I have")
        self.assertIn("12,345", reply)
        self.assertIn("80", reply)
        self.assertIn("12", self.ask("what is my powerplay rank"))

    def test_unknown_numbers_are_not_made_up(self):
        self.state.power = "Aisling Duval"
        self.assertIn("haven't seen", self.ask("how many merits do I have"))
        self.assertIn("don't know", self.ask("what is my power rank"))
        self.state.merits_session = 40
        self.assertIn("40", self.ask("how many merits do I have"))

    def test_whose_space(self):
        self.assertIn("No Power", self.ask("whose space is this"))
        self.state.system_power = {"power": "Yuri Grom", "state": "Stronghold", "powers": [], "reinforcement": None, "undermining": None}
        reply = self.ask("which power controls this system")
        self.assertIn("Yuri Grom", reply)
        self.assertIn("stronghold", reply)

    def test_how_to_earn_merits(self):
        for text in ("how do I earn merits", "how do merits work", "how do I undermine a system"):
            reply = self.ask(text)
            self.assertIn("merit", reply.lower(), text)

    def test_other_rank_questions_are_not_stolen(self):
        self.ask("what is my rank")
        self.assertNotEqual(self.topic(), "Brain_PP_Rank")

    def test_the_old_merit_mining_phrase_still_works(self):
        self.ask("I want to go merit mining")
        self.assertNotIn(self.topic(), ("Brain_PP_How", "Brain_PP_Merits"))


if __name__ == "__main__":
    unittest.main()
