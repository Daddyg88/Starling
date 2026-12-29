"""LIVE ANSWERS: questions about your own ship and about biology payouts, understood however you word them.

She already knew the ANSWERS (the fuel gauge, the hull, the cargo hold, the price of every species). What she did not know was the
QUESTIONS: the brain's patterns are exact sentences, so "how much fuel do I have left" worked for nobody. Here a question is understood by
its important words instead: a topic word (fuel, hull, cargo, jump range, exobiology...) plus a word that shows you are asking about a
quantity or about yourself (how much, left, my, level, highest, worth...). "What's my fuel level?", "have I got enough fuel?" and "how much
fuel is left in the tank" are all the same question.

It only ever READS her notes of the game (state) and the price list; it never presses a key. When she does not know the number yet
(the game has not told her), she says so instead of guessing. Her words are in voicepacks/default/live.json (Live_* keys).
"""

import re

from personality.ships_info import say_credits, say_number

MIN_WORDS = 2


def words_of(text):
    return re.findall(r"[a-z0-9]+", str(text or "").lower().replace("'", "").replace("’", ""))


def _any(words, group):
    return bool(words & group)


TRAVELLED = {"travelled", "traveled", "travelling", "traveling", "flown", "clocked", "covered", "mileage", "odometer", "lightyears", "ly"}
TRAVEL_NOT = {"route", "waypoint", "waypoints", "jumps", "plot", "plotted", "range", "carrier", "neutron", "supercruise", "to", "until", "from"}
FUEL = {"fuel", "tank", "gas", "petrol", "fuels"}
FUEL_NOT = {"scoop", "scooping", "scoops", "rat", "rats", "tritium", "price", "cost", "buy", "sell", "synthesis", "carrier", "cell", "cells",
            "limpet", "limpets", "capacity"}
ASKING = {"much", "many", "left", "remaining", "remain", "level", "levels", "percent", "percentage", "enough", "low", "got", "have", "my", "our",
          "how", "check", "whats", "what", "status", "gauge", "state", "condition", "at", "am", "are", "do", "does", "is"}
NOT_MY_SHIP = {"carrier", "carriers", "fleet", "neutron", "dwarf", "dwarfs", "thargoid", "thargoids", "guardian", "guardians"}
SELF = {"my", "i", "we", "our", "me", "have", "got", "left", "remaining", "level", "enough", "low", "percent", "much", "status", "condition"}
HULL = {"hull", "armour", "armor", "integrity", "damaged", "damage", "hp"}
SHIELDS = {"shield", "shields"}
CARGO = {"cargo", "hold"}
CARGO_ASK = {"much", "many", "space", "room", "capacity", "full", "carrying", "carry", "left", "free", "have", "got", "my", "empty", "load"}
FIT = {"hardpoints", "hardpoint", "slots", "slot", "utility", "utilities", "loadout", "fitted", "fit", "weapons", "mounts", "internals"}
FIT_NOT = {"suit", "suits", "srv", "carrier", "fleet", "engineer", "engineers", "buy", "sell", "price", "cost", "worth", "module", "modules"}
BIO = {"exobiology", "exobiologist", "exobio", "biology", "bio", "bios", "biological", "organic", "organics", "species", "flora", "lifeform",
       "lifeforms", "samples", "sample", "biologicals"}
BEST = {"highest", "most", "best", "top", "biggest", "maximum", "max", "richest", "greatest", "priciest", "expensive", "valuable",
        "lucrative", "largest", "better", "pays", "paying"}
WORST = {"lowest", "cheapest", "least", "worst", "smallest", "minimum", "poorest", "lowestpaying"}
MONEY = {"payout", "payouts", "pay", "pays", "paying", "worth", "value", "values", "valuable", "credits", "price", "prices", "payment",
         "reward", "earn", "earns", "money", "sell", "sale", "profit", "much", "get", "paid"}

MISSION = {"mission", "missions"}
MISSION_ASK = {"many", "active", "have", "got", "running", "holding", "carrying", "number", "do"}
MISSION_ROOM = {"can", "take", "accept", "more", "spare", "room", "space", "another", "another"}
MISSION_NOT = {"reward", "rewards", "completed", "complete", "failed", "fail", "abandon", "payout", "pay", "board", "expire", "expires",
               "expiring", "destination", "where", "best", "find", "mine", "mining", "massacre", "delivery", "courier"}
BODIES = {"bodies", "body", "planets", "planet", "moons", "moon", "worlds", "world"}
LEFT = {"left", "remaining", "remain", "still", "more", "outstanding", "unmapped", "togo"}
DISCOVERED = {"discover", "discovered", "discovery", "found", "scanned", "find", "scan"}
HERE = {"system", "here"}
REBUY = {"rebuy", "rebuys", "insurance", "excess"}
BOUNTY = {"bounty", "bounties", "bond", "bonds", "vouchers", "voucher"}
BOUNTY_ASK = {"total", "much", "got", "have", "current", "unclaimed", "owed", "carrying", "earned", "my", "worth", "holding", "collected"}
BOUNTY_NOT = {"here", "wanted", "head", "placed", "place", "put", "hunting", "hunt", "hunter", "mission", "missions", "claim", "redeem", "cash", "best"}


class LiveAnswers:
    """answer(text, state) -> (dialogue key, values) or None."""

    def __init__(self, state_provider=None):
        self.state_provider = state_provider
        from journal.ship_travel import ShipTravel
        self.travel = ShipTravel(persist=False)      # the app replaces this with the live one (journal/ship_travel.py): how far each ship has gone

    def _state(self):
        return self.state_provider() if self.state_provider else None

    def answer(self, text, state=None):
        said = words_of(text)
        if len(said) < MIN_WORDS:
            return None
        state = state if state is not None else self._state()
        if state is None:
            return None
        words = set(said)
        joined = " ".join(said)
        for check in (self._travel, self._bio, self._fit, self._fuel, self._hull, self._shields, self._cargo, self._range, self._jumps, self._material,
                      self._missions, self._bodies, self._rebuy, self._bounty, self._pad):
            found = check(words, joined, state)
            if found is not None:
                return found
        return None

    # ---- how far each ship has travelled (0.96.296) ----
    def _travel(self, words, joined, state):
        """'How far has my Caspian travelled?', 'how many light years has this ship done?', 'which ship has gone the furthest?'"""
        travel = self.travel
        if travel is None:
            return None
        asking = (_any(words, TRAVELLED) or ("far" in words and _any(words, {"been", "gone", "done", "flown", "travelled"}))
                  or ({"light", "years"} <= words and _any(words, {"has", "have", "done", "clocked", "got", "on"})))
        if not asking or _any(words, TRAVEL_NOT):
            return None
        named = travel.find(joined)
        general = _any(words, {"ship", "ships", "ive", "weve"}) or _any(words, {"my", "this", "our", "we", "i"})
        if named is None and not general:
            return None
        from journal.ship_travel import say_ly
        if _any(words, {"furthest", "farthest", "most", "longest", "biggest", "highest", "top", "best"}) and named is None:
            key = travel.top()
            if key is None:
                return "Live_Travel_None", {}
            return "Live_Travel_Top", {"ship": travel.display(key), "ly": say_ly(travel.ships[key]["ly"])}
        if named is None and _any(words, {"all", "total", "altogether", "combined", "every", "ships", "fleet", "overall"}):
            ly, count = travel.total()
            if not count:
                return "Live_Travel_None", {}
            return "Live_Travel_All", {"ly": say_ly(ly), "count": count, "s": "" if count == 1 else "s"}
        key = named or travel.current_key()
        record = travel.ships.get(key) if key else None
        if not record or record["ly"] <= 0:
            return "Live_Travel_None", {}
        fields = {"ship": travel.display(key), "ly": say_ly(record["ly"]), "jumps": record["jumps"], "s": "" if record["jumps"] == 1 else "s"}
        return ("Live_Travel_Ship" if named else "Live_Travel_Here"), fields

    # ---- the ship ----
    @staticmethod
    def _fit(words, joined, state):
        """"What hardpoints do I have?" The journal lists only what is fitted, so she says what is fitted."""
        if not _any(words, FIT) or _any(words, FIT_NOT) or not _any(words, SELF | {"what", "whats", "which", "how"}):
            return None
        fit = getattr(state, "slot_fit", None)
        if not fit:
            return "Live_Fit_Unknown", {}
        weapons = ", ".join("%d %s" % (n, size) for size, n in sorted(fit["weapons"].items(), key=lambda kv: ("huge", "large", "medium", "small").index(kv[0])))
        total = sum(fit["weapons"].values())
        if not total:
            return "Live_Fit_NoWeapons", {"utility": fit["utility"], "internal": fit["internal"]}
        return "Live_Fit", {"total": total, "weapons": weapons, "utility": fit["utility"], "internal": fit["internal"]}

    @staticmethod
    def _fuel(words, joined, state):
        if not _any(words, FUEL) or _any(words, FUEL_NOT) or not _any(words, SELF):
            return None
        tons = getattr(state, "fuel_main", None)
        if tons is None:
            return "Live_Fuel_Unknown", {}
        capacity = getattr(state, "fuel_capacity", None)
        values = {"tons": say_number(tons)}
        if capacity:
            percent = int(round(100.0 * tons / float(capacity)))
            values.update(percent=percent, capacity=say_number(capacity))
            return ("Live_Fuel_Low" if percent <= 25 else "Live_Fuel"), values
        return "Live_Fuel_Tons", values

    @staticmethod
    def _hull(words, joined, state):
        if not _any(words, HULL) or not _any(words, ASKING | SELF):
            return None
        hull = int(round(float(getattr(state, "hull_health", 1.0) or 0) * 100))
        return ("Live_Hull_Low" if hull < 50 else "Live_Hull"), {"hull": hull}

    @staticmethod
    def _shields(words, joined, state):
        if not _any(words, SHIELDS) or not _any(words, ASKING | SELF):
            return None
        return ("Live_Shields_Up" if getattr(state, "shields_up", True) else "Live_Shields_Down"), {}

    @staticmethod
    def _cargo(words, joined, state):
        if not _any(words, CARGO) or not _any(words, CARGO_ASK) or _any(words, {"sell", "buy", "price", "best", "worth"}):
            return None
        capacity = getattr(state, "cargo_capacity", None)
        carried = getattr(state, "cargo_tons", None)
        if capacity is None and carried is None:
            return "Live_Cargo_Unknown", {}
        if capacity is None:
            return "Live_Cargo_Carried", {"carried": say_number(carried)}
        carried = float(carried or 0)
        if carried <= 0:
            return "Live_Cargo_Empty", {"capacity": say_number(capacity)}
        return "Live_Cargo", {"carried": say_number(carried), "capacity": say_number(capacity), "free": say_number(max(0.0, capacity - carried))}

    @staticmethod
    def _range(words, joined, state):
        if _any(words, NOT_MY_SHIP):
            return None                           # "how far can a fleet carrier jump" is a fact about the game, not your ship
        if not (("range" in words and ("jump" in words or "fsd" in words or "my" in words)) or ("far" in words and "jump" in words and "can" in words)):
            return None
        value = getattr(state, "max_jump_range", None)
        if not value:
            return "Live_Range_Unknown", {}
        return "Live_Range", {"range": say_number(value)}

    @staticmethod
    def _jumps(words, joined, state):
        if "jumps" not in words and "jump" not in words:
            return None
        if not _any(words, {"left", "remaining", "togo", "more"}) and "to go" not in joined:
            return None
        if _any(words, {"made", "done", "total", "made", "ive"}):
            return None
        if "range" in words:
            return None
        left = getattr(state, "route_jumps_left", None)
        if left is None:
            return "Live_Jumps_None", {}
        return "Live_Jumps", {"jumps": left, "s": "" if left == 1 else "s"}

    @staticmethod
    def _material(words, joined, state):
        held = getattr(state, "materials", None) or {}
        if not held or not _any(words, {"much", "many", "have", "got", "holding", "carrying", "left", "do"}):
            return None
        for name in sorted(held, key=len, reverse=True):
            if re.search(r"\b%s\b" % re.escape(str(name).lower()), joined):
                return "Live_Material", {"name": str(name), "count": held[name]}
        return None

    # ---- the session's small numbers (journal/session_facts.py, 0.96.269) ----
    @staticmethod
    def _facts(state):
        return getattr(state, "facts", None)

    def _missions(self, words, joined, state):
        facts = self._facts(state)
        if facts is None or not _any(words, MISSION) or _any(words, MISSION_NOT):
            return None
        asking_room = "many" in words and _any(words, MISSION_ROOM) or _any(words, {"room", "spare"})
        if not asking_room and not _any(words, MISSION_ASK):
            return None
        count = facts.mission_count()
        if count is None:
            return "Live_Missions_Unknown", {}
        if asking_room:
            room = max(0, 20 - count)
            return ("Live_Missions_Full", {}) if room == 0 else ("Live_Missions_Room", {"room": room, "s": "" if room == 1 else "s"})
        if count == 0:
            return "Live_Missions_None", {}
        return "Live_Missions", {"n": count, "s": "" if count == 1 else "s"}

    def _bodies(self, words, joined, state):
        facts = self._facts(state)
        if facts is None:
            return None
        planets = _any(words, BODIES)
        if "what" in words and _any(words, DISCOVERED) and (_any(words, HERE) or "summary" in words) or ("discovery" in words and "summary" in words):
            return self._discovered(facts, state)
        if ("map" in words or "unmapped" in words) and _any(words, LEFT) and (planets or "many" in words):
            if not facts.planets:
                return "Live_ToMap_None", {}
            left = facts.to_map()
            return ("Live_ToMap_Done", {}) if left == 0 else ("Live_ToMap", {"left": left})
        if "mapped" in words and "many" in words:
            return ("Live_Mapped", {"n": len(facts.mapped)}) if facts.mapped else ("Live_Mapped_None", {})
        if "many" in words and planets and (_any(words, LEFT | DISCOVERED) or (_any(words, HERE) and _any(words, {"are", "there", "total"}))):
            scanned = len(facts.scanned)
            if facts.all_found and facts.body_total:
                return "Live_Bodies_Done", {"total": facts.body_total}
            if facts.body_total is None:
                return ("Live_Bodies_NoHonk", {"scanned": scanned}) if scanned else ("Live_Bodies_None", {})
            return "Live_Bodies", {"scanned": scanned, "total": facts.body_total, "left": facts.to_scan()}
        return None

    @staticmethod
    def _discovered(facts, state):
        scanned = len(facts.scanned)
        if not scanned and not facts.mapped:
            return "Live_Discovered_None", {}
        if facts.body_total:
            detail = "You've scanned %d of %d bodies here" % (scanned, facts.body_total)
        else:
            detail = "You've scanned %d bod%s here" % (scanned, "y" if scanned == 1 else "ies")
        detail += " and mapped %d." % len(facts.mapped) if facts.mapped else "."
        notable = [str(v.get("kind")) for v in (getattr(state, "notable", None) or {}).values()
                   if isinstance(v, dict) and v.get("system") == facts.system and v.get("kind")]
        if notable:
            detail += " Worth a note: %s." % ", ".join(notable[:3])
        return "Live_Discovered", {"detail": detail}

    def _rebuy(self, words, joined, state):
        facts = self._facts(state)
        if facts is None or not _any(words, REBUY) or not _any(words, ASKING | SELF | {"what", "whats", "how"}):
            return None
        if facts.rebuy is None:
            return "Live_Rebuy_Unknown", {}
        balance = getattr(state, "balance", None)
        afford = ""
        if isinstance(balance, (int, float)) and facts.rebuy > 0:
            times = int(balance // facts.rebuy)
            afford = ("You could cover that %d time%s." % (times, "" if times == 1 else "s")) if times else "That is more than the credits you have."
        return "Live_Rebuy", {"rebuy": say_credits(facts.rebuy), "afford": afford}

    def _bounty(self, words, joined, state):
        facts = self._facts(state)
        if facts is None or not _any(words, BOUNTY) or _any(words, BOUNTY_NOT) or not _any(words, BOUNTY_ASK):
            return None
        parts = []
        if facts.bounties:
            parts.append("bounties worth %s" % say_credits(facts.bounties))
        if facts.bonds:
            parts.append("combat bonds worth %s" % say_credits(facts.bonds))
        if not parts:
            return "Live_Bounty_None", {}
        return "Live_Bounty", {"detail": " and ".join(parts)}

    def _pad(self, words, joined, state):
        facts = self._facts(state)
        if facts is None or "pad" not in words or not _any(words, {"landing", "my", "which", "where", "what", "whats", "number", "our"}):
            return None
        if facts.pad is None:
            return "Live_Pad_Unknown", {}
        return "Live_Pad", {"pad": facts.pad}

    # ---- exobiology payouts ----
    def _bio(self, words, joined, state):
        tracker = getattr(state, "exobiology", None)
        prices = tracker._prices() if tracker is not None and hasattr(tracker, "_prices") else {}
        if not prices:
            return None
        species = self._species_in(joined, prices)
        if species is not None:
            return "Live_Bio_Species", {"name": species.title(), "value": say_credits(prices[species])}
        genus = self._genus_in(joined, tracker, prices)
        if genus is not None and _any(words, MONEY | BEST | WORST):
            members = sorted(((n, v) for n, v in prices.items() if n.startswith(genus + " ")), key=lambda kv: -kv[1])
            if members:
                return "Live_Bio_Genus", {"genus": genus.title(), "best": members[0][0].title(), "best_value": say_credits(members[0][1]),
                                          "worst_value": say_credits(members[-1][1])}
        if not _any(words, BIO) or not _any(words, BEST | WORST):
            return None
        ranked = sorted(prices.items(), key=lambda kv: -kv[1])
        if _any(words, WORST) and not _any(words, BEST - {"most", "pays", "paying"}):
            ranked = list(reversed(ranked))
            key = "Live_Bio_Worst"
        else:
            key = "Live_Bio_Best"
        (a, av), (b, bv) = ranked[0], ranked[1]
        return key, {"name": a.title(), "value": say_credits(av), "second": b.title(), "second_value": say_credits(bv)}

    @staticmethod
    def _species_in(joined, prices):
        for name in sorted(prices, key=len, reverse=True):
            if len(name.split()) >= 2 and re.search(r"\b%s\b" % re.escape(name), joined):
                return name
        return None

    @staticmethod
    def _genus_in(joined, tracker, prices):
        genera = set(getattr(tracker, "distances", {}) or {})
        for genus in sorted(genera, key=len, reverse=True):
            if re.search(r"\b%s\b" % re.escape(genus), joined) and any(n.startswith(genus + " ") for n in prices):
                return genus
        return None
