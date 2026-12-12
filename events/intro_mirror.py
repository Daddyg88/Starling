"""The stream intro: she is checking the mirror"""

from events.base_event import BaseEvent
from core.event_bus import LOW


class IntroMirror(BaseEvent):
    """Made up by STARLING herself (streaming/ publishes it on the bus); only the hologram listens."""
    name = "IntroMirror"
    priority = LOW
    source = "app"
    summary = "The stream intro: she is checking the mirror"
