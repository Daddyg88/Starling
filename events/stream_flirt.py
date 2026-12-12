"""A viewer subscribed, cheered or sent a Super Chat: a flirty look"""

from events.base_event import BaseEvent
from core.event_bus import LOW


class StreamFlirt(BaseEvent):
    """Made up by STARLING herself (streaming/ publishes it on the bus); only the hologram listens."""
    name = "StreamFlirt"
    priority = LOW
    source = "app"
    summary = "A viewer subscribed, cheered or sent a Super Chat: a flirty look"
