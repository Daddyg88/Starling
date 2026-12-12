"""The stream intro: she is fixing her hair (the hologram plays a hair clip)"""

from events.base_event import BaseEvent
from core.event_bus import LOW


class IntroHair(BaseEvent):
    """Made up by STARLING herself (streaming/ publishes it on the bus); only the hologram listens."""
    name = "IntroHair"
    priority = LOW
    source = "app"
    summary = "The stream intro: she is fixing her hair (the hologram plays a hair clip)"
