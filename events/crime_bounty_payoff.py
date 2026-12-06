"""Law and Disorder update (9 December 2026): you paid off bounties and fines. The game writes one CrimeBountyPayoff line that lists every
place (faction or Power) the payment went to. She says what was cleared and where."""

from events.base_event import BaseEvent
from core.event_bus import LOW


def _whole(value):
    return int(value) if isinstance(value, (int, float)) and value >= 0 else 0


class CrimeBountyPayoff(BaseEvent):
    name = "CrimeBountyPayoff"
    priority = LOW
    keep = ("WasGlobalPayoff",)
    summary = "Paid off {total_text} credits in {where}"

    def handle(self, entry):
        places = [p for p in (entry.get("Jurisdictions") or []) if isinstance(p, dict)]
        total = sum(_whole(p.get("Bounty")) + _whole(p.get("Fine")) for p in places)
        names = [str(p.get("Name")) for p in places if p.get("Name")]
        where = names[0] if len(names) == 1 else ("%d places" % len(places) if places else "the galaxy")
        return {"total": total, "total_text": "{:,}".format(total), "count": len(places), "where": where,
                "global": bool(entry.get("WasGlobalPayoff"))}

    def update_state(self, entry, state):
        pass            # the new law system can leave you wanted somewhere else: the Wanted flag stays whatever the game last said
