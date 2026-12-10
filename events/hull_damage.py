"""Your hull took damage. SAFETY: always announced."""

from events.base_event import BaseEvent
from core.event_bus import CRITICAL


class HullDamage(BaseEvent):
    name = "HullDamage"
    priority = CRITICAL
    keep = ("Health", "PlayerPilot", "Fighter",)

    def handle(self, entry):
        data = super().handle(entry)
        data.setdefault("Fighter", False)
        data.setdefault("PlayerPilot", True)
        health = entry.get("Health")
        if isinstance(health, (int, float)):
            data["Percent"] = round(health * 100)
        return data

    def update_state(self, entry, state):
        if entry.get("PlayerPilot", True) and not entry.get("Fighter", False):
            import time
            state.attacked_at = time.monotonic()
        health = entry.get("Health")
        in_srv = bool(int(getattr(state, "status_flags", 0) or 0) & (1 << 26))      # the SRV has its own hull: it is not the ship's
        if isinstance(health, (int, float)) and entry.get("PlayerPilot", True) \
                and not entry.get("Fighter", False) and not in_srv:
            state.hull_health = health

    def describe(self, data):
        who = "Fighter hull" if data.get("Fighter") else "Hull integrity"
        return "%s at %s%%" % (who, data.get("Percent", "?"))
