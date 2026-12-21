import types
import unittest

from core import gpu_watch
from core.gpu_watch import GpuWatch


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def runner(*outputs):
    items = list(outputs)

    def run(command):
        value = items.pop(0) if len(items) > 1 else items[0]
        if isinstance(value, Exception):
            raise value
        return types.SimpleNamespace(returncode=0 if value is not None else 1, stdout=value or "")
    return run


class ParseTests(unittest.TestCase):
    def test_reads_the_first_card(self):
        self.assertEqual(gpu_watch.parse("97, 5120, 8192\n12, 100, 4096\n"), (97, 5120, 8192))

    def test_garbage_is_none(self):
        for text in ("", None, "no devices", "a, b, c"):
            self.assertIsNone(gpu_watch.parse(text))


class WatchTests(unittest.TestCase):
    def make(self, *outputs, listener=None):
        clock = Clock()
        watch = GpuWatch(lambda: listener, run=runner(*outputs), clock=clock)
        return watch, clock

    def test_no_card_stops_quietly(self):
        watch, _ = self.make(FileNotFoundError("nvidia-smi"))
        self.assertFalse(watch.step())
        watch2, _ = self.make(None)
        self.assertFalse(watch2.step())

    def test_summary_line_every_ten_minutes_with_listening_work(self):
        listener = types.SimpleNamespace(transcribed=0, transcribe_seconds=0.0)
        watch, clock = self.make("40, 3000, 8192", listener=listener)
        with self.assertLogs("starling.gpu_watch", "INFO") as seen:
            watch.step()
            listener.transcribed, listener.transcribe_seconds = 7, 2.5
            clock.now = 601.0
            watch.step()
        text = " ".join(seen.output)
        self.assertIn("busy 40% on average", text)
        self.assertIn("7 sounds", text)
        self.assertEqual(watch.readings, [])
        self.assertEqual(watch._listening(), (7, 2.5))

    def test_first_summary_comes_after_two_minutes_then_ten(self):
        watch, clock = self.make("30, 1000, 8192")
        with self.assertLogs("starling.gpu_watch", "INFO") as seen:
            clock.now = 130.0
            watch.step()
            clock.now = 400.0
            watch.step()                       # only 270 s since the first: no second line yet
            clock.now = 130.0 + 601.0
            watch.step()
        lines = [line for line in seen.output if "Graphics card, last" in line]
        self.assertEqual(len(lines), 2)

    def test_busy_line_after_three_readings_once_per_ten_minutes(self):
        watch, clock = self.make("95, 7000, 8192")
        with self.assertLogs("starling.gpu_watch", "INFO") as seen:
            for i in range(8):
                clock.now = i * 30.0
                watch.step()
        busy = [line for line in seen.output if "at 90% or more" in line]
        self.assertEqual(len(busy), 1)

    def test_a_dip_resets_the_streak(self):
        watch, clock = self.make("95, 1, 2", "95, 1, 2", "20, 1, 2", "95, 1, 2", "95, 1, 2")
        for i in range(5):
            clock.now = i * 30.0
            watch.step()
        self.assertLess(watch._streak, 3)

    def test_listener_without_counters_is_fine(self):
        watch, _ = self.make("10, 1, 2", listener=object())
        self.assertEqual(watch._listening(), (0, 0.0))


class ListenerCountersTests(unittest.TestCase):
    def test_listener_has_counters(self):
        import inspect
        from stt import listener
        source = inspect.getsource(listener.Listener)
        self.assertIn("self.transcribed += 1", source)
        self.assertIn("self.transcribe_seconds += took", source)


if __name__ == "__main__":
    unittest.main()


class PerProgramTests(unittest.TestCase):
    def test_programs_with_the_same_name_are_added_and_na_is_left_out(self):
        text = ("1200, C:\\Games\\EliteDangerous64.exe, 4100\n"
                "3300, C:\\Python312\\python.exe, 900\n"
                "3400, C:\\Python312\\python.exe, 1000\n"
                "5000, C:\\obs\\obs64.exe, [N/A]\n")
        self.assertEqual(gpu_watch.parse_apps(text), {"EliteDangerous64.exe": 4100, "python.exe": 1900})

    def test_text_lists_biggest_first_and_says_so_when_empty(self):
        self.assertEqual(gpu_watch.apps_text({"a.exe": 100, "b.exe": 900}), "b.exe 900 MB, a.exe 100 MB")
        self.assertIn("does not say", gpu_watch.apps_text({}))
        self.assertEqual(gpu_watch.parse_apps(None), {})

    def test_summary_also_logs_memory_by_program(self):
        clock = Clock()

        def run(command):
            out = "40, 3000, 8192" if "--query-gpu=utilization.gpu,memory.used,memory.total" in command else "9, x\\python.exe, 1500"
            return types.SimpleNamespace(returncode=0, stdout=out)
        watch = GpuWatch(lambda: None, run=run, clock=clock)
        with self.assertLogs("starling.gpu_watch", "INFO") as seen:
            watch.step()
            clock.now = 601.0
            watch.step()
        self.assertIn("by program: python.exe 1500 MB", " ".join(seen.output))
        self.assertEqual(watch.apps, {"python.exe": 1500})
