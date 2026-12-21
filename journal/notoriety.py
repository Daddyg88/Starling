"""Which of your ships are notorious.

Law and Disorder (9 December 2026) put notoriety on the SHIP, not on you: every confirmed crime adds to the ship it was done in, and a clean ship
has none. (Bounties and fines still belong to you.) The journal does not list a ship's notoriety, so she keeps her own note: a ship is marked
when a crime is committed in it, and the mark goes when a Record Cleaner cleans it (she notices that by herself, or you tell her). Paying a bounty
or a fine does NOT clear it (0.96.272: the update notes say notoriety is removed for a fee, not by paying off what you owe). The marks are saved (data/notorious_ships.json) so a
restart does not forget them. Her hourly 'being wanted' mood drain only runs while you fly a marked ship."""
import json
import logging
import time

log = logging.getLogger("starling.notoriety")


GUESSED_KEY = "_guessed"


LEVEL_STEPS = (1, 10_000, 100_000, 500_000, 2_000_000)      # points (credits of confirmed bounty and fine) where the level becomes 1, 2, 3, 4, 5


def level_for(points):
    level = 0
    for step in LEVEL_STEPS:
        if points >= step:
            level += 1
    return level


class NotoriousShips:
    """Her own estimate, per ship: the points are the credits of every confirmed bounty and fine done in that ship (a crime with no amount counts
    1), and the level (0 to 5) comes from them. The game's real notoriety is only on the cockpit screen (the journal never writes it), so this can
    be off: for example the squadron Crime Decay perk lowers it by waiting, and she cannot see that."""

    def __init__(self, path=None):
        self.path = path
        self.points = {}
        self.cleared = {}                  # ship id -> (points, when): what a clean wiped, so 'it is not clean' can put it back
        self.guessed = set()               # 0.96.283: ships whose state is only a GUESS (she guessed a clean from credits, or the mark is from an old list)
        self._load()

    @property
    def ships(self):
        return set(self.points)

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                raw = json.load(handle)
            if isinstance(raw, dict):               # 0.96.240 and later: {"ship id": points}; 0.96.283 adds "_guessed": [ship ids]
                self.points = {int(k): max(1, int(v)) for k, v in raw.items() if k != GUESSED_KEY and isinstance(v, (int, float))}
                self.guessed = {int(x) for x in raw.get(GUESSED_KEY, []) if isinstance(x, (int, float))}
            else:                                   # before: a plain list of marked ships (no amounts, so the levels are only a guess)
                self.points = {int(x): 1 for x in raw if isinstance(x, (int, float))}
                self.guessed = set(self.points)
        except Exception:
            self.points = {}

    def _save(self):
        if not self.path:
            return
        try:
            with open(self.path, "w", encoding="utf-8") as handle:
                data = {str(k): v for k, v in sorted(self.points.items())}
                if self.guessed:
                    data[GUESSED_KEY] = sorted(self.guessed)
                json.dump(data, handle)
        except Exception:
            log.debug("Could not save the notorious ships", exc_info=True)

    def mark(self, ship_id, amount=0):
        if isinstance(ship_id, int):
            add = int(amount) if isinstance(amount, (int, float)) and amount > 0 else 1
            self.points[ship_id] = self.points.get(ship_id, 0) + add
            self._save()

    def clear(self, ship_id, now=None, guess=False):
        """A clean. guess=True when SHE decided it (from credits leaving); False when the player told her, which makes the ship's state certain."""
        if ship_id in self.points:
            self.cleared[ship_id] = (self.points[ship_id], time.time() if now is None else now)
            del self.points[ship_id]
        if isinstance(ship_id, int):
            if guess:
                self.guessed.add(ship_id)
            else:
                self.guessed.discard(ship_id)
        self._save()

    def undo(self, ship_id, now=None, within=1800.0):
        """Put back what the last clean wiped (within half an hour); else mark the ship at level 1. Returns True when it was the old number."""
        now = time.time() if now is None else now
        old = self.cleared.pop(ship_id, None)
        if old is not None and now - old[1] <= within:
            self.points[ship_id] = old[0]
            self.guessed.discard(ship_id)                  # you told her: the wrong guess is put right
            self._save()
            return True
        if ship_id not in self.points and isinstance(ship_id, int):
            self.mark(ship_id, 1)
        return False

    def has(self, ship_id):
        return ship_id in self.points

    def level(self, ship_id):
        return level_for(self.points.get(ship_id, 0))

    def how_sure(self, ship_id):
        """'guess' (she guessed a clean from credits, or the mark is from an old list), 'seen' (she counted the crimes herself) or 'clean' (no mark,
        nothing guessed). Even 'seen' is an estimate: the game never writes notoriety, so decay by waiting is invisible to her."""
        if ship_id in self.guessed:
            return "guess"
        return "seen" if ship_id in self.points else "clean"


def mark_current_ship(state, amount=0):
    """A crime was just confirmed in the ship you are flying (amount: the credits of its bounty and fine, if known)."""
    book = getattr(state, "notoriety", None)
    if book is not None:
        book.mark(getattr(state, "ship_id", None), amount)


def on_foot_crime(entry=None, state=None):
    """True for a crime done on foot (CrimeType onFoot_...) or while Status.json says you are on foot. Those give a bounty or a fine, but the
    ship has no part in them, so they never add to the ship's notoriety (0.96.280: Gav's on-foot murders turned his ship red)."""
    if str((entry or {}).get("CrimeType") or "").lower().startswith("onfoot"):
        return True
    return bool(state is not None and isinstance(getattr(state, "status_flags2", 0), int) and getattr(state, "status_flags2", 0) & 1)


def clear_current_ship(state, guess=False):
    book = getattr(state, "notoriety", None)
    if book is not None:
        book.clear(getattr(state, "ship_id", None), guess=guess)


def how_sure(state):
    """How sure she is about the ship you fly: 'guess', 'seen', 'clean' or 'unknown' (she has no ship number yet)."""
    book = getattr(state, "notoriety", None)
    ship_id = getattr(state, "ship_id", None)
    if book is None or ship_id is None:
        return "unknown"
    return book.how_sure(ship_id)


def undo_clean_current_ship(state):
    book = getattr(state, "notoriety", None)
    if book is not None and getattr(state, "ship_id", None) is not None:
        return book.undo(state.ship_id)
    return False


def ship_level(state):
    """0 (clean) to 5: how notorious the ship you fly is, by her own estimate."""
    book = getattr(state, "notoriety", None)
    ship_id = getattr(state, "ship_id", None)
    if book is not None and ship_id is not None:
        return book.level(ship_id)
    return 1 if getattr(state, "wanted", False) else 0


def ship_is_wanted(state):
    """True while the ship you are flying is notorious. When she does not know which ship it is (no ship number seen yet) she falls back to the
    older 'you are wanted' flag, so nothing is lost."""
    if state is None:
        return False
    book = getattr(state, "notoriety", None)
    ship_id = getattr(state, "ship_id", None)
    if book is not None and ship_id is not None:
        return book.has(ship_id)
    return bool(getattr(state, "wanted", False))


class NotorietyWatch:
    """Looks at the ship you fly whenever something could have changed it (a crime, paying, a ship swap, logging in, undocking) and says so on the
    bus, so her mood, her voice and her hologram follow: NotorietyUp (the same ship got worse), NotorietyDark (you are in a notorious ship: she
    glitches), NotorietyClean (you left for a clean ship: she glitches back), NotorietyDown (this ship got cleaner)."""

    WATCH = ("CommitCrime", "CrimeConfirm", "PayFines", "PayBounties", "CrimeBountyPayoff", "ShipCleaned", "Loadout", "LoadGame",
             "Undocked", "Docked", "ShipyardSwap", "ShipyardNew", "Died")

    def __init__(self, bus, state_provider, enabled=None):
        self.bus = bus
        self.state_provider = state_provider
        self.enabled = enabled or (lambda: True)
        self.ship = None
        self.level = None                 # None = she has not looked yet

    def attach(self):
        for name in self.WATCH:
            self.bus.subscribe(name, self.look)

    def look(self, event=None):
        state = self.state_provider()
        if state is None or getattr(state, "ship_id", None) is None:
            return
        ship, level = state.ship_id, ship_level(state)
        before_ship, before = self.ship, self.level
        self.ship, self.level = ship, level
        name = None
        if before is None:
            name = "NotorietyDark" if level > 0 else None
        elif ship != before_ship:
            name = "NotorietyDark" if level > 0 else ("NotorietyClean" if before > 0 else None)
        elif level > before:
            name = "NotorietyUp" if before > 0 else "NotorietyDark"
        elif level < before:
            name = "NotorietyDown"
        if name and self.enabled():
            self.bus.publish(name, {"level": level, "before": before or 0}, "low")
