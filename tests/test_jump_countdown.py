import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from navigation.jump_countdown import JumpCountdown, CHARGING_FLAG


class FakeSpeech:
    def __init__(self, clock):
        self.said = []
        self.clock = clock

    def say(self, text=None, **kwargs):
        self.said.append((round(self.clock.now, 1), text, kwargs))
        return True


class FakeClock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Rig:
    def __init__(self, store=None, flags=CHARGING_FLAG, supercruise=False, target="Somewhere"):
        self.clock = FakeClock()
        self.speech = FakeSpeech(self.clock)
        self.state = SimpleNamespace(status_seen=True, status_flags=flags, in_supercruise=supercruise, fsd_target=target)
        self.settings = SimpleNamespace(get=lambda key, default=None: default)
        self.count = JumpCountdown(None, lambda: self.speech, None, self.settings, lambda: self.state, store,
                                   clock=self.clock, sleep=self.clock.sleep, spawn=lambda work: work())


class JumpCountdownTests(unittest.TestCase):
    def test_numbers_are_a_second_apart_and_the_one_lands_as_the_jump_starts(self):
        rig = Rig()
        rig.count.on_charging()
        words = [(t, w) for t, w, _ in rig.speech.said]
        self.assertEqual([w for _, w in words], ["Four.", "Three.", "Two.", "One."])
        times = [t for t, _ in words]
        self.assertEqual([round(b - a, 1) for a, b in zip(times, times[1:])], [1.0, 1.0, 1.0])
        self.assertAlmostEqual(times[-1], 100.0 + 14.3 - 1, places=1)          # the "One" is one second before the expected jump

    def test_numbers_are_not_left_waiting(self):
        rig = Rig()
        rig.count.on_charging()
        for _t, _w, kwargs in rig.speech.said:
            self.assertEqual(kwargs["event_name"], "jump_countdown")
            self.assertLessEqual(kwargs["max_age"], 2)

    def test_cancelling_the_charge_stops_the_numbers(self):
        rig = Rig()
        original = rig.clock.sleep

        def sleep_then_cancel(seconds):
            original(seconds)
            rig.state.status_flags = 0                       # you let go of the button
        rig.count.sleep = sleep_then_cancel
        rig.count.on_charging()
        self.assertEqual(rig.speech.said, [])

    def test_a_new_charge_cancels_the_old_countdown(self):
        rig = Rig()
        rig.count.spawn = lambda work: None                  # do not run them: just start two charges
        rig.count.on_charging()
        first = rig.count._run
        rig.count.on_charging()
        self.assertFalse(rig.count._live(first))
        self.assertTrue(rig.count._live(rig.count._run))

    def test_the_jump_starting_stops_the_counting(self):
        rig = Rig()
        rig.count.spawn = lambda work: None
        rig.count.on_charging()
        run = rig.count._run
        rig.count.on_start(SimpleNamespace(data={"JumpType": "Hyperspace"}))
        self.assertFalse(rig.count._live(run))

    def test_she_learns_the_charge_time_and_saves_it(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Path(folder) / "jump_charge.json"
            rig = Rig(store)
            rig.count.spawn = lambda work: None
            rig.count.on_charging()
            rig.clock.now += 9.0
            rig.count.on_start(SimpleNamespace(data={"JumpType": "Hyperspace"}))
            self.assertAlmostEqual(rig.count.charge_seconds("Hyperspace"), 9.0)
            self.assertEqual(json.load(open(store))["Hyperspace"], 9.0)
            again = Rig(store)                                 # remembered next time she starts
            self.assertAlmostEqual(again.count.charge_seconds("Hyperspace"), 9.0)
            self.assertAlmostEqual(again.count.charge_seconds("Supercruise"), 5.0)      # not learned yet: the starting guess

    def test_a_second_measurement_moves_it_part_of_the_way(self):
        rig = Rig()
        rig.count.spawn = lambda work: None
        for seconds in (10.0, 20.0):
            rig.count.on_charging()
            rig.clock.now += seconds
            rig.count.on_start(SimpleNamespace(data={"JumpType": "Hyperspace"}))
        self.assertAlmostEqual(rig.count.charge_seconds("Hyperspace"), 0.6 * 10 + 0.4 * 20)

    def test_a_silly_measurement_is_ignored(self):
        rig = Rig()
        rig.count.spawn = lambda work: None
        rig.count.on_charging()
        rig.clock.now += 300.0                               # she never saw the jump start (cancelled, then a long wait)
        rig.count.on_start(SimpleNamespace(data={"JumpType": "Hyperspace"}))
        self.assertAlmostEqual(rig.count.charge_seconds("Hyperspace"), 14.3)

    def test_from_supercruise_or_with_a_target_it_is_hyperspace(self):
        self.assertEqual(Rig(supercruise=True, target=None).count.kind_now(), "Hyperspace")
        self.assertEqual(Rig(supercruise=False, target="Sol").count.kind_now(), "Hyperspace")
        self.assertEqual(Rig(supercruise=False, target=None).count.kind_now(), "Supercruise")

    def test_a_short_supercruise_charge_gets_a_shorter_countdown(self):
        rig = Rig(supercruise=False, target=None)
        rig.count.on_charging()                               # supercruise: expected 5 seconds: Three, Two, One
        self.assertEqual([w for _, w, _ in rig.speech.said], ["Three.", "Two.", "One."])

    def test_a_very_short_charge_gets_no_numbers(self):
        rig = Rig(supercruise=False, target=None)
        rig.count.learned["Supercruise"] = 3.0
        rig.count.on_charging()
        self.assertEqual(rig.speech.said, [])

    def test_nothing_is_said_when_she_is_muted(self):
        rig = Rig()
        rig.count.settings = SimpleNamespace(get=lambda key, default=None: False if key == "speech.enabled" else default)
        rig.count.on_charging()
        self.assertEqual(rig.speech.said, [])


if __name__ == "__main__":
    unittest.main()
