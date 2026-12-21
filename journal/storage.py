"""Where your stored ships and modules are (0.96.284).

The game writes StoredShips when you open the shipyard's ship list (every ship at this station and where the others are) and StoredModules when you
open module storage; ModuleStore and ModuleRetrieve follow each change. Until now she threw all of that away. Now she keeps the newest picture
(saved in data/storage.json), so "where did I park my Python?" and "where is my frame shift drive?" have an answer. She only knows what the game
showed her the last time you opened those screens, so every answer says so when it matters."""
import json
import re

from core.logger import get_logger

log = get_logger("storage")


def _text(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def _words(value):
    return re.sub(r"[^a-z0-9 ]+", " ", str(value or "").lower().replace("_", " ")).split()


class StorageBook:
    def __init__(self, path=None):
        self.path = path
        self.ships = []             # {id, type, name, system, station, price, minutes, here}
        self.modules = []           # {name, system, station, price, minutes, in_transit}
        self.seen = False           # she has seen at least one of the two lists
        self._load()

    # ---- saving ----
    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
            self.ships = [s for s in data.get("ships", []) if isinstance(s, dict)]
            self.modules = [m for m in data.get("modules", []) if isinstance(m, dict)]
            self.seen = bool(self.ships or self.modules)
        except Exception:
            self.ships, self.modules = [], []

    def _save(self):
        if not self.path:
            return
        try:
            with open(self.path, "w", encoding="utf-8") as handle:
                json.dump({"ships": self.ships, "modules": self.modules}, handle)
        except Exception:
            log.debug("Could not save the storage list", exc_info=True)

    # ---- the journal lines ----
    def on_stored_ships(self, entry):
        here_system, here_station = _text(entry.get("StarSystem")), _text(entry.get("StationName"))
        ships = []
        for item in entry.get("ShipsHere") or []:
            if isinstance(item, dict):
                ships.append(self._ship(item, here_system, here_station, True))
        for item in entry.get("ShipsRemote") or []:
            if isinstance(item, dict):
                ships.append(self._ship(item, _text(item.get("StarSystem")), None, False))
        self.ships = ships
        self.seen = True
        self._save()

    @staticmethod
    def _ship(item, system, station, here):
        return {"id": item.get("ShipID"), "type": _text(item.get("ShipType_Localised")) or _text(item.get("ShipType")) or "ship",
                "name": _text(item.get("Name")), "system": system, "station": station, "here": here,
                "price": item.get("TransferPrice") if isinstance(item.get("TransferPrice"), (int, float)) else None,
                "minutes": round(item["TransferTime"] / 60) if isinstance(item.get("TransferTime"), (int, float)) else None,
                "transit": bool(item.get("InTransit"))}

    def on_stored_modules(self, entry):
        modules = []
        for item in entry.get("Items") or []:
            if not isinstance(item, dict):
                continue
            name = _text(item.get("Name_Localised")) or _text(item.get("Name"))
            if not name:
                continue
            modules.append({"name": name, "system": _text(item.get("StarSystem")) or _text(entry.get("StarSystem")), "station": _text(entry.get("StationName")) if not item.get("StarSystem") else None,
                            "price": item.get("TransferCost") if isinstance(item.get("TransferCost"), (int, float)) else None,
                            "minutes": round(item["TransferTime"] / 60) if isinstance(item.get("TransferTime"), (int, float)) else None,
                            "in_transit": bool(item.get("InTransit")), "engineered": bool(item.get("EngineerModifications"))})
        self.modules = modules
        self.seen = True
        self._save()

    def on_module_store(self, entry, system=None, station=None):
        name = _text(entry.get("StoredItem_Localised")) or _text(entry.get("StoredItem"))
        if name:
            self.modules.append({"name": name, "system": system, "station": station, "price": None, "minutes": None, "in_transit": False,
                                 "engineered": bool(entry.get("EngineerModifications"))})
            self.seen = True
            self._save()

    def on_module_retrieve(self, entry):
        name = _text(entry.get("RetrievedItem_Localised")) or _text(entry.get("RetrievedItem"))
        for i, module in enumerate(self.modules):
            if name and module.get("name", "").lower() == name.lower():
                del self.modules[i]
                self._save()
                return

    # ---- questions ----
    def find_ships(self, tidy):
        """Stored ships whose name or type is in the spoken text, most specific first (a name beats a type)."""
        tidy = " %s " % " ".join(_words(tidy))
        named, typed = [], []
        for ship in self.ships:
            name = " ".join(_words(ship.get("name")))
            kind = " ".join(_words(ship.get("type")))
            first = kind.split(" ")[0] if kind else ""
            if name and " %s " % name in tidy:
                named.append(ship)
            elif kind and " %s " % kind in tidy or (len(first) > 3 and " %s " % first in tidy):
                typed.append(ship)
        return named or typed

    def find_modules(self, tidy):
        """Stored modules where every word of the spoken text that is part of the module's name matches (at least two words)."""
        spoken = set(_words(tidy))
        found = []
        for module in self.modules:
            words = [w for w in _words(module.get("name")) if len(w) > 1]
            if words and sum(1 for w in words if w in spoken) >= min(2, len(words)):
                found.append(module)
        return found

    @staticmethod
    def where(item):
        if item.get("here"):
            return "here at %s" % (item.get("station") or "this station")
        if item.get("transit") or item.get("in_transit"):
            return "on its way to you"
        return "in %s" % (item.get("system") or "a system I don't know")
