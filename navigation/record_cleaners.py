"""Record Cleaners (Law and Disorder): the contact that erases criminal records and ship notoriety. They only appear in criminal systems.

The game's exact name for the service in the journal (StationServices) is not published yet, so she LEARNS it: when you dock somewhere and the
service list has a word with "clean" or "record" in it, she remembers that station here (data/record_cleaners.json). Then even when Spansh
cannot be searched for it she can tell you about one you have seen."""
import json
import math
import re
import time

from core.logger import get_logger

log = get_logger("recordcleaners")

TOKEN = re.compile(r"clean|record|underworld", re.IGNORECASE)      # the real journal word is "UnderworldContact" (seen at McArthur City, Kurughnaye, 10 Dec 3312)
SEEN = ({"station": "McArthur City", "system": "Kurughnaye", "when": 0},)     # a Record Cleaner a tester saw in the game (a High Criminal system)
MAX_STATIONS = 20


class RecordCleanerMemory:
    def __init__(self, path=None, clock=time.time):
        self.path = path
        self.clock = clock
        self.token = ""
        self.stations = []             # newest first: {"station", "system", "when"}
        self._load()

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8")) if self.path else {}
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            self.token = str(data.get("token") or "")
            self.stations = [s for s in data.get("stations", []) if isinstance(s, dict) and s.get("station") and s.get("system")][:MAX_STATIONS]

    def _save(self):
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"token": self.token, "stations": self.stations}, indent=1), encoding="utf-8")
        except OSError:
            log.warning("Could not save the record cleaners")

    def learn(self, entry):
        """A Docked entry: remember the station when its services include a record cleaner. Returns True when it did."""
        services = entry.get("StationServices")
        station, system = entry.get("StationName"), entry.get("StarSystem")
        if not isinstance(services, list) or not station or not system:
            return False
        tokens = [str(s) for s in services if TOKEN.search(str(s))]
        if not tokens:
            return False
        self.token = tokens[0]
        self.stations = [s for s in self.stations if not (s["station"] == station and s["system"] == system)]
        self.stations.insert(0, {"station": str(station), "system": str(system), "when": int(self.clock())})
        del self.stations[MAX_STATIONS:]
        self._save()
        return True

    def latest(self):
        return self.stations[0] if self.stations else dict(SEEN[0])


def load_known(path=None):
    """config/record_cleaners.json: the Record Cleaners found on Inara (Spansh does not list the service yet)."""
    try:
        from core import paths
        path = path or (paths.CONFIG_DIR / "record_cleaners.json")
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, ImportError):
        return {}
    return data if isinstance(data, dict) else {}


def nearest_known(star_pos, current_system="", known=None, limit=2):
    """The nearest known Record Cleaners, as options the 'which one?' question understands: [{station, system, distance}].
    The list only knows each station's distance from Kurughnaye, so how far it is from YOU is an estimate: your distance to Kurughnaye, or the
    station's own distance from it if that is bigger (the error is never more than the station's distance from Kurughnaye)."""
    known = known if known is not None else load_known()
    reference = known.get("reference") or {}
    away = None
    try:
        ref = reference.get("pos")
        if star_pos and ref and len(star_pos) == 3:
            away = math.dist([float(v) for v in star_pos], [float(v) for v in ref])
    except (TypeError, ValueError):
        away = None
    here = str(current_system or "").casefold()
    options = []
    for item in known.get("stations") or []:
        if not isinstance(item, dict) or not item.get("station") or not item.get("system"):
            continue
        ly = float(item.get("ly") or 0)
        if here and str(item["system"]).casefold() == here:
            guess = 0.0
        elif away is None:
            guess = max(ly, 1.0)               # does not know where you are: the distance from Kurughnaye is the best she has
        else:
            guess = round(max(away, ly), 1)
        options.append({"station": str(item["station"]), "system": str(item["system"]), "distance": guess, "_ly": ly})
    options.sort(key=lambda o: (o["distance"], o["_ly"]))
    for option in options:
        option.pop("_ly", None)
    return options[:limit]
