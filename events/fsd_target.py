"""You selected the next jump target."""

from events.base_event import BaseEvent
from core.event_bus import LOW


class FSDTarget(BaseEvent):
    name = "FSDTarget"
    priority = LOW
    keep = ("Name", "RemainingJumpsInRoute", "SystemAddress",)
    summary = "Next jump target: {Name}"

    def update_state(self, entry, state):
        state.fsd_target = entry.get("Name") or state.fsd_target
        state.fsd_target_address = entry.get("SystemAddress") or None      # says exactly where it is (navigation/system_address.py)
        left = entry.get("RemainingJumpsInRoute")
        state.route_jumps_left = int(left) if isinstance(left, (int, float)) else None
