"""You are flying a notorious ship (she glitches).

Made up by STARLING herself (journal/notoriety.py NotorietyWatch publishes it on the bus); the game writes no line for it."""

from events.base_event import BaseEvent
from core.event_bus import LOW


class NotorietyDark(BaseEvent):
    name = "NotorietyDark"
    priority = LOW
    source = "app"
    announce = False
    summary = "You are flying a notorious ship (she glitches)"
