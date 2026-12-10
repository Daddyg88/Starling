import json
import unittest

from personality import line_keys


class E:
    def __init__(self, name, **data):
        self.name, self.data = name, data


class CarrierDockingLineTests(unittest.TestCase):
    def test_a_carrier_gets_its_own_docking_lines(self):
        for name in ("DockingRequested", "DockingGranted", "Docked", "Undocked"):
            for kind in ("FleetCarrier", "SquadronCarrier"):
                self.assertEqual(line_keys.keys_for(E(name, StationType=kind)), [name + "_Carrier"], (name, kind))

    def test_a_normal_station_is_unchanged(self):
        self.assertEqual(line_keys.keys_for(E("Docked", StationType="Coriolis")), ["Docked"])
        self.assertEqual(line_keys.keys_for(E("DockingGranted", StationType="Outpost", LandingPad=5)), ["DockingGranted"])
        self.assertEqual(line_keys.keys_for(E("Undocked")), ["Undocked"])

    def test_the_lines_exist_and_do_not_sound_like_a_station(self):
        pack = json.load(open("voicepacks/default/carriers.json", encoding="utf8"))
        for key in ("DockingRequested_Carrier", "DockingGranted_Carrier", "Docked_Carrier", "Undocked_Carrier"):
            self.assertGreaterEqual(len(pack[key]), 8, key)
        every = [l for k, v in pack.items() if (k.endswith("_Carrier") or "_Carrier_" in k) for l in v]
        self.assertEqual(len(every), len(set(every)))
        for line in every:
            self.assertNotIn("{", line)
            self.assertLessEqual(len(line), 110, line)

    def test_the_events_keep_the_station_type(self):
        from events.docking_requested import DockingRequested
        from events.docking_granted import DockingGranted
        from events.undocked import Undocked
        for cls in (DockingRequested, DockingGranted, Undocked):
            data = cls().handle({"StationName": "X", "StationType": "FleetCarrier"})
            self.assertEqual(data["StationType"], "FleetCarrier")


class OwnCarrierTests(unittest.TestCase):
    def run_entries(self, entries):
        from core.event_bus import EventBus
        from events.registry import load_registry
        from journal.game_state import GameState
        from journal.processor import EventProcessor
        bus, got = EventBus(), []
        bus.subscribe("*", lambda e: got.append((e.name, e.data)))
        proc = EventProcessor(bus, {}, GameState(), load_registry())
        for entry in entries:
            proc.handle_entry(entry)
        return got

    STATS = {"event": "CarrierStats", "CarrierID": 1, "CarrierType": "FleetCarrier", "Callsign": "K7Q-B0Z", "Name": "Sea Breeze"}

    def test_your_own_carrier_is_marked_and_someone_elses_is_not(self):
        got = self.run_entries([self.STATS,
                                {"event": "DockingGranted", "StationName": "K7Q-B0Z", "StationType": "FleetCarrier", "LandingPad": 3},
                                {"event": "DockingGranted", "StationName": "X1X-Y2Y", "StationType": "FleetCarrier", "LandingPad": 3},
                                {"event": "DockingRequested", "StationName": "K7Q-B0Z"}])
        mine, theirs, no_type = [d for n, d in got if n in ("DockingGranted", "DockingRequested")]
        self.assertTrue(mine.get("OwnCarrier"))
        self.assertEqual(mine["StationName"], "Sea Breeze")                 # her name for it, never the serial
        self.assertFalse(theirs.get("OwnCarrier"))
        self.assertTrue(no_type.get("OwnCarrier"))                          # an older line with no type still counts as yours
        self.assertEqual(no_type["StationType"], "FleetCarrier")

    def test_your_own_carrier_gets_the_home_lines_first(self):
        class Ev:
            def __init__(self, name, **data):
                self.name, self.data = name, data
        for name in ("DockingRequested", "DockingGranted", "Docked", "Undocked"):
            self.assertEqual(line_keys.keys_for(Ev(name, StationType="FleetCarrier", OwnCarrier=True)), [name + "_OwnCarrier", name + "_Carrier"])

    def test_the_home_lines_exist_and_fill_in_the_name(self):
        pack = json.load(open("voicepacks/default/carriers.json", encoding="utf8"))
        every = []
        for key, lines in pack.items():
            if "OwnCarrier" in key:
                every += lines
        for key in ("DockingRequested_OwnCarrier", "DockingGranted_OwnCarrier", "Docked_OwnCarrier", "Undocked_OwnCarrier"):
            self.assertGreaterEqual(len(pack[key]), 6, key)
        self.assertEqual(len(every), len(set(every)))
        for line in every:
            self.assertLessEqual(len(line), 110, line)
            line.format(StationName="Sea Breeze")                           # only {StationName} is used


if __name__ == "__main__":
    unittest.main()
