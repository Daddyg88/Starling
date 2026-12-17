"""
"Where is the nearest black market?" Finds the closest station that offers a service, using Spansh (the same community site as the
neutron plotter and merit mining). One search: stations with that service, nearest to your current system first.

Runs on its own thread (never freezes the game or her voice), cached for 15 minutes, and fails politely when offline.
Fleet carriers are skipped: they move, so the answer could be wrong by the time you get there.
"""
import json
import re
import threading
import time
import urllib.error
import urllib.request

from core.logger import get_logger
from core.secure_open import open_url

log = get_logger("services")

BASE_URL = "https://spansh.co.uk/api"
CACHE_SECONDS = 15 * 60
TIMEOUT_SECONDS = 15.0
BLACK_MARKET = "Black Market"

# What she can look for. (Spansh service name, how she says it, the words you might use). Add a line here and in
# config/brain_intents.json to teach her another one.
SERVICES = [
    ("Black Market", "black market", ["black ?markets?"]),
    ("Material Trader", "material trader", ["material (?:trader|traders|trading)", "materials? (?:trader|traders)"]),
    ("Technology Broker", "technology broker", ["tech(?:nology)? brokers?"]),
    ("Interstellar Factors Contact", "interstellar factors", ["interstellar factors?", "factors? contact", "bounty clearing"]),
    ("Universal Cartographics", "Universal Cartographics", ["universal cartographics", "cartographics"]),
    ("Vista Genomics", "Vista Genomics", ["vista genomics", "genomics"]),
    ("Shipyard", "shipyard", ["ship ?yards?", "ship (?:seller|sellers|dealer|dealers)", "place to buy a ship"]),
    ("Outfitting", "outfitting", ["outfitting", "module (?:seller|sellers|shop|shops|store)", "place to buy modules?"]),
    ("Redemption Office", "redemption office", ["redemption offices?"]),
    ("Pioneer Supplies", "Pioneer Supplies", ["pioneer supplies"]),
    ("Frontline Solutions", "Frontline Solutions", ["frontline solutions"]),
    ("Bartender", "bartender", ["bartenders?", "a bar"]),
    ("Record Cleaner", "record cleaner", ["record ?cleaners?", "clean (?:my|the) record"]),
    ("Administrative Contact", "administrative contact", ["admin(?:istrative|istration)? contacts?", "(?:somewhere|place|where (?:can|do) i go) to pay (?:my )?(?:fines?|bounties|bounty)|pay (?:my )?(?:fines?|bounties|bounty)"]),
    ("Repair", "repair", ["can i (?:get (?:my ship |it )?)?repair(?:ed)?", "repair (?:station|shop|services?|point)", "somewhere to repair", "place to repair"]),
    ("Refuel", "refuel point", ["refuel(?:ling)? (?:station|point)", "somewhere to refuel", "place to refuel", "fuel (?:station|stop)"]),
    ("Restock", "rearm point", ["rearm", "restock", "resupply", "somewhere to rearm", "place to rearm"]),
    ("Search and Rescue", "rescue megaship", ["rescue (?:megaships?|ships?)", "search and rescue", "megaships?"]),
    ("Crew Lounge", "crew lounge", ["crew lounges?", "place to hire crew", "somewhere to hire crew"]),
    ("Apex Interstellar", "Apex Interstellar", ["apex(?: interstellar)?", "taxi"]),
]

# Record Cleaners are new (Law and Disorder). The journal calls the service "UnderworldContact"; the name Spansh uses is not known yet, so these are tried one after the other.
RECORD_CLEANER = ("Record Cleaner", "Underworld Contact", "UnderworldContact", "Record Cleaners")
# The cash-in point for fines and bounties now that Interstellar Factors is gone. Several guesses for the same reason.
ADMIN_CONTACT = ("Administrative Contact", "Administration Contact", "Admin Contact", "AdministrativeContact")
ADMIN_WORDS = re.compile(r"admin", re.IGNORECASE)
MANY_NAMES = {"Record Cleaner": RECORD_CLEANER, "Administrative Contact": ADMIN_CONTACT}       # services whose Spansh name is not certain


def names_for(service):
    """The Spansh name of a service, or the few names to try one after the other when the right one is not certain."""
    return MANY_NAMES.get(service, service)


SERVICE_LIST_PATH = "/stations/field_values/services"      # the list of service names Spansh knows (what its own search page offers)
CLEANER_WORDS = re.compile(r"record|underworld|clean", re.IGNORECASE)


def request_body(service, reference, size=25):
    return {"filters": {"services": [{"name": service}]}, "sort": [{"distance": {"direction": "asc"}}],
            "size": size, "page": 0, "reference_system": reference}


def parse_stations(raw, service, limit=2):
    """Spansh station search reply -> [{station, system, distance, arrival, type}], nearest first. Never raises."""
    results = raw.get("results") if isinstance(raw, dict) else None
    found = []
    for item in results or []:
        if not isinstance(item, dict):
            continue
        name, system = item.get("name"), item.get("system_name")
        kind = str(item.get("type") or "")
        if not name or not system or "carrier" in kind.lower():
            continue
        offered = item.get("services")
        if isinstance(offered, list) and offered:
            names = [str(s.get("name") if isinstance(s, dict) else s).lower() for s in offered]
            if service.lower() not in names:
                continue                       # the service's own filter is not trusted blindly
        distance, arrival = item.get("distance"), item.get("distance_to_arrival")
        found.append({"station": str(name), "system": str(system), "type": kind,
                      "distance": distance if isinstance(distance, (int, float)) else None,
                      "arrival": int(arrival) if isinstance(arrival, (int, float)) else None})
        if len(found) >= limit:
            break
    return found


def get_json(path, timeout=TIMEOUT_SECONDS):
    request = urllib.request.Request(BASE_URL + path, method="GET", headers={"User-Agent": "Starling/1.0 (Elite Dangerous companion)",
                                                                           "Accept": "application/json"})
    with open_url(request, timeout=timeout) as reply:
        return json.loads(reply.read().decode("utf-8"))


def strings_in(raw, found=None):
    """Every text value inside a reply of any shape (a list, or a dict holding lists). Never raises."""
    found = [] if found is None else found
    if isinstance(raw, str):
        found.append(raw)
    elif isinstance(raw, dict):
        for value in raw.values():
            strings_in(value, found)
    elif isinstance(raw, (list, tuple)):
        for value in raw:
            strings_in(value, found)
    return found


def post_json(path, body, timeout=TIMEOUT_SECONDS):
    request = urllib.request.Request(BASE_URL + path, data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"User-Agent": "Starling/1.0 (Elite Dangerous companion)",
                                              "Content-Type": "application/json", "Accept": "application/json"})
    with open_url(request, timeout=timeout) as reply:
        return json.loads(reply.read().decode("utf-8"))


class ServiceFinder:
    def __init__(self, settings=None, post=post_json, clock=time.monotonic, thread_factory=None, get="auto"):
        self.get = (get_json if post is post_json else None) if get == "auto" else get      # a test that swaps the search never reaches the real site
        self._learned = {}
        self.settings = settings
        self.post = post
        self.clock = clock
        self.thread_factory = thread_factory or (lambda target: threading.Thread(target=target, daemon=True, name="service-finder"))
        self._cache = {}
        self._lock = threading.Lock()

    def enabled(self):
        return self.settings is None or bool(self.settings.get("mining.prices", True))

    def lookup(self, system, service=BLACK_MARKET):
        """(stations, ok). ok is False when Spansh could not be reached. Blocking: call from a thread."""
        names = [service] if isinstance(service, str) else list(service)       # a few possible names: the first one Spansh knows and has stations for
        key = (str(system).lower(), "|".join(names).lower())
        now = self.clock()
        with self._lock:
            cached = self._cache.get(key)
            if cached and now - cached[0] < CACHE_SECONDS:
                return cached[1], True
        stations, failed = [], None
        for name in names:
            try:
                stations = parse_stations(self.post("/stations/search", request_body(name, system)), name)
            except urllib.error.HTTPError as error:
                log.warning("Service search for %s was refused (%s)", name, error)
                failed = error
                if error.code in (400, 404, 422):
                    continue                                        # Spansh does not know that name: try the next one
                return [], False
            except (urllib.error.URLError, OSError, ValueError, TimeoutError) as error:
                log.warning("Service search failed (%s)", error)
                return [], False
            except Exception:
                log.exception("Service search crashed")
                return [], False
            failed = None
            if stations:
                break
        if failed is not None and not stations and len(names) == 1:
            return [], False
        if not stations and len(names) > 1:
            learned = self.discover_name(names, ADMIN_WORDS if names[0] == ADMIN_CONTACT[0] else CLEANER_WORDS)
            if learned:
                try:
                    stations = parse_stations(self.post("/stations/search", request_body(learned, system)), learned)
                except Exception:
                    log.warning("Service search for %s failed", learned, exc_info=True)
        with self._lock:
            self._cache[key] = (now, stations)
        return stations, True

    def discover_name(self, tried, words=CLEANER_WORDS):
        """None of the guessed names found anything, so ask Spansh which services it knows and pick the one that looks right (a word that
        matches `words`: record, underworld or clean for the cleaner; admin for the administrative contact). Written to the log either way, so
        a diagnostics zip shows what Spansh calls it."""
        if self.get is None:
            return None
        known = self._learned.get(words.pattern)
        if known is None:
            try:
                names = sorted({s for s in strings_in(self.get(SERVICE_LIST_PATH)) if 0 < len(s) < 60})
            except Exception as error:
                log.info("Could not ask Spansh for its service names (%s)", error)
                self._learned[words.pattern] = ""
                return None
            log.info("Spansh knows these services: %s", ", ".join(names)[:1500])
            matches = [n for n in names if words.search(n)]
            known = self._learned[words.pattern] = matches[0] if matches else ""
            log.info("Name on Spansh for %s: %s", words.pattern, known or "(none found)")
        return known if known and known not in tried else None

    def lookup_async(self, system, done, service=BLACK_MARKET):
        def work():
            try:
                stations, ok = self.lookup(system, service)
            except Exception:
                log.exception("Service search crashed")
                stations, ok = [], False
            try:
                done(stations, ok)
            except Exception:
                log.exception("Service answer crashed")
        self.thread_factory(work).start()
