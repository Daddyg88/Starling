"""The jump countdown: you press the jump button, she says the drive is charging, then counts "Four. Three. Two. One." one number a second so that
the "One" lands just as the jump starts, and the jump itself (StartJump) gets the ending ("Engage.").

The game does not say how long the charge will take, so she learns it from your own jumps: the time from the drive starting to charge
(the ship's status, which changes the moment you press the button) to the journal's StartJump. It is saved in data/jump_charge.json, one
figure for hyperspace and one for supercruise, and moves a little with every jump (a different ship or drive just works after a jump or two)."""
import json
import logging
import threading
import time

log = logging.getLogger("starling.jumpcount")

START_DEFAULT = {"Hyperspace": 14.3, "Supercruise": 5.0}     # seconds from the button to the jump, until she has learned yours
SHORTEST, LONGEST = 2.0, 40.0                                # a measured charge outside this is a cancelled charge, not a real one
HOW_MANY = 4                                                 # "Four. Three. Two. One."
CHARGING_FLAG = 1 << 17
WORDS = {1: "One.", 2: "Two.", 3: "Three.", 4: "Four.", 5: "Five."}
LATE = 0.8                                                   # a number later than this many seconds is skipped: late is worse than silent


class JumpCountdown:
    def __init__(self, bus, speech_provider, dialogue, settings, state_provider, store_file=None, clock=time.monotonic, sleep=time.sleep, spawn=None):
        self.bus = bus
        self.speech_provider = speech_provider
        self.dialogue = dialogue
        self.settings = settings
        self.state_provider = state_provider
        self.store_file = store_file
        self.clock = clock
        self.sleep = sleep
        self.spawn = spawn or self._thread
        self.learned = self._load()
        self._run = 0                # a new charge cancels the countdown of the one before
        self._started = None         # when the drive started charging
        self._kind = None
        self._stopped = False

    def attach(self):
        self.bus.subscribe("FsdCharging", self.on_charging)
        self.bus.subscribe("StartJump", self.on_start)

    def stop(self):
        self._stopped = True
        self._run += 1

    # ---- what she knows ----
    def charge_seconds(self, kind):
        return float(self.learned.get(kind) or START_DEFAULT.get(kind, START_DEFAULT["Hyperspace"]))

    def _load(self):
        try:
            with open(self.store_file, encoding="utf-8") as handle:
                data = json.load(handle)
            return {k: float(v) for k, v in data.items() if k in START_DEFAULT and SHORTEST <= float(v) <= LONGEST}
        except Exception:
            return {}

    def _save(self):
        if not self.store_file:
            return
        try:
            with open(self.store_file, "w", encoding="utf-8") as handle:
                json.dump(self.learned, handle)
        except Exception:
            log.debug("Could not save the charge times", exc_info=True)

    def kind_now(self):
        """A jump from supercruise, or with a system picked as the target, is a hyperspace jump; otherwise the button charges supercruise."""
        state = self.state_provider()
        if getattr(state, "in_supercruise", False) or getattr(state, "fsd_target", None):
            return "Hyperspace"
        return "Supercruise"

    # ---- the two events ----
    def on_charging(self, _event=None):
        if self._stopped:
            return
        self._run += 1
        run = self._run
        self._started = self.clock()
        self._kind = self.kind_now()
        expected = self.charge_seconds(self._kind)
        self.spawn(lambda: self._count(run, self._started, expected))

    def on_start(self, event=None):
        """The jump has started: that is the end of the charge. Learn how long it took."""
        self._run += 1                                   # nothing more to count
        if self._started is None:
            return
        elapsed = self.clock() - self._started
        self._started = None
        kind = str((getattr(event, "data", None) or {}).get("JumpType") or "")
        if kind in START_DEFAULT and SHORTEST <= elapsed <= LONGEST:
            old = self.learned.get(kind)
            self.learned[kind] = round(elapsed if old is None else 0.6 * old + 0.4 * elapsed, 2)
            log.info("%s charge took %.1f s (she now expects %.1f s)", kind, elapsed, self.learned[kind])
            self._save()

    # ---- the counting ----
    def _live(self, run):
        if self._stopped or run != self._run:
            return False
        state = self.state_provider()
        if getattr(state, "status_seen", False) and not (int(getattr(state, "status_flags", 0) or 0) & CHARGING_FLAG):
            return False                                 # you cancelled the charge
        return True

    def _count(self, run, started, expected):
        how_many = min(HOW_MANY, int(expected - 2))
        if how_many < 2:
            return                                       # too short a charge to fit a countdown
        for number in range(how_many, 0, -1):
            wait = started + expected - number - self.clock()
            if wait < -LATE:
                continue                                 # too late for this one
            if wait > 0:
                self.sleep(wait)
            if not self._live(run):
                return
            self._say(number)

    def _say(self, number):
        speech = self.speech_provider()
        if speech is None or not self.settings.get("speech.enabled", True):
            return
        text = WORDS[number]
        try:
            dialogue = self.dialogue() if callable(self.dialogue) else self.dialogue
            line = dialogue.pick("Jump_Tick_%d" % number, "", False, False) if dialogue is not None else None
            text = line.text if line is not None and line.text else text
        except Exception:
            pass
        speech.say(text=text, priority="normal", event_name="jump_countdown", max_age=1.5)

    @staticmethod
    def _thread(work):
        threading.Thread(target=work, name="jump-countdown", daemon=True).start()
