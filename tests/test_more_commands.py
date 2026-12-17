"""0.96.270: dropping out of supercruise, cancelling a jump, the camera, reverse thrust, quick comms and the SRV commands.

The two jump keys TOGGLE, so the rule these tests protect is: a jump key is never pressed unless Status.json says there is something to stop."""

import unittest
from pathlib import Path

from control.binds import Keystroke
from control.catalog import by_id
from control.matcher import Matcher
from tests import test_commands as base_tests

SUPERCRUISE, SRV_HANDBRAKE, SRV_TURRET_VIEW, SRV_DRIVE_ASSIST, FSD_CHARGING, IN_SRV = 1 << 4, 1 << 12, 1 << 13, 1 << 15, 1 << 17, 1 << 26


class MatchingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.matcher = Matcher()

    def check(self, text, command, intent):
        found = self.matcher.match(text)
        self.assertIsNotNone(found, text)
        self.assertEqual((found.command.id, found.intent), (command, intent), text)

    def test_no_two_commands_claim_the_same_sentence(self):
        self.assertEqual(self.matcher.conflicts, [])

    def test_dropping_out_and_cancelling(self):
        for text in ("drop out of supercruise", "exit supercruise", "disengage supercruise", "come out of supercruise", "leave supercruise"):
            self.check(text, "supercruise_exit", "off")
        for text in ("cancel the jump", "abort the jump", "cancel jump", "scrub the jump", "cancel hyperspace", "abort the countdown"):
            self.check(text, "jump_cancel", "off")

    def test_engaging_is_unchanged_and_never_cancels(self):
        self.check("engage supercruise", "supercruise", "press")
        self.check("jump", "hyperspace", "press")
        self.check("hyperspace", "hyperspace", "press")

    def test_the_new_ones(self):
        self.check("open the external camera", "photo_camera", "on")
        self.check("close the camera", "photo_camera", "off")
        self.check("take a photo", "photo_camera", "on")
        self.check("go in reverse", "reverse_throttle", "toggle")
        self.check("open quick comms", "quick_comms", "on")
        self.check("apply the handbrake", "srv_handbrake", "on")
        self.check("release the handbrake", "srv_handbrake", "off")
        self.check("turn on drive assist", "srv_drive_assist", "on")
        self.check("drive assist off", "srv_drive_assist", "off")
        self.check("use the srv turret", "srv_turret", "on")
        self.check("leave the turret view", "srv_turret", "off")
        self.check("toggle the srv lights", "srv_lights", "toggle")

    def test_the_jump_commands_have_no_on_or_press_wording(self):
        for command_id in ("supercruise_exit", "jump_cancel"):
            command = by_id(command_id)
            self.assertEqual(list(command.phrases), ["off"], command_id)
            self.assertTrue(command.strict and command.needs_state, command_id)

    def test_the_action_names_are_the_games(self):
        # from a real controls file (gist.github.com/vishless/35f9e4442a48002ae675b39c91b5b48d): a wrong name would just be 'not in your file'
        expected = {"photo_camera": "PhotoCameraToggle", "reverse_throttle": "ToggleReverseThrottleInput", "quick_comms": "QuickCommsPanel",
                    "srv_handbrake": "AutoBreakBuggyButton", "srv_drive_assist": "ToggleDriveAssist", "srv_turret": "ToggleBuggyTurretButton",
                    "srv_lights": "HeadlightsBuggyButton", "supercruise_exit": "Supercruise", "jump_cancel": "Hyperspace"}
        for command_id, action in expected.items():
            self.assertEqual(by_id(command_id).action, action)


class RunTests(unittest.TestCase):
    """Borrows the pretend game, keys and sender from tests.test_commands (without re-running its tests)."""

    def setUp(self):
        base = base_tests.RunnerTests("setUp")
        base.setUp()
        self.base = base
        self.book, self.sender, self.speech, self.state, self.now = base.book, base.sender, base.speech, base.state, base.now
        self.runner, self.hear = base.runner, base.hear
        for action in ("Supercruise", "Hyperspace", "PhotoCameraToggle", "ToggleReverseThrottleInput", "QuickCommsPanel", "AutoBreakBuggyButton",
                       "ToggleDriveAssist", "ToggleBuggyTurretButton", "HeadlightsBuggyButton"):
            self.book.table[action] = (Keystroke("Key_" + action[:3]), "")
        self.state.status_seen = True

    def say(self, text):
        self.now[0] += 5
        self.sender.pressed.clear()
        self.hear("x", command=text)

    def flags(self, value):
        self.state.status_flags = value
        self.state.status_seen = True

    def test_dropping_out_presses_only_in_supercruise(self):
        self.runner()
        self.flags(SUPERCRUISE)
        self.say("drop out of supercruise")
        self.assertEqual(len(self.sender.pressed), 1)
        self.flags(0)
        self.say("drop out of supercruise")
        self.assertEqual(self.sender.pressed, [])                          # already in normal space: pressing would START supercruise
        self.assertIn("already", self.speech.said[-1]["text"].lower())

    def test_cancelling_presses_only_while_the_jump_is_charging(self):
        self.runner()
        self.flags(FSD_CHARGING)
        self.say("cancel the jump")
        self.assertEqual(len(self.sender.pressed), 1)
        self.flags(0)
        self.say("cancel the jump")
        self.assertEqual(self.sender.pressed, [])                          # nothing charging: pressing would START a jump
        self.assertIn("already", self.speech.said[-1]["text"].lower())

    def test_unknown_state_presses_nothing_for_the_jump_keys(self):
        self.runner()
        self.state.status_seen = False
        for text in ("drop out of supercruise", "cancel the jump"):
            self.say(text)
            self.assertEqual(self.sender.pressed, [], text)
            self.assertTrue(self.speech.said, text)

    def test_engaging_still_just_presses(self):
        self.runner()
        self.state.status_seen = False
        self.say("engage supercruise")
        self.assertEqual(len(self.sender.pressed), 1)

    def test_srv_commands_work_in_the_srv(self):
        self.runner()
        self.flags(IN_SRV)
        for text in ("apply the handbrake", "turn on drive assist", "use the srv turret", "toggle the srv lights"):
            self.say(text)
            self.assertEqual(len(self.sender.pressed), 1, text)

    def test_srv_commands_press_nothing_in_a_ship_or_when_unsure(self):
        self.runner()
        self.flags(0)
        for text in ("apply the handbrake", "turn on drive assist", "use the srv turret", "toggle the srv lights"):
            self.say(text)
            self.assertEqual(self.sender.pressed, [], text)
            self.assertIn("srv", self.speech.said[-1]["text"].lower(), text)
        self.state.status_seen = False
        self.say("apply the handbrake")
        self.assertEqual(self.sender.pressed, [])

    def test_srv_state_is_noticed(self):
        self.runner()
        self.flags(IN_SRV | SRV_HANDBRAKE | SRV_DRIVE_ASSIST)
        self.say("apply the handbrake")
        self.assertEqual(self.sender.pressed, [])
        self.assertIn("already", self.speech.said[-1]["text"].lower())
        self.say("release the handbrake")
        self.assertEqual(len(self.sender.pressed), 1)

    def test_camera_reverse_and_quick_comms_just_press(self):
        self.runner()
        self.flags(0)
        for text in ("open the camera", "go in reverse", "quick comms"):
            self.say(text)
            self.assertEqual(len(self.sender.pressed), 1, text)

    def test_explain_and_binding_report_know_the_new_commands(self):
        runner = self.runner()
        lines = runner.explain("cancel the jump")
        self.assertTrue(lines)
        working, problems = runner.binding_report()
        self.assertGreater(working, 5)


if __name__ == "__main__":
    unittest.main()
