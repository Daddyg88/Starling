"""Are you carrying illegal cargo into this system? (0.96.258)

When you arrive in a system she looks in your hold (Cargo.json, the file the game keeps up to date) and speaks up once per system if:
  * any cargo is marked stolen (the game counts these in "Stolen"; stolen goods are a crime to carry anywhere), or
  * you carry a good from config/illegal_cargo.json (slaves and so on: illegal in a lot of systems, though not all), or
  * the ScanWatch note says you bought black-market goods and have not sold any since (the same guess her scan lines use).
She says it once for each system you jump into, never again until you have been somewhere else. The journal never says what is illegal where,
so this is a heads-up, not a promise. Switch: personality.law_calls."""
import json
import threading
from pathlib import Path

from core import paths
from core.logger import get_logger

log = get_logger("cargolaw")


def usually_illegal():
    try:
        data = json.loads((paths.CONFIG_DIR / "illegal_cargo.json").read_text(encoding="utf-8"))
        return {str(n).lower() for n in data.get("usually_illegal", [])}
    except (OSError, ValueError):
        return {"slaves", "imperialslaves", "basicnarcotics", "battleweapons"}


def read_hold(folder):
    """The Inventory list from Cargo.json, or [] when it cannot be read."""
    if not folder:
        return []
    try:
        data = json.loads((Path(folder) / "Cargo.json").read_text(encoding="utf-8", errors="ignore"))
    except (OSError, ValueError):
        return []
    return [item for item in (data.get("Inventory") or []) if isinstance(item, dict)]


def _whole(value):
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def spoken_name(item):
    return str(item.get("Name_Localised") or item.get("Name") or "cargo").strip()


def judge_hold(inventory, illegal_names, contraband_flag=False):
    """(kind, item) for the worst thing aboard, or None. kind is 'stolen', 'illegal' or 'contraband'."""
    for item in inventory:
        if _whole(item.get("Stolen")) > 0:
            return "stolen", spoken_name(item)
    for item in inventory:
        if str(item.get("Name", "")).lower() in illegal_names and _whole(item.get("Count")) > 0:
            return "illegal", spoken_name(item)
    if contraband_flag:
        return "contraband", ""
    return None


class CargoLaw:
    def __init__(self, bus, settings, folder_provider, contraband_provider=None):
        self.bus = bus
        self.settings = settings
        self.folder_provider = folder_provider
        self.contraband_provider = contraband_provider or (lambda: False)
        self.said_in = None
        self._lock = threading.Lock()

    def attach(self):
        self.bus.subscribe("FSDJump", self.on_jump)

    def detach(self):
        self.bus.unsubscribe("FSDJump", self.on_jump)

    def on_jump(self, event):
        try:
            self._check(event)
        except Exception:
            log.exception("Could not check the hold for illegal cargo")          # a warning must never get in the way of the jump

    def _check(self, event):
        if not self.settings.get("personality.law_calls", True):
            return
        system = str((event.data or {}).get("StarSystem") or "")
        with self._lock:
            if system and system == self.said_in:
                return
        found = judge_hold(read_hold(self.folder_provider()), usually_illegal(), bool(self.contraband_provider()))
        if found is None:
            with self._lock:
                self.said_in = None                    # clean hold: next time it counts as new
            return
        kind, item = found
        with self._lock:
            self.said_in = system
        log.info("Carrying %s cargo into %s (%s)", kind, system, item or "bought on the black market")
        self.bus.publish("IllegalCargoHere", {"StarSystem": system, "Item": item, "Kind": kind}, "normal")
