"""The stream intro: a flirty look at chat"""

from events.base_event import BaseEvent
from core.event_bus import LOW


class IntroFlirt(BaseEvent):
    """Made up by STARLING herself (streaming/ publishes it on the bus); only the hologram listens."""
    name = "IntroFlirt"
    priority = LOW
    source = "app"
    summary = "The stream intro: a flirty look at chat"
