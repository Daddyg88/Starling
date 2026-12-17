"""You arrived in a new system."""

from events.base_event import BaseEvent
from events.system_facts import remember_star_pos, remember_system_facts
import random

from journal import bgs, power_here
from journal.hge_states import likely_materials, spoken_list

from core.event_bus import NORMAL

def is_criminal_system(entry):
    """Law and Disorder turned the Anarchy systems into Criminal systems. The journal's word for it is not known yet, so either word counts."""
    text = " ".join(str(entry.get(k) or "") for k in ("SystemGovernment", "SystemGovernment_Localised", "SystemSecurity", "SystemSecurity_Localised")).lower()
    return "criminal" in text or "anarchy" in text


JUMPS_LEFT_CHANCE = 0.3       # how often she mentions how many jumps are left


class FSDJump(BaseEvent):
    name = "FSDJump"
    priority = NORMAL
    keep = ("StarSystem", "JumpDist", "FuelUsed", "FuelLevel", "StarClass", "Wanted",)
    summary = "Jumped to {StarSystem} ({JumpDist:.1f} ly)"

    def update_state(self, entry, state):
        state.system = entry.get("StarSystem") or state.system
        state.bio.set_system(state.system)          # forget the last system's planets
        state.wanted = bool(entry.get("Wanted", False))
        if state.wanted:
            state.pending_events.append(("WantedHere", {"StarSystem": entry.get("StarSystem") or ""}))      # she tells you (events/crime_law.py)
        if is_criminal_system(entry):
            state.pending_events.append(("CriminalSystemHere", {"StarSystem": entry.get("StarSystem") or ""}))      # enforcers, not police (events/crime_law.py)
        remember_system_facts(entry, state)
        arrival = bgs.arrival_event(state)
        if arrival:
            state.pending_events.append(arrival)          # who leads here, a war, your own faction (journal/bgs.py)
        power_call = power_here.arrival_event(state)
        if power_call:
            state.pending_events.append(power_call)       # your Power's system, or someone else's (journal/power_here.py)
        state.docked = False
        state.station = None
        state.in_supercruise = True
        state.awaiting_discovery = True
        remember_star_pos(entry, state)
        if str(state.fsd_target or "").casefold() == str(entry.get("StarSystem") or "").casefold():
            state.fsd_target = None            # we got there
        if state.owned.has(entry.get("StarSystem")):
            state.pending_events.append(("OwnSystemArrival", {"StarSystem": entry.get("StarSystem") or ""}))
        hint = likely_materials(entry)
        if hint:
            state.pending_events.append(("HighGradeHint", {"State": hint[0], "Materials": spoken_list(hint[1]),
                                                           "StarSystem": entry.get("StarSystem") or ""}))
        left, state.route_jumps_left = state.route_jumps_left, None
        if isinstance(left, int) and left >= 1 and (left == 1 or random.random() < JUMPS_LEFT_CHANCE):
            state.pending_events.append(("JumpsLeft", {"jumps": left, "last": left == 1}))
