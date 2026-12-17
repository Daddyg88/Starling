"""Law trouble she warns you about (0.96.258).

WantedHere      you arrive in a system where you are wanted (the FSDJump line says "Wanted": true).
BountyPlaced    a bounty has just been put on you (a confirmed CommitCrime with a bounty).
CriminalSystemHere  you arrive in a Criminal system (Law and Disorder: the old Anarchy systems), where enforcers take the place of police.
IllegalCargoHere  you arrive in a system carrying stolen goods or contraband (journal/cargo_law.py works that out from Cargo.json).

None of these is a line the game writes: STARLING makes them up from lines she already reads. They are never in a dashboard tab, so a
tab being switched off does not silence a legal warning. One switch, 'She warns me about the law' (personality.law_calls), turns all three off."""

from core.event_bus import NORMAL
from events.base_event import BaseEvent


class WantedHere(BaseEvent):
    name = "WantedHere"
    priority = NORMAL
    source = "status"
    summary = "You are wanted in {StarSystem}"


class BountyPlaced(BaseEvent):
    name = "BountyPlaced"
    priority = NORMAL
    source = "status"
    summary = "A bounty was put on you: {BountyText}"


class CriminalSystemHere(BaseEvent):
    name = "CriminalSystemHere"
    priority = NORMAL
    source = "status"
    summary = "{StarSystem} is a criminal system"


class IllegalCargoHere(BaseEvent):
    name = "IllegalCargoHere"
    priority = NORMAL
    source = "app"
    announce = False
    summary = "You carry illegal cargo into {StarSystem}"
