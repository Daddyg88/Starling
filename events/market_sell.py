"""You sold something at a market."""

from events.base_event import BaseEvent
from core.event_bus import LOW


class MarketSell(BaseEvent):
    name = "MarketSell"
    priority = LOW
    keep = ("Type", "Count", "SellPrice", "TotalSale", "AvgPricePaid", "IllegalGoods", "StolenGoods", "BlackMarket",)
    summary = "Sold {Count} {Type}"

    def update_state(self, entry, state):
        from mining.hold import hold
        hold.remove(entry.get("Type"), entry.get("Count"))      # sold mined cargo is no longer in the hold
