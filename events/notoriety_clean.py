"""You moved to a clean ship (she glitches back).

Made up by STARLING herself (journal/notoriety.py NotorietyWatch publishes it on the bus); the game writes no line for it."""

from events.base_event import BaseEvent
from core.event_bus import LOW


class NotorietyClean(BaseEvent):
    name = "NotorietyClean"
    priority = LOW
    source = "app"
    announce = False
    summary = "You moved to a clean ship (she glitches back)"
