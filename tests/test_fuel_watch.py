import unittest

from navigation.fuel_watch import FuelWatch


def jump(used=1.0, level=20.0, star="N"):
    return {"FuelUsed": used, "FuelLevel": level, "StarClass": star}


class FuelWatchTests(unittest.TestCase):
    def test_learns_the_cost_of_a_jump(self):
        w = FuelWatch()
        w.on_jump(jump(1.0), 32, None)
        w.on_jump(jump(2.5), 32, None)
        self.assertEqual(w.per_jump(), 2.5)

    def test_scoop_here_when_low_and_the_route_is_longer_than_the_fuel(self):
        w = FuelWatch()
        said = w.on_jump(jump(2.0, level=12.0, star="K"), 32, 30)          # 12 t = 6 jumps, 30 to go, 37% tank
        self.assertEqual(said[0], "FuelWatchScoop")
        self.assertEqual(said[1]["percent"], 38)

    def test_no_scoop_hint_when_the_tank_is_fine(self):
        self.assertIsNone(FuelWatch().on_jump(jump(2.0, level=28.0, star="G"), 32, 30))

    def test_warning_at_a_star_you_cannot_scoop(self):
        said = FuelWatch().on_jump(jump(2.0, level=5.0, star="N"), 32, 30)         # 2 jumps of fuel left at a neutron star
        self.assertEqual(said[0], "FuelWatchNoScoop")
        self.assertEqual(said[1]["jumps"], 2)

    def test_quiet_when_the_tank_covers_the_route(self):
        self.assertIsNone(FuelWatch().on_jump(jump(2.0, level=10.0, star="N"), 32, 4))

    def test_quiet_with_no_route(self):
        self.assertIsNone(FuelWatch().on_jump(jump(2.0, level=2.0, star="N"), 32, None))

    def test_unscoopable_star_classes(self):
        for star in ("N", "DA", "H", "AeBe", "L", "T", "TTS", ""):
            self.assertIsNone(FuelWatch().on_jump(jump(2.0, level=20.0, star=star), 32, 30), star)      # plenty of fuel: no scoop hint
        for star in ("K", "M", "O"):
            self.assertEqual(FuelWatch().on_jump(jump(2.0, level=10.0, star=star), 32, 30)[0], "FuelWatchScoop", star)

    def test_plan_at_plot_time(self):
        w = FuelWatch()
        w.on_jump(jump(2.0, level=30.0), 32, None)
        key, values = w.plan(30.0, 32, 40)                  # 80 t needed, 30 in the tank
        self.assertEqual(key, "RouteFuelNeed")
        self.assertEqual(values["possible"], 15)
        self.assertEqual(values["scoops"], 2)
        self.assertIsNone(w.plan(30.0, 32, 10))             # 20 t is fine
        self.assertIsNone(FuelWatch().plan(30.0, 32, 40))   # nothing learned yet: no guess


    def test_half_tank_nudge_once(self):
        w = FuelWatch()
        said = w.on_jump(jump(2.0, level=15.0, star="N"), 32, 40)             # 47% at a neutron star, 7 jumps left in the tank
        self.assertEqual(said[0], "FuelWatchHalf")
        self.assertIsNone(w.on_jump(jump(2.0, level=13.0, star="N"), 32, 39))   # not again straight away

    def test_half_tank_nudge_can_come_back_after_a_refill(self):
        w = FuelWatch()
        w.on_jump(jump(2.0, level=15.0, star="N"), 32, 40)
        w.on_jump(jump(2.0, level=31.0, star="K"), 32, 39)                    # scooped back up
        self.assertEqual(w.on_jump(jump(2.0, level=15.0, star="N"), 32, 30)[0], "FuelWatchHalf")

    def test_scoop_here_beats_the_half_nudge(self):
        w = FuelWatch()
        self.assertEqual(w.on_jump(jump(2.0, level=15.0, star="K"), 32, 40)[0], "FuelWatchScoop")
        self.assertIsNone(w.on_jump(jump(2.0, level=13.0, star="N"), 32, 39))

    def test_warning_comes_at_five_jumps(self):
        said = FuelWatch().on_jump(jump(2.0, level=10.0, star="N"), 32, 40)   # 5 jumps of fuel, 31%
        self.assertIn(said[0], ("FuelWatchNoScoop", "FuelWatchHalf"))

    def test_no_nudge_when_the_tank_covers_the_route(self):
        self.assertIsNone(FuelWatch().on_jump(jump(2.0, level=15.0, star="N"), 32, 5))


if __name__ == "__main__":
    unittest.main()
