"""Session facts (0.96.269): missions, bodies mapped, rebuy, bounty total and landing pad, from journal lines, spoken as honest answers."""

import unittest
from pathlib import Path
from types import SimpleNamespace

from journal.session_facts import SessionFacts
from personality.live_answers import LiveAnswers


def feed(facts, *entries):
    for entry in entries:
        facts.on_entry(entry)


class MissionTests(unittest.TestCase):
    def test_unknown_until_the_game_gives_the_list_or_she_sees_one_accepted(self):
        facts = SessionFacts()
        self.assertIsNone(facts.mission_count())
        feed(facts, {"event": "Missions", "Active": [{"MissionID": 1, "Name": "A"}, {"MissionID": 2, "LocalisedName": "B"}], "Failed": [], "Complete": []})
        self.assertEqual(facts.mission_count(), 2)

    def test_accepted_and_finished_missions_move_the_count(self):
        facts = SessionFacts()
        feed(facts, {"event": "Missions", "Active": [{"MissionID": 1}], "Failed": [], "Complete": []},
             {"event": "MissionAccepted", "MissionID": 2, "LocalisedName": "Haul"},
             {"event": "MissionAccepted", "MissionID": 3})
        self.assertEqual(facts.mission_count(), 3)
        feed(facts, {"event": "MissionCompleted", "MissionID": 2}, {"event": "MissionFailed", "MissionID": 3}, {"event": "MissionAbandoned", "MissionID": 99})
        self.assertEqual(facts.mission_count(), 1)

    def test_a_mission_taken_after_login_without_a_list_still_counts(self):
        facts = SessionFacts()
        feed(facts, {"event": "MissionAccepted", "MissionID": 5})
        self.assertEqual(facts.mission_count(), 1)

    def test_strange_lines_change_nothing(self):
        facts = SessionFacts()
        feed(facts, {"event": "Missions", "Active": "nope"}, {"event": "MissionAccepted", "MissionID": "x"}, {"event": "MissionAccepted"},
             {"event": "Bounty", "TotalReward": "lots"}, {"event": "Loadout", "Rebuy": -5}, {"event": "DockingGranted", "LandingPad": "7"}, {}, {"event": None},
             {"event": "Scan"}, {"event": "SAAScanComplete"}, {"event": "FSSDiscoveryScan", "BodyCount": -2})
        facts.on_entry(None)
        self.assertIsNone(facts.mission_count())
        self.assertEqual((facts.bounties, facts.rebuy, facts.pad, facts.body_total), (0, None, None, None))


class MoneyTests(unittest.TestCase):
    def test_bounties_and_bonds_add_up_and_come_off_when_handed_in(self):
        facts = SessionFacts()
        feed(facts, {"event": "Bounty", "TotalReward": 50000}, {"event": "Bounty", "TotalReward": 70000}, {"event": "FactionKillBond", "Reward": 30000})
        self.assertEqual((facts.bounties, facts.bonds), (120000, 30000))
        feed(facts, {"event": "RedeemVoucher", "Type": "bounty", "Amount": 100000}, {"event": "RedeemVoucher", "Type": "CombatBond", "Amount": 99999999},
             {"event": "RedeemVoucher", "Type": "scannable", "Amount": 5})
        self.assertEqual((facts.bounties, facts.bonds), (20000, 0))                # never below zero, other voucher types ignored

    def test_rebuy_is_the_ships_and_an_srv_does_not_change_it(self):
        facts = SessionFacts()
        feed(facts, {"event": "Loadout", "Ship": "python", "Rebuy": 1135234})
        feed(facts, {"event": "Loadout", "Ship": "testbuggy", "Rebuy": 0})
        self.assertEqual(facts.rebuy, 1135234)


class PadTests(unittest.TestCase):
    def test_the_pad_is_kept_until_you_leave(self):
        facts = SessionFacts()
        feed(facts, {"event": "DockingGranted", "LandingPad": 12, "StationName": "Jameson Memorial"})
        self.assertEqual((facts.pad, facts.pad_station), (12, "Jameson Memorial"))
        feed(facts, {"event": "Docked"})
        self.assertEqual(facts.pad, 12)
        feed(facts, {"event": "Undocked"})
        self.assertIsNone(facts.pad)
        feed(facts, {"event": "DockingGranted", "LandingPad": 3}, {"event": "DockingDenied"})
        self.assertIsNone(facts.pad)


class BodyTests(unittest.TestCase):
    def system(self):
        facts = SessionFacts()
        feed(facts, {"event": "FSDJump", "StarSystem": "Col 285 Sector"},
             {"event": "FSSDiscoveryScan", "BodyCount": 6},
             {"event": "Scan", "BodyName": "Col 285 A", "ScanType": "AutoScan", "StarType": "K"},
             {"event": "Scan", "BodyName": "Col 285 A 1", "ScanType": "Detailed", "PlanetClass": "Earthlike body"},
             {"event": "Scan", "BodyName": "Col 285 A 2", "ScanType": "Detailed", "PlanetClass": "Icy body"},
             {"event": "Scan", "BodyName": "Col 285 A 2 A Ring", "ScanType": "Detailed"},
             {"event": "Scan", "BodyName": "Col 285 A Belt Cluster 1", "ScanType": "Detailed"},
             {"event": "Scan", "BodyName": "Col 285 A 3", "ScanType": "Nonsense", "PlanetClass": "Icy body"})
        return facts

    def test_counts_leave_out_rings_belts_and_unknown_scan_types(self):
        facts = self.system()
        self.assertEqual(len(facts.scanned), 3)                  # the star and two planets
        self.assertEqual(facts.planets, {"Col 285 A 1", "Col 285 A 2"})
        self.assertEqual(facts.to_scan(), 3)
        self.assertEqual(facts.to_map(), 2)

    def test_mapping_reduces_what_is_left_and_all_found_ends_the_count(self):
        facts = self.system()
        feed(facts, {"event": "SAAScanComplete", "BodyName": "Col 285 A 1"})
        self.assertEqual((len(facts.mapped), facts.to_map()), (1, 1))
        feed(facts, {"event": "FSSAllBodiesFound"})
        self.assertEqual(facts.to_scan(), 0)

    def test_no_honk_means_no_total(self):
        facts = SessionFacts()
        feed(facts, {"event": "Scan", "BodyName": "X 1", "ScanType": "Detailed", "PlanetClass": "Icy body"})
        self.assertIsNone(facts.to_scan())

    def test_a_new_system_starts_the_count_again_but_the_same_system_does_not(self):
        facts = self.system()
        feed(facts, {"event": "Location", "StarSystem": "Col 285 Sector"})
        self.assertEqual(len(facts.scanned), 3)
        feed(facts, {"event": "FSDJump", "StarSystem": "Sol"})
        self.assertEqual((len(facts.scanned), facts.body_total, len(facts.mapped)), (0, None, 0))

    def test_the_sets_have_a_ceiling(self):
        facts = SessionFacts()
        for number in range(1000):
            feed(facts, {"event": "Scan", "BodyName": "B %d" % number, "ScanType": "Detailed"}, {"event": "SAAScanComplete", "BodyName": "B %d" % number},
                 {"event": "MissionAccepted", "MissionID": number})
        self.assertLessEqual(len(facts.scanned), 300)
        self.assertLessEqual(len(facts.mapped), 300)
        self.assertLessEqual(len(facts.missions), 300)


def ask(text, facts=None, **state):
    state.setdefault("balance", None)
    state.setdefault("notable", {})
    state["facts"] = facts
    return LiveAnswers().answer(text, SimpleNamespace(**state))


class AnswerTests(unittest.TestCase):
    def test_missions(self):
        facts = SessionFacts()
        self.assertEqual(ask("how many missions do I have", facts)[0], "Live_Missions_Unknown")
        feed(facts, {"event": "Missions", "Active": [{"MissionID": 1}, {"MissionID": 2}]})
        self.assertEqual(ask("how many missions do I have", facts), ("Live_Missions", {"n": 2, "s": "s"}))
        self.assertEqual(ask("how many active missions have I got", facts)[0], "Live_Missions")
        self.assertEqual(ask("how many missions can I take", facts), ("Live_Missions_Room", {"room": 18, "s": "s"}))
        self.assertEqual(ask("do I have room for more missions", facts)[0], "Live_Missions_Room")
        feed(facts, {"event": "MissionCompleted", "MissionID": 1}, {"event": "MissionCompleted", "MissionID": 2})
        self.assertEqual(ask("how many missions do I have", facts)[0], "Live_Missions_None")
        for number in range(20):
            feed(facts, {"event": "MissionAccepted", "MissionID": 100 + number})
        self.assertEqual(ask("how many missions can I take", facts)[0], "Live_Missions_Full")

    def test_mission_questions_about_something_else_are_left_alone(self):
        facts = SessionFacts()
        feed(facts, {"event": "Missions", "Active": []})
        for text in ("what are the best missions for credits", "where is my mission destination", "how much is the mission reward", "how do I abandon a mission"):
            self.assertIsNone(ask(text, facts), text)

    def test_bodies(self):
        facts = BodyTests().system()
        self.assertEqual(ask("how many bodies have I mapped", facts)[0], "Live_Mapped_None")
        self.assertEqual(ask("how many bodies are left to map", facts), ("Live_ToMap", {"left": 2}))
        self.assertEqual(ask("how many bodies are left to scan", facts), ("Live_Bodies", {"scanned": 3, "total": 6, "left": 3}))
        self.assertEqual(ask("how many bodies are in this system", facts)[0], "Live_Bodies")
        feed(facts, {"event": "SAAScanComplete", "BodyName": "Col 285 A 1"}, {"event": "SAAScanComplete", "BodyName": "Col 285 A 2"})
        self.assertEqual(ask("how many bodies have I mapped", facts), ("Live_Mapped", {"n": 2}))
        self.assertEqual(ask("how many planets are left to map", facts)[0], "Live_ToMap_Done")
        feed(facts, {"event": "FSSAllBodiesFound"})
        self.assertEqual(ask("how many bodies are left to scan", facts), ("Live_Bodies_Done", {"total": 6}))

    def test_the_discovery_summary(self):
        facts = BodyTests().system()
        key, values = ask("what did I discover in this system", facts, notable={"Col 285 A 1": {"kind": "earth-like world", "system": "Col 285 Sector"},
                                                                              "Elsewhere 1": {"kind": "water world", "system": "Other"}})
        self.assertEqual(key, "Live_Discovered")
        self.assertIn("scanned 3 of 6", values["detail"])
        self.assertIn("earth-like world", values["detail"])
        self.assertNotIn("water world", values["detail"])
        self.assertEqual(ask("give me a discovery summary", facts)[0], "Live_Discovered")
        self.assertEqual(ask("what have I found here", SessionFacts())[0], "Live_Discovered_None")

    def test_body_questions_that_are_facts_about_the_game_are_left_alone(self):
        facts = BodyTests().system()
        for text in ("how many planets are in the galaxy", "how many bodies orbit the sun", "what is a terraformable planet"):
            self.assertIsNone(ask(text, facts), text)

    def test_no_honk_is_said_honestly(self):
        facts = SessionFacts()
        self.assertEqual(ask("how many bodies are left to scan", facts)[0], "Live_Bodies_None")
        feed(facts, {"event": "Scan", "BodyName": "X 1", "ScanType": "Detailed"})
        self.assertEqual(ask("how many bodies are left to scan", facts)[0], "Live_Bodies_NoHonk")
        self.assertEqual(ask("how many bodies are left to map", facts)[0], "Live_ToMap_None")

    def test_rebuy(self):
        facts = SessionFacts()
        self.assertEqual(ask("what is my rebuy", facts)[0], "Live_Rebuy_Unknown")
        feed(facts, {"event": "Loadout", "Ship": "python", "Rebuy": 1000000})
        key, values = ask("how many rebuys do I have", facts, balance=3500000)
        self.assertEqual(key, "Live_Rebuy")
        self.assertIn("3 times", values["afford"])
        self.assertIn("more than", ask("what's my rebuy", facts, balance=10)[1]["afford"])
        self.assertEqual(ask("what's my rebuy", facts)[1]["afford"], "")                     # balance unknown: she does not guess

    def test_bounty_total(self):
        facts = SessionFacts()
        self.assertEqual(ask("what is my current bounty total", facts)[0], "Live_Bounty_None")
        feed(facts, {"event": "Bounty", "TotalReward": 1200000}, {"event": "FactionKillBond", "Reward": 300000})
        key, values = ask("how much bounty have I got", facts)
        self.assertEqual(key, "Live_Bounty")
        self.assertIn("bounties worth about 1.2 million", values["detail"])
        self.assertIn("combat bonds worth 300,000", values["detail"])
        for text in ("what are my bounties here", "am I wanted here", "who is the best bounty hunter", "how do I claim my bounty"):
            self.assertIsNone(ask(text, facts), text)

    def test_landing_pad(self):
        facts = SessionFacts()
        self.assertEqual(ask("where is my landing pad", facts)[0], "Live_Pad_Unknown")
        feed(facts, {"event": "DockingGranted", "LandingPad": 7})
        self.assertEqual(ask("which pad am I on", facts), ("Live_Pad", {"pad": 7}))
        self.assertEqual(ask("what is my landing pad number", facts)[0], "Live_Pad")

    def test_without_facts_nothing_is_said(self):
        for text in ("how many missions do I have", "what is my rebuy", "where is my landing pad", "what is my bounty total"):
            self.assertIsNone(ask(text, None), text)


class WiringTests(unittest.TestCase):
    def test_the_events_and_voice_lines_exist(self):
        from events.registry import load_registry
        import json
        self.assertIn("Missions", load_registry())
        live = json.loads(Path("voicepacks/default/live.json").read_text(encoding="utf-8"))
        source = Path("personality/live_answers.py").read_text(encoding="utf-8")
        import re
        for key in set(re.findall(r'"(Live_[A-Za-z_]+)"', source)):
            self.assertIn(key, live, key)
            self.assertTrue(live[key], key)

    def test_every_line_formats_with_the_fields_it_gets(self):
        import json
        live = json.loads(Path("voicepacks/default/live.json").read_text(encoding="utf-8"))
        fields = {"n": 2, "s": "s", "room": 3, "left": 4, "scanned": 5, "total": 6, "detail": "x", "rebuy": "1 credits", "afford": "", "pad": 7, "mapped": 1}
        for key, lines in live.items():
            if key.startswith("Live_") and key in ("Live_Missions", "Live_Missions_Room", "Live_Mapped", "Live_ToMap", "Live_Bodies", "Live_Bodies_Done", "Live_Bodies_NoHonk",
                                                    "Live_Discovered", "Live_Rebuy", "Live_Bounty", "Live_Pad"):
                for text in lines:
                    text.format(**fields)

    def test_the_app_feeds_it_from_every_journal_line(self):
        source = Path("core/app.py").read_text(encoding="utf-8")
        self.assertIn("self.processor.raw_listeners.append(self.state.facts.on_entry)", source)
        from journal.game_state import GameState
        self.assertIsNone(GameState().facts)


class BrainTests(unittest.TestCase):
    def test_she_answers_out_loud_through_the_brain(self):
        from tests.test_brain import Base
        base = Base("setUp")
        base.setUp()
        facts = SessionFacts()
        feed(facts, {"event": "Missions", "Active": [{"MissionID": 1}, {"MissionID": 2}, {"MissionID": 3}]})
        base.state.facts = facts
        base.state.balance = None
        reply = base.ask("how many missions do I have")
        self.assertIn("3", reply)


if __name__ == "__main__":
    unittest.main()
