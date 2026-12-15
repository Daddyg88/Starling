import threading
import unittest

from core import timing
from core.event_bus import EventBus
from core.timing import JobTimer


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.saved = timing.SHARED
        self.timer = JobTimer()
        timing.SHARED = self.timer

    def tearDown(self):
        timing.SHARED = self.saved

    def test_a_watched_function_is_timed_with_its_thread(self):
        @timing.watch("demo")
        def work(x):
            """doc"""
            return x * 2
        self.assertEqual(work(4), 8)
        self.assertEqual(work.__name__, "work")
        entry = self.timer.jobs["screen.demo"]
        self.assertEqual(entry[0], 1)
        self.assertIn(threading.current_thread().name, self.timer._where["screen.demo"])

    def test_it_is_timed_even_when_the_function_fails_and_the_error_still_comes_out(self):
        @timing.watch("boom")
        def work():
            raise ValueError("x")
        with self.assertRaises(ValueError):
            work()
        self.assertEqual(self.timer.jobs["screen.boom"][0], 1)

    def test_with_no_timer_it_just_runs(self):
        timing.SHARED = None

        @timing.watch("none")
        def work():
            return 5
        self.assertEqual(work(), 5)

    def test_a_slow_screen_read_is_reported_at_a_lower_limit_than_other_jobs(self):
        with self.assertLogs("starling.timing", "INFO") as logs:
            self.timer.record("screen.find_tab", 0.2, "MainThread")
        self.assertIn("Slow job: screen.find_tab took 0.20 s (MainThread)", logs.output[0])
        with self.assertNoLogs("starling.timing", "INFO"):
            self.timer.record("something.else", 0.2)

    def test_the_report_has_a_screen_reading_line(self):
        self.timer.record("screen.capture", 0.05, "Thread-7")
        self.timer.record("screen.capture", 0.07, "Thread-7")
        self.timer.record("other", 0.01)
        with self.assertLogs("starling.timing", "INFO") as logs:
            self.timer.report()
        text = "\n".join(logs.output)
        self.assertIn("Screen reading, last", text)
        self.assertIn("capture 2 x, 0.1 s in all, longest 0.07 s (on Thread-7)", text)

    def test_the_event_bus_shares_its_timer(self):
        bus = EventBus()
        self.assertIs(timing.SHARED, bus.timer)

    def test_the_real_readers_are_watched(self):
        from control import panel_reader, role_reader, role_walk
        from navigation import radar_read
        for function in (panel_reader.capture_screen, panel_reader.find_tab, panel_reader.find_button, panel_reader.find_list_row,
                         role_reader.lit_button, role_reader.selected_tab, role_reader.focus_button, role_walk.read_all, radar_read.find_icons):
            self.assertTrue(hasattr(function, "__wrapped__"), function.__name__)


if __name__ == "__main__":
    unittest.main()
