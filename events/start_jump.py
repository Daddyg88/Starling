"""Your jump drive has started charging."""

from events.base_event import BaseEvent

SCOOPABLE = set("OBAFGKM")      # the fuel scoop only works on these star classes
from core.event_bus import NORMAL
from core.logger import get_logger
_dbg = get_logger("start_jump")


class StartJump(BaseEvent):
    name = "StartJump"
    priority = NORMAL
    keep = ("JumpType", "StarSystem", "StarClass",)
    summary = "Charging {JumpType} jump"

    def handle(self, entry):
        data = super().handle(entry)
        star = str(entry.get("StarClass") or "").strip()
        if star:
            data["Scoopable"] = star[:1].upper() in SCOOPABLE and star.upper() not in ("N", "H")
            if star.upper() == "N":
                data["Boost"] = "neutron"           # not for fuel, but you can supercharge the drive there
            elif star[:1].upper() == "D":
                data["Boost"] = "whitedwarf"        # white dwarfs (D, DA, DB...) give a smaller supercharge
        return data

    def update_state(self, entry, state):
        if str(entry.get("JumpType") or "").lower() == "hyperspace":
            # the arrival star's class: the game's FSDJump entry does not carry it, this one does (the fuel watch needs it on arrival)
            state.jump_star = (str(entry.get("StarSystem") or ""), str(entry.get("StarClass") or "").strip())
            try:
                state.bio.start_leaving()          # the biology overlay goes now, not when you arrive
            except Exception:
                _dbg.debug("ignored error (line 32)", exc_info=True)
                pass
