"""The jump countdown: "Four. Three. Two. One." and then the ending ("Engage.").

How the game does it (measured in a real journal, 23 hyperspace jumps and 6 supercruise charges): you press the button and the drive charges
(she says her usual charging line then); when the charge is done the journal writes StartJump, and the ship really leaves exactly 5 seconds
later (the FSDJump tunnel starts 5 s after StartJump for hyperspace, and SupercruiseEntry comes 5 s after StartJump for supercruise, every time).
So StartJump is the START of a 5 second countdown.

She says it as ONE line with beats ("Four.||Three.||Two.||One.||Engage."). The voice (tts/kokoro_tts.py, PAUSE_MARK) starts each part 0.95 s after
the one before, so the numbers cannot drift. (0.96.221 queued each number as its own line: every one took about 1.5 s to say, so they ran late.)"""
import logging
import threading
import time

log = logging.getLogger("starling.jumpcount")

NUMBER_WORDS = ("Four.", "Three.", "Two.", "One.")
WATCH_SECONDS = 25.0                # while the drive charges (about 14 s) the journal is read ten times a second, so StartJump is seen at once
LORE_EVERY = 3                      # a fact on every 3rd hyperspace jump, not every one (setting speech.witch_space_lore_every; 1 = every jump)
LORE_DELAY = 8.0                    # seconds after StartJump: the count and its ending are done, the ship is in the tunnel (it lasts to about +18 s)
LORE_MAX_AGE = 2.5
MAX_AGE = 2.0                       # a countdown that could not start within this many seconds of StartJump is not said at all: late is worse than silent


class JumpCountdown:
    def __init__(self, bus, speech_provider, dialogue, settings, monitor_provider=None, timer_factory=threading.Timer):
        self.bus = bus
        self.timer_factory = timer_factory
        self._lore_timer = None
        self._lore_token = 0
        self._hyperspace_jumps = 0
        self.monitor_provider = monitor_provider
        self.speech_provider = speech_provider
        self.dialogue = dialogue
        self.settings = settings
        self._stopped = False

    def attach(self):
        self.bus.subscribe("StartJump", self.on_start)
        self.bus.subscribe("FsdCharging", self.on_charging)
        self.bus.subscribe("FSDJump", self.on_arrival)

    def _cancel_lore(self):
        self._lore_token += 1
        timer, self._lore_timer = self._lore_timer, None
        if timer is not None:
            timer.cancel()

    def on_arrival(self, event=None):
        self._cancel_lore()                                 # we are out of the tunnel: no more lore

    def _lore(self, token):
        """One short fact or bit of lore while the ship is in witch space (Witch_Space_Lore in voicepacks/default/jumps.json)."""
        if self._stopped or token != self._lore_token or not self.settings.get("speech.witch_space_lore", True):
            return
        speech = self.speech_provider()
        if speech is None or not self.settings.get("speech.enabled", True):
            return
        try:
            dialogue = self.dialogue() if callable(self.dialogue) else self.dialogue
            picked = dialogue.pick("Witch_Space_Lore", "", False, False) if dialogue is not None else None
        except Exception:
            return
        if picked is not None and picked.text:
            speech.say(text=picked.text, priority="normal", event_name="witch_lore", max_age=LORE_MAX_AGE)

    def _look_fast(self, seconds):
        """The journal is normally read once a second, which made her start the count up to a second late. Read it ten times a second while charging."""
        try:
            monitor = self.monitor_provider() if self.monitor_provider else None
            if monitor is not None:
                monitor.look_fast(seconds)
        except Exception:
            log.exception("Could not speed up the journal reading")

    def on_charging(self, event=None):
        if not self._stopped:
            self._look_fast(WATCH_SECONDS)

    def stop(self):
        self._stopped = True
        self._cancel_lore()

    def on_start(self, event=None):
        if self._stopped:
            return
        self._look_fast(0)                                  # back to the cheap one-second reading
        kind = str((getattr(event, "data", None) or {}).get("JumpType") or "")
        if kind not in ("Hyperspace", "Supercruise"):
            return
        speech = self.speech_provider()
        if speech is None or not self.settings.get("speech.enabled", True):
            return
        key = "Jump_Engage" if kind == "Hyperspace" else "Jump_Engage_Supercruise"
        stamp = getattr(event, "timestamp", None)
        if stamp:
            log.info("Countdown starts %.2f s after StartJump reached her", max(0.0, time.time() - stamp))     # for the next tester zip
        speech.say(text=self.line(key), priority="normal", event_name="jump_countdown", max_age=MAX_AGE)
        self._cancel_lore()
        if kind == "Hyperspace":
            self._hyperspace_jumps += 1
            try:
                every = max(1, int(self.settings.get("speech.witch_space_lore_every", LORE_EVERY)))
            except (TypeError, ValueError):
                every = LORE_EVERY
            if self._hyperspace_jumps % every:
                return
            token = self._lore_token
            self._lore_timer = self.timer_factory(LORE_DELAY, self._lore, args=(token,))
            self._lore_timer.daemon = True
            self._lore_timer.start()

    def line(self, key):
        """'Four.||Three.||Two.||One.||<ending>' (each || is one beat). The ending comes from her varied lines."""
        ending = "Engage."
        try:
            dialogue = self.dialogue() if callable(self.dialogue) else self.dialogue
            picked = dialogue.pick(key, "", False, False) if dialogue is not None else None
            if picked is not None and picked.text:
                ending = picked.text.strip()
        except Exception:
            log.debug("ignored error (%s line 120)", __name__, exc_info=True)
            pass
        return "||".join(NUMBER_WORDS + (ending,))
