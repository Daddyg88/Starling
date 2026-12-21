"""You docked at a station."""

from events.base_event import BaseEvent
from events.carriers import remember_carrier_visit, spoken_station
from core.event_bus import NORMAL
from core.logger import get_logger
_dbg = get_logger("docked")


class Docked(BaseEvent):
    name = "Docked"
    priority = NORMAL
    keep = ("StationName", "StationType", "MarketID", "StarSystem", "Wanted", "StationServices",)
    summary = "Docked at {StationName} in {StarSystem}"

    def update_state(self, entry, state):
        state.docked = True
        if "Wanted" in entry:
            state.wanted = bool(entry["Wanted"])
        state.station = spoken_station(entry, state)
        state.system = entry.get("StarSystem") or state.system
        state.in_supercruise = False
        try:
            from journal.bgs import remember_station_faction
            remember_station_faction(entry, state)
        except Exception:
            _dbg.debug("ignored error (line 24)", exc_info=True)
            pass
        remember_carrier_visit(entry, state)
        cleaners = getattr(state, "record_cleaners", None)
        if cleaners is not None:
            try:
                state.cleaner_here = bool(cleaners.learn(entry))      # a station with a Record Cleaner (Law and Disorder): she remembers where
            except Exception:
                state.cleaner_here = False
        else:
            state.cleaner_here = False
