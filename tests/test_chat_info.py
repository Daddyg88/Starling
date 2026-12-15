"""Chat may ASK for everything she knows, but never make her DO anything (0.96.260)."""
import json
import unittest
from pathlib import Path

from streaming.chat import is_action_request
from tests import test_neutron
from tests.test_guardian import Spansh as GuardianSpansh


class ActionFilterTests(unittest.TestCase):
    def test_orders_are_refused(self):
        for text in ("can you plot a course to Colonia", "plot a course", "take me to sol", "open the galaxy map please", "hey starling, deploy hardpoints",
                     "could you turn off the lights", "please cancel the route", "go to sleep", "Starling, boost now", "will you jump to the next system"):
            self.assertTrue(is_action_request(text), text)

    def test_questions_are_not(self):
        for text in ("what system are we in", "can you tell me where the carrier is", "how far is the target", "what is a neutron star",
                     "tell me about the squad", "who are the squad", "do you like me", "what do you scan for", "where is the nearest engineer",
                     "show me what you know about thor", "can you tell me about the titans", "is the ship damaged", ""):
            self.assertFalse(is_action_request(text), text)


class InfoOnlyTests(unittest.TestCase):
    build = test_neutron.VoiceTests.build
    keys = test_neutron.VoiceTests.keys

    def setUp(self):
        self.build(spansh=GuardianSpansh())
        self.state.star_pos = (0.0, 0.0, 0.0)
        self.plotted = []
        self.v.plot_macro = lambda s: self.plotted.append(s) or (True, "")

    def test_where_is_a_titan_and_its_story_are_answered(self):
        self.assertIsNotNone(self.v.info_only("where is the titan cocijo"))
        self.assertIsNotNone(self.v.info_only("tell me about cocijo"))
        self.assertEqual(self.plotted, [])

    def test_going_to_a_titan_is_not_answered_and_nothing_is_plotted(self):
        self.assertIsNone(self.v.info_only("plot me a route to the nearest titan"))
        self.assertIsNone(self.v.info_only("take me to thor"))
        self.assertEqual(self.plotted, [])
        self.assertFalse(self.v.follower.active)

    def test_routes_cannot_be_plotted_cancelled_or_saved_from_chat(self):
        for text in ("plot a neutron route to colonia", "cancel the route", "save this system as bookmark 3", "take us to my carrier", "replot the route"):
            self.assertIsNone(self.v.info_only(text), text)
        self.assertFalse(self.v.follower.active)
        self.assertEqual(self.plotted, [])
        self.assertEqual(self.narr.said, [])

    def test_the_carrier_question_is_answered_and_the_switch_hides_it(self):
        self.state.fleet_carrier_name = "Sea Breeze"
        self.state.fleet_carrier_system = "Colonia"
        self.state.fleet_carrier_pos = (3.0, 4.0, 0.0)
        self.assertIsNotNone(self.v.info_only("where is my carrier"))
        self.assertEqual(self.keys(), ["CarrierWhere"])
        self.narr.said.clear()
        self.v.settings.set("streaming.share_carrier", False)
        self.assertIsNone(self.v.info_only("where is my carrier"))
        self.assertEqual(self.narr.said, [])

    def test_the_route_status_is_read_only(self):
        self.assertIsNotNone(self.v.info_only("how many jumps are left on the route"))          # no route: she says so
        self.assertEqual(self.keys(), ["RouteNone"])

    def test_an_ordinary_question_is_left_to_the_brain(self):
        for text in ("what is a neutron star", "what time is it", ""):
            self.assertIsNone(self.v.info_only(text), text)


class WiringTests(unittest.TestCase):
    def test_the_refusal_lines_exist_and_format(self):
        data = json.loads(Path("voicepacks/default/streaming.json").read_text(encoding="utf-8"))
        self.assertTrue(data["StreamChat_NoActions"])
        for text in data["StreamChat_NoActions"]:
            text.format(user="Someone")

    def test_the_switch_is_on_by_default_and_on_a_page(self):
        from core import settings
        from ui import settings_model
        self.assertTrue(settings.DEFAULTS["streaming"]["share_carrier"])
        keys = [f.key for page in settings_model.build_pages() for f in page.fields]
        self.assertIn("streaming.share_carrier", keys)


if __name__ == "__main__":
    unittest.main()
