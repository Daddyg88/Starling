"""You paid off fines. (Only used for Starling's mood.)"""

from events.base_event import BaseEvent
from core.event_bus import LOW
from journal.notoriety import clear_current_ship


class PayFines(BaseEvent):
    name = "PayFines"
    priority = LOW
    keep = ("Amount", "AllFines",)
    summary = "Paid fines: {Amount:,} credits"

    def update_state(self, entry, state):
        state.wanted = False
        clear_current_ship(state)       # paid off: this ship is clean again
