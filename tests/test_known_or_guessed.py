"""0.96.283: she says how sure she is about a ship's notoriety (counted, guessed or unknown)."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from journal.notoriety import NotoriousShips, how_sure, clear_current_ship
from tests.test_brain import Base


class BookTests(unittest.TestCase):
    def test_counted_crimes_are_seen_and_a_clean_ship_is_clean(self):
        book = NotoriousShips()
        book.mark(5, 20_000)
        self.assertEqual(book.how_sure(5), "seen")
        self.assertEqual(book.how_sure(6), "clean")

    def test_her_own_clean_guess_stays_a_guess_until_you_confirm(self):
        book = NotoriousShips()
        book.mark(5, 20_000)
        book.clear(5, guess=True)
        self.assertEqual(book.how_sure(5), "guess")
        book.clear(5)                                   # you told her
        self.assertEqual(book.how_sure(5), "clean")

    def test_a_wrong_guess_put_right_is_known_again(self):
        book = NotoriousShips()
        book.mark(5, 20_000)
        book.clear(5, guess=True)
        self.assertTrue(book.undo(5))
        self.assertEqual(book.how_sure(5), "seen")
        self.assertEqual(book.level(5), 2)

    def test_guess_survives_a_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "n.json"
            book = NotoriousShips(path)
            book.mark(5, 20_000)
            book.mark(6, 500)
            book.clear(5, guess=True)
            again = NotoriousShips(path)
            self.assertEqual(again.how_sure(5), "guess")
            self.assertEqual(again.how_sure(6), "seen")
            self.assertEqual(again.ships, {6})

    def test_an_old_list_file_is_only_guessed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "n.json"
            path.write_text(json.dumps([7, 9]))
            book = NotoriousShips(path)
            self.assertEqual(book.how_sure(7), "guess")

    def test_no_ship_number_is_unknown(self):
        self.assertEqual(how_sure(SimpleNamespace(notoriety=NotoriousShips(), ship_id=None)), "unknown")

    def test_clear_current_ship_default_is_certain(self):
        book = NotoriousShips()
        book.mark(5, 1)
        s = SimpleNamespace(notoriety=book, ship_id=5)
        clear_current_ship(s)
        self.assertEqual(book.how_sure(5), "clean")


class SpeechTests(Base):
    def setUp(self):
        super().setUp()
        self.book = NotoriousShips()
        self.state.notoriety = self.book
        self.state.ship_id = 5

    def said(self):
        return " ".join(str(x) for x in self.speech.said) if hasattr(self.speech, "said") else str(self.speech.__dict__)

    def test_counted_level_is_hedged(self):
        self.book.mark(5, 20_000)
        self.assertTrue(self.ask("how notorious is my ship"))
        self.assertIn("level 2", self.said())

    def test_clean_ship_is_hedged(self):
        self.assertTrue(self.ask("is my ship clean"))
        self.assertRegex(self.said().lower(), r"think|say|guess|know")

    def test_guessed_clean_says_guess(self):
        self.book.mark(5, 20_000)
        self.book.clear(5, guess=True)
        self.assertTrue(self.ask("am i notorious"))
        self.assertRegex(self.said().lower(), r"guess")

    def test_unknown_ship(self):
        self.state.ship_id = None
        self.assertTrue(self.ask("how notorious is my ship"))
        self.assertIn("don't know", self.said())


if __name__ == "__main__":
    unittest.main()
