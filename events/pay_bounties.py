"""You paid off bounties. (Only used for Starling's mood.)"""

from events.base_event import BaseEvent
from core.event_bus import LOW
from journal.notoriety import clear_current_ship


class PayBounties(BaseEvent):
    name = "PayBounties"
    priority = LOW
    keep = ("Amount", "Faction",)
    summary = "Paid bounties: {Amount:,} credits"

    def update_state(self, entry, state):
        state.wanted = False
        clear_current_ship(state)       # paid off: this ship is clean again
