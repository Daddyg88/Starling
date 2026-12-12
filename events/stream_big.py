"""A big gift, raid or cheer: a big happy reaction"""

from events.base_event import BaseEvent
from core.event_bus import LOW


class StreamBig(BaseEvent):
    """Made up by STARLING herself (streaming/ publishes it on the bus); only the hologram listens."""
    name = "StreamBig"
    priority = LOW
    source = "app"
    summary = "A big gift, raid or cheer: a big happy reaction"
