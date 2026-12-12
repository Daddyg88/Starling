"""You committed a crime that was never confirmed, and nobody traced it to you: you got away with it.

Made up by STARLING herself (journal/crime_watch.py publishes it on the bus); the game writes no line for it. She is relieved, and enjoys it a little."""

from events.base_event import BaseEvent
from core.event_bus import LOW


class CrimeGotAway(BaseEvent):
    name = "CrimeGotAway"
    priority = LOW
    source = "app"
    announce = False
    summary = "You got away with it"
