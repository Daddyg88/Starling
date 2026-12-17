"""The list of your active missions, which the game writes when you load in. Not announced; journal/session_facts.py counts them."""

from events.base_event import BaseEvent
from core.event_bus import LOW


class Missions(BaseEvent):
    name = "Missions"
    priority = LOW
    announce = False
