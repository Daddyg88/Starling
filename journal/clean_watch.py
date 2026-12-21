"""She notices a Record Cleaner herself (0.96.267).

Using a Record Cleaner writes NOTHING to the journal, and Status.json has no notoriety. But it does cost credits, and the credits are in Status.json
(Balance). Every normal purchase (fuel, repairs, ammo, cargo, modules) also writes a journal line within a second or two. So this is the sign she
looks for: you are DOCKED in a ship she thinks is notorious, your credits DROP, and NO journal line appears around it. A silent spend like that is the
Record Cleaner. At a station that lists a Record Cleaner the drop can be small (1,000 credits or more); at any other station it has to be bigger
(5,000 or more) before she believes it. When she decides, she clears the ship, says so, and the usual relief follows (event ShipCleaned). She says
it as a guess ('tell me if I'm wrong'), and 'my ship is not clean' puts the mark back (journal/notoriety.py keeps the old number for half an hour).

What she cannot see: a squadron Crime Decay perk lowering notoriety by waiting, or a cleaner used while she was not running."""
import logging
import re
import threading
import time
from collections import deque

from journal.notoriety import ship_is_wanted

log = logging.getLogger("starling.cleanwatch")

MIN_DROP_AT_CLEANER = 500          # 0.96.277: lowered (a tester's clean was never guessed; the real fee is not known yet)
MIN_DROP_ELSEWHERE = 1_500
# A journal line only explains a spend away when it is a PURCHASE (0.96.277). Before, ANY known line within a few seconds did, so a harmless line (the market
# opening, a loadout, cargo, statistics) could hide a Record Cleaner. Lines she has no event file for never explain anything (the game's own Record Cleaner
# line, if it ever writes one, must not hide itself).
PURCHASE = re.compile(r"^(Buy|Sell|Refuel|Repair|Restock|Pay|Module|Shipyard|MarketBuy|MarketSell|Store|Fetch|Carrier|Crew|NpcCrew|Clear|Engineer|Technology|"
                      r"Mission|CrimeBountyPayoff|FineBounty|MaterialTrade|Transfer|Outfitting|Powerplay|Donate|Rebuy|Contribut|Colonisation|Hire)", re.IGNORECASE)
QUIET_SECONDS = 4.0              # how long she waits for a journal line to explain the spend
PAYOFF = re.compile(r"^(CrimeBountyPayoff|PayBounties|PayFines)", re.IGNORECASE)
PAYOFF_SECONDS = 60.0            # 0.96.280: a big payoff reaches Status.json in several steps, so it explains the credits leaving for this long
BEFORE_SECONDS = 3.0             # a line this long BEFORE the drop also explains it (the game writes lines and Status.json at slightly different times)


def _payoff_total(line):
    """The credits a payoff line paid (bounties and fines of every place in it), or None when it cannot be read."""
    try:
        import json
        data = json.loads(line) if isinstance(line, str) and line.strip() else line
        places = [p for p in (data or {}).get("Jurisdictions") or [] if isinstance(p, dict)]
        total = sum(int(p.get("Bounty") or 0) + int(p.get("Fine") or 0) for p in places)
        if not places:
            total = int((data or {}).get("Amount") or 0)
        return total if total > 0 else None
    except Exception:
        return None


class CleanWatch:
    def __init__(self, state_provider, publish, clock=time.time, timer_factory=threading.Timer, enabled=None):
        self.state_provider = state_provider
        self.publish = publish                       # publish(name, data): onto the bus
        self.clock = clock
        self.timer_factory = timer_factory
        self.enabled = enabled or (lambda: True)
        self._balance = None
        self._lines = deque(maxlen=40)               # when the last PURCHASE-like journal lines arrived
        self._names = deque(maxlen=30)               # (when, name) of EVERY journal line, for the diagnostics note
        self.note = None                             # note(dict): where she writes what she saw (journal/law_notes.py), for the diagnostics zip
        self._payoffs = deque(maxlen=10)             # when a bounty or fine payoff line arrived
        self._pending = None                         # (when, drop, ship_id, cleaner_here)
        self._timer = None

    # ---- feeds ----
    def on_entry(self, entry, silent=False):
        """A journal line that has an event file (kept for the tests; the app feeds on_line)."""
        self.on_line(str((entry or {}).get("event") or ""), "", silent)

    def on_line(self, name, line="", silent=False):
        """Every journal line, known or not (the processor's line listener)."""
        if silent or not name:
            return
        now = self.clock()
        self._names.append((now, name))
        if PAYOFF.match(name):
            self._payoffs.append([now, _payoff_total(line)])     # a payoff explains only what it paid (see _payoff_explains), not every drop near it
        elif PURCHASE.match(name):
            self._lines.append(now)

    def on_status(self, state):
        """After every Status.json read."""
        balance = getattr(state, "balance", None)
        if not isinstance(balance, int):
            return
        before, self._balance = self._balance, balance
        if before is None or balance >= before or self._pending is not None:
            return
        drop = before - balance
        if not (self.enabled() and getattr(state, "docked", False) and ship_is_wanted(state)):
            return
        cleaner = bool(getattr(state, "cleaner_here", False))
        if drop < (MIN_DROP_AT_CLEANER if cleaner else MIN_DROP_ELSEWHERE):
            self._report(drop, cleaner, "too small to be a Record Cleaner")
            return
        self._pending = (self.clock(), drop, getattr(state, "ship_id", None), cleaner)
        try:
            self._timer = self.timer_factory(QUIET_SECONDS + 0.5, self.check)
            self._timer.daemon = True
            self._timer.start()
        except Exception:
            log.debug("Could not start the clean-ship timer", exc_info=True)

    # ---- deciding ----
    def check(self, now=None):
        """Called once the wait is over. Returns True when she decided the ship was cleaned."""
        pending, self._pending = self._pending, None
        if pending is None:
            return False
        when, drop, ship_id, cleaner = pending
        state = self.state_provider()
        if state is None or getattr(state, "ship_id", None) != ship_id or not ship_is_wanted(state):
            return False                               # you left, swapped ship, or it was cleaned another way meanwhile
        if any(when - BEFORE_SECONDS <= t <= when + QUIET_SECONDS for t in self._lines) or self._payoff_explains(when, drop):
            self._report(drop, cleaner, "a purchase line explains it", when)
            return False                               # a journal line explains it: an ordinary purchase
        self._report(drop, cleaner, "no purchase line: she decides it was a Record Cleaner", when)
        from journal.notoriety import clear_current_ship
        clear_current_ship(state, guess=True)             # 0.96.283: her own guess, so she says 'I think' until you confirm
        log.info("Record Cleaner guessed: %d credits left silently while docked in a notorious ship%s", drop, " at a Record Cleaner station" if cleaner else "")
        self.publish("ShipCleaned", {"guessed": True, "Cost": drop})
        self.publish("CleanGuess", {"Cost": drop, "CostText": "{:,}".format(drop)})
        return True

    def _payoff_explains(self, when, drop):
        """A payoff explains credits leaving only up to what it paid. A big payoff reaches the balance in steps (1.05M came as 502,498 and then more), but a LATER, bigger
        drop than what is left of the payoff is something else: a Record Cleaner (0.96.280, a tester's real clean came 12 s after a payoff)."""
        for item in self._payoffs:
            t, total = item
            if not (when - PAYOFF_SECONDS <= t <= when + QUIET_SECONDS):
                continue
            if total is None:
                if t >= when - BEFORE_SECONDS:                   # an amount she could not read: only a payoff right beside the drop explains it
                    return True
                continue
            if drop <= total + 1000:
                item[1] = max(0, total - drop)
                return True
        return False

    def _report(self, drop, cleaner, why, when=None):
        """Every credit drop while docked in a notorious ship goes in the log and in the diagnostics notes, so a missed clean can be explained."""
        when = self.clock() if when is None else when
        near = [name for t, name in self._names if when - 6.0 <= t <= when + QUIET_SECONDS + 1.0]
        log.info("Credits dropped %d while docked in a notorious ship (cleaner here: %s): %s. Journal lines around it: %s", drop, cleaner, why, ", ".join(near) or "none")
        if self.note is not None:
            try:
                self.note({"note": "credits dropped while docked in a notorious ship", "drop": drop, "cleaner_here": cleaner, "decision": why, "lines_around": near})
            except Exception:
                log.debug("Could not write the clean-watch note", exc_info=True)
