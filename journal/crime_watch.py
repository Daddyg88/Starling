"""Did you get away with it?  (Law and Disorder, 9 December 2026)

A crime in the new system starts out UNCONFIRMED: the journal's CommitCrime line says "Confirmed": false for it. Nothing is on your record yet. If an
authority ship scans you (or someone reports it) a CrimeConfirm line follows and the fine or bounty is real. If you leave the scene without being
detected or scanned, the game just clears it and writes NOTHING.  So she cannot see the escape itself; she waits instead. When an unconfirmed crime has
gone this long (setting crime.got_away_seconds, 120 by default) with no CrimeConfirm, no new confirmed crime and no death, she decides you got away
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
            return max(5.0, float(self.settings.get("crime.got_away_seconds", DEFAULT_SECONDS) or DEFAULT_SECONDS))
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
