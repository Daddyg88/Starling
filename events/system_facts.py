from core.logger import get_logger
_dbg = get_logger("system_facts")
"""What the journal says about the system you are in (FSDJump and Location both carry it). Used by the Home page."""


def remember_system_facts(entry, state):
    security = entry.get("SystemSecurity_Localised") or entry.get("SystemSecurity")
    if isinstance(security, str) and security:
        state.system_security = security.replace("$SYSTEM_SECURITY_", "").replace(";", "").replace("_", " ").strip().title() + " Security" \
            if security.startswith("$") else security
    allegiance = entry.get("SystemAllegiance")
    state.system_allegiance = allegiance if isinstance(allegiance, str) and allegiance else (
        "Independent" if "SystemAllegiance" in entry else state.system_allegiance)
    try:
        from journal.bgs import remember_factions, remember_station_faction
        remember_factions(entry, state)
        remember_station_faction(entry, state)
        from journal.power_here import remember_power_state
        remember_power_state(entry, state)
    except Exception:
        _dbg.debug("ignored error (line 18)", exc_info=True)
        pass                                     # a strange faction list must never stop a jump from being read
    population = entry.get("Population")
    if isinstance(population, (int, float)):
        state.system_population = int(population)


def remember_star_pos(entry, state):
    """The galaxy coordinates of the system (journal "StarPos": [x, y, z]). The emergency route finder needs them."""
    state.game_quit = False                  # a jump or a login means the game is running
    pos = entry.get("StarPos")
    if isinstance(pos, (list, tuple)) and len(pos) == 3 and all(isinstance(v, (int, float)) for v in pos):
        state.star_pos = (float(pos[0]), float(pos[1]), float(pos[2]))
        try:
            state.bio.set_position(state.star_pos)       # the biology codex is kept per galaxy region
        except Exception:
            _dbg.debug("ignored error (line 33)", exc_info=True)
            pass
