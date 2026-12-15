import json
import unittest
from pathlib import Path

from personality.tastes import Tastes
from tests.test_mood import MoodBase

THEMES = {"exploring": {"seed": 0.6, "name": "exploring", "enjoy": "", "avoid": "", "categories": ["discovery"], "tabs": []},
          "fighting": {"seed": -0.4, "name": "fighting", "enjoy": "", "avoid": "", "categories": ["violence"], "tabs": []},
          "plain": {"seed": 0.0, "name": "plain", "enjoy": "", "avoid": "", "categories": ["trade"], "tabs": []}}


class Setup(MoodBase):
    def setUp(self):
        super().setUp()
        self.tastes = Tastes(themes=THEMES, persist=False, clock=self.clock)
        self.engine.tastes = self.tastes

    def feed(self, theme, count=8):
        for _ in range(count):
            self.tastes.note({"exploring": "discovery", "fighting": "violence", "plain": "trade"}[theme], 1.0)


class DominantTests(Setup):
    def test_it_needs_enough_events_and_picks_the_main_theme(self):
        self.assertIsNone(self.tastes.dominant())
        self.feed("exploring", 4)
        self.assertIsNone(self.tastes.dominant())                    # too few to say
        self.feed("exploring", 4)
        self.feed("plain", 2)
        theme, share = self.tastes.dominant()
        self.assertEqual(theme, "exploring")
        self.assertAlmostEqual(share, 0.8)

    def test_old_events_are_forgotten(self):
        self.feed("exploring", 8)
        self.clock.wait(60)                                            # an hour later
        self.assertIsNone(self.tastes.dominant())


class EngagementTests(Setup):
    def test_a_session_full_of_what_she_loves_cheers_her_up_a_little(self):
        self.feed("exploring")
        before = self.engine.score
        self.assertEqual(self.engine.check_engagement(), "up")
        self.assertGreater(self.engine.score, before)
        self.assertLess(self.engine.score - before, 2.0)               # a nudge, not a lurch
        self.assertEqual(self.engine.explain()["label"], "Enjoying exploring")

    def test_a_session_full_of_what_she_dislikes_wears_her_down(self):
        self.feed("fighting")
        before = self.engine.score
        self.assertEqual(self.engine.check_engagement(), "down")
        self.assertLess(self.engine.score, before)

    def test_a_theme_she_does_not_care_about_changes_nothing(self):
        self.feed("plain")
        before = self.engine.score
        self.assertIsNone(self.engine.check_engagement())
        self.assertEqual(self.engine.score, before)

    def test_it_thinks_about_the_session_at_most_every_ten_minutes(self):
        self.feed("exploring")
        self.assertEqual(self.engine.check_engagement(), "up")
        self.feed("exploring")
        self.assertIsNone(self.engine.check_engagement())
        self.clock.wait(11)
        self.assertEqual(self.engine.check_engagement(), "up")

    def test_the_switch_and_a_fixed_mood_stop_it(self):
        self.feed("exploring")
        self.settings.set("personality.tastes", False)
        self.assertIsNone(self.engine.check_engagement())
        self.settings.set("personality.tastes", True)
        self.settings.set("personality.mood_mode", "fixed")
        self.assertIsNone(self.engine.check_engagement())

    def test_nothing_without_tastes(self):
        self.engine.tastes = None
        self.assertIsNone(self.engine.check_engagement())


class WhyAfterwardsTests(Setup):
    def push(self, rule_id, category, delta, event=None):
        rule = {"id": rule_id, "label": "Finding a thing", "delta": delta, "category": category}
        self.engine._apply(rule, None, self.clock())

    def test_a_loved_theme_that_changes_her_mood_gets_explained(self):
        self.engine.score = 9.0
        self.push("a", "discovery", 3.0)
        self.assertTrue(self.said)
        self.assertIn("exploring", self.said[-1])

    def test_a_setback_in_a_theme_she_loves_is_explained_as_a_sting(self):
        self.engine.score = 11.0
        self.push("b", "discovery", -4.0)
        self.assertTrue(self.said)
        self.assertIn("exploring", self.said[-1])

    def test_a_theme_she_does_not_care_about_gets_the_plain_shift_line_only(self):
        self.engine.score = 9.0
        self.push("c", "trade", 3.0)
        self.assertTrue(self.said)
        self.assertNotIn("plain", self.said[-1])

    def test_the_switch_turns_the_explanation_off(self):
        self.settings.set("personality.tastes", False)
        self.engine.score = 9.0
        self.push("d", "discovery", 3.0)
        self.assertTrue(self.said)
        self.assertNotIn("exploring", self.said[-1])

    def test_the_explanation_of_an_engagement_shift_names_the_theme(self):
        self.engine.score = 9.5
        self.feed("exploring")
        self.engine.check_engagement()
        self.assertTrue(self.said)
        self.assertIn("exploring", self.said[-1])


class LinesTests(unittest.TestCase):
    def test_every_line_formats(self):
        data = json.loads(Path("voicepacks/default/moodvoice.json").read_text(encoding="utf-8"))
        for key, lines in data.items():
            self.assertTrue(lines, key)
            for text in lines:
                text.format(reason="Finding a thing", theme="exploring")


if __name__ == "__main__":
    unittest.main()
