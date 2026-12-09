"""Fleet carrier facts for the "plot a route to my carrier" command. None of these are spoken; they only update what she knows.

CarrierStats     your own carrier exists: its callsign (K7Q-B0Z style) tells us which carrier is yours
CarrierLocation  written when you load the game: which system your carrier is in
CarrierJump      the carrier you are aboard jumped (only counted when it is yours); she says it arrived
CarrierJumpRequest    a carrier jump was ordered: she says where, how long until it leaves, how far and how much tritium
CarrierJumpCancelled  the order was cancelled
SquadronStartup  you are in a squadron
"""

import json
import re
from datetime import datetime, timezone

from events.base_event import BaseEvent
from core.event_bus import LOW, NORMAL


def _text(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def nice_name(value):
    """The game writes carrier and squadron names in CAPITALS ("BATTLESTAR PEGASUS"). A voice can spell those out letter by letter, so
    an all-capitals name is turned into ordinary capitals ("Battlestar Pegasus"). A name with any lower-case letter is left exactly as it is."""
    text = _text(value)
    if text and text.isupper() and len(text) > 1:
        return " ".join(word.capitalize() if len(word) > 1 else word for word in text.split(" "))
    return text


CALLSIGN = re.compile(r"^[A-Z0-9]{3}-[A-Z0-9]{3}$")


def looks_like_callsign(text):
    """A carrier serial such as K7Q-B0Z."""
    return bool(CALLSIGN.match((text or "").strip().upper()))


def is_own_carrier(entry, state):
    """True when this Docked/Location/CarrierJump entry is YOUR carrier: its callsign, its name, or its market id matches."""
    station = _text(entry.get("StationName"))
    if not station:
        return False
    callsign = _text(getattr(state, "fleet_carrier_callsign", None))
    name = _text(getattr(state, "fleet_carrier_name", None))
    if callsign and station.casefold() == callsign.casefold():
        return True
    if name and station.casefold() == name.casefold():
        return True
    carrier_id, market = getattr(state, "fleet_carrier_id", None), entry.get("MarketID")
    return bool(carrier_id and market and carrier_id == market and str(entry.get("StationType", "")).lower() == "fleetcarrier")


def spoken_station(entry, state):
    """What she should call this station: a carrier's NAME, never its serial, when the name is known."""
    station = _text(entry.get("StationName"))
    if station and str(entry.get("StationType", "")).lower() == "squadroncarrier":
        return (getattr(state, "carrier_names", None) or {}).get(station.upper()) or station      # squadron callsigns are 4 letters (EAOC), not XXX-XXX
    if station and (is_own_carrier(entry, state) or str(entry.get("StationType", "")).lower() == "fleetcarrier") and looks_like_callsign(station):
        if is_own_carrier(entry, state):
            return _text(getattr(state, "fleet_carrier_name", None)) or station
        return (getattr(state, "carrier_names", None) or {}).get(station.upper()) or station
    return station


MEMORY_FILE = None          # the app sets this to data/carrier.json so she still knows your carrier after a restart
_FIELDS = ("fleet_carrier_callsign", "fleet_carrier_name", "fleet_carrier_id", "fleet_carrier_system", "fleet_carrier_pos")
_last_saved = {}


def load_memory(state, path=None):
    """Put back what she knew about your carrier last time (only fills gaps; the journal always wins)."""
    path = path or MEMORY_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path else {}
    except (OSError, ValueError):
        return
    if not isinstance(data, dict):
        return
    for field in _FIELDS:
        value = data.get(field)
        if field == "fleet_carrier_pos":
            value = tuple(value) if isinstance(value, list) and len(value) == 3 else None
        if field == "fleet_carrier_name":
            value = nice_name(value)                # a name saved in capitals by an older version
        if value and not getattr(state, field, None):
            setattr(state, field, value)
    _last_saved.clear()
    _last_saved.update({f: getattr(state, f, None) for f in _FIELDS})


def save_memory(state, path=None):
    """Write the carrier facts down when they changed (a few bytes, a few times a session)."""
    path = path or MEMORY_FILE
    if not path:
        return
    now = {f: getattr(state, f, None) for f in _FIELDS}
    if now == _last_saved:
        return
    try:
        path.write_text(json.dumps({f: (list(v) if isinstance(v, tuple) else v) for f, v in now.items()}), encoding="utf-8")
        _last_saved.clear()
        _last_saved.update(now)
    except OSError:
        pass


def _pos(entry):
    pos = entry.get("StarPos")
    if isinstance(pos, (list, tuple)) and len(pos) == 3:
        try:
            return tuple(float(v) for v in pos)
        except (TypeError, ValueError):
            return None
    return None


def carrier_label(state):
    """What she calls your carrier: its name, never the serial. None when the name is not known yet."""
    return _text(getattr(state, "fleet_carrier_name", None))


def remember_carrier_visit(entry, state):
    """Docked / Location / CarrierJump: if the station is YOUR carrier, then your carrier is in this system."""
    system = _text(entry.get("StarSystem"))
    if system and is_own_carrier(entry, state):
        if system != getattr(state, "fleet_carrier_system", None):
            state.fleet_carrier_pos = None
        state.fleet_carrier_system = system
        pos = _pos(entry)
        if pos:
            state.fleet_carrier_pos = pos
        save_memory(state)


SQUADRON = "SquadronCarrier"
MADE_UP = re.compile(r"\b[A-Za-z]{2}-[A-Za-z] [a-h]\d+(-\d+)?$")        # a system name the game makes up: its number says where it is
MAX_DECODE_ERROR = 45.0                                                 # ly: a box any bigger than this is too coarse for a distance


def note_carrier(state, entry, **facts):
    """Keep what the journal says about each carrier (you can own a fleet carrier AND use a squadron carrier)."""
    carrier_id = entry.get("CarrierID")
    if not carrier_id:
        return {}
    book = getattr(state, "carriers", None)
    if book is None:
        book = state.carriers = {}
    info = book.setdefault(carrier_id, {})
    kind = _text(entry.get("CarrierType"))
    if kind:
        info["type"] = kind
    info.update({k: v for k, v in facts.items() if v not in (None, "")})
    return info


def is_squadron(entry):
    return _text(entry.get("CarrierType")) == SQUADRON


def parse_time(text):
    try:
        return datetime.strptime(str(text), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def wait_text(minutes):
    if minutes is None:
        return "soon"
    if minutes <= 1:
        return "in about a minute"
    return "in about %d minutes" % minutes


def jump_distance(start, goal, name=None):
    """Rough light years between two (position, error) pairs, or None when either end is not exact enough to say."""
    if not start or not goal:
        return None
    (a, err_a), (b, err_b) = start, goal
    if max(err_a, err_b) > MAX_DECODE_ERROR:
        return None
    total = sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5
    return int(round(total / 10.0)) * 10


def where_it_is(address, system, exact=None):
    """((x, y, z), error) for a system: the exact journal position if we have it, else the game's own number, if the name is made up."""
    if exact:
        return tuple(exact), 0.0
    if not address or not MADE_UP.search(str(system or "")):
        return None
    from navigation.system_address import decode_address
    return decode_address(address)


class CarrierStats(BaseEvent):
    name = "CarrierStats"
    priority = LOW
    announce = False

    def update_state(self, entry, state):
        note_carrier(state, entry, name=nice_name(entry.get("Name")), callsign=_text(entry.get("Callsign")),
                     fuel=entry.get("FuelLevel"), jump_range=entry.get("JumpRangeCurr"))
        callsign = _text(entry.get("Callsign"))
        if callsign and _text(entry.get("Name")):
            names = getattr(state, "carrier_names", None)
            if names is not None:
                names[callsign.upper()] = nice_name(entry.get("Name"))      # so a carrier you dock at or ride is called by its NAME, squadron carrier too
        if is_squadron(entry):
            return                                  # the squadron carrier's stats must not replace your own fleet carrier

        if callsign:
            state.fleet_carrier_callsign = callsign
        name = nice_name(entry.get("Name"))
        if name:
            state.fleet_carrier_name = name
        if entry.get("CarrierID"):
            state.fleet_carrier_id = entry.get("CarrierID")
        save_memory(state)


class CarrierLocation(BaseEvent):
    name = "CarrierLocation"
    priority = LOW
    announce = False

    def update_state(self, entry, state):
        system = _text(entry.get("StarSystem"))
        note_carrier(state, entry, system=system, address=entry.get("SystemAddress"))
        if is_squadron(entry):
            return                                  # written right after yours at every start-up: it must not become 'your carrier'
        if system:
            if system != getattr(state, "fleet_carrier_system", None):
                state.fleet_carrier_pos = None
            state.fleet_carrier_system = system
            if system.casefold() == str(getattr(state, "system", "") or "").casefold() and getattr(state, "star_pos", None):
                state.fleet_carrier_pos = tuple(state.star_pos)
            save_memory(state)


class CarrierJump(BaseEvent):
    name = "CarrierJump"
    priority = LOW
    announce = True                                 # only to carry the spoken line below; the event itself says nothing

    def update_state(self, entry, state):
        remember_carrier_visit(entry, state)
        state.bio.set_system(entry.get("StarSystem") or state.system)
        if entry.get("MarketID"):
            note_carrier(state, {"CarrierID": entry.get("MarketID")}, system=_text(entry.get("StarSystem")), address=entry.get("SystemAddress"))
        system = _text(entry.get("StarSystem"))
        if system:
            known = (getattr(state, "carriers", None) or {}).get(entry.get("MarketID"), {}).get("name")
            state.pending_events.append(("CarrierJumpDone", {"carrier": known or spoken_station(entry, state) or "the carrier", "system": system}))

    def handle(self, entry):
        return {"_silent": True}


class CarrierJumpRequest(BaseEvent):
    """A carrier jump was ordered (by you, from the carrier management screen). Not spoken itself: it makes CarrierJumpOrdered."""
    name = "CarrierJumpRequest"
    priority = LOW
    announce = True

    def update_state(self, entry, state):
        system = _text(entry.get("SystemName"))
        if not system:
            return
        info = note_carrier(state, entry)
        carrier_id = entry.get("CarrierID")
        name = info.get("name") or (getattr(state, "fleet_carrier_name", None) if carrier_id and carrier_id == getattr(state, "fleet_carrier_id", None) else None)
        sent, leaves = parse_time(entry.get("timestamp")), parse_time(entry.get("DepartureTime"))
        minutes = max(0, int(round((leaves - sent).total_seconds() / 60.0))) if sent and leaves else None
        exact = getattr(state, "fleet_carrier_pos", None) if carrier_id == getattr(state, "fleet_carrier_id", None) else None
        far = jump_distance(where_it_is(info.get("address"), info.get("system"), exact), where_it_is(entry.get("SystemAddress"), system))
        facts = []
        if far:
            facts.append("It is roughly %d light years." % far)
        fuel = info.get("fuel")
        if isinstance(fuel, (int, float)) and fuel >= 0:
            facts.append("She has %d tonnes of tritium on board." % int(fuel))
        state.pending_events.append(("CarrierJumpOrdered", {
            "carrier": name or "the carrier", "system": system, "minutes": minutes, "when": wait_text(minutes),
            "ly": far, "fuel": int(fuel) if isinstance(fuel, (int, float)) else None, "details": " ".join(facts)}))

    def handle(self, entry):
        return {"_silent": True}


class CarrierJumpCancelled(BaseEvent):
    name = "CarrierJumpCancelled"
    priority = LOW
    announce = True

    def update_state(self, entry, state):
        info = (getattr(state, "carriers", None) or {}).get(entry.get("CarrierID"), {})
        name = info.get("name") or (getattr(state, "fleet_carrier_name", None) if entry.get("CarrierID") == getattr(state, "fleet_carrier_id", None) else None)
        state.pending_events.append(("CarrierJumpCalledOff", {"carrier": name or "the carrier"}))

    def handle(self, entry):
        return {"_silent": True}


class CarrierJumpOrdered(BaseEvent):
    """Made up by STARLING from CarrierJumpRequest: where the carrier is going, when it leaves, how far, how much tritium."""
    name = "CarrierJumpOrdered"
    priority = NORMAL
    source = "status"
    summary = "{carrier} jumps to {system} {when}"


class CarrierJumpCalledOff(BaseEvent):
    name = "CarrierJumpCalledOff"
    priority = NORMAL
    source = "status"
    summary = "{carrier} jump cancelled"


class CarrierJumpDone(BaseEvent):
    name = "CarrierJumpDone"
    priority = NORMAL
    source = "status"
    summary = "{carrier} arrived at {system}"


class SquadronStartup(BaseEvent):
    name = "SquadronStartup"
    priority = LOW
    announce = False

    def update_state(self, entry, state):
        name = nice_name(entry.get("SquadronName"))
        if name:
            state.squadron = name
