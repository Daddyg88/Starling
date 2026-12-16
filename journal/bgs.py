"""The background simulation (BGS): who runs the system you are in (0.96.264).

FSDJump, Location and Docked lines carry the minor factions of a system: each one's influence (0 to 1), state (Boom, War, Election...), how you
stand with it (MyReputation, -100 to 100) and any conflicts. This keeps the useful part in the game state and works out what she should say.

She never invents numbers: everything comes from the line the game wrote when you arrived (it can be a little out of date, as the game only
refreshes it when you jump in). Which faction is YOURS (the East Orion Company's own minor faction, say) is a setting ('bgs.my_faction'),
because the journal does not say."""
import re
import time

MAX_FACTIONS = 10
CLOSE_GAP = 0.05                   # the top two are within 5 points: a race
DANGER = 0.05                      # a faction under 5% is close to being forced out (the game removes it under 2.5%)
SAY_AGAIN_SECONDS = 1800           # one call per system per half hour
WAR_STATES = ("war", "civilwar", "election")


def _clean_state(value):
    text = str(value or "").strip()
    return "" if text.lower() in ("none", "") else text


def _states(items):
    found = []
    for item in items or []:
        name = item.get("State") if isinstance(item, dict) else item
        if isinstance(name, str) and name.strip():
            found.append(name.strip())
    return found


def spoken_state(state_name):
    """'CivilWar' -> 'civil war', 'PirateAttack' -> 'pirate attack'."""
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(state_name or "")).strip().lower()
    return "civil war" if text == "civilwar" else text


def remember_factions(entry, state):
    """Called for FSDJump and Location. Keeps the factions, who controls the system and the conflicts there."""
    factions = []
    raw = entry.get("Factions")
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("Name"), str) or not item["Name"].strip():
            continue
        influence = item.get("Influence")
        if not isinstance(influence, (int, float)) or isinstance(influence, bool):
            continue
        rep = item.get("MyReputation")
        factions.append({
            "name": item["Name"].strip(),
            "influence": max(0.0, min(1.0, float(influence))),
            "state": _clean_state(item.get("FactionState")),
            "government": str(item.get("Government_Localised") or item.get("Government") or "").replace("$government_", "").replace(";", "").strip(),
            "reputation": float(rep) if isinstance(rep, (int, float)) and not isinstance(rep, bool) else None,
            "active": _states(item.get("ActiveStates")),
            "pending": _states(item.get("PendingStates")),
            "recovering": _states(item.get("RecoveringStates")),
        })
    factions.sort(key=lambda f: -f["influence"])
    state.factions = factions[:MAX_FACTIONS]
    controlling = entry.get("SystemFaction")
    state.controlling_faction = controlling.get("Name").strip() if isinstance(controlling, dict) and isinstance(controlling.get("Name"), str) else None
    conflicts = []
    for item in entry.get("Conflicts") if isinstance(entry.get("Conflicts"), list) else []:
        if not isinstance(item, dict):
            continue
        one, two = item.get("Faction1"), item.get("Faction2")
        if isinstance(one, dict) and isinstance(two, dict) and one.get("Name") and two.get("Name"):
            conflicts.append({"type": spoken_state(item.get("WarType") or "war"), "status": str(item.get("Status") or "").lower(),
                              "a": str(one["Name"]), "b": str(two["Name"])})
    state.conflicts = conflicts


def remember_station_faction(entry, state):
    """Docked and Location carry the faction that owns the station."""
    faction = entry.get("StationFaction")
    if isinstance(faction, dict) and isinstance(faction.get("Name"), str) and faction["Name"].strip():
        state.station_faction = faction["Name"].strip()


def war_phrase(kind):
    """'civil war' -> 'a civil war', 'election' -> 'an election'."""
    kind = str(kind or "").strip() or "war"
    return ("an " if kind[0] in "aeiou" else "a ") + kind


def percent(influence):
    return int(round(float(influence) * 100))


def my_faction_name(state):
    provider = getattr(state, "my_faction_provider", None)
    try:
        return str(provider() or "").strip() if provider else ""
    except Exception:
        return ""


def find(state, name):
    wanted = str(name or "").strip().lower()
    for faction in getattr(state, "factions", None) or []:
        if faction["name"].lower() == wanted:
            return faction
    return None


def standing(state):
    """{"leader", "second", "gap", "controlling", "mine"} or None when the system has no factions (an empty system)."""
    factions = getattr(state, "factions", None) or []
    if not factions:
        return None
    mine = find(state, my_faction_name(state)) if my_faction_name(state) else None
    return {"leader": factions[0], "second": factions[1] if len(factions) > 1 else None,
            "gap": factions[0]["influence"] - factions[1]["influence"] if len(factions) > 1 else 1.0,
            "controlling": getattr(state, "controlling_faction", None), "mine": mine}


def conflict_of(state):
    """The most interesting conflict here: {"type", "a", "b", "mine"} or None. Uses the Conflicts list, else any faction in a war or election."""
    mine_name = my_faction_name(state).lower()
    for item in getattr(state, "conflicts", None) or []:
        if item.get("status") == "" or item.get("status") in ("active", "pending"):
            return dict(item, mine=bool(mine_name) and mine_name in (item["a"].lower(), item["b"].lower()))
    fighting = [f for f in getattr(state, "factions", None) or [] if any(s.replace(" ", "").lower() in WAR_STATES for s in [f["state"]] + f["active"])]
    if len(fighting) >= 2:
        kind = spoken_state(fighting[0]["state"] or fighting[0]["active"][0])
        return {"type": kind, "a": fighting[0]["name"], "b": fighting[1]["name"],
                "mine": bool(mine_name) and mine_name in (fighting[0]["name"].lower(), fighting[1]["name"].lower())}
    return None


def arrival_event(state, now=None):
    """What she should say on arriving in a system: ("SystemFactions", data) or None. Only when it matters: a conflict, your own faction, a close
    race. Never twice for the same system within half an hour."""
    now = time.time() if now is None else now
    found = standing(state)
    if found is None:
        return None
    system = getattr(state, "system", "") or ""
    said = state.__dict__.setdefault("bgs_said", {})
    if now - said.get(system.lower(), -1e9) < SAY_AGAIN_SECONDS:
        return None
    leader, second, mine = found["leader"], found["second"], found["mine"]
    data = {"StarSystem": system, "Leader": leader["name"], "LeaderPct": percent(leader["influence"]),
            "Second": second["name"] if second else "", "SecondPct": percent(second["influence"]) if second else 0}
    kind = None
    war = conflict_of(state)
    if mine is not None:
        data.update({"Mine": mine["name"], "MinePct": percent(mine["influence"])})
        if mine["influence"] < DANGER:
            kind = "Mine_Danger"
        elif war is not None and war["mine"]:
            kind = "Mine_Conflict"
        elif mine is leader:
            kind = "Mine_Leading"
        else:
            kind = "Mine_Behind"
    elif war is not None:
        kind = "Conflict"
    elif second is not None and found["gap"] < CLOSE_GAP and leader["influence"] >= 0.2:
        kind = "Close"
    if kind is None:
        return None
    if war is not None:
        data.update({"A": war["a"], "B": war["b"], "WarType": war_phrase(war["type"])})
    data["Kind"] = kind
    said[system.lower()] = now
    return "SystemFactions", data
