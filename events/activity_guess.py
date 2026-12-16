"""She guesses what you are doing in the ship you have just taken (0.96.262). Made up by STARLING (personality/activity.py); the game writes no line for it."""

from core.event_bus import LOW
from events.base_event import BaseEvent


class ActivityGuess(BaseEvent):
    name = "ActivityGuess"
    priority = LOW
    source = "app"
    announce = False
    summary = "She guesses you are {Doing} in the {Ship}"
