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


class FromTheStream(unittest.TestCase):
    """Questions chat asked on the 3 December stream that she answered badly."""
    @classmethod
    def setUpClass(cls):
        cls.k = Knowledge()

    def says(self, text, needle):
        got = self.k.lookup(text)
        self.assertTrue(got and needle in got[1].lower(), (text, got))

    def test_stream_questions(self):
        self.says("what is the significance of 42", "hitchhiker")
        self.says("how many neutron stars are there in the galaxy", "million")
        self.says("open the pod bay doors", "afraid i can't")
        self.says("how about global thermonuclear war", "only winning move")
        self.says("who is your favourite cmdr", "my commander")
        self.says("will she notice other human players if they are in the same instance but not in a wing", "journal")

    def test_a_neutron_star_is_still_a_neutron_star(self):
        self.says("what is a neutron star", "collapsed core")

    def test_how_are_you_with_a_name(self):
        from personality.smalltalk import intent_for
        for text in ("how are you ben", "how are you commander", "how are you doing today"):
            self.assertEqual(intent_for(text), "Talk_HowAreYou", text)
        self.assertNotEqual(intent_for("what are you doing"), "Talk_HowAreYou")

    def test_plotting_line_does_not_name_spansh(self):
        import json
        from pathlib import Path
        lines = json.loads((Path(__file__).resolve().parent.parent / "voicepacks/default/route.json").read_text(encoding="utf-8"))
        self.assertFalse([line for line in lines["RoutePlotting"] if "spansh" in line.lower()])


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
