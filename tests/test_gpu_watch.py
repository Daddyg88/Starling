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


class WindowsCounterTests(unittest.TestCase):
    COUNTERS = ('"(PDH-CSV 4.0)","\\\\PC\\GPU Process Memory(pid_10_luid_0x0_0x1_phys_0)\\Dedicated Usage",'
                '"\\\\PC\\GPU Process Memory(pid_20_luid_0x0_0x1_phys_0)\\Dedicated Usage",'
                '"\\\\PC\\GPU Process Memory(pid_20_luid_0x0_0x1_phys_1)\\Dedicated Usage",'
                '"\\\\PC\\GPU Process Memory(pid_30_luid_0x0_0x1_phys_0)\\Dedicated Usage"\n'
                '"12/24/2026 22:20:00.100","4294967296","524288000","209715200","10485760"\n'
                'Exiting, please wait...  The command completed successfully.\n')
    TASKS = '"EliteDangerous64.exe","10","Console","1","900,000 K"\n"pythonw.exe","20","Console","1","90,000 K"\n"obs64.exe","30","Console","1","5 K"\n'

    def test_counters_are_added_per_program_in_megabytes(self):
        self.assertEqual(gpu_watch.parse_process_counters(self.COUNTERS), {10: 4096, 20: 700, 30: 10})

    def test_garbage_gives_nothing(self):
        for text in ("", None, "Error: no valid counters.", "a,b\n", "x"):
            self.assertEqual(gpu_watch.parse_process_counters(text), {})

    def test_text_names_programs_and_totals_hers(self):
        text = gpu_watch.process_text({10: 4096, 20: 700, 30: 10}, gpu_watch.parse_tasks(self.TASKS))
        self.assertEqual(text, "EliteDangerous64.exe 4096 MB, pythonw.exe 700 MB; her programs (python/pythonw/llama) together 700 MB")

    def test_unknown_program_is_shown_by_number(self):
        self.assertIn("pid 99 600 MB", gpu_watch.process_text({99: 600}, {}))

    def test_summary_and_busy_lines_log_the_windows_counters(self):
        clock = Clock()

        def run(command):
            if "--query-gpu=utilization.gpu,memory.used,memory.total" in command:
                out = "99, 7600, 8192"
            elif command[0] == "typeperf":
                out = self.COUNTERS
            elif command[0] == "tasklist":
                out = self.TASKS
            else:
                out = ""
            return types.SimpleNamespace(returncode=0, stdout=out)
        watch = GpuWatch(lambda: None, run=run, clock=clock)
        with self.assertLogs("starling.gpu_watch", "INFO") as seen:
            for _ in range(3):
                watch.step()
                clock.now += 30.0
            clock.now = 601.0
            watch.step()
        joined = " ".join(seen.output)
        self.assertIn("(Windows counters, while busy): EliteDangerous64.exe 4096 MB", joined)
        self.assertIn("(Windows counters, summary)", joined)

    def test_a_failing_windows_tool_is_quiet(self):
        def run(command):
            if command[0] == "typeperf":
                raise OSError("no typeperf")
            return types.SimpleNamespace(returncode=0, stdout="40, 3000, 8192")
        watch = GpuWatch(lambda: None, run=run, clock=Clock())
        self.assertEqual(watch.read_processes(), "")


class EngineCounterTests(unittest.TestCase):
    HEAD = ('"t","\\\\PC\\GPU Engine(pid_10_luid_0x0_0x1_phys_0_eng_0_engtype_3D)\\Utilization Percentage",'
            '"\\\\PC\\GPU Engine(pid_10_luid_0x0_0x1_phys_0_eng_1_engtype_Copy)\\Utilization Percentage",'
            '"\\\\PC\\GPU Engine(pid_20_luid_0x0_0x1_phys_0_eng_0_engtype_Compute_0)\\Utilization Percentage",'
            '"\\\\PC\\GPU Engine(pid_20_luid_0x0_0x1_phys_0_eng_2_engtype_Compute_0)\\Utilization Percentage"\n')
    TWO = HEAD + '"a","0","0","0","0"\n"b","95.5","2","1.2","0.8"\nExiting, please wait...\n'
    TASKS = '"EliteDangerous64.exe","10","Console","1","9 K"\n"pythonw.exe","20","Console","1","9 K"\n'

    def test_second_sample_is_used_and_busiest_kind_wins(self):
        self.assertEqual(gpu_watch.parse_engine_counters(self.TWO), {10: 96, 20: 2})

    def test_one_sample_would_read_zero_so_it_is_refused(self):
        self.assertEqual(gpu_watch.parse_engine_counters(self.HEAD + '"a","0","0","0","0"\n'), {})

    def test_garbage_gives_nothing(self):
        for text in ("", None, "Error", "a,b,c\n"):
            self.assertEqual(gpu_watch.parse_engine_counters(text), {})

    def test_text_names_the_busy_program_and_totals_hers(self):
        text = gpu_watch.engine_text({10: 96, 20: 2}, gpu_watch.parse_tasks(self.TASKS))
        self.assertEqual(text, "EliteDangerous64.exe 96%; her programs together 2%")

    def test_nonsense_memory_numbers_are_left_out(self):
        text = gpu_watch.process_text({1: 2300141, 10: 4000}, {1: "QmlRenderer.exe", 10: "EliteDangerous64.exe"})
        self.assertNotIn("QmlRenderer", text)
        self.assertIn("EliteDangerous64.exe 4000 MB", text)

    def test_busy_line_logs_who_keeps_the_card_busy(self):
        clock = Clock()

        def run(command):
            if "--query-gpu=utilization.gpu,memory.used,memory.total" in command:
                out = "99, 7600, 8192"
            elif command[0] == "typeperf" and "GPU Engine" in command[1]:
                out = self.TWO
            elif command[0] == "tasklist":
                out = self.TASKS
            else:
                out = ""
            return types.SimpleNamespace(returncode=0, stdout=out)
        watch = GpuWatch(lambda: None, run=run, clock=clock)
        with self.assertLogs("starling.gpu_watch", "INFO") as seen:
            for _ in range(3):
                watch.step()
                clock.now += 30.0
        self.assertIn("BUSY by program (Windows counters, while busy): EliteDangerous64.exe 96%; her programs together 2%", " ".join(seen.output))
