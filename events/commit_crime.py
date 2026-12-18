"""You committed a crime.

Law and Disorder (9 December 2026) removed Faction, Bounty and Fine from this line and put a list called Jurisdictions in their place
(each has a Name, a Bounty, and whether it is Confirmed or Hostile). So that the old voice lines and mood rules keep working, the old
three names are worked out from that list when the game does not write them."""

from events.base_event import BaseEvent
from core.event_bus import NORMAL
from journal.notoriety import mark_current_ship, on_foot_crime


def _places(entry):
    return [p for p in (entry.get("Jurisdictions") or []) if isinstance(p, dict)]


def _whole(value):
    return int(value) if isinstance(value, (int, float)) and value > 0 else 0


def _confirmed(entry):
    """Is this crime already confirmed (it counts: fines, bounties, notoriety), or only unconfirmed (someone may have seen it, but nothing is on
    your record yet)? In a real journal an on-foot theft or a murder nobody has reported yet says "Confirmed": false in its Jurisdictions; a CrimeConfirm
    line follows if it is then traced to you. A line from before the update (no Jurisdictions list) is always a real crime."""
    places = _places(entry)
    if not places:
        return True
    return any(p.get("Confirmed") for p in places) or not any("Confirmed" in p for p in places)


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
        data["confirmed"] = _confirmed(entry)
        return data

    def update_state(self, entry, state):
        if not _confirmed(entry):
            return                               # not confirmed yet: no notoriety, no bounty. If it is traced to you, CrimeConfirm does it
        credits = sum(_whole(p.get("Bounty")) + _whole(p.get("Fine")) for p in _places(entry)) or _whole(entry.get("Bounty")) + _whole(entry.get("Fine"))
        if not on_foot_crime(entry, state):
            mark_current_ship(state, credits)    # notoriety belongs to the ship the crime was done in (not for a crime on foot)
        bounty = entry.get("Bounty", 0)
        was_wanted = bool(getattr(state, "wanted", False))
        amount = _whole(bounty) or sum(_whole(p.get("Bounty")) for p in _places(entry))
        if amount > 0:
            state.wanted = True          # you now have a bounty (notoriety); the new law system keeps it inside Jurisdictions
            state.pending_events = list(getattr(state, "pending_events", None) or []) + [("BountyPlaced", {"Bounty": amount, "BountyText": "{:,} credits".format(amount), "More": was_wanted,
                                                          "CrimeType": str(entry.get("CrimeType") or ""), "StarSystem": getattr(state, "system", "") or ""})]
