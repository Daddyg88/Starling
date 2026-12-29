"""How far each of your ships has travelled (0.96.296).

The game does not put a ship's own distance in the journal, but every hyperspace jump says how far it went (JumpDist) and the journal always
says which ship you were in (ShipID), so a ship's total is the sum of its jumps:
  * live: every jump you make is added to the ship you are flying,
  * from your old journals: the "learn from my old journals" scan adds up every jump it finds (journal/history_scan.py). A ship's total
    only ever goes UP (the larger of what she counted live and what the scan found), so reading the journals again is safe.
Limits, said honestly: it counts jumps only (not supercruise or carrier jumps), and only as far back as your journal files go. The
game's own number may therefore be bigger. Saved in data/ship_travel.json. Nothing is sent anywhere."""
import json
import re
import time
from pathlib import Path

from core import paths
from core.logger import get_logger
from core.ships import is_ship, ship_name

log = get_logger("ship_travel")

MILESTONES = (10_000, 25_000, 50_000, 100_000, 250_000, 500_000, 750_000, 1_000_000, 2_000_000, 3_000_000, 5_000_000, 10_000_000)
MAX_SHIPS = 80
GENERIC = {"mk", "ii", "iii", "iv", "v", "the", "my", "a", "type"}


def say_ly(value):
    """1034512 -> 'about 1.03 million light years', 85000 -> '85,000 light years'."""
    value = float(value or 0)
    if value >= 1e6:
        return "about %s million light years" % ("%.2f" % (value / 1e6)).rstrip("0").rstrip(".")
    return "{:,} light years".format(int(round(value)))


def crossed(before, after):
    """The biggest milestone passed going from 'before' to 'after' light years, or None."""
    passed = [m for m in MILESTONES if before < m <= after]
    return passed[-1] if passed else None


class ShipTravel:
    def __init__(self, path=None, persist=True, clock=time.time, state_provider=None, announce=None):
        self.path = path or (paths.DATA_DIR / "ship_travel.json")
        self.persist = persist
        self.clock = clock
        self.state_provider = state_provider
        self.announce = announce          # (key, fields) -> None; she says a milestone
        self.scanned = False              # True once the old journals have been added up
        self.ships = {}                   # ship id (text) -> {"code", "model", "name", "ident", "ly", "jumps"}
        self._last_save = 0.0
        self._dirty = False
        self._load()

    # ---- keeping ----
    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                raw = json.load(handle)
            self.scanned = bool(raw.get("scanned"))
            for key, item in (raw.get("ships") or {}).items():
                if isinstance(item, dict):
                    self.ships[str(key)] = {"code": str(item.get("code") or ""), "model": str(item.get("model") or ""), "name": str(item.get("name") or ""),
                                            "ident": str(item.get("ident") or ""), "ly": float(item.get("ly") or 0), "jumps": int(item.get("jumps") or 0)}
        except (OSError, ValueError, AttributeError, TypeError):
            self.ships = {}

    def save(self):
        self._last_save = self.clock()
        if not self.persist or not self._dirty:
            return
        try:
            with open(self.path, "w", encoding="utf-8") as handle:
                json.dump({"ships": self.ships, "scanned": self.scanned}, handle)
            self._dirty = False
        except OSError:
            log.debug("Could not save the ship travel totals", exc_info=True)

    def _record(self, ship_id):
        key = str(ship_id)
        if key not in self.ships:
            if len(self.ships) >= MAX_SHIPS:
                return None
            self.ships[key] = {"code": "", "model": "", "name": "", "ident": "", "ly": 0.0, "jumps": 0}
        return self.ships[key]

    def note(self, ship_id, code=None, name=None, ident=None):
        """What the ship is called now (its model, your own name for it, its ident). Only fills in what is known."""
        record = self._record(ship_id)
        if record is None:
            return None
        if code:
            record["code"] = str(code)
            record["model"] = ship_name(code) or record["model"]
        if name is not None and str(name).strip():
            record["name"] = str(name).strip()
        if ident is not None and str(ident).strip():
            record["ident"] = str(ident).strip()
        self._dirty = True
        return record

    def add_jump(self, ship_id, distance):
        record = self._record(ship_id)
        if record is None or not isinstance(distance, (int, float)) or not 0 < distance < 100000:
            return None
        before = record["ly"]
        record["ly"] = before + float(distance)
        record["jumps"] += 1
        self._dirty = True
        if self.clock() - self._last_save >= 60.0:
            self.save()
        return crossed(before, record["ly"])

    def raise_to(self, ship_id, ly, jumps):
        """From the old-journal scan: a total only ever goes up."""
        record = self._record(ship_id)
        if record is None:
            return
        if ly > record["ly"]:
            record["ly"] = float(ly)
            self._dirty = True
        if jumps > record["jumps"]:
            record["jumps"] = int(jumps)
            self._dirty = True

    # ---- listening ----
    def attach(self, bus):
        bus.subscribe("FSDJump", self._on_jump)

    def _on_jump(self, event):
        try:
            state = self.state_provider() if self.state_provider else None
            ship_id = getattr(state, "ship_id", None)
            if ship_id is None or not is_ship(getattr(state, "ship", "")):
                return
            self.note(ship_id, getattr(state, "ship", None), getattr(state, "ship_name", None))
            passed = self.add_jump(ship_id, (event.data or {}).get("JumpDist"))
            if passed and self.announce:
                self.announce("Travel_Milestone", {"ship": self.display(str(ship_id)), "ly": say_ly(passed)})
        except Exception:
            log.debug("A jump could not be added to the ship's distance", exc_info=True)

    # ---- asking ----
    def display(self, key):
        record = self.ships.get(str(key)) or {}
        model, name = record.get("model") or "ship", record.get("name") or ""
        return "%s, %s" % (model, name) if name and name.lower() != model.lower() else model

    def current_key(self):
        state = self.state_provider() if self.state_provider else None
        ship_id = getattr(state, "ship_id", None)
        return str(ship_id) if ship_id is not None and str(ship_id) in self.ships else None

    def find(self, joined):
        """The ship a sentence names ('my caspian', 'the python called Lucky'): its model, then your own name for it. Best travelled wins."""
        best, best_ly = None, -1.0
        words = set(joined.split())
        for key, record in self.ships.items():
            hits = False
            model = re.sub(r"[^a-z0-9 ]", " ", (record.get("model") or "").lower()).split()
            main = [w for w in model if w not in GENERIC and len(w) >= 3 and not w.isdigit()]
            if main and main[0] in words:
                hits = True
            name = re.sub(r"[^a-z0-9 ]", " ", (record.get("name") or "").lower()).strip()
            if len(name) >= 3 and (" %s " % name) in (" %s " % joined):
                hits = True
            if hits and record["ly"] > best_ly:
                best, best_ly = key, record["ly"]
        return best

    def top(self):
        if not self.ships:
            return None
        key = max(self.ships, key=lambda k: self.ships[k]["ly"])
        return key if self.ships[key]["ly"] > 0 else None

    def total(self):
        return sum(r["ly"] for r in self.ships.values()), sum(1 for r in self.ships.values() if r["ly"] > 0)

    # ---- the old journals ----
    WANTED = (b'"event":"FSDJump"', b'"event":"LoadGame"', b'"event":"Loadout"')

    def scan_folder(self, folder, stop=lambda: False, pause=0.02, sleep=time.sleep):
        """Adds up every jump in the old journal files for the ship it was made in. Reads line by line, one file at a time, pausing between
        files so the game and the stream are not disturbed. Safe to run again: totals only go up. Returns how many ships it found."""
        found = {}
        try:
            files = sorted(Path(folder).glob("Journal*.log"))
        except (OSError, TypeError):
            return 0
        for file in files:
            if stop():
                return 0
            current = None                 # each file says which ship it starts in (LoadGame) before any jump
            try:
                with open(file, "rb") as handle:
                    for raw in handle:
                        if not any(tag in raw for tag in self.WANTED):
                            continue
                        try:
                            entry = json.loads(raw)
                        except ValueError:
                            continue
                        kind = entry.get("event")
                        if kind in ("LoadGame", "Loadout"):
                            ship_id, code = entry.get("ShipID"), entry.get("Ship")
                            if ship_id is not None and code:
                                current = str(ship_id)
                                item = found.setdefault(current, {"ly": 0.0, "jumps": 0, "code": code, "name": "", "ident": ""})
                                item["code"] = code
                                item["name"] = entry.get("ShipName") or item["name"]
                                item["ident"] = entry.get("ShipIdent") or item["ident"]
                        elif kind == "FSDJump" and current is not None:
                            dist = entry.get("JumpDist")
                            if isinstance(dist, (int, float)) and 0 < dist < 100000:
                                found[current]["ly"] += float(dist)
                                found[current]["jumps"] += 1
            except OSError:
                continue
            sleep(pause)
        for ship_id, item in found.items():
            if item["ly"] > 0 and is_ship(item["code"]):
                self.note(ship_id, item["code"], item["name"], item["ident"])
                self.raise_to(ship_id, item["ly"], item["jumps"])
        self.scanned = True
        self._dirty = True
        self.save()
        log.info("Added up the old journals: %d ships, %s in all", len(self.ships), say_ly(self.total()[0]))
        return len(self.ships)
