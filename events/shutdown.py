"""The game is closing."""

from events.base_event import BaseEvent
from core.event_bus import NORMAL
from core.logger import get_logger
_dbg = get_logger("shutdown")


class Shutdown(BaseEvent):
    name = "Shutdown"
    priority = NORMAL
    summary = "Game shutting down"

    def update_state(self, entry, state):
        state.in_world = False
        state.at_main_menu = False
        state.game_quit = True            # every overlay hides
        try:
            state.bio.reset()             # and the biology memory of the system is dropped
        except Exception:
            _dbg.debug("ignored error (line 18)", exc_info=True)
            pass
