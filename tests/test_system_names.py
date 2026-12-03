import unittest

from navigation import system_names as sn
from navigation.neutron_router import NeutronRouter, dist

# real systems from the neutron list: name -> true position
REAL = {
    "Eorgh Prooe CQ-Y f0": (-10922.34375, -1762.6875, 19756.34375),
    "Greou Eorg KX-U e2-0": (-28073.90625, -1097.84375, 3332.40625),
    "Greou Eorg JR-W e1-0": (-27652.9375, -1135.71875, 3113.375),
    "Greou Hypeia QX-U e2-0": (-27199.0, -1082.96875, 13638.9375),
}


def table():
    return sn.learn_sectors([(n, p) for n, p in REAL.items()])


class DecodeFromName(unittest.TestCase):
    def test_lands_inside_the_cube(self):
        sectors = table()
        for name, real in REAL.items():
            guess, error = sn.decode(name, sectors)
            self.assertLessEqual(dist(guess, real), error + 1, name)

    def test_a_different_system_in_a_known_sector(self):
        guess, _ = sn.decode("Greou Eorg PD-T e3-0", table())          # real position (-28035, -1116, 3417)
        self.assertLess(dist(guess, (-28035.15625, -1116.25, 3417.0)), 140)

    def test_unknown_sector_or_hand_named_system_gives_nothing(self):
        self.assertIsNone(sn.decode("Nowhere Land AB-C d1", table()))
        self.assertIsNone(sn.decode("Sol", table()))
        self.assertIsNone(sn.decode("", table()))

    def test_any_capital_letters_work(self):
        sectors = table()
        a = sn.decode("Eorgh Prooe CQ-Y f0", sectors)
        self.assertEqual(sn.decode("eorgh prooe cq-y f0", sectors), a)
        self.assertEqual(sn.decode("EORGH PROOE CQ-Y F0", sectors), a)

    def test_said_aloud_with_spaces_instead_of_hyphens(self):
        sectors = table()
        a = sn.decode("Eorgh Prooe CQ-Y f0", sectors)
        self.assertEqual(sn.decode("Eorgh Prooe Cq Y F0", sectors), a)
        self.assertEqual(sn.decode("eorgh prooe cq y f 0", sectors), a)
        self.assertEqual(sn.decode("Greou Eorg Kx U E2 0", sectors), sn.decode("Greou Eorg KX-U e2-0", sectors))

    def test_canonical_spelling(self):
        sectors = table()
        self.assertEqual(sn.canonical("Eorgh Prooe Cq Y F9", sectors), "Eorgh Prooe CQ-Y f9")
        self.assertEqual(sn.canonical("greou eorg kx u e2 0", sectors), "Greou Eorg KX-U e2-0")
        self.assertIsNone(sn.canonical("Sol", sectors))
        self.assertIsNone(sn.canonical("Nowhere Land AB-C d1", sectors))

    def test_big_cubes_are_too_rough(self):
        self.assertIsNone(sn.decode("Greou Eorg AA-A h0", table()))

    def test_a_name_in_two_places_is_dropped(self):
        both = sn.learn_sectors([("Odd Sector AA-A d1-0", (0.0, 0.0, 0.0)), ("Odd Sector AA-A d1-1", (30000.0, 0.0, 0.0))])
        self.assertIsNone(both["Odd Sector"])
        self.assertIsNone(sn.decode("Odd Sector BB-B d1-0", both))

    def test_router_locate_uses_list_then_name(self):
        router = NeutronRouter([(n, p) for n, p in REAL.items()])
        self.assertEqual(router.locate("Eorgh Prooe CQ-Y f0"), REAL["Eorgh Prooe CQ-Y f0"])
        guess = router.locate("Greou Eorg PD-T e3-0")
        self.assertIsNotNone(guess)
        self.assertIsNone(router.locate("Sol"))




class AddressTests(unittest.TestCase):
    def test_real_system_number(self):
        from navigation.system_address import decode_address
        (x, y, z), error = decode_address(1558243964)          # Dryao Chroa RZ-O e6-0, listed at (9456.8, 1147.6, 29571.9)
        self.assertLess(abs(x - 9456.8) + abs(y - 1147.6) + abs(z - 29571.9), 3 * error)

    def test_rubbish_numbers(self):
        from navigation.system_address import decode_address
        self.assertIsNone(decode_address(None))
        self.assertIsNone(decode_address("x"))
        self.assertIsNone(decode_address(0))

    def test_small_size_names_are_not_trusted(self):
        from navigation.system_names import decode
        self.assertIsNone(decode("Dryao Chroa CX-A c27-6", {"Dryao Chroa": (7, 32, 23)}))


if __name__ == "__main__":
    unittest.main()
