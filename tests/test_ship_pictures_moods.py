"""Ship pictures, and the two new moods (Infatuated above Close, Upset below Frustrated)."""
import json
import tempfile
import unittest
from pathlib import Path

from core import paths
from personality import moods
from personality.dialogue import DialogueManager
from personality.mood_engine import BANDS, MoodEngine
from ui import portraits, ship_pictures


class ShipPictureTests(unittest.TestCase):
    def test_names_become_the_same_slug(self):
        self.assertEqual(ship_pictures.slug("Cobra MkIII"), "cobra3")
        self.assertEqual(ship_pictures.slug("Cobra Mark 3"), "cobra3")
        self.assertEqual(ship_pictures.slug("Type-9 Heavy"), "type9heavy")

    def test_finds_by_game_code_and_by_name(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "cobra3.png").write_bytes(b"x")
            (Path(folder) / "anaconda.jpg").write_bytes(b"x")
            self.assertEqual(ship_pictures.picture_for("cobramkiii", folders=[folder]).name, "cobra3.png")
            self.assertEqual(ship_pictures.picture_for("", "Anaconda", folders=[folder]).name, "anaconda.jpg")
            self.assertIsNone(ship_pictures.picture_for("python", folders=[folder]))

    def test_newer_ships_without_a_localised_name_are_said_properly_and_have_pictures(self):
        from core.ships import ship_name
        for code, said, picture in (("smallcombat01_nx", "Kestrel Mark 2", "kestrel2.webp"), ("mediumtransport01", "Lynx Highliner", "lynxhighliner.webp"),
                                    ("anacondamkii", "Anaconda Mark 2", "anaconda2.webp")):
            self.assertEqual(ship_name(code), said)
            self.assertEqual(ship_pictures.picture_for(code, "").name, picture)

    def test_the_copperhead_has_its_picture_by_code_and_by_name(self):
        self.assertEqual(ship_pictures.picture_for("mediumsmuggler01", "").name, "copperhead.webp")
        self.assertEqual(ship_pictures.picture_for("mediumsmuggler01", "Copperhead").name, "copperhead.webp")
        self.assertEqual(ship_pictures.picture_for("", "Copperhead").name, "copperhead.webp")

    def test_mk1_wiki_names_match(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "sidewinder1.png").write_bytes(b"x")
            self.assertIsNotNone(ship_pictures.picture_for("sidewinder", folders=[folder]))

    def test_every_bundled_picture_is_named_with_a_slug(self):
        for path in ship_pictures.ASSETS.iterdir():
            if path.suffix in ship_pictures.EXTENSIONS:
                self.assertEqual(ship_pictures.slug(path.stem), path.stem)

    def test_known_ships_have_their_picture(self):
        for code in ("anaconda", "cobramkiii", "typex", "federation_dropship_mkii", "python_nx", "sidewinder"):
            self.assertIsNotNone(ship_pictures.picture_for(code, folders=[ship_pictures.ASSETS]), code)


class MoodTests(unittest.TestCase):
    def engine(self):
        return MoodEngine.__new__(MoodEngine)

    def band(self, score, current=None):
        engine = self.engine()
        engine.options = {"frustrated_at": -35, "sarcastic_at": -10, "friendly_at": 10, "close_at": 30,
                          "infatuated_at": 60, "upset_at": -60, "hysteresis": 4}
        return engine._band_for(score, current)

    def test_seven_bands_in_order(self):
        self.assertEqual(BANDS, list(moods.ORDER))

    def test_new_bands_reached_going_up_and_down(self):
        self.assertEqual(self.band(45), "Close")
        self.assertEqual(self.band(60), "Infatuated")
        self.assertEqual(self.band(60, "Close"), "Infatuated")
        self.assertEqual(self.band(-50), "Frustrated")
        self.assertEqual(self.band(-61, "Frustrated"), "Frustrated")    # hysteresis: 4 points past the line going down
        self.assertEqual(self.band(-65, "Frustrated"), "Upset")
        self.assertEqual(self.band(-61, "Upset"), "Upset")
        self.assertEqual(self.band(-58, "Upset"), "Frustrated")         # back up the moment she crosses the line

    def test_new_moods_use_the_older_lines_and_their_own(self):
        dialogue = DialogueManager(paths.VOICEPACKS_DIR / "default").load()
        close = len(dialogue.pool("FSDJump", "Close"))
        self.assertGreaterEqual(len(dialogue.pool("FSDJump", "Infatuated")), close + 1)
        self.assertGreaterEqual(len(dialogue.pool("FSDJump", "Upset")), len(dialogue.pool("FSDJump", "Frustrated")) + 1)

    def test_every_own_line_has_the_placeholders_the_old_ones_use(self):
        data = json.load(open(Path(__file__).resolve().parent.parent / "voicepacks/default/moods.json", encoding="utf-8"))
        for key, lines in data.items():
            if key.startswith("_"):
                continue
            self.assertTrue(key.rsplit("_", 1)[1] in ("Infatuated", "Upset"), key)
            self.assertTrue(all(isinstance(line, str) and line for line in lines))

    def test_your_own_pictures_win_and_are_kept_outside_the_program_folder(self):
        with tempfile.TemporaryDirectory() as mine:
            self.assertEqual(portraits.USER_PORTRAITS.parts[-2:], ("data", "portraits"))          # data/ is kept by every update
            self.assertNotEqual(portraits.portrait_for("Friendly", user_folder=mine).parent.name, "")       # nothing of yours yet: the shipped picture
            Path(mine, "Neutral.png").write_bytes(b"x")
            self.assertEqual(portraits.portrait_for("Friendly", user_folder=mine), Path(mine, "Neutral.png"))
            Path(mine, "Friendly.jpg").write_bytes(b"x")
            self.assertEqual(portraits.portrait_for("Friendly", user_folder=mine).name, "Friendly.jpg")
            self.assertEqual(portraits.portrait_for("Sarcastic", user_folder=mine).name, "Neutral.png")

    def test_portrait_falls_back_to_the_parent_mood(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "Close.png").write_bytes(b"x")
            (Path(folder) / "Neutral.png").write_bytes(b"x")
            self.assertEqual(portraits.portrait_for("Infatuated", folder).name, "Close.png")
            self.assertEqual(portraits.portrait_for("Upset", folder).name, "Neutral.png")


if __name__ == "__main__":
    unittest.main()
