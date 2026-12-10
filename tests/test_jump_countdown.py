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
