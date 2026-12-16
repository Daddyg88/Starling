"""She guesses the Record Cleaner was used (0.96.267). Made up by STARLING (journal/clean_watch.py); the game writes no line for it.

CleanGuess   credits left silently while docked in a notorious ship, so she marked the ship clean and says so (and that you can tell her if she is wrong)."""

from core.event_bus import NORMAL
from events.base_event import BaseEvent


class CleanGuess(BaseEvent):
    name = "CleanGuess"
    priority = NORMAL
    source = "app"
    summary = "She thinks the ship was just cleaned"
