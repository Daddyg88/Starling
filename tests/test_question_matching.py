"""She knows the answers; these check she connects differently worded questions to them."""
import unittest

from personality.knowledge import Knowledge
from personality.live_answers import LiveAnswers


class QuestionMatching(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = Knowledge()

    def has(self, text, needle):
        got = self.k.lookup(text)
        got = got[1] if got else None
        self.assertTrue(got and needle in str(got).lower(), (text, got))

    def test_contractions_and_paraphrases(self):
        self.has("what's the distance to andromeda", "andromeda")
        self.has("how far does a carrier jump", "carrier")
        self.has("how many stars are in the galaxy", "billion")

    def test_non_elite_elite_guard(self):
        got = self.k.lookup("what is the hardest thing in elite")
        got = got[1] if got else None
        self.assertFalse(got and "diamond" in str(got).lower())

    def test_carrier_range_is_not_my_ship(self):
        self.assertIsNone(LiveAnswers(lambda: object()).answer("how far can a fleet carrier jump", object()))


class CarrierLines(unittest.TestCase):
    def test_owner_does_not_hear_she_wants_one(self):
        import json
        from pathlib import Path
        lines = json.loads((Path(__file__).resolve().parent.parent / "voicepacks/default/brain.json").read_text(encoding="utf-8"))
        own = " ".join(lines["Brain_Carriers_Own"]).lower()
        self.assertIn("love", own)
        self.assertNotIn("i'd love one", own)
        self.assertNotIn("want", own)

    def test_brain_picks_the_own_pool(self):
        from personality.brain import Brain
        b = Brain.__new__(Brain)
        class S: fleet_carrier_name = "Home Sweet"
        b.state_provider = lambda: S()
        self.assertTrue(b._owns_carrier())
        b.state_provider = lambda: object()
        self.assertFalse(b._owns_carrier())


if __name__ == "__main__":
    unittest.main()
