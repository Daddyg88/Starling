"""Did you get away with it?  (Law and Disorder, 9 December 2026)

A crime in the new system starts out UNCONFIRMED: the journal's CommitCrime line says "Confirmed": false for it. Nothing is on your record yet. If an
authority ship scans you (or someone reports it) a CrimeConfirm line follows and the fine or bounty is real. If you leave the scene without being
detected or scanned, the game just clears it and writes NOTHING.  So she cannot see the escape itself; she waits instead. When an unconfirmed crime has
gone this long (setting personality.got_away_seconds, 120 by default) with no CrimeConfirm, no new confirmed crime and no death, she decides you got away
with it and publishes "CrimeGotAway". The mood rules (config/mood_rules.json) turn that into relief and a little enjoyment.

If the crime is confirmed late after all, nothing breaks: CrimeConfirm is an ordinary event with its own mood rule."""
import logging
import threading

log = logging.getLogger("starling.crimewatch")

DEFAULT_SECONDS = 120.0
RESET_ON = ("CrimeConfirm", "Died", "PayFines", "PayBounties", "CrimeBountyPayoff")     # these end the wait: no relief to give


class CrimeWatch:
    def __init__(self, bus, settings, timer_factory=threading.Timer):
        self.bus = bus
        self.settings = settings
        self.timer_factory = timer_factory
        self._timer = None
        self._token = 0
        self.pending = 0                      # unconfirmed crimes waiting to be confirmed
        self._stopped = False

    def attach(self):
        self.bus.subscribe("CommitCrime", self.on_crime)
        for name in RESET_ON:
            self.bus.subscribe(name, self.on_reset)

    def seconds(self):
        try:
            return max(5.0, float(self.settings.get("personality.got_away_seconds", DEFAULT_SECONDS) or DEFAULT_SECONDS))
        except (TypeError, ValueError):
            return DEFAULT_SECONDS

    def _cancel(self):
        self._token += 1
        timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()

    def on_crime(self, event):
        data = getattr(event, "data", None) or {}
        if data.get("confirmed", True):
            self._cancel()                    # a real crime: it is on your record, there is nothing to get away from
            self.pending = 0
            return
        self.pending += 1
        self._cancel()                        # every new unconfirmed crime restarts the wait
        token = self._token
        timer = self.timer_factory(self.seconds(), lambda: self._fire(token))
        timer.daemon = True
        self._timer = timer
        timer.start()

    def on_reset(self, event=None):
        self._cancel()
        self.pending = 0

    def _fire(self, token):
        if self._stopped or token != self._token or self.pending <= 0:
            return
        count, self.pending, self._timer = self.pending, 0, None
        log.info("Got away with %d unconfirmed crime(s): nothing confirmed them", count)
        try:
            self.bus.publish("CrimeGotAway", {"count": count}, "low")
        except Exception:
            log.exception("Could not publish CrimeGotAway")

    def stop(self):
        self._stopped = True
        self._cancel()


class ScanWatch:
    """You were scanned for cargo while carrying contraband (0.96.239).

    The journal says "Scanned" with ScanType "Cargo" when an authority ship looks in your hold, but never says what is in it, so she keeps a
    simple note of her own: illegal goods bought at a market (IllegalGoods) mean "probably carrying contraband" until you sell some or die.
    On a cargo scan with that note set she publishes CargoScanTense (silent: a spoken line would use up her speaking gap before the payoff). If no crime shows up within a few seconds (SCAN_SECONDS) she says you passed it (CargoScanPassed). The fitted Manifest Scan Neutraliser
    (item hpt_manifestscanneutraliser, seen in a real journal) makes the pass a bigger win (data "neutraliser": true). She cannot tell whether
    it was switched on, only whether it is fitted. Both are guesses from the journal, not facts the game writes."""

    SCAN_SECONDS = 20.0
    SCAN_TYPES = ("cargo", "manifest")
    END_ON = ("CrimeConfirm", "CommitCrime", "Died", "PayFines", "PayBounties")

    def __init__(self, bus, settings=None, modules_provider=None, timer_factory=threading.Timer):
        self.bus = bus
        self.settings = settings
        self.modules_provider = modules_provider or (lambda: None)
        self.timer_factory = timer_factory
        self.illegal_aboard = False
        self._timer = None
        self._token = 0
        self._stopped = False

    def attach(self):
        self.bus.subscribe("MarketBuy", self.on_buy)
        self.bus.subscribe("MarketSell", self.on_sell)
        self.bus.subscribe("Scanned", self.on_scanned)
        for name in self.END_ON:
            self.bus.subscribe(name, self.on_end)

    def neutraliser_fitted(self):
        try:
            return any("manifestscanneutraliser" in str(m).lower() for m in (self.modules_provider() or []))
        except Exception:
            return False

    def on_buy(self, event):
        data = getattr(event, "data", None) or {}
        if data.get("IllegalGoods"):
            self.illegal_aboard = True

    def on_sell(self, event):
        data = getattr(event, "data", None) or {}
        if data.get("IllegalGoods") or data.get("StolenGoods") or data.get("BlackMarket"):
            self.illegal_aboard = False

    def _cancel(self):
        self._token += 1
        timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()

    def on_end(self, event):
        self._cancel()
        if getattr(event, "name", "") == "Died":
            self.illegal_aboard = False

    def on_scanned(self, event):
        data = getattr(event, "data", None) or {}
        if str(data.get("ScanType", "")).lower() not in self.SCAN_TYPES or not self.illegal_aboard:
            return
        neutraliser = self.neutraliser_fitted()
        self._cancel()
        try:
            self.bus.publish("CargoScanTense", {"neutraliser": neutraliser}, "low")
        except Exception:
            log.exception("Could not publish CargoScanTense")
        token = self._token
        timer = self.timer_factory(self.SCAN_SECONDS, lambda: self._fire(token, neutraliser))
        timer.daemon = True
        self._timer = timer
        timer.start()

    def _fire(self, token, neutraliser):
        if self._stopped or token != self._token:
            return
        self._timer = None
        log.info("Passed a cargo scan with contraband aboard (neutraliser fitted: %s)", neutraliser)
        try:
            self.bus.publish("CargoScanPassed", {"neutraliser": neutraliser}, "low")
        except Exception:
            log.exception("Could not publish CargoScanPassed")

    def stop(self):
        self._stopped = True
        self._cancel()
