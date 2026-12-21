"""0.96.287: waits that follow Status.json (GuiFocus) instead of a fixed time, with a floor and a fallback."""
import unittest

from journal.game_state import GameState
from tests import test_macros


def runner(gui_sequence, seen=True, on=True):
    t = test_macros.MacroTests()
    r = t.build()
    state = GameState()
    state.status_seen = seen
    readings = list(gui_sequence)

    class Live:
        def __getattr__(self, name):
            return getattr(state, name)

        @property
        def gui_focus(self):
            return readings.pop(0) if len(readings) > 1 else readings[0]
    r.state_provider = lambda: Live()
    r.settings.set("controls.status_waits", on)
    slept = []
    r.sleep = slept.append
    return r, slept


class Waits(unittest.TestCase):
    def test_stops_as_soon_as_the_screen_changed(self):
        r, slept = runner([5, 5, 0])                      # still on the screen, still, then closed
        gui = r._wait_for_gui(lambda g: g == 0, 1.2, 0.4)
        self.assertEqual(gui, 0)
        self.assertLess(sum(slept), 1.2)
        self.assertGreaterEqual(sum(slept), 0.4)          # the floor is always waited

    def test_never_longer_than_the_old_time(self):
        r, slept = runner([5])
        r._wait_for_gui(lambda g: g == 0, 1.2, 0.4)
        self.assertLessEqual(sum(slept), 1.25)

    def test_unreadable_status_waits_the_old_time_in_one_go(self):
        r, slept = runner([0], seen=False)
        r._wait_for_gui(lambda g: True, 1.2, 0.4)
        self.assertEqual(slept, [1.2])

    def test_switched_off_waits_the_old_time(self):
        r, slept = runner([0], on=False)
        r._wait_for_gui(lambda g: True, 1.6, 0.5)
        self.assertEqual(slept, [1.6])

    def test_status_going_unreadable_midway_finishes_the_old_wait(self):
        r, slept = runner([5, "?"])
        r._wait_for_gui(lambda g: g == 0, 1.2, 0.4)
        self.assertAlmostEqual(sum(slept), 1.2, places=2)

    def test_the_switch_exists_with_a_default(self):
        from core.settings import DEFAULTS
        self.assertTrue(DEFAULTS["controls"]["status_waits"])
        with open("ui/settings_model.py", encoding="utf-8") as handle:
            self.assertIn("controls.status_waits", handle.read())


if __name__ == "__main__":
    unittest.main()
