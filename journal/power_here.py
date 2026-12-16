"""Whose space you are in (Powerplay), from the FSDJump / Location line (0.96.265).

The line carries ControllingPower, Powers (every Power with a stake), PowerplayState (Stronghold, Fortified, Exploited...) and, in the newer game,
how much reinforcement and undermining the system has had. She says something on arrival only when you serve a Power and it matters:
your own Power's system (and when it is being undermined), another Power's system, or a system you serve a stake in but do not hold."""
import time

SAY_AGAIN_SECONDS = 1800
STRONG = ("stronghold", "fortified", "exploited", "controlled")


def _num(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def remember_power_state(entry, state):
    controlling = entry.get("ControllingPower")
    powers = [p.strip() for p in entry.get("Powers", []) if isinstance(p, str) and p.strip()] if isinstance(entry.get("Powers"), list) else []
    if not (isinstance(controlling, str) and controlling.strip()) and not powers and "PowerplayState" not in entry:
        state.system_power = None
        return
    state.system_power = {"power": controlling.strip() if isinstance(controlling, str) and controlling.strip() else None,
                          "state": str(entry.get("PowerplayState") or "").strip(), "powers": powers,
                          "reinforcement": _num(entry.get("PowerplayStateReinforcement")), "undermining": _num(entry.get("PowerplayStateUndermining"))}


def arrival_event(state, now=None):
    """("PowerSystem", data) or None. Once per system per half hour."""
    now = time.time() if now is None else now
    mine = str(getattr(state, "power", "") or "").strip()
    here = getattr(state, "system_power", None)
    if not mine or not here:
        return None
    system = getattr(state, "system", "") or ""
    said = state.__dict__.setdefault("power_said", {})
    if now - said.get(system.lower(), -1e9) < SAY_AGAIN_SECONDS:
        return None
    controlling = here["power"]
    lowered = mine.lower()
    kind = None
    if controlling and controlling.lower() == lowered:
        under, reinf = here["undermining"], here["reinforcement"]
        kind = "Home_Pressure" if under and under > (reinf or 0) else "Home"
    elif controlling:
        kind = "Hostile"
    elif lowered in [p.lower() for p in here["powers"]]:
        kind = "Contested"
    if kind is None:
        return None
    said[system.lower()] = now
    return "PowerSystem", {"Kind": kind, "StarSystem": system, "ControllingPower": controlling or "nobody", "Power": mine,
                           "PowerState": here["state"].lower() or "controlled"}
