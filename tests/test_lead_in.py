"""0.96.292: people say "ok so ... then", "right then, ... mate". Those words must never change what she does."""
import random
import unittest

from control.matcher import Matcher
from core import lead_in
from personality.brain import strip_address
from tests.test_brain import Base
from tests.test_commands import RunnerTests
from control.binds import Keystroke


class Trim(unittest.TestCase):
    def test_lead_ins_and_tails_come_off(self):
        cases = {
            "Ok so what factions are here": "what factions are here",
            "So who controls this system then?": "who controls this system",
            "right then, lower the landing gear": "lower the landing gear",
            "Alright then open the galaxy map mate": "open the galaxy map",
            "Right so red alert": "red alert",
            "and what about fuel": "what about fuel",
            "Hmm, cargo scoop": "cargo scoop",
            "oh. Request docking, please": "Request docking",
            "go on then": "go on",
            "now what should we do": "what should we do",
            "ok docking": "docking",
            "Well, thanks mate": "thanks mate",
        }
        for said, expected in cases.items():
            self.assertEqual(lead_in.trim(said), expected, said)

    def test_things_that_are_meaning_are_left_alone(self):
        for said in ("well done", "right on", "so what", "now what", "then what", "ok so", "um", "right then", "right panel",
                     "open the right panel", "right alert", "turn right", "yes", "yeah", "no", "mark", "thank you", "cheers mate",
                     "stand by, deploy the landing gear", "red alert", "boost now", ""):
            self.assertEqual(lead_in.trim(said), said, said)

    def test_never_empties_a_sentence_and_copes_with_odd_input(self):
        self.assertTrue(lead_in.trim("ok so then"))                       # never an empty sentence
        self.assertIsNone(lead_in.trim(None))
        self.assertEqual(lead_in.trim("   "), "   ")


class EveryCommandStillWorks(unittest.TestCase):
    """A sweep: real command sentences with lead-ins and tails added must reach the same command once trimmed."""

    def test_command_sentences_with_filler_match_the_same_command(self):
        matcher = Matcher()
        sentences = [s for s in matcher._sentences if isinstance(s, str) and 2 <= len(s.split()) <= 4]
        random.Random(5).shuffle(sentences)
        leads = ["ok so ", "so ", "right so ", "right then ", "alright ", "alright then ", "all right ", "well ", "and ", "and then ", "now ",
                 "then ", "um ", "erm ", "hmm ", "oh ", "okay, "]
        tails = ["", " then", " please", " mate", " for me", " cheers", " buddy", " yeah"]

        def command(text):
            found = matcher.match(text)
            return getattr(getattr(found, "command", None), "id", None)

        checked = 0
        for sentence in sentences[:200]:
            plain = command(sentence)
            if not plain:
                continue
            for lead in leads:
                for tail in tails:
                    said = lead + sentence + tail
                    checked += 1
                    self.assertEqual(command(lead_in.trim(said)), plain, said)
        self.assertGreater(checked, 1000)


class Brain(Base):
    def test_her_answers_cope_with_filler(self):
        for said in ("Ok so what factions are here", "So who controls this system then?", "right so is there a war here",
                     "alright then how do i hurt this faction", "and what is my hull at", "so how much is my rebuy then", "well how many kills have i got"):
            self.assertIsNotNone(self.brain.try_handle(said), said)
            self.clock.now += 100

    def test_strip_address_also_takes_filler_off(self):
        self.assertEqual(strip_address("ok so what is my rank then"), "what is my rank")
        self.assertEqual(strip_address("hey starling what is my rank"), "what is my rank")
        self.assertEqual(strip_address("well done"), "well done")


class Runner(RunnerTests):
    def test_a_command_with_filler_presses_the_same_key(self):
        self.runner()
        self.hear("x", command="Ok so, right then, lower the landing gear please mate")
        self.assertEqual(self.sender.pressed, [Keystroke("Key_L")])


if __name__ == "__main__":
    unittest.main()
