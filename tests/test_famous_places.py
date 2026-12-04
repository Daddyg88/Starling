import tempfile
import unittest
from pathlib import Path

from navigation import famous_places
from navigation.known_positions import KnownPositions
from navigation.voice import FAVOURITES, clean


class FamousPlacesTests(unittest.TestCase):
    def test_every_alias_points_at_a_place_with_a_position(self):
        for spoken, name in famous_places.ALIASES.items():
            self.assertIsNotNone(famous_places.position(name), "%s -> %s" % (spoken, name))

    def test_known_values_are_checked_ones(self):
        self.assertEqual(famous_places.position("colonia"), (-9530.5, -910.28125, 19808.125))
        self.assertEqual(famous_places.position("Sagittarius A*"), (25.21875, -20.90625, 25899.96875))
        self.assertEqual(famous_places.position("Beagle Point"), (-1111.5625, -134.21875, 65269.75))
        self.assertEqual(famous_places.position("Sol"), (0.0, 0.0, 0.0))

    def test_no_data_files_needed_known_positions_knows_them(self):
        k = KnownPositions(Path(tempfile.mkdtemp()) / "k.json")
        self.assertEqual(k.get("Shinrarta Dezhra"), (55.71875, 17.59375, 27.15625))
        self.assertIsNone(k.get("Nowhere Special"))

    def test_what_you_learn_beats_the_built_in_value(self):
        k = KnownPositions(Path(tempfile.mkdtemp()) / "k.json")
        k.learn("Sol", (1, 2, 3))
        self.assertEqual(k.get("Sol"), (1.0, 2.0, 3.0))

    def test_spoken_names_become_the_real_system(self):
        for said, system in (("sacaqawea space port", "Skaudai CH-B d14-34"), ("hutton orbital", "Alpha Centauri"),
                             ("the pleiades", "Maia"), ("trappist-1", "Trappist-1"), ("salome's reach", "Oevasy SG-Y d0"),
                             ("barnard's star", "Barnard's Star")):
            self.assertEqual(FAVOURITES.get(clean(said)), system, said)

    def test_old_favourites_are_untouched(self):
        self.assertEqual(FAVOURITES["jaques"], "Colonia")
        self.assertEqual(FAVOURITES["the bubble"], "Sol")


if __name__ == "__main__":
    unittest.main()
