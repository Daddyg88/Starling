"""Remembers where systems are, so her own plotter can find a destination without the internet.

Every Spansh route carries the position of every stop, and the journal gives the position of every system you jump to.
She keeps them in data/known_positions.json (name -> x, y, z). Hand-named systems like Colonia are not in the neutron list
and cannot be worked out from their name, so over time this fills the gap. Nothing here leaves your computer."""
import json
import os
import threading

from core.paths import DATA_DIR
from navigation.famous_places import position as famous_position

FILE = DATA_DIR / "known_positions.json"
MAX_ENTRIES = 20000                 # about 1 MB: more than anyone visits


def _key(name):
    return " ".join(str(name or "").split()).casefold()


class KnownPositions:
    def __init__(self, path=None):
        self.path = path or FILE
        self._lock = threading.Lock()
        self._items = {}            # key -> [name, x, y, z]
        self._dirty = 0
        self.fallback = None        # another place to ask (the stars you have visited), set by the plotter
        self._load()

    def _load(self):
        try:
            with open(str(self.path), "r", encoding="utf-8") as handle:
                data = json.load(handle)
            for key, row in (data or {}).items():
                if isinstance(row, list) and len(row) == 4:
                    self._items[key] = [str(row[0]), float(row[1]), float(row[2]), float(row[3])]
        except (OSError, ValueError, TypeError):
            self._items = {}        # missing or damaged: start fresh, it is only a convenience

    def get(self, name):
        row = self._items.get(_key(name))
        if row:
            return (row[1], row[2], row[3])
        if self.fallback is not None:
            found = self.fallback(name)
            if found:
                return found
        return famous_position(name)                                        # the famous ones are built in

    def learn(self, name, position):
        """Remember a position. Returns True if it was new or changed."""
        try:
            x, y, z = (float(v) for v in position)
        except (TypeError, ValueError):
            return False
        key = _key(name)
        if not key:
            return False
        with self._lock:
            old = self._items.get(key)
            if old and abs(old[1] - x) < 0.01 and abs(old[2] - y) < 0.01 and abs(old[3] - z) < 0.01:
                return False
            if old is None and len(self._items) >= MAX_ENTRIES:
                self._items.pop(next(iter(self._items)))        # forget the oldest
            self._items[key] = [str(name).strip(), x, y, z]
            self._dirty += 1
            return True

    def learn_route(self, waypoints):
        """Remember every stop of a route that has positions. Returns how many were new."""
        added = sum(1 for w in waypoints or [] if "x" in w and self.learn(w.get("system"), (w["x"], w["y"], w["z"])))
        if added:
            self.save()
        return added

    def save(self):
        with self._lock:
            if not self._dirty:
                return
            self._dirty = 0
            data = dict(self._items)
        try:
            os.makedirs(os.path.dirname(str(self.path)), exist_ok=True)
            temp = str(self.path) + ".tmp"
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
            os.replace(temp, str(self.path))
        except OSError:
            pass                    # never let remembering get in the way of plotting

    def __len__(self):
        return len(self._items)
