"""You paid off bounties. (Only used for Starling's mood.)"""

from events.base_event import BaseEvent
from core.event_bus import LOW


class PayBounties(BaseEvent):
    name = "PayBounties"
    priority = LOW
    keep = ("Amount", "Faction",)
    summary = "Paid bounties: {Amount:,} credits"

    def update_state(self, entry, state):
        state.wanted = False
        # The ship's notoriety is NOT cleared here: since Law and Disorder it is only removed by a Record Cleaner (or the squadron Crime
        # Decay perk), not by paying a fine or a bounty. Her clean detection (journal/clean_watch.py) handles the cleaner.
