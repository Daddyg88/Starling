"""0.96.288: a long settings page (What she reacts to, 200+ rows) is built when it is opened, a few rows at a time, not before the
dashboard window shows. Before this the window could stay invisible for minutes on a slower computer."""

import importlib
import sys
import unittest
from unittest import mock

from tests.test_commands import ControlsTestScreenTests
from ui.lazy_rows import CHUNK, LazyRows


class LazyRowsTests(unittest.TestCase):
    def make(self, count=30, chunk=10, fail_at=None):
        built, queue = [], []

        def build_one(index, item):
            if index == fail_at:
                raise ValueError("boom")
            built.append((index, item))

        done = []
        rows = LazyRows(["r%d" % n for n in range(count)], build_one, queue.append, chunk=chunk, on_done=lambda: done.append(1))
        return rows, built, queue, done

    def run_queue(self, queue):
        while queue:
            queue.pop(0)()

    def test_nothing_is_built_until_started(self):
        rows, built, queue, _ = self.make()
        self.assertEqual(built, [])
        self.assertEqual(queue, [])
        self.assertFalse(rows.started)

    def test_first_chunk_now_the_rest_a_chunk_at_a_time(self):
        rows, built, queue, done = self.make(count=30, chunk=10)
        rows.start()
        self.assertEqual(len(built), 10)
        self.assertEqual(len(queue), 1)                      # one later step is waiting
        queue.pop(0)()
        self.assertEqual(len(built), 20)
        self.run_queue(queue)
        self.assertEqual([i for i, _ in built], list(range(30)))     # every row once, in order
        self.assertTrue(rows.done)
        self.assertEqual(done, [1])

    def test_starting_twice_builds_nothing_twice(self):
        rows, built, queue, _ = self.make()
        rows.start()
        rows.start()
        self.run_queue(queue)
        self.assertEqual(len(built), 30)
        self.assertEqual(len({i for i, _ in built}), 30)

    def test_finish_builds_the_rest_at_once_and_later_steps_do_nothing(self):
        rows, built, queue, done = self.make(count=25, chunk=10)
        rows.start()
        rows.finish()
        self.assertEqual(len(built), 25)
        self.run_queue(queue)                                # the step that was already waiting finds nothing left
        self.assertEqual(len(built), 25)
        self.assertEqual(done, [1])                           # on_done runs once

    def test_one_bad_row_is_skipped_and_the_rest_still_build(self):
        rows, built, queue, done = self.make(count=12, chunk=5, fail_at=3)
        rows.start()
        self.run_queue(queue)
        self.assertEqual([i for i, _ in built], [n for n in range(12) if n != 3])
        self.assertEqual(done, [1])

    def test_if_scheduling_fails_the_rest_is_built_straight_away(self):
        built = []
        rows = LazyRows(range(25), lambda i, item: built.append(i), mock.Mock(side_effect=RuntimeError("window gone")), chunk=10)
        rows.start()
        self.assertEqual(built, list(range(25)))

    def test_default_chunk_is_small(self):
        self.assertLessEqual(CHUNK, 20)


class DashboardOpensFastTests(unittest.TestCase):
    """The real dashboard code against a pretend window library."""

    def setUp(self):
        self.saved = sys.modules.get("customtkinter")
        fake = mock.MagicMock()
        fake.CTkCanvas.return_value.winfo_width.return_value = 800
        fake.CTkCanvas.return_value.winfo_height.return_value = 78
        sys.modules["customtkinter"] = fake
        self.addCleanup(lambda: sys.modules.pop("customtkinter", None) if self.saved is None
                        else sys.modules.__setitem__("customtkinter", self.saved))
        self.saved_tk = sys.modules.get("tkinter")
        self.tk = mock.MagicMock()
        sys.modules["tkinter"] = self.tk                      # the light rows use plain tkinter widgets
        self.addCleanup(lambda: sys.modules.pop("tkinter", None) if self.saved_tk is None
                        else sys.modules.__setitem__("tkinter", self.saved_tk))
        import ui.dashboard as dashboard
        importlib.reload(dashboard)
        self.dashboard = dashboard
        self.app = ControlsTestScreenTests().make()[0]

    def reaction_fields(self, d):
        return [f for f in d.model.field_list() if f.key.startswith("events.modes.")] if hasattr(d.model, "field_list") else \
            [f for p in d.model.pages for f in p.fields if f.key.startswith("events.modes.")]

    def widgets_made(self, d):
        return [name for name in vars(d) if name.startswith("_w_events_modes_")]

    def test_the_reactions_page_is_not_built_before_the_window_shows(self):
        d = self.dashboard.Dashboard(self.app)
        self.assertIn("reactions", d.page_frames)            # the page exists...
        self.assertEqual(self.widgets_made(d), [])           # ...but none of its 200+ rows were made yet
        self.assertIn("reactions", d._lazy)
        # the other pages are still built the usual way
        self.assertTrue(any(name.startswith("_w_speech_") for name in vars(d)))

    def test_opening_it_builds_the_first_rows_then_the_rest_in_steps(self):
        d = self.dashboard.Dashboard(self.app)
        total = len(self.reaction_fields(d))
        self.assertGreater(total, 100)
        d.show("reactions")
        first = len(self.widgets_made(d))
        self.assertGreater(first, 0)
        self.assertLess(first, total)                        # not all at once
        d.root.after.assert_called()                         # the next step was asked for
        step = d.root.after.call_args.args[1]
        for _ in range(total):                               # run the waiting steps
            if d._lazy["reactions"].done:
                break
            step()
        self.assertEqual(len(self.widgets_made(d)), total)

    def test_scrolling_to_a_setting_builds_every_row_first(self):
        d = self.dashboard.Dashboard(self.app)
        field = self.reaction_fields(d)[-1]
        page = next(p for p in d.model.pages if p.id == "reactions")
        d.goto_field("reactions", page, field)
        self.assertEqual(len(self.widgets_made(d)), len(self.reaction_fields(d)))

    def test_opening_it_twice_does_not_build_the_rows_twice(self):
        d = self.dashboard.Dashboard(self.app)
        d.show("reactions")
        made = len(self.widgets_made(d))
        d.show("home")
        d.show("reactions")
        self.assertEqual(len(self.widgets_made(d)), made)

    def test_reaction_rows_are_light_plain_widgets_not_menus(self):
        d = self.dashboard.Dashboard(self.app)
        self.tk.Button.reset_mock()
        self.tk.Label.reset_mock()
        d._open_lazy("reactions", everything=True)
        fields = self.reaction_fields(d)
        self.assertEqual(self.tk.Button.call_count, len(fields))          # one light button per event
        self.assertGreaterEqual(self.tk.Label.call_count, len(fields))    # a title (and a note) per event
        # none of the 200+ rows used the fancy drop-down menu (only the Settings set menu at the top, plus other pages' menus before this point)
        menus_for_events = [name for name in vars(d) if name.startswith("_w_events_modes_") and vars(d)[name] is not self.tk.Button.return_value]
        self.assertEqual(menus_for_events, [])

    def test_clicking_a_reaction_button_cycles_and_saves_the_choice(self):
        d = self.dashboard.Dashboard(self.app)
        d._open_lazy("reactions", everything=True)
        field = self.reaction_fields(d)[0]
        page_field = next(f for f in d.model.field_list() if f.key == field.key) if hasattr(d.model, "field_list") else field
        button = self.tk.Button.return_value
        command = button.configure.call_args_list
        cycles = [call.kwargs["command"] for call in command if "command" in call.kwargs]
        self.assertTrue(cycles)
        # run the first row's click three times: speak -> quiet -> ignore -> speak
        first = cycles[0]
        seen = []
        for _ in range(3):
            first()
            seen.append(self.app.settings.get(page_field.key))
        self.assertEqual(seen, ["quiet", "ignore", "speak"])

    def test_if_plain_tkinter_is_missing_the_normal_rows_are_used(self):
        sys.modules["tkinter"] = None                       # makes "import tkinter" fail
        importlib.reload(self.dashboard)
        d = self.dashboard.Dashboard(self.app)
        d._open_lazy("reactions", everything=True)
        self.assertEqual(len(self.widgets_made(d)), len(self.reaction_fields(d)))   # every row still exists (old style)

    def test_one_resize_watcher_per_card_and_labels_only_change_when_the_width_does(self):
        labels = []
        for _ in range(3):
            label = mock.Mock(spec=["configure"])
            label.configure = mock.Mock()
            labels.append(label)
        self.dashboard.Dashboard._rewrap(labels, 900)
        self.dashboard.Dashboard._rewrap(labels, 900)        # same width again: nothing to do
        for label in labels:
            label.configure.assert_called_once_with(wraplength=560)
        self.dashboard.Dashboard._rewrap(labels, 500)
        self.assertEqual(labels[0].configure.call_args.kwargs["wraplength"], 240)
        self.dashboard.Dashboard._rewrap(labels, "bad")      # a strange width never crashes


if __name__ == "__main__":
    unittest.main()
