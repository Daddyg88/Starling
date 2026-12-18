"""Law and Disorder update (9 December 2026): a crime you committed was confirmed (someone saw it, or it was traced to you).
The line lists, for each faction or Power, the confirmed bounty and fine. She says nothing about it (CommitCrime and the payoff lines
already speak), but she remembers that you are wanted."""

from events.base_event import BaseEvent
from core.event_bus import LOW
from journal.notoriety import mark_current_ship, on_foot_crime


def _whole(value):
    return int(value) if isinstance(value, (int, float)) and value > 0 else 0


class CrimeConfirm(BaseEvent):
    name = "CrimeConfirm"
    priority = LOW
    announce = False
    summary = "Crime confirmed: {total_text} credits"

    def handle(self, entry):
        places = [p for p in (entry.get("Jurisdictions") or []) if isinstance(p, dict)]
        total = sum(_whole(p.get("ConfirmedBounty")) + _whole(p.get("ConfirmedFine")) for p in places)
        return {"total": total, "total_text": "{:,}".format(total), "count": len(places)}

    def update_state(self, entry, state):
        credits = sum(_whole(p.get("ConfirmedBounty")) + _whole(p.get("ConfirmedFine")) for p in (entry.get("Jurisdictions") or []) if isinstance(p, dict))
        if not on_foot_crime(entry, state):
            mark_current_ship(state, credits)
        if any(_whole(p.get("ConfirmedBounty")) for p in (entry.get("Jurisdictions") or []) if isinstance(p, dict)):
            state.wanted = True
