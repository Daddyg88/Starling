import unittest

from mining import commodities
from tests.test_brain import Base


class FakePrices:
    def __init__(self):
        self.calls = []

    def enabled(self):
        return True

    def lookup_async(self, system, commodity, cb, mode="sell", order="best"):
        self.calls.append((system, commodity, mode, order))


class TradeGoodsTests(Base):
    def setUp(self):
        super().setUp()
        self.prices = FakePrices()
        self.brain.prices = self.prices

    def test_names_map_to_game_symbols(self):
        self.assertEqual(commodities.from_speech("find me narcotics")[0], "basicnarcotics")
        self.assertEqual(commodities.from_speech("battle weapons please")[0], "battleweapons")
        self.assertEqual(commodities.from_speech("imperial slaves")[0], "imperialslaves")
        self.assertIsNone(commodities.from_speech("get me some water"))

    def test_find_me_narcotics_looks_it_up(self):
        self.assertIsNotNone(self.ask("find me narcotics"))
        self.assertEqual(self.prices.calls[-1][1:3], ("basicnarcotics", "buy"))

    def test_find_me_battle_weapons(self):
        self.ask("find me battle weapons")
        self.assertEqual(self.prices.calls[-1][1:3], ("battleweapons", "buy"))

    def test_i_want_to_buy_is_not_carriers(self):
        self.ask("i want to buy narcotics")
        self.assertEqual(self.prices.calls[-1][1:3], ("basicnarcotics", "buy"))

    def test_where_can_i_buy_still_works(self):
        self.ask("where can i buy narcotics")
        self.assertEqual(self.prices.calls[-1][1], "basicnarcotics")

    def test_selling_a_trade_good(self):
        self.ask("where can i sell battle weapons")
        self.assertEqual(self.prices.calls[-1][1:3], ("battleweapons", "sell"))


if __name__ == "__main__":
    unittest.main()
