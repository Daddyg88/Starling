"""You paid for a specific repair (hull, a module, or the paintwork)."""

from events.base_event import BaseEvent
from core.event_bus import LOW


class Repair(BaseEvent):
    name = "Repair"
    priority = LOW
    keep = ("Item", "Cost",)
    summary = "Repaired {Item}"

    def update_state(self, entry, state):
        if str(entry.get("Item", "")).lower() in ("hull", "all"):
            state.hull_health = 1.0         # paying for a hull repair (or "all") fixes the hull
