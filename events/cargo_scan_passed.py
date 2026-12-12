"""The cargo scan with contraband aboard led to nothing.

Made up by STARLING herself (journal/crime_watch.py and the brain publish it on the bus); the game writes no line for it."""

from events.base_event import BaseEvent
from core.event_bus import LOW


class CargoScanPassed(BaseEvent):
    name = "CargoScanPassed"
    priority = LOW
    source = "app"
    announce = False
    summary = "You passed a cargo scan"
