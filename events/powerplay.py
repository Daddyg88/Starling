"""Powerplay: which Power you serve, your merits and rank, and what you do for it (0.96.265).

Powerplay        written when you load the game, if you are pledged: {"Power": "Aisling Duval", "Rank", "Merits"...}. Not spoken
PowerplayJoin    you pledged to a power
PowerplayDefect  you changed power: {"FromPower", "ToPower"}
PowerplayLeave   you left your power
PowerplayMerits  merits earned: {"Power", "MeritsGained", "TotalMerits"}. She keeps a running total for the session and says it every so often
PowerplayRank    a new rank in your Power
PowerplayCollect / PowerplayDeliver  Power goods picked up and handed in (events/profession_lines.py used to hold these quietly)

Everything is read defensively: the journal fields are only partly documented, so a missing number is just left out of what she says.
One switch ('She reacts to Powerplay', personality.powerplay_calls) silences all of the spoken ones; her answers and the merit mining search stay."""

from events.base_event import BaseEvent
from core.event_bus import LOW, NORMAL


def _name(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def _number(value):
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else None


class Powerplay(BaseEvent):
    name = "Powerplay"
    priority = LOW
    announce = False

    def update_state(self, entry, state):
        power = _name(entry.get("Power"))
        if power:
            state.power = power
        rank, merits = _number(entry.get("Rank")), _number(entry.get("Merits"))
        if rank is not None:
            state.power_rank = rank
        if merits is not None:
            state.power_merits = merits
        state.merits_session = 0                                # a new session of merits starts when you load in


class _Spoken(BaseEvent):
    """Fills in anything the journal left out, so a line never has a hole in it."""
    defaults = {"Power": "your Power"}

    def handle(self, entry):
        data = super().handle(entry)
        for key, value in self.defaults.items():
            if not data.get(key):
                data[key] = value
        return data


class PowerplayJoin(_Spoken):
    name = "PowerplayJoin"
    priority = NORMAL
    keep = ("Power",)
    summary = "You pledged to {Power}"

    def update_state(self, entry, state):
        power = _name(entry.get("Power"))
        if power:
            state.power = power
            state.power_merits = 0
            state.power_rank = 0


class PowerplayDefect(_Spoken):
    defaults = {"FromPower": "your old Power", "ToPower": "your new Power"}
    name = "PowerplayDefect"
    priority = NORMAL
    keep = ("FromPower", "ToPower",)
    summary = "You changed from {FromPower} to {ToPower}"

    def update_state(self, entry, state):
        power = _name(entry.get("ToPower"))
        if power:
            state.power = power
            state.power_merits = 0
            state.power_rank = 0


class PowerplayLeave(_Spoken):
    name = "PowerplayLeave"
    priority = NORMAL
    keep = ("Power",)
    summary = "You left {Power}"

    def update_state(self, entry, state):
        state.power = None
        state.power_rank = None
        state.power_merits = None


class PowerplayMerits(_Spoken):
    name = "PowerplayMerits"
    priority = LOW
    keep = ("Power", "MeritsGained", "TotalMerits", "SessionMerits",)
    summary = "{MeritsGained} merits for {Power}"

    def handle(self, entry):
        data = super().handle(entry)
        if not _number(entry.get("MeritsGained")):
            data["_silent"] = True                  # nothing gained: nothing to say
        return data

    def update_state(self, entry, state):
        gained = _number(entry.get("MeritsGained"))
        total = _number(entry.get("TotalMerits"))
        power = _name(entry.get("Power"))
        if power and not getattr(state, "power", None):
            state.power = power
        if total is not None:
            state.power_merits = total
        if gained:
            state.merits_session = (getattr(state, "merits_session", 0) or 0) + gained
        entry["SessionMerits"] = getattr(state, "merits_session", 0) or 0       # what she says: a running total, not just the last handful


class PowerplayRank(_Spoken):
    defaults = {"Power": "your Power", "Rank": "a new"}
    name = "PowerplayRank"
    priority = NORMAL
    keep = ("Power", "Rank",)
    summary = "New rank in {Power}: {Rank}"

    def update_state(self, entry, state):
        rank = _number(entry.get("Rank"))
        if rank is not None:
            state.power_rank = rank


class PowerplayCollect(_Spoken):
    name = "PowerplayCollect"
    priority = LOW
    keep = ("Power", "Type", "Type_Localised", "Count",)
    summary = "Collected {Count} {Type} for {Power}"

    def handle(self, entry):
        data = super().handle(entry)
        data["Type"] = str(entry.get("Type_Localised") or entry.get("Type") or "goods")
        data["Count"] = entry["Count"] if isinstance(entry.get("Count"), int) and entry["Count"] > 0 else "some"
        return data


class PowerplayDeliver(_Spoken):
    name = "PowerplayDeliver"
    priority = LOW
    keep = ("Power", "Type", "Type_Localised", "Count",)
    summary = "Delivered {Count} {Type} for {Power}"

    def handle(self, entry):
        data = super().handle(entry)
        data["Type"] = str(entry.get("Type_Localised") or entry.get("Type") or "goods")
        data["Count"] = entry["Count"] if isinstance(entry.get("Count"), int) and entry["Count"] > 0 else "some"
        return data
