"""This ship got cleaner.

Made up by STARLING herself (journal/notoriety.py NotorietyWatch publishes it on the bus); the game writes no line for it."""

from events.base_event import BaseEvent
from core.event_bus import LOW


class NotorietyDown(BaseEvent):
    name = "NotorietyDown"
    priority = LOW
    source = "app"
    announce = False
    summary = "This ship got cleaner"
