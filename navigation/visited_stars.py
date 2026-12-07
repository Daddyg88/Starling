"""The stars you have been to, remembered, so she can navigate better with no internet.

What she keeps in data/visited_stars.json (name -> x, y, z, how many times you scooped fuel there):
  * every system you jumped to, with its position. Her plotter can then find any of them by name, offline.
  * the systems where you REALLY scooped fuel. That is proof the star works, so they are used as fuel stops
    (the best kind: you know they work).

She reads your old journal files ONCE, quietly, in the background (it is fast: only a few kinds of line are looked at).
After that she learns one jump at a time. Nothing here leaves your computer."""
import json
import os
import threading
import time
from pathlib import Path

from core.logger import get_logger
from core.paths import DATA_DIR

log = get_logger("visited_stars")

FILE = DATA_DIR / "visited_stars.json"
MAX_ENTRIES = 60000                  # about 4 MB: more than anyone visits
WANTED = (b'"event":"FSDJump"', b'"event":"Location"', b'"event":"CarrierJump"', b'"event":"FuelScoop"')
PAUSE_BETWEEN_FILES = 0.02


def _key(name):
    return " ".join(str(name or "").split()).casefold()


class VisitedStars:
    def __init__(self, path=None):
        self.path = Path(path) if path else FILE
        self._lock = threading.Lock()
        self._items = {}              # key -> [name, x, y, z, scoops]
        self._dirty = 0
        self.backfilled = False
        self._load()

    def _load(self):
        try:
            with open(str(self.path), "r", encoding="utf-8") as handle:
                data = json.load(handle)
            self.backfilled = bool(data.get("backfilled", False))
            for key, row in (data.get("stars") or {}).items():
                if isinstance(row, list) and len(row) == 5:
                    self._items[key] = [str(row[0]), float(row[1]), float(row[2]), float(row[3]), int(row[4])]
        except (OSError, ValueError, TypeError, AttributeError):
            self._items = {}                          # missing or damaged: start fresh, it is only a convenience

    def learn(self, name, position):
        """Remember a system you were in. Returns True when it is new."""
        try:
            x, y, z = (float(v) for v in position)
        except (TypeError, ValueError):
            return False
        key = _key(name)
        if not key:
            return False
        with self._lock:
            old = self._items.get(key)
            if old is not None:
                return False
            if len(self._items) >= MAX_ENTRIES:
                self._items.pop(next(iter(self._items)))
            self._items[key] = [str(name).strip(), x, y, z, 0]
            self._dirty += 1
            return True

    def scooped(self, name):
        """You scooped fuel in this system (it must already be known: a scoop always follows an arrival)."""
        with self._lock:
            row = self._items.get(_key(name))
            if row is None:
                return False
            row[4] += 1
            self._dirty += 1
            return True

    def get(self, name):
        row = self._items.get(_key(name))
        return (row[1], row[2], row[3]) if row else None

    def been_here(self, name):
        return _key(name) in self._items

    def scoop_stars_near(self, pos, radius):
        """Systems where you have scooped fuel within radius light years of pos, nearest first, in the fuel finder's shape.
        The scoopable star's distance is not known (-> no "ls"), but the star is proven to work."""
        px, py, pz = (float(v) for v in pos)
        out = []
        with self._lock:
            rows = [r for r in self._items.values() if r[4] > 0]
        for name, x, y, z, _ in rows:
            if abs(x - px) > radius or abs(y - py) > radius or abs(z - pz) > radius:
                continue
            d = ((x - px) ** 2 + (y - py) ** 2 + (z - pz) ** 2) ** 0.5
            if 0 < d <= radius:
                out.append((d, {"system": name, "x": x, "y": y, "z": z, "star": "", "neutron": False, "visited": True}))
        out.sort(key=lambda pair: pair[0])
        return [row for _, row in out]

    def save(self):
        with self._lock:
            if not self._dirty:
                return
            self._dirty = 0
            data = {"backfilled": self.backfilled, "stars": dict(self._items)}
        try:
            os.makedirs(os.path.dirname(str(self.path)), exist_ok=True)
            temp = str(self.path) + ".tmp"
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
            os.replace(temp, str(self.path))
        except OSError:
            pass                                      # never let remembering get in the way of playing

    def __len__(self):
        return len(self._items)

    def scoop_count(self):
        return sum(1 for r in self._items.values() if r[4] > 0)

    # ---- the one-off read of the old journals ----
    def backfill(self, folder, stop=lambda: False, pause=PAUSE_BETWEEN_FILES):
        """Reads every old journal file once. Returns how many systems were new. Does nothing the second time."""
        if self.backfilled or not folder:
            return 0
        before, system = len(self), None
        for file in sorted(Path(folder).glob("Journal*.log")):
            if stop():
                self.save()
                return len(self) - before                # stopped early: it will try again next time
            system = None
            try:
                handle = open(file, "rb")
            except OSError:
                continue
            with handle:
                for raw in handle:
                    if not any(tag in raw for tag in WANTED):
                        continue
                    try:
                        entry = json.loads(raw)
                    except ValueError:
                        continue
                    kind = entry.get("event")
                    if kind == "FuelScoop":
                        if system and (entry.get("Scooped") or 0) > 0:
                            self.scooped(system)
                    elif entry.get("StarSystem"):
                        system = entry["StarSystem"]
                        self.learn(system, entry.get("StarPos"))
            time.sleep(pause)
        self.backfilled = True
        self._dirty += 1
        self.save()
        return len(self) - before
