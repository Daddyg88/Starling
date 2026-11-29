"""
One shared rule for the overlays: they behave like the hologram.

  * They only show while Elite is the window you are in. When you alt-tab to something else (the browser, OBS, Starling's own window)
    the biology list, route map, red alert banner, settlement map and hack panel go away, and they come back when Elite is in front again.
    Where the window in front cannot be read (not Windows) nothing is hidden. Switch: `overlay.follow_game`.
  * They go away while a game screen is open (left or right panel, comms, the galaxy map, system map, FSS, station menus...: Status.json's
    GuiFocus is not 0) and come back when you are back in the cockpit or on foot. Switch: `overlay.hide_on_screens`.
    The route map keeps its own rule for this (it stays up for a route you have only just plotted).
The test buttons still show every overlay.
"""

import time

from core.logger import get_logger

log = get_logger("game_front")

CHECK_EVERY = 0.5            # asking Windows for the window in front more than twice a second is not needed

_cache = {"at": -100.0, "away": False}
title_provider = None        # tests put a fake here; None = ask Windows
state_getter = None          # the dashboard puts `lambda: app.state` here; tests put a fake. None = cannot tell which screen is open


def _title():
    if title_provider is not None:
        return title_provider()
    from ui.hologram_window import foreground_title
    return foreground_title()


def _window_away(settings, now):
    """True when Elite is not the window in front (asked at most twice a second)."""
    if not settings.get("overlay.follow_game", True):
        return False
    now = time.monotonic() if now is None else now
    if now - _cache["at"] < CHECK_EVERY:
        return _cache["away"]
    _cache["at"] = now
    title = _title()
    if title is None or title == "":
        _cache["away"] = False                 # cannot be read (or no window in front at all): leave the overlays alone
    else:
        from control.sender import _is_game
        _cache["away"] = not _is_game(title)
    return _cache["away"]


def screen_open(settings):
    """True while a game screen is open (GuiFocus is not 0): a side panel, the galaxy map, a station menu..."""
    if not settings.get("overlay.hide_on_screens", True) or state_getter is None:
        return False
    state = state_getter()
    return bool(int(getattr(state, "gui_focus", 0) or 0))


def away(settings, now=None, screens=True):
    """True when the overlays should be hidden: Elite is not in front, or (screens=True) a game screen is open."""
    try:
        if _window_away(settings, now):
            return True
        return bool(screens and screen_open(settings))
    except Exception:
        log.debug("Could not tell whether the overlays should be hidden", exc_info=True)
        return False


def reset():
    _cache["at"] = -100.0
    _cache["away"] = False
