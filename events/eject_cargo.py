"""You dumped cargo."""

from events.base_event import BaseEvent
from core.event_bus import NORMAL


class EjectCargo(BaseEvent):
    name = "EjectCargo"
    priority = NORMAL
    keep = ("Type", "Count",)
    summary = "Ejected {Count} {Type}"

    def update_state(self, entry, state):
        from mining.hold import hold
        hold.remove(entry.get("Type"), entry.get("Count"))      # jettisoned mined cargo is no longer in the hold
