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
        every = [l for k, v in pack.items() if k.endswith("Carrier") or "_Carrier_" in k for l in v]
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


if __name__ == "__main__":
    unittest.main()
