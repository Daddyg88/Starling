"""What she says about the factions of the system you arrive in (0.96.264). Made up by STARLING from the FSDJump / Location line (journal/bgs.py).

SystemFactions   Kind is one of Conflict, Mine_Leading, Mine_Behind, Mine_Danger, Close. One switch, 'She tells me about the factions' (personality.bgs_calls)."""

from core.event_bus import NORMAL
from events.base_event import BaseEvent


class SystemFactions(BaseEvent):
    name = "SystemFactions"
    priority = NORMAL
    source = "status"
    summary = "Factions in {StarSystem}: {Leader} leads at {LeaderPct}%"
