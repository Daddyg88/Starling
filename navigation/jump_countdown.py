"""The jump countdown: "Four. Three. Two. One." and then the ending ("Engage.").

How the game does it (measured in a real journal, 23 hyperspace jumps and 6 supercruise charges): you press the button and the drive charges
(she says her usual charging line then); when the charge is done the journal writes StartJump, and the ship really leaves exactly 5 seconds
later (the FSDJump tunnel starts 5 s after StartJump for hyperspace, and SupercruiseEntry comes 5 s after StartJump for supercruise, every time).
So StartJump is the START of a 5 second countdown, and she counts it in step: Four now, Three a second later, Two, One, then the ending as the ship goes."""
import logging
import threading
import time

log = logging.getLogger("starling.jumpcount")

NUMBERS = ((4, 0.0), (3, 1.0), (2, 2.0), (1, 3.0))      # (number, seconds after StartJump)
ENDING_AT = 4.0                                         # the ending ("Engage.") is spoken this long after StartJump: the jump is at 5.0
WORDS = {1: "One.", 2: "Two.", 3: "Three.", 4: "Four."}
LATE = 0.8                                              # a number later than this many seconds is skipped: late is worse than silent


class JumpCountdown:
    def __init__(self, bus, speech_provider, dialogue, settings, clock=time.monotonic, sleep=time.sleep, spawn=None):
        self.bus = bus
        self.speech_provider = speech_provider
        self.dialogue = dialogue
        self.settings = settings
        self.clock = clock
        self.sleep = sleep
        self.spawn = spawn or self._thread
        self._run = 0                # a new jump cancels the countdown of the one before
        self._stopped = False

    def attach(self):
        self.bus.subscribe("StartJump", self.on_start)

    def stop(self):
        self._stopped = True
        self._run += 1

    def on_start(self, event=None):
        if self._stopped:
            return
        kind = str((getattr(event, "data", None) or {}).get("JumpType") or "")
        if kind not in ("Hyperspace", "Supercruise"):
            return
        self._run += 1
        run, started = self._run, self.clock()
        self.spawn(lambda: self._count(run, started, kind))

    def _count(self, run, started, kind):
        steps = [(offset, number) for number, offset in NUMBERS] + [(ENDING_AT, 0)]
        for offset, number in steps:
            wait = started + offset - self.clock()
            if wait < -LATE:
                continue                                 # too late for this one
            if wait > 0:
                self.sleep(wait)
            if self._stopped or run != self._run:
                return                                   # another jump started, or she is closing
            if number:
                self._say("Jump_Tick_%d" % number, WORDS[number], "jump_countdown")
            else:
                self._say("Jump_Engage" if kind == "Hyperspace" else "Jump_Engage_Supercruise", "Engage.", "jump_countdown")

    def _say(self, key, fallback, event_name):
        speech = self.speech_provider()
        if speech is None or not self.settings.get("speech.enabled", True):
            return
        text = fallback
        try:
            dialogue = self.dialogue() if callable(self.dialogue) else self.dialogue
            line = dialogue.pick(key, "", False, False) if dialogue is not None else None
            text = line.text if line is not None and line.text else fallback
        except Exception:
            pass
        speech.say(text=text, priority="normal", event_name=event_name, max_age=1.5)

    @staticmethod
    def _thread(work):
        threading.Thread(target=work, name="jump-countdown", daemon=True).start()
