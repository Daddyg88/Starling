"""You committed a crime.

Law and Disorder (9 December 2026) removed Faction, Bounty and Fine from this line and put a list called Jurisdictions in their place
(each has a Name, a Bounty, and whether it is Confirmed or Hostile). So that the old voice lines and mood rules keep working, the old
three names are worked out from that list when the game does not write them."""

from events.base_event import BaseEvent
from core.event_bus import NORMAL
from journal.notoriety import mark_current_ship


def _places(entry):
    return [p for p in (entry.get("Jurisdictions") or []) if isinstance(p, dict)]


def _whole(value):
    return int(value) if isinstance(value, (int, float)) and value > 0 else 0


class CommitCrime(BaseEvent):
    name = "CommitCrime"
    priority = NORMAL
    keep = ("CrimeType", "Faction", "Fine", "Bounty",)
    summary = "Crime committed: {CrimeType}"

    def handle(self, entry):
        data = super().handle(entry)
        places = _places(entry)
        if places:
            if "Bounty" not in data:
                data["Bounty"] = sum(_whole(p.get("Bounty")) for p in places)
            if "Faction" not in data:
                names = [str(p.get("Name")) for p in places if p.get("Type") == "Faction" and p.get("Name")]
                if names:
                    data["Faction"] = names[0]
            data["hostile"] = any(p.get("Hostile") for p in places)
        return data

    def update_state(self, entry, state):
        mark_current_ship(state)                 # notoriety belongs to the ship the crime was done in
        bounty = entry.get("Bounty", 0)
        if isinstance(bounty, (int, float)) and bounty > 0:
            state.wanted = True          # you now have a bounty (notoriety)
        elif any(_whole(p.get("Bounty")) for p in _places(entry)):
            state.wanted = True          # the new law system: the bounty is inside Jurisdictions
