import unittest
from types import SimpleNamespace

from navigation.jump_countdown import JumpCountdown


class FakeSpeech:
    def __init__(self):
        self.said = []

    def say(self, text=None, **kwargs):
        self.said.append((text, kwargs))
        return True


def start(kind="Hyperspace"):
    return SimpleNamespace(name="StartJump", data={"JumpType": kind})


class Rig:
    def __init__(self, enabled=True):
        self.speech = FakeSpeech()
        self.settings = SimpleNamespace(get=lambda key, default=None: enabled if key == "speech.enabled" else default)
        self.count = JumpCountdown(None, lambda: self.speech, None, self.settings)


class JumpCountdownTests(unittest.TestCase):
    def test_one_line_with_a_beat_between_each_number_and_the_ending(self):
        rig = Rig()
        rig.count.on_start(start())
        text, kwargs = rig.speech.said[0]
        self.assertEqual(text, "Four.||Three.||Two.||One.||Engage.")
        self.assertEqual(kwargs["event_name"], "jump_countdown")

    def test_supercruise_counts_too(self):
        rig = Rig()
        rig.count.on_start(start("Supercruise"))
        self.assertTrue(rig.speech.said[0][0].startswith("Four.||Three.||Two.||One.||"))

    def test_the_ending_comes_from_her_varied_lines(self):
        rig = Rig()
        rig.count.dialogue = SimpleNamespace(pick=lambda key, *a: SimpleNamespace(text="Drive engaged."))
        rig.count.on_start(start())
        self.assertEqual(rig.speech.said[0][0], "Four.||Three.||Two.||One.||Drive engaged.")

    def test_it_is_not_left_waiting(self):
        rig = Rig()
        rig.count.on_start(start())
        self.assertLessEqual(rig.speech.said[0][1]["max_age"], 2)

    def test_other_jump_types_stay_silent(self):
        rig = Rig()
        rig.count.on_start(start("Something"))
        self.assertEqual(rig.speech.said, [])

    def test_stop_and_speech_off_silence_it(self):
        rig = Rig()
        rig.count.stop()
        rig.count.on_start(start())
        self.assertEqual(rig.speech.said, [])
        off = Rig(enabled=False)
        off.count.on_start(start())
        self.assertEqual(off.speech.said, [])


if __name__ == "__main__":
    unittest.main()


class FastLookTests(unittest.TestCase):
    def test_charging_reads_the_journal_fast_and_the_jump_start_stops_it(self):
        calls = []
        rig = Rig()
        rig.count.monitor_provider = lambda: SimpleNamespace(look_fast=calls.append)
        rig.count.on_charging()
        rig.count.on_start(start())
        self.assertEqual(calls, [25.0, 0])

    def test_no_monitor_is_fine(self):
        rig = Rig()
        rig.count.on_charging()
        rig.count.on_start(start())
        self.assertEqual(len(rig.speech.said), 1)


class FakeTimer:
    made = []

    def __init__(self, delay, function, args=()):
        self.delay, self.function, self.args, self.cancelled, self.daemon = delay, function, args, False, False
        FakeTimer.made.append(self)

    def start(self):
        pass

    def cancel(self):
        self.cancelled = True

    def fire(self):
        if not self.cancelled:
            self.function(*self.args)


class WitchSpaceLoreTests(unittest.TestCase):
    def make(self):
        FakeTimer.made = []
        rig = Rig()
        rig.count.timer_factory = FakeTimer
        rig.count.settings = SimpleNamespace(get=lambda key, default=None: 1 if key == "speech.witch_space_lore_every" else default)
        rig.count.dialogue = SimpleNamespace(pick=lambda key, *a: SimpleNamespace(text="Fact." if key == "Witch_Space_Lore" else "Engage."))
        return rig

    def test_a_hyperspace_jump_says_one_fact_in_the_tunnel(self):
        rig = self.make()
        rig.count.on_start(start())
        self.assertEqual(FakeTimer.made[-1].delay, 8.0)
        FakeTimer.made[-1].fire()
        text, kwargs = rig.speech.said[-1]
        self.assertEqual(text, "Fact.")
        self.assertEqual(kwargs["event_name"], "witch_lore")
        self.assertLessEqual(kwargs["max_age"], 3)

    def test_supercruise_has_no_lore(self):
        rig = self.make()
        rig.count.on_start(start("Supercruise"))
        self.assertEqual(FakeTimer.made, [])

    def test_arriving_first_cancels_it(self):
        rig = self.make()
        rig.count.on_start(start())
        rig.count.on_arrival()
        FakeTimer.made[-1].fire()
        self.assertEqual(len(rig.speech.said), 1)

    def test_the_setting_turns_it_off(self):
        rig = self.make()
        rig.count.settings = SimpleNamespace(get=lambda key, default=None: False if key == "speech.witch_space_lore" else (1 if key == "speech.witch_space_lore_every" else default))
        rig.count.on_start(start())
        FakeTimer.made[-1].fire()
        self.assertEqual(len(rig.speech.said), 1)

    def test_only_every_third_jump_by_default(self):
        FakeTimer.made = []
        rig = Rig()
        rig.count.timer_factory = FakeTimer
        for _ in range(7):
            rig.count.on_start(start())
        self.assertEqual(len(FakeTimer.made), 2)                 # the 3rd and the 6th

    def test_the_lore_lines_are_short_and_clean(self):
        import json
        lines = json.load(open("voicepacks/default/jumps.json", encoding="utf8"))["Witch_Space_Lore"]
        self.assertGreaterEqual(len(lines), 60)
        self.assertEqual(len(lines), len(set(lines)))
        for line in lines:
            self.assertLessEqual(len(line), 105, line)        # about seven seconds: it must be finished before the arrival
            self.assertNotIn("{", line)
