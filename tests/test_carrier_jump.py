"""Carrier jumps: she says where the carrier is going, when it leaves, how far, how much tritium, and when it arrived."""
import json
import re
import unittest
from pathlib import Path

from core.event_bus import EventBus
from events.registry import load_registry
from journal.game_state import GameState
from journal.processor import EventProcessor

FLEET, SQUAD = 111, 222
OLD, NEW = 2283412689626, 5032191791834          # two real made-up systems, a cube apart (decoded: about 40 ly)


def stats(carrier=FLEET, kind="FleetCarrier", name="Sea Breeze", call="K7Q-B0Z", fuel=836):
    return {"event": "CarrierStats", "CarrierID": carrier, "CarrierType": kind, "Callsign": call, "Name": name, "FuelLevel": fuel}


def where(system="Wregoe LP-E c25-8", address=OLD, carrier=FLEET, kind="FleetCarrier"):
    return {"event": "CarrierLocation", "CarrierID": carrier, "CarrierType": kind, "StarSystem": system, "SystemAddress": address}


def request(system="Wregoe JU-E c25-18", address=NEW, carrier=FLEET, stamp="2026-11-11T18:31:36Z", leaves="2026-11-11T18:47:10Z"):
    return {"event": "CarrierJumpRequest", "timestamp": stamp, "CarrierType": "FleetCarrier", "CarrierID": carrier,
            "SystemName": system, "Body": system + " ABC 2 f", "SystemAddress": address, "BodyID": 41, "DepartureTime": leaves}


def run(entries, silent=False):
    bus, got = EventBus(), []
    bus.subscribe("*", lambda e: got.append((e.name, e.data)))
    state = GameState()
    proc = EventProcessor(bus, {}, state, load_registry())
    for entry in entries:
        proc.handle_entry(entry, silent=silent)
    return got, state


def said(got, name):
    return [data for n, data in got if n == name]


class JumpOrdered(unittest.TestCase):
    def test_she_says_where_when_how_far_and_the_tritium(self):
        got, _ = run([stats(), where(), request()])
        (line,) = said(got, "CarrierJumpOrdered")
        self.assertEqual(line["carrier"], "Sea Breeze")
        self.assertEqual(line["system"], "Wregoe JU-E c25-18")
        self.assertEqual(line["minutes"], 16)                           # 18:31:36 -> 18:47:10
        self.assertEqual(line["when"], "in about 16 minutes")
        self.assertEqual(line["ly"], 40)
        self.assertEqual(line["fuel"], 836)
        self.assertIn("roughly 40 light years", line["details"])
        self.assertIn("836 tonnes of tritium", line["details"])

    def test_the_request_itself_says_nothing(self):
        got, _ = run([stats(), where(), request()])
        self.assertNotIn("CarrierJumpRequest", [n for n, _ in got])

    def test_a_hand_named_system_gets_no_distance_but_still_the_rest(self):
        got, _ = run([stats(), where(), request("HIP 30377", 79247165795)])
        (line,) = said(got, "CarrierJumpOrdered")
        self.assertIsNone(line["ly"])
        self.assertNotIn("light years", line["details"])
        self.assertIn("836 tonnes", line["details"])
        self.assertEqual(line["system"], "HIP 30377")

    def test_an_exact_journal_position_is_used_for_the_start(self):
        got, state = run([stats(), where()])
        state.fleet_carrier_pos = (315.0, 35.0, 35.0)
        proc_got, _ = [], None
        bus, out = EventBus(), []
        bus.subscribe("*", lambda e: out.append((e.name, e.data)))
        proc = EventProcessor(bus, {}, state, load_registry())
        proc.handle_entry(request())
        self.assertEqual(said(out, "CarrierJumpOrdered")[0]["ly"], 40)

    def test_nothing_known_still_works(self):
        got, _ = run([request()])
        (line,) = said(got, "CarrierJumpOrdered")
        self.assertEqual(line["carrier"], "the carrier")
        self.assertIsNone(line["fuel"])
        self.assertEqual(line["details"], "")
        self.assertEqual(line["system"], "Wregoe JU-E c25-18")

    def test_no_time_means_soon(self):
        entry = request()
        entry.pop("DepartureTime")
        got, _ = run([stats(), entry])
        line = said(got, "CarrierJumpOrdered")[0]
        self.assertIsNone(line["minutes"])
        self.assertEqual(line["when"], "soon")

    def test_catching_up_on_old_journal_lines_says_nothing(self):
        got, state = run([stats(), where(), request()], silent=True)
        self.assertEqual(got, [])
        self.assertEqual(state.pending_events, [])

    def test_a_request_with_no_system_says_nothing(self):
        entry = request()
        entry["SystemName"] = ""
        got, _ = run([stats(), entry])
        self.assertEqual(said(got, "CarrierJumpOrdered"), [])


class TwoCarriers(unittest.TestCase):
    def test_the_squadron_carrier_never_replaces_your_fleet_carrier(self):
        _, state = run([stats(), where(), stats(SQUAD, "SquadronCarrier", "Fort Agincourt", "EAOC", 877),
                        where("Wregoe JU-E c25-18", NEW, SQUAD, "SquadronCarrier")])
        self.assertEqual(state.fleet_carrier_name, "Sea Breeze")
        self.assertEqual(state.fleet_carrier_id, FLEET)
        self.assertEqual(state.fleet_carrier_system, "Wregoe LP-E c25-8")
        self.assertEqual(state.carriers[SQUAD]["fuel"], 877)
        self.assertEqual(state.carriers[FLEET]["fuel"], 836)

    def test_a_squadron_jump_uses_its_own_name_and_tritium(self):
        got, _ = run([stats(), stats(SQUAD, "SquadronCarrier", "Fort Agincourt", "EAOC", 877), request(carrier=SQUAD)])
        line = said(got, "CarrierJumpOrdered")[0]
        self.assertEqual(line["carrier"], "Fort Agincourt")
        self.assertEqual(line["fuel"], 877)


class CancelledAndArrived(unittest.TestCase):
    def test_cancelled(self):
        got, _ = run([stats(), {"event": "CarrierJumpCancelled", "CarrierID": FLEET}])
        self.assertEqual(said(got, "CarrierJumpCalledOff"), [{"carrier": "Sea Breeze", "summary": "Sea Breeze jump cancelled"}])

    def test_arrival_names_the_carrier_not_the_serial(self):
        jump = {"event": "CarrierJump", "Docked": True, "StationName": "K7Q-B0Z", "StationType": "FleetCarrier",
                "MarketID": FLEET, "StarSystem": "HIP 30377", "SystemAddress": 79247165795}
        got, state = run([stats(), jump])
        (line,) = said(got, "CarrierJumpDone")
        self.assertEqual((line["carrier"], line["system"]), ("Sea Breeze", "HIP 30377"))
        self.assertEqual(state.fleet_carrier_system, "HIP 30377")
        self.assertNotIn("CarrierJump", [n for n, _ in got])            # the journal event itself stays quiet

    def test_arrival_is_quiet_while_catching_up(self):
        jump = {"event": "CarrierJump", "StationName": "K7Q-B0Z", "StarSystem": "HIP 30377"}
        got, _ = run([stats(), jump], silent=True)
        self.assertEqual(got, [])


class SquadronCarrierAboard(unittest.TestCase):
    def test_riding_the_squadron_carrier_uses_its_name_not_its_callsign(self):
        jump = {"event": "CarrierJump", "Docked": True, "StationName": "EAOC", "StationType": "SquadronCarrier",
                "MarketID": SQUAD, "StarSystem": "HIP 30377", "SystemAddress": 79247165795}
        got, state = run([stats(), stats(SQUAD, "SquadronCarrier", "Fort Agincourt", "EAOC", 877), jump])
        self.assertEqual(said(got, "CarrierJumpDone")[0]["carrier"], "Fort Agincourt")
        self.assertEqual(state.fleet_carrier_name, "Sea Breeze")          # your fleet carrier is still yours
        self.assertEqual(state.carrier_names["EAOC"], "Fort Agincourt")

    def test_docking_lines_name_the_squadron_carrier_too(self):
        from events.carriers import spoken_station
        _, state = run([stats(SQUAD, "SquadronCarrier", "Fort Agincourt", "EAOC", 877)])
        self.assertEqual(spoken_station({"StationName": "EAOC", "StationType": "SquadronCarrier"}, state), "Fort Agincourt")
        _, state = run([stats(SQUAD, "SquadronCarrier", "Fort Agincourt", "EA0-C1X", 877)])
        self.assertEqual(spoken_station({"StationName": "EA0-C1X", "StationType": "FleetCarrier"}, state), "Fort Agincourt")


class Wiring(unittest.TestCase):
    NAMES = ("CarrierJumpOrdered", "CarrierJumpCalledOff", "CarrierJumpDone")

    def test_settings_and_cooldowns_exist(self):
        events = json.loads(Path("config/events.json").read_text(encoding="utf-8"))["events"]
        speech = json.loads(Path("config/speech.json").read_text(encoding="utf-8"))["cooldown_seconds"]
        for name in self.NAMES:
            self.assertIn(name, events)
            self.assertIn(name, speech)

    def test_every_line_exists_formats_and_is_clean(self):
        data = json.loads(Path("voicepacks/default/carriers.json").read_text(encoding="utf-8"))
        fields = {"carrier": "Sea Breeze", "system": "Colonia", "when": "in about 16 minutes", "details": "It is roughly 40 light years."}
        banned = ("laugh", "giggle", "chortle", "uploading", "baka", "ug,", "uhh", "gtfo")
        for name in self.NAMES:
            for suffix in ("", "_Sarcastic", "_Close", "_Frustrated"):
                lines = data[name + suffix]
                self.assertGreaterEqual(len(lines), 2, name + suffix)
                self.assertEqual(len(lines), len(set(lines)), name + suffix)
                for line in lines:
                    self.assertFalse(set(re.findall(r"\{(\w+)\}", line)) - set(fields), line)
                    spoken = line.format(**fields)
                    self.assertFalse([w for w in banned if w in spoken.lower()], line)
        for line in data["CarrierJumpOrdered"]:
            self.assertIn("{system}", line)
            self.assertIn("{when}", line)


if __name__ == "__main__":
    unittest.main()
