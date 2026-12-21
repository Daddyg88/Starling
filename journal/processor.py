"""
The EventProcessor: the middle-man between raw journal lines and the event bus.

For each line it:
  1. works out the event name,
  2. asks the matching file in events/ to update the game state and tidy the data,
  3. checks events.json (enabled? priority?),
  4. announces the result on the event bus.

SAFETY RULE: an event whose own file says it is CRITICAL is always announced
as critical, even if someone edits events.json to try to silence it.
"""

from collections import Counter

from core.event_bus import CRITICAL
from core.logger import get_logger
from journal import parser

log = get_logger("processor")


def looks_like_carrier(entry, state):
    """DockingGranted and friends do not say the station type: a serial that is YOUR carrier's counts."""
    from events.carriers import is_own_carrier
    return is_own_carrier(entry, state)


class EventProcessor:
    def __init__(self, bus, event_config, state, registry):
        self.bus = bus
        self.event_config = event_config
        self.state = state
        self.registry = registry
        self.unknown_events = 0     # lines we deliberately ignore
        self.ignored = Counter()    # which event names we ignored, and how often
        self.damaged_lines = 0
        self.skipped_by_settings = 0
        self.modes = lambda: {}     # the app sets this to the 'events.modes' setting: {event name: speak | quiet | ignore} (core/event_modes.py)
        self.line_listeners = []    # functions called as listener(name, line, silent) for EVERY journal line, known or not (journal/law_notes.py)
        self.raw_listeners = []     # functions called as listener(entry, silent) for every journal line that has an event file (the settlement recorder)

    # ---- journal lines ----
    def handle_line(self, line, silent=False):
        """Process one journal line. silent=True updates state but says nothing."""
        name = parser.extract_event_name(line)
        for listener in self.line_listeners:
            try:
                listener(name, line, silent)
            except Exception:
                log.exception("A journal line listener failed")
        if name == "Music":
            self._note_music(line)
        handler = self.registry.get(name) if name else None
        if handler is None or handler.source != "journal":
            self.unknown_events += 1
            if name:
                self.ignored[name] += 1
            return
        entry = parser.parse_entry(line)
        if entry is None:
            self.damaged_lines += 1
            log.warning("Skipping a damaged journal line (%s)", name)
            return
        self.handle_entry(entry, silent)

    def _note_music(self, line):
        """The game plays the 'MainMenu' track when you are at the main menu, and a different one once you are back in the world.
        Status.json is not rewritten at the menu, so this is how she knows you left the cockpit."""
        try:
            track = str((parser.parse_entry(line) or {}).get("MusicTrack") or "")
        except Exception:
            return
        if track:
            self.state.at_main_menu = track.lower() == "mainmenu"

    def handle_entry(self, entry, silent=False):
        handler = self.registry.get(entry.get("event"))
        if handler is None or handler.source != "journal":
            return
        handler.update_state(entry, self.state)
        for listener in self.raw_listeners:
            try:
                listener(entry, silent)
            except Exception:
                log.exception("A journal listener failed")
        pending, self.state.pending_events = list(getattr(self.state, "pending_events", None) or []), []
        if handler.name == "FSDJump" and not silent:
            self.bus.publish("journal.arrived", {"StarSystem": entry.get("StarSystem", "")}, "low")    # auto honk listens for this
        if silent or not handler.announce:
            return
        data = handler.handle(entry)
        if data.get("StationName"):
            try:
                from events.carriers import spoken_station
                data["StationName"] = spoken_station(dict(entry, StationType=entry.get("StationType") or ("FleetCarrier" if looks_like_carrier(entry, self.state) else "")), self.state) or data["StationName"]
            except Exception:
                log.exception("The station name could not be tidied")
        if data.get("StationName") and handler.name in ("DockingRequested", "DockingGranted", "Docked", "Undocked"):
            try:
                from events.carriers import is_own_carrier
                if not data.get("StationType") and looks_like_carrier(entry, self.state):
                    data["StationType"] = "FleetCarrier"             # an older journal line without the type
                if is_own_carrier(dict(entry, StationType=data.get("StationType") or entry.get("StationType") or ""), self.state):
                    data["OwnCarrier"] = True                        # YOUR carrier: she says "home" (line_keys.py)
            except Exception:
                log.exception("Could not tell whether this is your own carrier")
        if getattr(handler, "tag_on_foot", False):
            data["OnFoot"] = bool(getattr(self.state, "status_flags2", 0) & 1)      # Status.json Flags2 bit 0
        if not data.pop("_silent", False):
            self._announce(handler, data)
        for name, extra in pending:       # things this line made her notice (undiscovered system, jumps left)
            self.emit(name, extra)

    # ---- events made up from Status.json ----
    def emit(self, name, data):
        """Announce an event STARLING worked out for herself (e.g. LowFuel)."""
        handler = self.registry.get(name)
        if handler is None:
            log.error("emit() called for unknown event %s", name)
            return
        self._announce(handler, data)

    # ---- shared ----
    def _announce(self, handler, data):
        priority = handler.priority
        enabled = True
        config = self.event_config.get(handler.name)
        if config:
            enabled = config["enabled"]
            priority = config["priority"]
        if handler.priority == CRITICAL:
            priority = CRITICAL
            enabled = True
        if not enabled:
            self.skipped_by_settings += 1
            return
        mode = "speak"
        try:
            from core.event_modes import mode_of
            mode = mode_of(self.modes(), handler.name, critical=(priority == CRITICAL))
        except Exception:
            log.debug("Could not read the event modes", exc_info=True)
        if mode == "ignore":
            self.skipped_by_settings += 1
            return
        data = dict(data)
        if mode == "quiet":
            data["quiet"] = True                      # still published (mood, memory and the log see it); the speaker leaves it alone
        data["summary"] = handler.describe(data)
        self.bus.publish(handler.name, data, priority)

    # ---- "what did I miss?" ----
    def ignored_report(self, limit=None):
        """Lines like 'ShipTargeted: 412' for events STARLING does not know yet."""
        items = self.ignored.most_common(limit)
        return ["%s: %d" % (name, count) for name, count in items]
