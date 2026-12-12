"""The stream intro: she is straightening her collar or suit"""

from events.base_event import BaseEvent
from core.event_bus import LOW


class IntroSuit(BaseEvent):
    """Made up by STARLING herself (streaming/ publishes it on the bus); only the hologram listens."""
    name = "IntroSuit"
    priority = LOW
    source = "app"
    summary = "The stream intro: she is straightening her collar or suit"
