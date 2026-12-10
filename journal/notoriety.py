"""Which of your ships are notorious.

Law and Disorder (9 December 2026) put notoriety on the SHIP, not on you: every confirmed crime adds to the ship it was done in, and a clean ship
has none. (Bounties and fines still belong to you.) The journal does not list a ship's notoriety, so she keeps her own note: a ship is marked
when a crime is committed in it, and the mark goes when you pay off a bounty or fine in it. The marks are saved (data/notorious_ships.json) so a
restart does not forget them. Her hourly 'being wanted' mood drain only runs while you fly a marked ship."""
import json
import logging

log = logging.getLogger("starling.notoriety")


class NotoriousShips:
    def __init__(self, path=None):
        self.path = path
        self.ships = set()
        self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                self.ships = {int(x) for x in json.load(handle) if isinstance(x, (int, float))}
        except Exception:
            self.ships = set()

    def _save(self):
        if not self.path:
            return
        try:
            with open(self.path, "w", encoding="utf-8") as handle:
                json.dump(sorted(self.ships), handle)
        except Exception:
            log.debug("Could not save the notorious ships", exc_info=True)

    def mark(self, ship_id):
        if isinstance(ship_id, int) and ship_id not in self.ships:
            self.ships.add(ship_id)
            self._save()

    def clear(self, ship_id):
        if ship_id in self.ships:
            self.ships.discard(ship_id)
            self._save()

    def has(self, ship_id):
        return ship_id in self.ships


def mark_current_ship(state):
    """A crime was just committed in the ship you are flying."""
    book = getattr(state, "notoriety", None)
    if book is not None:
        book.mark(getattr(state, "ship_id", None))


def clear_current_ship(state):
    book = getattr(state, "notoriety", None)
    if book is not None:
        book.clear(getattr(state, "ship_id", None))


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
