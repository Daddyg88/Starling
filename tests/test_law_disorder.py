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


if __name__ == "__main__":
    unittest.main()
