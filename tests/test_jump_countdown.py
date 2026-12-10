import unittest
from types import SimpleNamespace

from navigation.jump_countdown import JumpCountdown


class FakeClock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeSpeech:
    def __init__(self, clock):
        self.said, self.clock = [], clock

    def say(self, text=None, **kwargs):
        self.said.append((round(self.clock.now - 100.0, 1), text, kwargs))
        return True


def start(kind="Hyperspace"):
    return SimpleNamespace(name="StartJump", data={"JumpType": kind})


class Rig:
    def __init__(self):
        self.clock = FakeClock()
        self.speech = FakeSpeech(self.clock)
        self.settings = SimpleNamespace(get=lambda key, default=None: default)
        self.count = JumpCountdown(None, lambda: self.speech, None, self.settings,
                                   clock=self.clock, sleep=self.clock.sleep, spawn=lambda work: work())


class JumpCountdownTests(unittest.TestCase):
    def test_counts_four_to_one_from_start_jump_then_engage_before_the_jump(self):
        rig = Rig()
        rig.count.on_start(start())
        self.assertEqual([(t, w) for t, w, _ in rig.speech.said],
                         [(0.0, "Four."), (1.0, "Three."), (2.0, "Two."), (3.0, "One."), (4.0, "Engage.")])

    def test_supercruise_counts_too(self):
        rig = Rig()
        rig.count.on_start(start("Supercruise"))
        self.assertEqual([w for _, w, _ in rig.speech.said][:4], ["Four.", "Three.", "Two.", "One."])
        self.assertEqual(len(rig.speech.said), 5)

    def test_other_jump_types_are_ignored(self):
        rig = Rig()
        rig.count.on_start(start("Something"))
        self.assertEqual(rig.speech.said, [])

    def test_lines_never_wait_long(self):
        rig = Rig()
        rig.count.on_start(start())
        for _t, _w, kwargs in rig.speech.said:
            self.assertEqual(kwargs["event_name"], "jump_countdown")
            self.assertLessEqual(kwargs["max_age"], 2)

    def test_a_new_jump_cancels_the_old_count(self):
        rig = Rig()
        rig.count.spawn = lambda work: None
        rig.count.on_start(start())
        first = rig.count._run
        rig.count.on_start(start())
        self.assertNotEqual(first, rig.count._run)

    def test_stop_silences_it(self):
        rig = Rig()
        rig.count.stop()
        rig.count.on_start(start())
        self.assertEqual(rig.speech.said, [])

    def test_late_numbers_are_skipped(self):
        rig = Rig()
        started = rig.clock()
        rig.clock.now += 2.5                                   # we noticed 2.5 s late
        rig.count._count(rig.count._run, started, "Hyperspace")
        self.assertIn("One.", [w for _, w, _ in rig.speech.said])
        self.assertNotIn("Four.", [w for _, w, _ in rig.speech.said])
        self.assertNotIn("Three.", [w for _, w, _ in rig.speech.said])


if __name__ == "__main__":
    unittest.main()
