"""0.96.286: known mishearings are put right, and the hint carries her own command words."""
import json
import unittest
from pathlib import Path

from control import sound_repairs
from control.matcher import Matcher
from stt.hints import COMMAND_WORDS, MAX_CHARS, build_hint


class Repairs(unittest.TestCase):
    def test_logged_mishearings_are_put_right(self):
        self.assertEqual(sound_repairs.apply("Turn off right alert."), "turn off red alert.")
        self.assertEqual(sound_repairs.apply("request stocking"), "request docking")
        self.assertEqual(sound_repairs.apply("plot next wave point"), "plot next waypoint")

    def test_only_short_sentences_and_whole_words(self):
        long = "I think the right alert light on the dashboard of my ship is broken today"
        self.assertEqual(sound_repairs.apply(long), long)
        self.assertEqual(sound_repairs.apply("restocking"), "restocking")
        self.assertEqual(sound_repairs.apply("lower gear"), "lower gear")

    def test_a_bad_file_does_not_break_her(self):
        self.assertEqual(sound_repairs.load(Path("nope.json")), [])
        self.assertEqual(sound_repairs.apply("anything", pairs=[]), "anything")

    def test_every_meant_phrase_is_something_she_knows(self):
        matcher = Matcher()
        vocab = matcher._vocab | {"red", "alert", "hack", "start"}
        for heard, meant in json.loads(Path("config/sound_repairs.json").read_text(encoding="utf-8"))["repairs"].items():
            for word in meant.split():
                self.assertIn(word, vocab, "%s -> %s" % (heard, meant))

    def test_a_repaired_command_is_understood(self):
        matcher = Matcher()
        fixed = sound_repairs.apply("request stocking")
        self.assertIsNotNone(matcher.match(fixed))

    def test_no_repair_hides_a_real_command(self):
        matcher = Matcher()
        for heard in json.loads(Path("config/sound_repairs.json").read_text(encoding="utf-8"))["repairs"]:
            self.assertNotIn(heard, matcher.index, "%r is already a command of its own" % heard)


class Hint(unittest.TestCase):
    def test_command_words_are_hers_and_in_the_hint(self):
        vocab = Matcher()._vocab | {"red", "alert"}
        for phrase in COMMAND_WORDS:
            for word in phrase.split():
                self.assertIn(word, vocab, phrase)
        hint = build_hint("Starling")
        self.assertIn("waypoint", hint)
        self.assertLessEqual(len(hint), MAX_CHARS)


if __name__ == "__main__":
    unittest.main()


class ShadowReview(unittest.TestCase):
    def test_the_review_counts_once_and_says_when_it_is_too_early(self):
        import tempfile
        from tools import review_shadow
        row = {"time": "t1", "heard": "x", "pick": None, "seconds": 1.0, "shown": ["a"]}
        with tempfile.TemporaryDirectory() as tmp:
            one = Path(tmp) / "a.jsonl"
            two = Path(tmp) / "b.jsonl"
            one.write_text(json.dumps(row) + "\n")
            two.write_text(json.dumps(row) + "\n" + json.dumps(dict(row, time="t2", pick={"id": "gear"}, seconds=9)) + "\n")
            rows = review_shadow.read([str(one), str(two)])
        self.assertEqual(len(rows), 2)
        text = review_shadow.summary(rows)
        self.assertIn("2 guesses: 1 picked", text)
        self.assertIn("not yet", text)
