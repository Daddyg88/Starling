"""'What is my rank?' and 'how many credits do I have?' used to fall through to the ship and chat answers (stream/real-game audit, 15 Dec)."""
import unittest

from events.registry import load_registry
from core.event_bus import EventBus
from journal.game_state import GameState
from journal.processor import EventProcessor
from journal.status_reader import StatusReader
from personality import ranks
from tests.helpers import make_processor
from tests.test_brain import Base


def run(entries):
    state = GameState()
    proc = EventProcessor(EventBus(), {}, state, load_registry())
    for entry in entries:
        proc.handle_entry(entry)
    return state


class RankNamesTests(unittest.TestCase):
    def test_names_and_the_top_of_the_ladder(self):
        self.assertEqual(ranks.rank_name("Combat", 6), "Dangerous")
        self.assertEqual(ranks.rank_name("Trade", 8), "Elite")
        self.assertEqual(ranks.rank_name("Explore", 13), "Elite V")
        self.assertIsNone(ranks.rank_name("Combat", 99))
        self.assertIsNone(ranks.one({"Federation": 0}, "Federation"))             # 'None' is not a rank worth saying

    def test_every_ladder_has_a_name_for_every_key(self):
        for key in ranks.RANK_KEYS:
            self.assertTrue(ranks.NAMES[key], key)


class JournalTests(unittest.TestCase):
    def test_the_rank_and_promotion_lines_are_remembered(self):
        state = run([{"event": "Rank", "Combat": 5, "Trade": 3, "Explore": 7, "Soldier": 1, "Exobiologist": 2, "Empire": 0, "Federation": 4, "CQC": 0},
                     {"event": "Promotion", "Combat": 6}])
        self.assertEqual(state.ranks["Combat"], 6)
        self.assertEqual(state.ranks["Trade"], 3)
        self.assertEqual(state.ranks["Federation"], 4)

    def test_junk_in_a_rank_line_is_ignored(self):
        state = run([{"event": "Rank", "Combat": "high", "Trade": -1, "Explore": True}])
        self.assertEqual(state.ranks, {})

    def test_the_credits_on_loading_in(self):
        self.assertEqual(run([{"event": "LoadGame", "Commander": "A", "Credits": 123456789}]).balance, 123456789)

    def test_the_balance_in_status_json(self):
        processor, _bus, _heard = make_processor()
        StatusReader(None, processor, min_gap_seconds={}).handle_status({"Flags": 16777216, "Balance": 5000000})
        self.assertEqual(processor.state.balance, 5000000)


class AnswerTests(Base):
    def setUp(self):
        super().setUp()
        self.state.ranks = {"Combat": 6, "Trade": 8, "Explore": 2, "Soldier": 3}
        self.state.balance = 5400000

    def test_rank_questions_get_a_rank_not_a_cheer(self):
        for text in ("what rank are we", "what is my rank", "what are my ranks", "what's my rank commander"):
            reply = self.ask(text)
            self.assertIn("Dangerous", reply, text)
            self.assertIn("Elite", reply, text)
            self.assertIn("Scout", reply, text)

    def test_a_named_rank(self):
        self.assertIn("Dangerous", self.ask("what is my combat rank"))
        self.assertIn("Elite", self.ask("what is my trade rank"))
        reply = self.ask("what is my soldier rank")
        self.assertIn("on-foot rank", reply)
        self.assertIn("Soldier", reply)
        self.assertIn("Scout", self.ask("what's our exploration rank"))

    def test_unknown_ranks_are_admitted(self):
        self.state.ranks = {}
        self.assertIn("ranks", self.ask("what is my rank"))

    def test_the_company_rank(self):
        from personality.eoc import EOCTeller
        self.brain.eoc = EOCTeller(self.speech, self.dialogue, self.settings, state_provider=lambda: self.state)
        self.state.commander = "Ben Can-Obi"
        self.assertIn("Admiral of the Fleet", self.ask("what is my rank in the squad"))
        self.state.commander = "Nobody Atall"
        self.assertIn("roster", self.ask("what is my rank in the eoc"))

    def test_credits_are_told_to_the_commander(self):
        for text in ("what is my balance", "how many credits do I have", "what's my credit balance", "how much money do we have", "how rich am I"):
            reply = self.ask(text)
            self.assertIn("5.4 million", reply, text)
            self.assertNotIn("Fer-de-Lance", reply, text)

    def test_credits_are_never_told_to_chat(self):
        self.brain.share_money = False
        for text in ("what is my balance", "how many credits do I have"):
            reply = self.ask(text)
            self.assertNotIn("5.4", reply, text)
            self.assertNotIn("million", reply, text)

    def test_unknown_balance_is_admitted(self):
        self.state.balance = None
        self.assertIn("balance", self.ask("what is my balance"))

    def test_price_and_other_questions_are_left_alone(self):
        for text in ("how many credits does a Bacterium pay", "what is the price of gold", "what does the Python cost in credits", "how do I make money"):
            reply = self.ask(text)
            self.assertNotIn("5.4 million", reply or "", text)

    def test_the_chat_brain_is_set_up_to_keep_credits_private(self):
        from streaming.wiring import make_chat_brain

        class App:
            pass
        app = App()
        app.brain = self.brain
        app.speech, app.dialogue, app.settings, app.state = self.speech, self.dialogue, self.settings, self.state
        for name in ("chitchat", "ask", "miner", "prices", "merit", "services", "stats", "llm", "lookup"):
            setattr(app, name, None)
        self.assertFalse(make_chat_brain(app).share_money)


if __name__ == "__main__":
    unittest.main()
