"""0.96.271: 'stand by for ... mark'. Nothing is pressed until the mark, and the normal checks run again at the mark."""

import unittest

from control.binds import Keystroke
from control.standby import StandBy, WINDOW_SECONDS
from tests import test_commands as base_tests

GEAR_DOWN = 1 << 2


class ParseTests(unittest.TestCase):
    def setUp(self):
        self.s = StandBy(lambda: 0)

    def test_the_ways_of_asking(self):
        for text, rest in (("stand by for the landing gear", "the landing gear"), ("Stand by to jump on my mark", "jump"),
                           ("standby boost", "boost"), ("on my mark boost", "boost"), ("stand by to deploy the landing gear when i say now", "deploy the landing gear"),
                           ("get ready to drop out of supercruise", "drop out of supercruise")):
            self.assertEqual(self.s.parse_arm(text)[0], rest, text)

    def test_only_stand_by_and_on_my_mark_are_certain(self):
        self.assertTrue(self.s.parse_arm("stand by for boost")[1])
        self.assertTrue(self.s.parse_arm("on my mark boost")[1])
        self.assertFalse(self.s.parse_arm("get ready to boost")[1])
        self.assertFalse(self.s.parse_arm("prepare for landing")[1])

    def test_ordinary_sentences_are_not_stand_bys(self):
        for text in ("what stands by", "stand by", "deploy the landing gear", "ready", "how many missions do i have"):
            self.assertIsNone(self.s.parse_arm(text), text)

    def test_release_words_only_count_while_armed(self):
        now = [0.0]
        s = StandBy(lambda: now[0])
        self.assertIsNone(s.listen("mark"))
        s.arm(object(), "boost")
        self.assertEqual(s.listen("Mark."), "mark")
        self.assertEqual(s.listen("punch it"), "mark")
        self.assertEqual(s.listen("never mind"), "cancel")
        self.assertIsNone(s.listen("what time is it"))
        self.assertTrue(s.active())                       # another sentence leaves it armed
        now[0] += WINDOW_SECONDS + 1
        self.assertFalse(s.active())                      # a forgotten stand-by can never fire later
        self.assertIsNone(s.listen("mark"))


class RunTests(unittest.TestCase):
    def setUp(self):
        base = base_tests.RunnerTests("setUp")
        base.setUp()
        self.base = base
        self.sender, self.speech, self.state, self.now = base.sender, base.speech, base.state, base.now
        self.runner, self.hear = base.runner, base.hear

    def say(self, text, wake=False):
        self.now[0] += 5
        if wake:
            self.hear("Starling " + text, wake=True, command=text)
        else:
            self.hear(text, wake=False)

    def test_arming_presses_nothing_and_the_mark_presses(self):
        self.runner()
        self.say("stand by to deploy the landing gear", wake=True)
        self.assertEqual(self.sender.pressed, [])
        self.assertIn("mark", self.speech.said[-1]["text"].lower())
        self.say("mark")                                                    # no wake word needed while armed
        self.assertEqual(self.sender.pressed, [Keystroke("Key_L")])

    def test_it_fires_once(self):
        self.runner()
        self.say("stand by to deploy the landing gear", wake=True)
        self.say("mark")
        self.say("mark")
        self.assertEqual(len(self.sender.pressed), 1)

    def test_cancel_presses_nothing(self):
        self.runner()
        self.say("stand by to deploy the landing gear", wake=True)
        self.say("cancel")
        self.say("mark")
        self.assertEqual(self.sender.pressed, [])
        self.assertTrue(self.speech.said)

    def test_mark_with_nothing_armed_does_nothing(self):
        self.runner()
        self.say("mark")
        self.say("now")
        self.assertEqual(self.sender.pressed, [])

    def test_it_expires(self):
        self.runner()
        self.say("stand by to deploy the landing gear", wake=True)
        self.now[0] += WINDOW_SECONDS + 5
        self.say("mark")
        self.assertEqual(self.sender.pressed, [])

    def test_other_commands_still_work_while_armed(self):
        self.runner()
        self.say("stand by to deploy the landing gear", wake=True)
        self.say("open the galaxy map", wake=True)
        self.assertEqual(len(self.sender.pressed), 1)                       # the map, not the gear
        self.assertNotEqual(self.sender.pressed[0], Keystroke("Key_L"))
        self.say("mark")
        self.assertEqual(self.sender.pressed[-1], Keystroke("Key_L"))

    def test_the_checks_run_again_at_the_mark(self):
        self.runner()
        self.say("stand by to deploy the landing gear", wake=True)
        self.state.status_seen, self.state.status_flags = True, GEAR_DOWN    # it came down by itself meanwhile
        self.say("mark")
        self.assertEqual(self.sender.pressed, [])
        self.assertIn("already", self.speech.said[-1]["text"].lower())

    def test_a_new_stand_by_replaces_the_old_one(self):
        self.runner()
        self.say("stand by to deploy the landing gear", wake=True)
        self.say("stand by to open the galaxy map", wake=True)
        self.say("mark")
        self.assertEqual(len(self.sender.pressed), 1)
        self.assertNotEqual(self.sender.pressed[0], Keystroke("Key_L"))

    def test_unknown_command_is_not_armed(self):
        self.runner()
        self.say("stand by to fold the laundry", wake=True)
        self.assertRegex(self.speech.said[-1]["text"].lower(), "not standing by|nothing is armed")
        self.say("mark")
        self.assertEqual(self.sender.pressed, [])

    def test_get_ready_with_an_unknown_command_falls_through(self):
        runner = self.runner()
        self.say("prepare for landing", wake=True)
        self.assertFalse(runner.standby.active())
        self.assertFalse(any("not standing by" in s["text"].lower() for s in self.speech.said))

    def test_new_dialogue_lines_exist(self):
        import json
        from core import paths
        data = json.loads((paths.VOICEPACKS_DIR / "default" / "commands.json").read_text(encoding="utf-8"))
        for key in ("CommandStandBy", "CommandStandByNone", "CommandStandByCancel"):
            self.assertTrue(data[key], key)
        self.assertTrue(all("{doing}" in line for line in data["CommandStandBy"]))


if __name__ == "__main__":
    unittest.main()
