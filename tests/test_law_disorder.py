"""Law and Disorder update (9 December 2026): the new CrimeBountyPayoff event, journal lines without the removed 'Hot' fields,
and the new Copperhead ship."""
import json
import unittest
from pathlib import Path

from core import ships
from core.event_bus import EventBus
from events.registry import load_registry
from journal.game_state import GameState
from journal.processor import EventProcessor


def run(entries):
    bus, got = EventBus(), []
    bus.subscribe("*", lambda e: got.append((e.name, e.data)))
    state = GameState()
    proc = EventProcessor(bus, {}, state, load_registry())
    for entry in entries:
        proc.handle_entry(entry, silent=False)
    return got, state


PAYOFF = {"event": "CrimeBountyPayoff", "timestamp": "2026-12-09T20:00:00Z", "WasGlobalPayoff": 0, "Jurisdictions": [
    {"Type": "Faction", "Name": "Sidewinder Syndicate", "FactionID": 3932277478106, "CrimeTier": 3, "Bounty": 1000, "Fine": 500},
    {"Type": "Power", "Name": "Felicia Winters", "PowerID": 200070, "CrimeTier": 1, "Bounty": 2000, "Fine": 0}]}


class Payoff(unittest.TestCase):
    def test_she_adds_up_what_was_paid_and_says_where(self):
        got, _ = run([PAYOFF])
        (name, data), = [g for g in got if g[0] == "CrimeBountyPayoff"]
        self.assertEqual((data["total"], data["count"], data["where"]), (3500, 2, "2 places"))
        self.assertEqual(data["total_text"], "3,500")

    def test_one_place_is_named(self):
        entry = dict(PAYOFF, Jurisdictions=PAYOFF["Jurisdictions"][:1])
        data = run([entry])[0][0][1]
        self.assertEqual((data["where"], data["total"]), ("Sidewinder Syndicate", 1500))

    def test_a_power_with_no_faction_id_is_fine(self):
        entry = dict(PAYOFF, Jurisdictions=PAYOFF["Jurisdictions"][1:])
        self.assertEqual(run([entry])[0][0][1]["where"], "Felicia Winters")

    def test_odd_lines_never_break_it(self):
        for jurisdictions in (None, [], ["x"], [{"Name": "A", "Bounty": "lots", "Fine": None}]):
            got, _ = run([dict(PAYOFF, Jurisdictions=jurisdictions)])
            self.assertEqual(got[0][0], "CrimeBountyPayoff")
            self.assertEqual(got[0][1]["total"], 0)

    def test_lines_and_switches_exist(self):
        data = json.loads(Path("voicepacks/default/combat.json").read_text(encoding="utf-8"))
        fields = {"total_text": "3,500", "where": "2 places"}
        for suffix in ("", "_Sarcastic", "_Close", "_Frustrated"):
            lines = data["CrimeBountyPayoff" + suffix]
            self.assertGreaterEqual(len(lines), 2)
            for line in lines:
                line.format(**fields)
        self.assertIn("CrimeBountyPayoff", json.loads(Path("config/events.json").read_text(encoding="utf-8"))["events"])
        self.assertIn("CrimeBountyPayoff", json.loads(Path("config/speech.json").read_text(encoding="utf-8"))["cooldown_seconds"])


class WithoutHot(unittest.TestCase):
    def test_lines_without_the_removed_hot_fields_still_work(self):
        entries = [
            {"event": "Loadout", "Ship": "copperhead", "ShipID": 7, "ShipName": "", "ShipIdent": "", "HullValue": 1, "ModulesValue": 1,
             "Rebuy": 1, "MaxJumpRange": 38.5, "FuelCapacity": {"Main": 32.0, "Reserve": 0.63}, "CargoCapacity": 8,
             "Modules": [{"Slot": "Armour", "Item": "copperhead_armour_grade1", "On": True, "Priority": 1, "Health": 1.0}]},
            {"event": "StoredShips", "ShipsHere": [{"ShipID": 1, "ShipType": "cobramkiii", "Name": "", "Value": 1}], "ShipsRemote": []},
            {"event": "StoredModules", "Items": [{"Name": "$int_hyperdrive_size5_class5_name;", "StorageSlot": "Slot01", "BuyPrice": 1}]},
            {"event": "ModuleStore", "Slot": "Slot01", "StoredItem": "int_hyperdrive_size5_class5", "Ship": "copperhead", "ShipID": 7},
            {"event": "ModuleRetrieve", "MarketID": 1, "Slot": "Slot01", "RetrievedItem": "x", "Ship": "copperhead", "ShipID": 7},
            {"event": "ShipTargeted", "TargetLocked": True, "Ship": "copperhead", "ScanStage": 3, "PilotName": "x", "LegalStatus": "Clean",
             "GlobalFine": 0, "GlobalBounty": 0, "LocalUnconfirmedFactionFine": 0, "LocalUnconfirmedFactionBounty": 0},
        ]
        for entry in entries:
            entry.setdefault("timestamp", "2026-12-09T20:00:00Z")
        got, state = run(entries)                                  # none of these may raise
        self.assertIsNotNone(state)


class Copperhead(unittest.TestCase):
    def test_she_says_the_new_ship_properly_on_day_one(self):
        self.assertEqual(ships.ship_name("copperhead"), "Copperhead")
        self.assertEqual(ships.ship_name("Copperhead"), "Copperhead")


COMMIT = {"event": "CommitCrime", "timestamp": "2026-12-09T20:00:00Z", "CrimeType": "assault", "Victim": "x", "Jurisdictions": [
    {"Type": "Faction", "Name": "Sidewinder Syndicate", "FactionID": 1, "Bounty": 400, "Confirmed": False, "Hostile": False},
    {"Type": "Power", "Name": "Felicia Winters", "PowerID": 2, "Bounty": 100, "Confirmed": True, "Hostile": True}]}


class NewCrimeLines(unittest.TestCase):
    def test_commit_crime_old_fields_are_worked_out_from_jurisdictions(self):
        got, state = run([COMMIT])
        data = dict(got)["CommitCrime"]
        self.assertEqual(data["Bounty"], 500)
        self.assertEqual(data["Faction"], "Sidewinder Syndicate")
        self.assertTrue(data["hostile"])
        self.assertTrue(state.wanted)

    def test_commit_crime_old_style_still_works(self):
        got, state = run([{"event": "CommitCrime", "timestamp": "2026-12-01T20:00:00Z", "CrimeType": "murder", "Faction": "F", "Bounty": 1000}])
        self.assertEqual(dict(got)["CommitCrime"]["Bounty"], 1000)
        self.assertTrue(state.wanted)

    def test_commit_crime_with_no_bounty_is_not_wanted(self):
        got, state = run([{"event": "CommitCrime", "timestamp": "2026-12-01T20:00:00Z", "CrimeType": "x", "Jurisdictions": [{"Type": "Faction", "Name": "F", "Bounty": 0}]}])
        self.assertFalse(state.wanted)

    def test_crime_confirm_marks_wanted_and_stays_quiet(self):
        entry = {"event": "CrimeConfirm", "timestamp": "2026-12-09T20:00:00Z", "Jurisdictions": [
            {"Type": "Faction", "Name": "F", "FactionID": 1, "ConfirmedBounty": 2000, "ConfirmedFine": 0}]}
        got, state = run([entry])
        self.assertEqual(got, [])                                   # announce is False: nothing is said
        self.assertTrue(state.wanted)
        from events.crime_confirm import CrimeConfirm
        self.assertEqual(CrimeConfirm().handle(entry)["total"], 2000)
        self.assertIn("CrimeConfirm", json.loads(Path("config/events.json").read_text(encoding="utf-8"))["events"])

    def test_commit_crime_without_any_jurisdictions_does_not_raise(self):
        run([{"event": "CommitCrime", "timestamp": "2026-12-01T20:00:00Z", "CrimeType": "x", "Jurisdictions": None}])


class ShipFit(unittest.TestCase):
    MODULES = [{"Slot": "LargeHardpoint1"}, {"Slot": "LargeHardpoint2"}, {"Slot": "MediumHardpoint1"}, {"Slot": "MediumHardpoint2"},
               {"Slot": "TinyHardpoint1"}, {"Slot": "TinyHardpoint2"}, {"Slot": "Slot01_Size6"}, {"Slot": "Slot02_Size5"}, {"Slot": "Military01"},
               {"Slot": "PowerPlant"}, {"Slot": "FrameShiftDrive"}]

    def test_counts_only_what_is_fitted(self):
        from events.loadout import count_fit
        self.assertEqual(count_fit(self.MODULES), {"weapons": {"large": 2, "medium": 2}, "utility": 2, "internal": 3})

    def test_loadout_fills_the_state_and_she_answers(self):
        from personality.live_answers import LiveAnswers
        got, state = run([{"event": "Loadout", "timestamp": "2026-12-09T20:00:00Z", "Ship": "copperhead", "ShipID": 1, "Modules": self.MODULES}])
        key, values = LiveAnswers(lambda: state).answer("what hardpoints do I have")
        self.assertEqual(key, "Live_Fit")
        self.assertEqual(values["weapons"], "2 large, 2 medium")
        lines = json.loads(Path("voicepacks/default/live.json").read_text(encoding="utf-8"))
        for line in lines["Live_Fit"]:
            line.format(**values)

    def test_unknown_fit_and_other_questions(self):
        from personality.live_answers import LiveAnswers
        answers = LiveAnswers(lambda: GameState())
        self.assertEqual(answers.answer("what hardpoints do I have")[0], "Live_Fit_Unknown")
        self.assertIsNone(answers.answer("what is my suit loadout"))


class CopperheadName(unittest.TestCase):
    """The real journal (9 Dec 2026): the Copperhead's code name is mediumsmuggler01 and its Loadout has no Ship_Localised."""

    def test_code_name_is_said_as_copperhead(self):
        from core.ships import ship_name
        self.assertEqual(ship_name("mediumsmuggler01"), "Copperhead")
        self.assertEqual(ship_name("mediumsmuggler01", "Copperhead"), "Copperhead")

    def test_loadout_without_a_localised_name_still_names_the_ship(self):
        got, state = run([{"event": "Loadout", "timestamp": "2026-12-09T14:45:52Z", "Ship": "mediumsmuggler01", "ShipID": 75, "ShipName": "",
                           "Modules": [{"Slot": "MediumHardpoint1", "Item": "hpt_pulselaser_fixed_small"}, {"Slot": "Slot09_Size2", "Item": "int_supercruiseassist"}]}])
        self.assertEqual(state.ship_model, "Copperhead")
        self.assertEqual(state.slot_fit, {"weapons": {"medium": 1}, "utility": 0, "internal": 1})

    def test_swap_then_loadout_keeps_the_proper_name(self):
        got, state = run([{"event": "ShipyardSwap", "timestamp": "2026-12-09T14:45:50Z", "ShipType": "mediumsmuggler01", "ShipType_Localised": "Copperhead", "ShipID": 75},
                          {"event": "Loadout", "timestamp": "2026-12-09T14:45:52Z", "Ship": "mediumsmuggler01", "ShipID": 75, "Modules": []}])
        self.assertEqual(state.ship_model, "Copperhead")


class CarrierNameInCapitals(unittest.TestCase):
    """The journal writes the carrier's name in capitals (BATTLESTAR PEGASUS); a voice can spell that out letter by letter."""

    def test_nice_name(self):
        from events.carriers import nice_name
        self.assertEqual(nice_name("BATTLESTAR PEGASUS"), "Battlestar Pegasus")
        self.assertEqual(nice_name("EAST ORION COMPANY"), "East Orion Company")
        self.assertEqual(nice_name("Already Fine"), "Already Fine")
        self.assertEqual(nice_name("The ARK"), "The ARK")             # any lower case letter: left alone
        self.assertEqual(nice_name("Q"), "Q")
        self.assertIsNone(nice_name(""))
        self.assertIsNone(nice_name(None))

    def test_carrier_stats_stores_the_spoken_name_and_docked_says_it(self):
        from events.carriers import spoken_station
        stats = {"event": "CarrierStats", "timestamp": "2026-12-09T15:10:35Z", "CarrierID": 3711030784, "CarrierType": "FleetCarrier",
                 "Callsign": "G6G-WVH", "Name": "BATTLESTAR PEGASUS", "FuelLevel": 650}
        got, state = run([stats])
        self.assertEqual(state.fleet_carrier_name, "Battlestar Pegasus")
        self.assertEqual(state.carrier_names["G6G-WVH"], "Battlestar Pegasus")
        docked = {"event": "Docked", "StationName": "G6G-WVH", "StationType": "FleetCarrier", "MarketID": 3711030784}
        self.assertEqual(spoken_station(docked, state), "Battlestar Pegasus")

    def test_squadron_name_is_tidied(self):
        got, state = run([{"event": "SquadronStartup", "timestamp": "2026-12-09T14:40:47Z", "SquadronID": 1, "SquadronName": "EAST ORION COMPANY"}])
        self.assertEqual(state.squadron, "East Orion Company")


class NeutronScanMute(unittest.TestCase):
    NEUTRON = {"event": "Scan", "timestamp": "2026-12-09T20:00:00Z", "BodyName": "X A", "StarType": "N", "BodyID": 1, "DistanceFromArrivalLS": 0.0}

    def _keys(self, active):
        from core.event_bus import Event
        from personality.line_keys import keys_for
        bus, got = EventBus(), []
        bus.subscribe("*", lambda e: got.append(e))
        state = GameState()
        state.route_active = (lambda: active)
        EventProcessor(bus, {}, state, load_registry()).handle_entry(dict(self.NEUTRON), silent=False)
        return [k for e in got if e.name == "Scan" for k in keys_for(e)]

    def test_neutron_scan_line_is_said_without_a_route(self):
        self.assertIn("Scan_NeutronStar", self._keys(False))

    def test_neutron_scan_line_is_muted_during_a_neutron_route(self):
        self.assertNotIn("Scan_NeutronStar", self._keys(True))


if __name__ == "__main__":
    unittest.main()
