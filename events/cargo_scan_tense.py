"""Scanned for cargo while she thinks you carry contraband.

Made up by STARLING herself (journal/crime_watch.py and the brain publish it on the bus); the game writes no line for it."""

from events.base_event import BaseEvent
from core.event_bus import LOW


class CargoScanTense(BaseEvent):
    name = "CargoScanTense"
    priority = LOW
    source = "app"
    announce = False
    summary = "Cargo scan with contraband aboard"
