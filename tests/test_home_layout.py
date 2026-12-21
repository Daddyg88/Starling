"""0.96.291: the Home page at the normal (not full screen) window size. A real screenshot showed the Current system card and the three
status tiles cut off ("Lo", "In", "2.", "JOURNA"), because the ship status card was about 390 px wide and left the middle column only
about 330. The ship card is slimmer now and narrow windows move it (and the quick actions) under the middle."""

import importlib
import sys
import unittest
from unittest import mock

from tests.test_commands import ControlsTestScreenTests


class HomeLayoutTests(unittest.TestCase):
    def setUp(self):
        self.saved = sys.modules.get("customtkinter")
        self.fake = mock.MagicMock()
        self.fake.CTkCanvas.return_value.winfo_width.return_value = 800
        self.fake.CTkCanvas.return_value.winfo_height.return_value = 78
        sys.modules["customtkinter"] = self.fake
        self.addCleanup(lambda: sys.modules.pop("customtkinter", None) if self.saved is None
                        else sys.modules.__setitem__("customtkinter", self.saved))
        import ui.dashboard as dashboard
        importlib.reload(dashboard)
        self.dashboard = dashboard
        self.app = ControlsTestScreenTests().make()[0]

    def test_the_ship_progress_bars_are_short_so_the_card_stays_slim(self):
        self.dashboard.Dashboard(self.app)
        widths = [call.kwargs.get("width") for call in self.fake.CTkProgressBar.call_args_list]
        self.assertGreaterEqual(len(widths), 4)
        self.assertTrue(all(w is not None and w <= 80 for w in widths[:4]), widths)   # the four ship bars; the default of 200 made the card 390 px wide

    def test_the_middle_column_has_a_minimum_width(self):
        d = self.dashboard.Dashboard(self.app)
        frame = d.page_frames["home"]
        calls = [c for c in frame.grid_columnconfigure.call_args_list if c.args and c.args[0] == 1]
        self.assertTrue(any(c.kwargs.get("minsize") == self.dashboard.HOME_MIDDLE_MIN for c in calls))

    def test_a_narrow_window_moves_the_right_cards_underneath_and_back(self):
        d = self.dashboard.Dashboard(self.app)
        ship, quick = mock.MagicMock(), mock.MagicMock()             # (the pretend window library hands every card the same object, so use two of our own)
        d._home_widgets["ship_card"], d._home_widgets["quick_card"] = ship, quick
        d._home_fit(self.dashboard.HOME_COMPACT_BELOW + 200)        # wide: nothing moves
        ship.grid_configure.assert_not_called()
        d._home_fit(self.dashboard.HOME_COMPACT_BELOW - 100)        # narrow: both drop under the middle
        self.assertEqual(ship.grid_configure.call_args.kwargs["row"], 2)
        self.assertEqual(quick.grid_configure.call_args.kwargs["row"], 3)
        self.assertEqual(ship.grid_configure.call_args.kwargs["columnspan"], 2)
        ship.grid_configure.reset_mock()
        d._home_fit(self.dashboard.HOME_COMPACT_BELOW + 20)         # just above the line: stays put (no flicker while dragging)
        ship.grid_configure.assert_not_called()
        d._home_fit(self.dashboard.HOME_COMPACT_BELOW + 100)        # clearly wide again: back to the right-hand column
        self.assertEqual(ship.grid_configure.call_args.kwargs["column"], 2)
        self.assertEqual(quick.grid_configure.call_args.kwargs["row"], 1)

    def test_a_width_of_zero_is_ignored(self):
        d = self.dashboard.Dashboard(self.app)
        d._home_fit(0)
        self.assertFalse(d._home_compact)

    def test_the_default_window_is_wide_enough_for_the_normal_layout(self):
        from ui import theme as T
        window = int(T.WINDOW_SIZE.split("x")[0])
        page = window - T.SIDEBAR_WIDTH - 60                        # sidebar, margins and the scroll bar
        self.assertGreaterEqual(page, self.dashboard.HOME_COMPACT_BELOW)


if __name__ == "__main__":
    unittest.main()
