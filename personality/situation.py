"""A short, true summary of what is happening in the game right now, for her AI chat to look at.

Without it the chat model only knows the system and the ship, so "how are we doing?" got a generic answer. With it she can say the hull is
low or that you are sat in a starport. Only NOTABLE things are included (a full tank or an untouched hull is left out), so it stays small:
about 20 to 50 tokens of the model's window. It is built from what the journal and Status.json already told her; nothing is looked up or sent anywhere."""
import re
import time

SRV_FLAG = 1 << 26
LANDED_FLAG = 1 << 1
ON_FOOT_FLAG2 = 1 << 0
RECENT_ATTACK_SECONDS = 120.0
LOW_FUEL_FRACTION = 0.4
LOW_HULL_FRACTION = 0.8
INSTRUCTION = "What is happening right now (use it only when it helps; never read numbers out unless asked): "


def _clean(text, limit=40):
    """A name from the game (station, planet) with anything odd removed: it goes into her instructions, so it must only be a name."""
    return re.sub(r"[^A-Za-z0-9 '.\-]", "", str(text or "")).strip()[:limit]


def situation_line(state, now=None):
    """One sentence about the game right now, or '' when there is nothing worth saying (no state, main menu, game closed)."""
    if state is None or getattr(state, "at_main_menu", False) or getattr(state, "game_quit", False):
        return ""
    now = time.monotonic() if now is None else now
    flags = int(getattr(state, "status_flags", 0) or 0)
    flags2 = int(getattr(state, "status_flags2", 0) or 0)
    parts = []
    station = _clean(getattr(state, "station", ""))
    body = _clean(getattr(state, "current_body", ""))
    if getattr(state, "docked", False):
        parts.append("docked at %s" % station if station else "docked")
    elif flags2 & ON_FOOT_FLAG2:
        parts.append("the Commander is on foot")
    elif flags & SRV_FLAG or getattr(state, "in_nomad", False):
        parts.append("the Commander is driving the SRV" + (" near %s" % body if body else ""))
    elif flags & LANDED_FLAG:
        parts.append("landed" + (" on %s" % body if body else ""))
    elif getattr(state, "in_supercruise", False):
        parts.append("in supercruise")
    elif getattr(state, "in_world", False):
        parts.append("flying in normal space" + (" near %s" % body if body else ""))
    hull = getattr(state, "hull_health", 1.0)
    if isinstance(hull, (int, float)) and hull < LOW_HULL_FRACTION:
        parts.append("the hull is at %d%%" % round(max(0.0, hull) * 100))
    if getattr(state, "shields_up", True) is False:
        parts.append("the shields are down")
    fuel, capacity = getattr(state, "fuel_main", None), getattr(state, "fuel_capacity", None)
    if isinstance(fuel, (int, float)) and isinstance(capacity, (int, float)) and capacity > 0 and fuel / capacity < LOW_FUEL_FRACTION:
        parts.append("fuel is low (%d%%)" % round(100.0 * fuel / capacity))
    cargo, hold = getattr(state, "cargo_tons", None), getattr(state, "cargo_capacity", None)
    if isinstance(cargo, (int, float)) and cargo > 0:
        parts.append("carrying %d of %d tonnes of cargo" % (round(cargo), round(hold)) if isinstance(hold, (int, float)) and hold > 0 else "carrying cargo")
    if getattr(state, "wanted", False):
        parts.append("the Commander is wanted here")
    if now - float(getattr(state, "attacked_at", -999.0) or -999.0) < RECENT_ATTACK_SECONDS:
        parts.append("the ship was just attacked")
    if getattr(state, "target_locked", False):
        parts.append("a ship is targeted")
    if now < float(getattr(state, "mining_until", 0.0) or 0.0):
        parts.append("mining")
    jumps = getattr(state, "route_jumps_left", None)
    if isinstance(jumps, int) and jumps > 0 and not getattr(state, "docked", False):
        parts.append("%d jump%s left on the route" % (jumps, "" if jumps == 1 else "s"))
    if not parts:
        return ""
    return INSTRUCTION + "; ".join(parts) + "."
