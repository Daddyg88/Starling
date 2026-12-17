import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from events.commit_crime import CommitCrime
from events.crime_confirm import CrimeConfirm
from events.loadout import Loadout
from events.pay_bounties import PayBounties
from events.pay_fines import PayFines
from journal.notoriety import NotoriousShips, ship_is_wanted


def state(book=None, ship_id=7, wanted=False):
    return SimpleNamespace(notoriety=book, ship_id=ship_id, wanted=wanted)


class ShipNotorietyTests(unittest.TestCase):
    def test_a_crime_marks_only_the_ship_it_was_done_in(self):
        book = NotoriousShips()
        s = state(book, ship_id=7)
        CommitCrime().update_state({"event": "CommitCrime", "CrimeType": "assault", "Jurisdictions": [{"Type": "Faction", "Name": "X", "Bounty": 400}]}, s)
        self.assertTrue(ship_is_wanted(s))
        s.ship_id = 8                                            # you swapped to a clean ship
        self.assertFalse(ship_is_wanted(s))
        s.ship_id = 7
        self.assertTrue(ship_is_wanted(s))

    def test_a_confirmed_crime_marks_the_ship(self):
        book = NotoriousShips()
        s = state(book)
        CrimeConfirm().update_state({"event": "CrimeConfirm", "Jurisdictions": [{"ConfirmedBounty": 100}]}, s)
        self.assertTrue(book.has(7))

    def test_paying_does_not_clear_the_mark(self):
        # Law and Disorder: notoriety goes at a Record Cleaner (or with the squadron perk), not by paying fines or bounties (0.96.272)
        for event in (PayBounties(), PayFines()):
            book = NotoriousShips()
            book.mark(7)
            s = state(book)
            event.update_state({"Amount": 100}, s)
            self.assertTrue(ship_is_wanted(s))
            self.assertFalse(s.wanted)                      # but you are no longer wanted

    def test_the_record_cleaner_still_clears_the_mark(self):
        from journal.notoriety import clear_current_ship
        book = NotoriousShips()
        book.mark(7)
        s = state(book)
        clear_current_ship(s)
        self.assertFalse(ship_is_wanted(s))

    def test_marks_are_remembered_after_a_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "n.json"
            NotoriousShips(path).mark(7)
            self.assertTrue(NotoriousShips(path).has(7))
            again = NotoriousShips(path)
            again.clear(7)
            self.assertFalse(NotoriousShips(path).has(7))

    def test_without_a_ship_number_the_old_wanted_flag_is_used(self):
        self.assertTrue(ship_is_wanted(state(NotoriousShips(), ship_id=None, wanted=True)))
        self.assertFalse(ship_is_wanted(state(NotoriousShips(), ship_id=None, wanted=False)))
        self.assertFalse(ship_is_wanted(None))

    def test_a_wanted_flag_from_the_game_does_not_drain_a_clean_ship(self):
        self.assertFalse(ship_is_wanted(state(NotoriousShips(), ship_id=7, wanted=True)))        # bounties are yours; notoriety is the ship's

    def test_the_loadout_gives_the_ship_number(self):
        s = SimpleNamespace(hull_health=1.0, ship=None, ship_name=None, ship_model=None, modules=[], slot_fit={}, ship_id=None)
        Loadout().update_state({"event": "Loadout", "Ship": "python", "ShipID": 42, "Modules": []}, s)
        self.assertEqual(s.ship_id, 42)


if __name__ == "__main__":
    unittest.main()
