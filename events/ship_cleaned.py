"""You told her the ship's record is clean again.

Made up by STARLING herself (journal/crime_watch.py and the brain publish it on the bus); the game writes no line for it."""

from events.base_event import BaseEvent
from core.event_bus import LOW


class ShipCleaned(BaseEvent):
    name = "ShipCleaned"
    priority = LOW
    source = "app"
    announce = False
    summary = "Ship record cleaned"
