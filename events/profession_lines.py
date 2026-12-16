"""Journal lines that only tell her what kind of work you do (0.96.263). Nothing is spoken for them; personality/activity.py counts them per ship.

ColonisationContribution   you delivered goods to a colony construction site
SearchAndRescue            you handed in rescue or salvage items
PowerplayCollect           you picked up Powerplay goods
PowerplayDeliver           you delivered Powerplay goods"""

from events.base_event import BaseEvent
from core.event_bus import LOW


class ColonisationContribution(BaseEvent):
    """Goes on the bus (so her mood can enjoy it: the 'building' taste) but she says nothing, there is no line for it."""
    name = "ColonisationContribution"
    priority = LOW
    keep = ("MarketID",)
    summary = "Delivered goods to a colony build site"


class SearchAndRescue(BaseEvent):
    name = "SearchAndRescue"
    priority = LOW
    announce = False


class PowerplayCollect(BaseEvent):
    name = "PowerplayCollect"
    priority = LOW
    announce = False


class PowerplayDeliver(BaseEvent):
    name = "PowerplayDeliver"
    priority = LOW
    announce = False
