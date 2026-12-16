"""Her red tint, 'I've cleaned my ship', and the clean-target call in red alert (0.96.266)."""
import json
import unittest
from types import SimpleNamespace

import numpy as np

from journal.game_state import GameState
from journal.notoriety import NotoriousShips
from personality import line_keys
from tests.test_brain import Base
from tests.test_combat_assist import make_processor
from ui.hologram import dark_tint, tint_matrix

CYAN = np.array([70.0, 180.0, 255.0], dtype=np.float32)


def colour(level):
    out = np.clip((dark_tint(level / 5.0) @ tint_matrix({"cyan": 1.0})) @ CYAN, 0, 255)
    return out


class TintTests(unittest.TestCase):
    def test_no_dark_side_is_no_change(self):
        np.testing.assert_allclose(colour(0), CYAN, atol=1.0)

    def test_every_level_is_a_real_colour_never_grey_or_white(self):
        for level in range(1, 6):
            r, g, b = colour(level)
            self.assertGreater(max(r, g, b) - min(r, g, b), 60, "level %d looks washed out: %s" % (level, (r, g, b)))

    def test_the_top_level_is_red(self):
        r, g, b = colour(5)
        self.assertGreater(r, 220)
        self.assertLess(g, 90)
        self.assertLess(b, 90)

    def test_it_gets_redder_step_by_step(self):
        reds = [colour(level)[0] - max(colour(level)[1], colour(level)[2]) for level in range(0, 6)]
        self.assertEqual(reds, sorted(reds))

    def test_it_works_for_the_other_colours_too(self):
        for name in ("green", "amber", "purple"):
            out = np.clip((dark_tint(1.0) @ tint_matrix({name: 1.0})) @ CYAN, 0, 255)
            self.assertTrue(np.isfinite(out).all())


class CleanedTests(Base):
    def setUp(self):
        super().setUp()
        self.state = GameState()
        self.state.ship, self.state.ship_id = "python", 7
        self.state.notoriety = NotoriousShips()
        self.state.notoriety.mark(7, 60000)
        self.brain.state_provider = lambda: self.state

    def test_the_way_the_microphone_writes_it(self):
        for text in ("I've cleaned my ship.", "I've cleaned the ship.", "I have cleaned the ship", "Ive just cleaned my ship",
                     "the ship has a clean record.", "my ship is clean now", "I cleared my notoriety", "I got my ship cleaned"):
            self.state.notoriety.mark(7, 60000)
            self.assertGreater(self.state.notoriety.level(7), 0)
            self.ask(text)
            self.assertEqual(self.state.notoriety.level(7), 0, text)
            self.assertEqual(self.topic() or "", "")        # (the clean answer is not a follow-up topic)

    def test_other_ships_are_left_alone(self):
        self.state.notoriety.mark(9, 60000)
        self.ask("I've cleaned my ship")
        self.assertGreater(self.state.notoriety.level(9), 0)

    def test_chat_about_cleaning_something_else_is_not_stolen(self):
        self.state.notoriety.mark(7, 60000)
        self.ask("I cleaned the kitchen")
        self.assertGreater(self.state.notoriety.level(7), 0)


class CleanTargetTests(unittest.TestCase):
    def setUp(self):
        self.processor, self.bus, self.heard = make_processor()
        self.state = self.processor.state

    def scan(self, stage, **extra):
        entry = {"event": "ShipTargeted", "TargetLocked": True, "ScanStage": stage, "Ship": "cobramkiii",
                 "Ship_Localised": "Cobra Mk III", "PilotName_Localised": "Dave"}
        entry.update(extra)
        self.processor.handle_line(json.dumps(entry))
        return [e for e in self.heard if e.name == "ShipTargeted"][-1].data

    def test_red_alert_calls_a_clean_target_once(self):
        self.state.red_alert_provider = lambda: True
        data = self.scan(2, LegalStatus="Clean")
        self.assertEqual(data["Announce"], "clean")
        self.assertEqual(line_keys.keys_for(SimpleNamespace(name="ShipTargeted", data=data)), ["ShipTargeted_Clean"])
        self.assertEqual(self.scan(3, LegalStatus="Clean")["Announce"], "")

    def test_hardpoints_out_counts_too(self):
        self.state.status_flags = 1 << 6
        self.scan(0)
        self.assertEqual(self.scan(3, LegalStatus="Clean")["Announce"], "clean")

    def test_quiet_when_nothing_is_wrong(self):
        self.assertEqual(self.scan(3, LegalStatus="Clean")["Announce"], "")

    def test_a_wanted_target_still_gets_the_bounty_call(self):
        self.state.red_alert_provider = lambda: True
        data = self.scan(3, LegalStatus="Wanted", Bounty=48000)
        self.assertEqual(data["Announce"], "bounty")
        self.assertEqual(data["BountyText"], "48,000")

    def test_a_new_clean_target_is_called_again(self):
        self.state.red_alert_provider = lambda: True
        self.scan(2, LegalStatus="Clean")
        data = self.scan(2, LegalStatus="Clean", Ship="vulture", Ship_Localised="Vulture", PilotName_Localised="Eve")
        self.assertEqual(data["Announce"], "clean")

    def test_a_broken_provider_is_harmless(self):
        def boom():
            raise RuntimeError("no")
        self.state.red_alert_provider = boom
        self.assertEqual(self.scan(2, LegalStatus="Clean")["Announce"], "")

    def test_the_lines_exist(self):
        from tests.test_dialogue import real_dialogue
        self.assertTrue(real_dialogue().pool("ShipTargeted_Clean", "", True, False))


if __name__ == "__main__":
    unittest.main()
