"""
SESSION FACTS (0.96.269): the small numbers a commander asks a copilot for, kept from the journal lines she already reads.

    "How many missions do I have?"            the active list (the Missions line at login, then accepted / completed / failed / abandoned)
    "How many bodies have I mapped?"          surface scans finished in this system (SAAScanComplete)
    "How many bodies left to map / scan?"     planets and moons she has seen scanned, and the system's body count from the honk
    "What did I discover in this system?"     the same, plus the notable ones
    "What's my rebuy?"                        the Rebuy figure of the ship you fly (Loadout line)
    "What's my bounty total?"                 bounties and combat bonds earned and not yet handed in (this session)
    "Where's my landing pad?"                 the pad the station gave you (DockingGranted)

She only ever says what the journal told her. A number she has not been told is "unknown", never a guess: the answers say so.
Nothing here touches the game or the keyboard. It is fed by processor.raw_listeners (called for every journal line, replayed lines included),
so a restart in the middle of a session rebuilds it from the current journal file.
"""

from core.ships import is_ship

MAX_MISSIONS = 20            # the game lets you hold 20 missions at once
MAX_TRACKED = 300            # a safety cap on every set and list here, so a strange journal cannot grow them forever
_SKIP_BODY_WORDS = ("belt cluster", " ring")
_SCAN_TYPES = ("Detailed", "AutoScan", "Basic", "NavBeaconDetail")


def _int(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


class SessionFacts:
    def __init__(self):
        self.missions = {}            # mission id -> name (active)
        self.missions_known = False   # True once the game has given the list (login) or she has seen a mission accepted
        self.rebuy = None
        self.bounties = 0             # credits of bounties earned and not handed in yet
        self.bonds = 0                # the same for combat bonds
        self.pad = None               # the landing pad number the station gave you
        self.pad_station = None
        self.system = None
        self.reset_system(None)

    def reset_system(self, system):
        self.system = system
        self.body_total = None        # the honk's body count (stars and planets, not belts)
        self.scanned = set()          # body names she has seen scanned here (belts and rings left out)
        self.planets = set()          # of those, the planets and moons (a PlanetClass): the ones you can map
        self.mapped = set()
        self.all_found = False

    # ---- the one entry point ----
    def on_entry(self, entry, silent=False):
        name = entry.get("event") if isinstance(entry, dict) else None
        handler = getattr(self, "_on_" + str(name), None) if name else None
        if handler is not None:
            handler(entry)

    # ---- missions ----
    def _on_Missions(self, entry):
        active = entry.get("Active")
        if not isinstance(active, list):
            return
        self.missions = {}
        for item in active[:MAX_TRACKED]:
            if isinstance(item, dict) and _int(item.get("MissionID")) is not None:
                self.missions[item["MissionID"]] = str(item.get("LocalisedName") or item.get("Name") or "")
        self.missions_known = True

    def _on_MissionAccepted(self, entry):
        number = _int(entry.get("MissionID"))
        if number is not None and len(self.missions) < MAX_TRACKED:
            self.missions[number] = str(entry.get("LocalisedName") or entry.get("Name") or "")
            self.missions_known = True

    def _gone(self, entry):
        self.missions.pop(entry.get("MissionID"), None)

    _on_MissionCompleted = _on_MissionFailed = _on_MissionAbandoned = _gone

    # ---- ship and money ----
    def _on_Loadout(self, entry):
        if entry.get("Ship") and not is_ship(entry.get("Ship")):
            return                                         # an SRV or the Nomad has no rebuy of its own
        rebuy = entry.get("Rebuy")
        if isinstance(rebuy, (int, float)) and not isinstance(rebuy, bool) and rebuy >= 0:
            self.rebuy = int(rebuy)

    def _on_Bounty(self, entry):
        reward = entry.get("TotalReward", entry.get("Reward"))
        if isinstance(reward, (int, float)) and reward > 0:
            self.bounties += int(reward)

    def _on_FactionKillBond(self, entry):
        reward = entry.get("Reward")
        if isinstance(reward, (int, float)) and reward > 0:
            self.bonds += int(reward)

    def _on_RedeemVoucher(self, entry):
        amount = entry.get("Amount")
        if not isinstance(amount, (int, float)) or amount <= 0:
            return
        kind = str(entry.get("Type") or "").lower()
        if kind == "bounty":
            self.bounties = max(0, self.bounties - int(amount))
        elif kind == "combatbond":
            self.bonds = max(0, self.bonds - int(amount))

    # ---- the landing pad ----
    def _on_DockingGranted(self, entry):
        pad = _int(entry.get("LandingPad"))
        if pad is not None:
            self.pad = pad
            self.pad_station = entry.get("StationName")

    def _forget_pad(self, entry):
        self.pad = None
        self.pad_station = None

    _on_Undocked = _on_SupercruiseEntry = _on_DockingCancelled = _on_DockingDenied = _forget_pad

    # ---- the system ----
    def _arrive(self, entry):
        system = entry.get("StarSystem")
        if system and system != self.system:
            self.reset_system(system)

    _on_Location = _on_CarrierJump = _arrive

    def _on_FSDJump(self, entry):
        self._forget_pad(entry)
        self._arrive(entry)

    def _on_FSSDiscoveryScan(self, entry):
        count = _int(entry.get("BodyCount"))
        if count is not None and count >= 0:
            self.body_total = count

    def _on_FSSAllBodiesFound(self, entry):
        self.all_found = True

    def _on_Scan(self, entry):
        body = str(entry.get("BodyName") or "")
        if not body or any(word in body.lower() for word in _SKIP_BODY_WORDS):
            return
        if entry.get("ScanType") not in _SCAN_TYPES or len(self.scanned) >= MAX_TRACKED:
            return
        self.scanned.add(body)
        if entry.get("PlanetClass"):
            self.planets.add(body)

    def _on_SAAScanComplete(self, entry):
        body = str(entry.get("BodyName") or "")
        if body and len(self.mapped) < MAX_TRACKED:
            self.mapped.add(body)

    # ---- the answers' numbers ----
    def mission_count(self):
        return len(self.missions) if self.missions_known else None

    def to_map(self):
        """Planets and moons she has seen scanned that are not mapped yet."""
        return len(self.planets - self.mapped)

    def to_scan(self):
        """How many bodies of the honk's count are not scanned yet, or None when she has no count (no honk seen)."""
        if self.body_total is None:
            return None
        if self.all_found:
            return 0
        return max(0, self.body_total - len(self.scanned))
