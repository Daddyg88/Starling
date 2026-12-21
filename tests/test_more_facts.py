"""0.96.284: stored ships and modules, carrier money and fuel, squadron, Powerplay pay, taxis and community goals."""
import json
import tempfile
import unittest
from pathlib import Path

from journal.storage import StorageBook
from tests.helpers import make_processor
from tests.test_brain import Base

STORED_SHIPS = {"event": "StoredShips", "StationName": "G6G-WVH", "MarketID": 1, "StarSystem": "Wregoe",
                "ShipsHere": [{"ShipID": 61, "ShipType": "viper", "ShipType_Localised": "Viper Mk III", "Value": 1},
                              {"ShipID": 23, "ShipType": "mandalay", "Name": "EXo 1", "Value": 1}],
                "ShipsRemote": [{"ShipID": 60, "ShipType": "python", "Name": "", "StarSystem": "Sol", "ShipMarketID": 2, "TransferPrice": 1262, "TransferTime": 300, "Value": 1}]}
STORED_MODULES = {"event": "StoredModules", "StationName": "Jameson", "StarSystem": "Shinrarta", "Items": [
    {"Name": "$int_hyperdrive_size5_class5_name;", "Name_Localised": "5A Frame Shift Drive", "StarSystem": "Sol", "TransferCost": 5000, "TransferTime": 600},
    {"Name": "$hpt_pulselaser_fixed_small_name;", "Name_Localised": "Pulse Laser", "StorageSlot": 3}]}


def run(lines):
    processor, bus, heard = make_processor()
    for line in lines:
        processor.handle_line(json.dumps(line))
    return processor, heard


class Storage(unittest.TestCase):
    def test_stored_ships_are_found_by_type_and_name(self):
        book = StorageBook()
        book.on_stored_ships(STORED_SHIPS)
        self.assertEqual([s["type"] for s in book.find_ships("python")], ["python"])
        self.assertEqual(book.find_ships("exo 1")[0]["type"], "mandalay")
        self.assertEqual(book.find_ships("viper")[0]["here"], True)
        self.assertEqual(book.find_ships("anaconda"), [])

    def test_modules_are_found_and_store_and_retrieve_update_them(self):
        book = StorageBook()
        book.on_stored_modules(STORED_MODULES)
        self.assertEqual(book.find_modules("frame shift drive")[0]["name"], "5A Frame Shift Drive")
        book.on_module_retrieve({"RetrievedItem_Localised": "5A Frame Shift Drive"})
        self.assertEqual(book.find_modules("frame shift drive"), [])
        book.on_module_store({"StoredItem_Localised": "Shield Booster"}, "Sol", "Abraham")
        self.assertEqual(book.find_modules("shield booster")[0]["station"], "Abraham")

    def test_it_survives_a_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "s.json"
            StorageBook(path).on_stored_ships(STORED_SHIPS)
            self.assertTrue(StorageBook(path).find_ships("python"))

    def test_the_journal_lines_fill_the_book(self):
        processor, _ = run([STORED_SHIPS, STORED_MODULES])
        self.assertTrue(processor.state.storage.find_ships("python"))
        self.assertTrue(processor.state.storage.find_modules("pulse laser"))


class Questions(Base):
    def setUp(self):
        super().setUp()
        self.book = StorageBook()
        self.state.storage = self.book

    def said(self):
        return " ".join(str(x) for x in self.speech.said)

    def test_where_did_i_park_my_python(self):
        self.book.on_stored_ships(STORED_SHIPS)
        self.assertTrue(self.ask("where did i park my python"))
        self.assertIn("Sol", self.said())
        self.assertIn("1,262", self.said())

    def test_a_module_question(self):
        self.book.on_stored_modules(STORED_MODULES)
        self.assertTrue(self.ask("where is my frame shift drive"))
        self.assertIn("Sol", self.said())

    def test_unknown_storage_is_said_not_guessed(self):
        self.assertTrue(self.ask("where did i park my python"))
        self.assertIn("haven't seen", self.said())

    def test_other_where_is_my_questions_are_left_alone(self):
        self.book.on_stored_ships(STORED_SHIPS)
        self.assertFalse(self.speech.said)
        self.ask("where is my carrier")
        self.assertNotIn("Store", self.topic() or "")


class Events(unittest.TestCase):
    def names(self, heard):
        return [e.name for e in heard]

    def test_carrier_fuel_money_and_decommission(self):
        processor, heard = run([
            {"event": "CarrierDepositFuel", "CarrierID": 5, "Amount": 100, "Total": 450},
            {"event": "CarrierBankTransfer", "CarrierID": 5, "Deposit": 1000000, "CarrierBalance": 7500000},
            {"event": "CarrierDecommission", "CarrierID": 5, "ScrapRefund": 1000, "ScrapTime": 4102444800},
            {"event": "CarrierCancelDecommission", "CarrierID": 5}])
        s = processor.state
        self.assertEqual((s.carrier_fuel, s.carrier_balance, s.carrier_scrapping), (450, 7500000, False))
        self.assertIn("CarrierDepositFuel", self.names(heard))
        self.assertIn("CarrierDecommission", self.names(heard))

    def test_someone_elses_carrier_does_not_change_yours(self):
        processor, _ = run([{"event": "CarrierStats", "CarrierID": 5, "Callsign": "AAA-111", "Name": "MINE"},
                            {"event": "CarrierDepositFuel", "CarrierID": 9, "Amount": 1, "Total": 99}])
        self.assertIsNone(processor.state.carrier_fuel)

    def test_squadron_changes(self):
        processor, heard = run([{"event": "JoinedSquadron", "SquadronName": "EAST ORION COMPANY"},
                                {"event": "SquadronPromotion", "SquadronName": "EAST ORION COMPANY", "OldRank": 1, "NewRank": 2}])
        self.assertEqual(processor.state.squadron, "East Orion Company")
        self.assertIn("SquadronPromotion", self.names(heard))
        processor, _ = run([{"event": "JoinedSquadron", "SquadronName": "X Y"}, {"event": "LeftSquadron", "SquadronName": "X Y"}])
        self.assertIsNone(processor.state.squadron)

    def test_powerplay_taxi_and_goal_lines(self):
        processor, heard = run([{"event": "PowerplaySalary", "Power": "Edmund Mahon", "Amount": 5000},
                                {"event": "BookTaxi", "Cost": 1000, "DestinationSystem": "Sol"},
                                {"event": "CommunityGoal", "CurrentGoals": [{"CGID": 1, "Title": "Rebuild", "SystemName": "Sol", "PlayerContribution": 5, "IsComplete": False}]},
                                {"event": "CommunityGoalReward", "Name": "Rebuild", "Reward": 90000}])
        for name in ("PowerplaySalary", "BookTaxi", "CommunityGoalReward"):
            self.assertIn(name, self.names(heard))
        self.assertEqual(processor.state.community_goals[0]["title"], "Rebuild")

    def test_silent_replay_says_nothing(self):
        processor, bus, heard = make_processor()
        processor.handle_line(json.dumps({"event": "SquadronPromotion", "SquadronName": "X"}), silent=True)
        self.assertEqual(heard, [])

    def test_every_new_spoken_event_has_lines_and_a_switch(self):
        import events.more_facts as mf
        from core.settings import load_event_config
        lines = json.loads(Path("voicepacks/default/more_facts.json").read_text(encoding="utf-8"))
        config = load_event_config()
        for cls in [c for c in vars(mf).values() if isinstance(c, type) and getattr(c, "name", "") and getattr(c, "announce", False)]:
            self.assertIn(cls.name, lines, cls.name)
            self.assertIn(cls.name, config, cls.name)


class Facts(Base):
    def said(self):
        return " ".join(str(x) for x in self.speech.said)

    def test_carrier_questions(self):
        self.ask("how much tritium is on my carrier")
        self.assertIn("haven't seen", self.said())
        self.state.carrier_fuel, self.state.carrier_balance = 450, 7_500_000
        self.speech.said.clear()
        self.ask("how much tritium is on my carrier")
        self.assertIn("450", self.said())
        self.speech.said.clear()
        self.ask("how much money is in my carrier")
        self.assertIn("7,500,000", self.said())

    def test_goals_question(self):
        self.state.community_goals = [{"title": "Rebuild", "system": "Sol", "contributed": 5000, "complete": False}]
        self.ask("any community goals")
        self.assertIn("Rebuild", self.said())


if __name__ == "__main__":
    unittest.main()
