"""Your ranks. The game writes "Rank" when you load in (every rank as a number) and "Promotion" when one goes up.

Nothing is spoken for these lines: they only let her answer "what is my rank?" (personality/ranks.py has the names)."""

from core.event_bus import LOW
from events.base_event import BaseEvent
from personality.ranks import RANK_KEYS


def _take(entry, state):
    for key in RANK_KEYS:
        value = entry.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            state.ranks = dict(getattr(state, "ranks", None) or {}, **{key: value})


class Rank(BaseEvent):
    name = "Rank"
    priority = LOW
    announce = False

    def update_state(self, entry, state):
        _take(entry, state)


class Promotion(BaseEvent):
    name = "Promotion"
    priority = LOW
    announce = False

    def update_state(self, entry, state):
        _take(entry, state)
