"""What she says on arriving in a system that belongs to a Power (0.96.265). Made up by STARLING (journal/power_here.py).

PowerSystem   Kind is Home, Home_Pressure, Hostile or Contested. Only when you serve a Power."""

from core.event_bus import NORMAL
from events.base_event import BaseEvent


class PowerSystem(BaseEvent):
    name = "PowerSystem"
    priority = NORMAL
    source = "status"
    summary = "{StarSystem} is {ControllingPower} space"
