"""The ship you fly got more notorious.

Made up by STARLING herself (journal/notoriety.py NotorietyWatch publishes it on the bus); the game writes no line for it."""

from events.base_event import BaseEvent
from core.event_bus import LOW


class NotorietyUp(BaseEvent):
    name = "NotorietyUp"
    priority = LOW
    source = "app"
    announce = False
    summary = "The ship you fly got more notorious"
