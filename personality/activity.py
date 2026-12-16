"""She guesses what you are doing (0.96.262).

From three things, added up for each job (mining, exploring, fighting, trading, mischief, helping):
  1. the ship's usual job (config/ship_roles.json: a Type-11 Prospector is a miner, a Vulture is a fighter),
  2. what the ship is FITTED with (mining lasers and a refinery, a detailed surface scanner, lots of guns or cargo racks),
  3. what you have actually DONE in that ship (kills, rocks refined, bodies scanned, sales), kept per ship in data/ship_history.json,
     plus its notoriety (a notorious ship is up to mischief).
She is only confident when one job clearly leads. She says her guess when you change ship or load in, and answers 'what do you think we're
doing?'. A job she loves puts her in a slightly better mood, one she dislikes a slightly worse one (config/mood_rules.json), which in turn
feeds her favourite ship (the ship you fly while her mood is good). Nothing here is sent anywhere."""
import json
import time

from core import paths
from core.logger import get_logger
from core.ships import is_ship, ship_name

log = get_logger("activity")

JOBS = ("mining", "exploring", "exobiology", "fighting", "thargoid", "trading", "colonising", "passengers", "helping", "powerplay", "mischief")
THEME = {"mining": "mining", "exploring": "exploring", "exobiology": "exploring", "fighting": "fighting", "thargoid": "fighting", "trading": "trading",
         "colonising": "building", "passengers": "helping", "helping": "helping", "powerplay": "powerplay", "mischief": "mischief"}      # which of her tastes (config/tastes.json) colours each job
DOING = {"mining": "mining", "exploring": "exploring", "exobiology": "hunting for life on planets", "fighting": "hunting bounties",
         "thargoid": "hunting Thargoids", "trading": "hauling cargo", "colonising": "hauling for a colony build", "passengers": "carrying passengers",
         "helping": "helping people out", "powerplay": "working for your Power", "mischief": "up to no good"}
MIN_SCORE = 1.0              # the winner must score at least this
MIN_LEAD = 0.35              # and beat the runner-up by this much
MAX_SHIPS = 60
_MINING_PARTS = ("mininglaser", "abrblstr", "subsurfdisp", "mrascanner", "dronecontrol_prospector", "dronecontrol_collection", "seismic")
COUNTERS = ("kills", "mined", "scans", "sold", "bio", "thargoid", "build", "passengers", "rescued", "merits")
_COUNTERS = {"Bounty": "kills", "FactionKillBond": "kills", "MiningRefined": "mined", "FSSDiscoveryScan": "scans", "SAAScanComplete": "scans",
             "MarketSell": "sold", "ScanOrganic": "bio"}                       # bus events counted for the ship you are flying
_JOURNAL = {"ColonisationContribution": ("build", 2), "SearchAndRescue": ("rescued", 2), "PowerplayCollect": ("merits", 1), "PowerplayDeliver": ("merits", 1), "PowerplayMerits": ("merits", 1)}
_MISSION_WORDS = (("passenger", "passengers"), ("sightseeing", "passengers"), ("massacre", "kills"), ("assassinat", "kills"), ("mining", "mined"),
                  ("salvage", "rescued"), ("rescue", "rescued"))                  # a word in the mission's name -> what it counts as


def load_roles(path=None):
    path = path or (paths.CONFIG_DIR / "ship_roles.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError) as error:
        log.error("Could not read ship_roles.json (%s): she guesses from fittings and history only", error)
        return {}
    roles = {}
    for code, jobs in (raw.get("ships") or {}).items():
        if isinstance(jobs, dict):
            roles[str(code).lower()] = {j: float(v) for j, v in jobs.items() if j in JOBS and isinstance(v, (int, float))}
    return roles


def prior(roles, code):
    """The table's scores for a ship code name; the longest matching key wins ('type9_military' beats 'type9')."""
    code = str(code or "").lower()
    best = None
    for key in roles:
        if key in code and (best is None or len(key) > len(best)):
            best = key
    return dict(roles[best]) if best else {}


def fitted(modules, slot_fit=None):
    """Scores from what is fitted. modules is a list of Item names ('hpt_mininglaser_fixed_small')."""
    items = [str(m).lower() for m in (modules or [])]
    score = dict.fromkeys(JOBS, 0.0)
    mining_parts = sum(1 for m in items if any(p in m for p in _MINING_PARTS))
    refinery = sum(1 for m in items if "refinery" in m)
    score["mining"] = min(2.0, 0.5 * mining_parts + 0.6 * refinery)
    score["exploring"] = min(2.0, (0.8 if any("detailedsurfacescanner" in m for m in items) else 0.0)
                             + (0.3 if any("fuelscoop" in m for m in items) else 0.0)
                             + (0.4 if any("guardianfsdbooster" in m for m in items) else 0.0))
    weapons = sum((slot_fit or {}).get("weapons", {}).values()) if isinstance(slot_fit, dict) else sum(1 for m in items if m.startswith("hpt_"))
    guns = max(0, weapons - sum(1 for m in items if any(p in m for p in _MINING_PARTS[:3])))
    score["fighting"] = min(1.6, 0.2 * guns)
    racks = sum(1 for m in items if "cargorack" in m)
    score["trading"] = min(1.2, 0.12 * racks) if guns <= 2 else 0.0
    score["passengers"] = min(2.0, 0.5 * sum(1 for m in items if "passengercabin" in m))
    score["helping"] = min(1.2, 0.4 * sum(1 for m in items if "fueltransfer" in m or "dronecontrol_repair" in m))
    score["thargoid"] = min(2.0, (0.8 if any("xenoscanner" in m for m in items) else 0.0)
                            + 0.5 * sum(1 for m in items if "hpt_at" in m or "causticsink" in m))
    score["exobiology"] = min(1.0, (0.4 if any("buggybay" in m for m in items) else 0.0) + (0.4 if any("detailedsurfacescanner" in m for m in items) else 0.0))
    return score


class ShipHistory:
    """What you have done in each ship: kills, rocks refined, bodies scanned, sales. Saved in data/ship_history.json."""

    def __init__(self, path=None, persist=True, clock=time.time):
        self.path = path or (paths.DATA_DIR / "ship_history.json")
        self.persist = persist
        self.clock = clock
        self.counts = {}               # ship id (text) -> {"kills": n, "mined": n, "scans": n, "sold": n}
        self._last_save = 0.0
        self._dirty = False
        self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                raw = json.load(handle)
            for key, item in raw.items():
                if isinstance(item, dict):
                    self.counts[str(key)] = {c: int(item.get(c, 0)) for c in COUNTERS}
        except (OSError, ValueError, AttributeError, TypeError):
            self.counts = {}

    def add(self, ship_id, counter, n=1):
        if ship_id is None or counter not in COUNTERS:
            return
        key = str(ship_id)
        if key not in self.counts and len(self.counts) >= MAX_SHIPS:
            return
        item = self.counts.setdefault(key, dict.fromkeys(COUNTERS, 0))
        item[counter] += int(n)
        self._dirty = True
        if self.clock() - self._last_save >= 60.0:
            self.save()

    def get(self, ship_id):
        return self.counts.get(str(ship_id), dict.fromkeys(COUNTERS, 0))

    def scores(self, ship_id, notoriety_level=0):
        c = self.get(ship_id)
        return {"fighting": min(2.0, c["kills"] / 8.0), "mining": min(2.0, c["mined"] / 10.0), "exploring": min(2.0, c["scans"] / 10.0),
                "trading": min(1.5, c["sold"] / 6.0), "mischief": min(2.0, 0.6 * max(0, int(notoriety_level))),
                "exobiology": min(2.0, c["bio"] / 12.0), "thargoid": min(2.0, c["thargoid"] / 6.0), "colonising": min(2.0, c["build"] / 6.0),
                "passengers": min(2.0, c["passengers"] / 6.0), "helping": min(2.0, c["rescued"] / 6.0), "powerplay": min(2.0, c["merits"] / 12.0)}

    def save(self):
        self._last_save = self.clock()
        if not self.persist or not self._dirty:
            return
        try:
            with open(self.path, "w", encoding="utf-8") as handle:
                json.dump(self.counts, handle)
            self._dirty = False
        except OSError:
            log.debug("Could not save the ship history", exc_info=True)


class ActivityGuess:
    def __init__(self, bus, settings, state_provider, history=None, roles=None, notoriety_provider=None, favourite=None, tastes=None):
        self.bus = bus
        self.settings = settings
        self.state_provider = state_provider
        self.history = history if history is not None else ShipHistory(persist=False)
        self.roles = roles if roles is not None else load_roles()
        self.notoriety_provider = notoriety_provider        # () -> the NotoriousShips book or None
        self.favourite = favourite                          # personality/favourite_ship.py
        self.tastes = tastes
        self._last_ship_id = None

    # ---- listening ----
    def attach(self):
        for name in _COUNTERS:
            self.bus.subscribe(name, self._on_event)

    def _on_event(self, event):
        try:
            state = self.state_provider()
            ship_id = getattr(state, "ship_id", None)
            if ship_id is None or not is_ship(getattr(state, "ship", "")):
                return
            counter = _COUNTERS[event.name]
            if counter == "kills" and "thargoid" in str((event.data or {}).get("VictimFaction", "")).lower():
                counter = "thargoid"                                              # an AX kill is not a bounty-hunting kill
            self.history.add(ship_id, counter)
        except Exception:
            log.debug("Could not count that for the ship history", exc_info=True)

    def on_entry(self, entry, silent=False):
        """Called for every journal line (the processor's raw listener). A Loadout for a different ship = she makes her guess."""
        if silent:
            return
        try:
            self._count_line(entry)
        except Exception:
            log.debug("Could not count that journal line", exc_info=True)
        if entry.get("event") != "Loadout" or not self.settings.get("personality.activity_guess", True):
            return
        state = self.state_provider()
        ship_id = getattr(state, "ship_id", None)
        if ship_id is None or ship_id == self._last_ship_id:
            return
        self._last_ship_id = ship_id
        found = self.guess()
        if found is None:
            return
        data = {"Activity": found["activity"], "Ship": found["ship"], "Doing": found["doing"], "Favourite": found["favourite"],
                "Taste": found["taste"], "Notoriety": found["notoriety"]}
        data["summary"] = "She guesses you are %s in the %s" % (found["doing"], found["ship"])
        self.bus.publish("ActivityGuess", data, "low")

    def _count_line(self, entry):
        """Journal lines that only say what work you do: colony deliveries, rescues, Powerplay goods, and the kind of mission you take."""
        state = self.state_provider()
        ship_id = getattr(state, "ship_id", None)
        if ship_id is None or not is_ship(getattr(state, "ship", "")):
            return
        name = entry.get("event")
        if name in _JOURNAL:
            counter, amount = _JOURNAL[name]
            self.history.add(ship_id, counter, amount)
        elif name in ("MissionAccepted", "MissionCompleted"):
            words = str(entry.get("Name") or "").lower()
            weight = 1 if name == "MissionAccepted" else 2
            if isinstance(entry.get("PassengerCount"), int) and entry["PassengerCount"] > 0:
                words += " passenger"
            for word, counter in _MISSION_WORDS:
                if word in words:
                    self.history.add(ship_id, counter, weight)
                    break

    # ---- guessing ----
    def scores(self):
        state = self.state_provider()
        code = getattr(state, "ship", "")
        ship_id = getattr(state, "ship_id", None)
        book = self.notoriety_provider() if self.notoriety_provider else None
        level = book.level(ship_id) if book is not None and ship_id is not None else 0
        table = prior(self.roles, code)
        fit = fitted(getattr(state, "modules", None), getattr(state, "slot_fit", None))
        done = self.history.scores(ship_id, level)
        return {job: table.get(job, 0.0) + fit.get(job, 0.0) + done.get(job, 0.0) for job in JOBS}, level

    def guess(self):
        """{"activity", "doing", "ship", "favourite", "taste", "notoriety", "score"} or None when she is not sure."""
        state = self.state_provider()
        code = getattr(state, "ship", "")
        if not code or not is_ship(code):
            return None
        scores, level = self.scores()
        ranked = sorted(scores.items(), key=lambda kv: -kv[1])
        (top, best), (_second, next_best) = ranked[0], ranked[1]
        if best < MIN_SCORE or best - next_best < MIN_LEAD:
            return None
        taste = "ok"
        if self.tastes is not None and self.settings.get("personality.tastes", True):
            value = self.tastes.taste(THEME[top]) if THEME[top] else 0.0
            taste = "love" if value >= 0.25 else "dislike" if value <= -0.15 else "ok"
        return {"activity": top, "doing": DOING[top], "score": best, "notoriety": level,
                "ship": ship_name(code, getattr(state, "ship_model", None)) or str(code),
                "favourite": bool(self.favourite is not None and self.favourite.is_favourite(code)), "taste": taste}
