import unittest

from core import gpu_limit, vram_guard
from core.gpu_watch import GpuWatch
from core.vram_guard import VramGuard

TOTAL = 8192


class Clock:
    def __init__(self):
        self.now = 10000.0

    def __call__(self):
        return self.now


class Harness:
    def __init__(self, **kwargs):
        self.clock = Clock()
        self.applied = []
        self.busy = False
        self.guard = VramGuard(self.apply, busy=lambda: self.busy, clock=self.clock, **kwargs)

    def apply(self, level):
        if self.busy:
            return False
        self.applied.append(level)
        return True

    def readings(self, used, count, every=30.0):
        for _ in range(count):
            self.guard.feed(used, TOTAL)
            self.clock.now += every


class GuardTests(unittest.TestCase):
    def test_a_station_sized_squeeze_is_now_caught(self):
        """0.96.293: at docking the card sat at 566 MB free and the old 500 MB limit never fired."""
        h = Harness()
        h.readings(8192 - 566, 2)
        self.assertEqual(h.applied, [1])
        self.assertEqual(vram_guard.LOW_FREE_MB, 900)

    def test_a_comfortable_card_is_left_alone(self):
        h = Harness()
        h.readings(7150, 50)                                  # 1042 MB free, a normal game session
        self.assertEqual(h.applied, [])

    def test_tight_for_two_readings_steps_down_once(self):
        h = Harness()
        h.readings(7900, 1)
        self.assertEqual(h.applied, [])                       # not yet: one reading is a blip
        h.readings(7900, 1)
        self.assertEqual(h.applied, [1])
        self.assertEqual(h.guard.level, 1)
        h.readings(7900, 4)                                   # inside the cool-down: no second step yet
        self.assertEqual(h.applied, [1])

    def test_a_single_blip_resets_the_count(self):
        h = Harness()
        h.readings(7900, 1)
        h.readings(7000, 1)
        h.readings(7900, 1)
        self.assertEqual(h.applied, [])

    def test_still_tight_after_the_cool_down_goes_to_the_processor(self):
        h = Harness()
        h.readings(7900, 2)
        h.readings(7900, 12)
        self.assertEqual(h.applied, [1, 2])
        h.readings(7900, 30)
        self.assertEqual(h.applied, [1, 2])                   # level 2 is the bottom

    def test_it_never_restarts_the_chat_in_the_middle_of_an_answer(self):
        h = Harness()
        h.busy = True
        h.readings(7900, 5)
        self.assertEqual(h.applied, [])
        h.busy = False
        h.readings(7900, 1)
        self.assertEqual(h.applied, [1])                      # the next reading after she finished

    def test_going_back_up_needs_room_for_long_enough(self):
        h = Harness()
        h.readings(7900, 2)                                   # down to level 1
        h.readings(7100, 2)                                   # (measures that the step gave back 800 MB)
        h.readings(6500, 8)                                   # 1692 free: less than 800 + 700 needed? no: more, but not for long enough yet
        self.assertEqual(h.applied, [1])
        h.readings(6500, 25)
        self.assertEqual(h.applied, [1, 0])
        self.assertEqual(h.guard.level, 0)

    def test_not_enough_room_never_goes_back_up(self):
        h = Harness()
        h.readings(7900, 2)
        h.readings(7150, 200)                                 # 1042 free: more than 'tight' but not enough for the step back
        self.assertEqual(h.applied, [1])

    def test_flapping_makes_it_wait_longer(self):
        h = Harness()
        h.readings(7900, 2)
        h.readings(4000, 40)                                  # plenty of room: back up
        self.assertEqual(h.applied, [1, 0])
        h.readings(7900, 2)                                   # tight again soon after going up
        self.assertEqual(h.applied, [1, 0, 1])
        self.assertEqual(h.guard.restore_wait, 2 * vram_guard.RESTORE_WAIT)

    def test_it_does_nothing_when_switched_off_or_the_chat_is_not_on_the_card(self):
        h = Harness(enabled=lambda: False)
        h.readings(8100, 10)
        self.assertEqual(h.applied, [])
        h = Harness(possible=lambda: False)
        h.readings(8100, 10)
        self.assertEqual(h.applied, [])

    def test_a_failing_change_is_not_remembered_as_done(self):
        clock = Clock()
        guard = VramGuard(lambda level: 1 / 0, clock=clock)
        for _ in range(5):
            guard.feed(8000, TOTAL)
            clock.now += 30
        self.assertEqual(guard.level, 0)


class LevelTests(unittest.TestCase):
    def tearDown(self):
        gpu_limit.set_chat_level(0)
        gpu_limit.set_percent(100)

    def test_levels_change_the_share_on_the_card(self):
        gpu_limit.set_percent(70)
        gpu_limit.set_chat_level(0)
        self.assertEqual(gpu_limit.chat_percent(), 70)
        full = gpu_limit.gpu_layers(None)
        gpu_limit.set_chat_level(1)
        self.assertEqual(gpu_limit.chat_percent(), 35)
        self.assertLess(gpu_limit.gpu_layers(None), full)
        gpu_limit.set_chat_level(2)
        self.assertEqual(gpu_limit.chat_percent(), 0)

    def test_an_explicit_percent_is_not_changed_by_the_level(self):
        gpu_limit.set_chat_level(1)
        self.assertEqual(gpu_limit.gpu_layers(None, percent_now=100), 99)


class WiringTests(unittest.TestCase):
    def test_the_graphics_card_log_feeds_the_guard(self):
        class Done:
            returncode = 0
            stdout = "50, 7900, 8192\n"
        watch = GpuWatch(run=lambda command: Done())
        seen = []
        watch.on_reading.append(lambda used, total: seen.append((used, total)))
        watch.on_reading.append(lambda used, total: 1 / 0)             # a broken listener must not stop the log
        self.assertTrue(watch.step())
        self.assertEqual(seen, [(7900, 8192)])

    def test_the_chat_reloads_with_the_new_level(self):
        from core.settings import DEFAULTS
        from personality.llm import LocalLLM

        class Settings(dict):
            def get(self, key, default=None):
                return dict.get(self, key, default)
        llm = LocalLLM(Settings({"llm.use_gpu": True, "llm.keep_loaded": False}))
        self.assertTrue(llm.gpu_possible())
        closed = []

        class Model:
            def close(self):
                closed.append(1)
        llm._model = Model()
        llm._busy = True
        self.assertFalse(llm.reload_for_memory())                      # never in the middle of an answer
        self.assertEqual(closed, [])
        llm._busy = False
        self.assertTrue(llm.reload_for_memory())
        self.assertEqual(closed, [1])
        self.assertIsNone(llm._model)
        self.assertFalse(LocalLLM(Settings({"llm.use_gpu": True, "gpu.gentle": True})).gpu_possible())

    def test_the_setting_exists_and_defaults_on(self):
        from core import settings
        from ui import settings_model
        self.assertTrue(settings.DEFAULTS["gpu"]["guard"])
        keys = [f.key for page in settings_model.build_pages() for f in page.fields]
        self.assertIn("gpu.guard", keys)


if __name__ == "__main__":
    unittest.main()
