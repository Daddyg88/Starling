"""You repaired your ship at a station."""

from events.base_event import BaseEvent
from core.event_bus import LOW


class RepairAll(BaseEvent):
    name = "RepairAll"
    priority = LOW
    keep = ("Cost",)
    summary = "Ship repaired"

    def update_state(self, entry, state):
        state.hull_health = 1.0             # a full repair puts the hull back to 100 percent
