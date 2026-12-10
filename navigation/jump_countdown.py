"""The jump countdown: "Four. Three. Two. One." and then the ending ("Engage.").

How the game does it (measured in a real journal, 23 hyperspace jumps and 6 supercruise charges): you press the button and the drive charges
(she says her usual charging line then); when the charge is done the journal writes StartJump, and the ship really leaves exactly 5 seconds
later (the FSDJump tunnel starts 5 s after StartJump for hyperspace, and SupercruiseEntry comes 5 s after StartJump for supercruise, every time).
So StartJump is the START of a 5 second countdown.

She says it as ONE line with beats ("Four.||Three.||Two.||One.||Engage."). The voice (tts/kokoro_tts.py, PAUSE_MARK) starts each part 0.95 s after
the one before, so the numbers cannot drift. (0.96.221 queued each number as its own line: every one took about 1.5 s to say, so they ran late.)"""
import logging

log = logging.getLogger("starling.jumpcount")

NUMBER_WORDS = ("Four.", "Three.", "Two.", "One.")
MAX_AGE = 2.0                       # a countdown that could not start within this many seconds of StartJump is not said at all: late is worse than silent


class JumpCountdown:
    def __init__(self, bus, speech_provider, dialogue, settings):
        self.bus = bus
        self.speech_provider = speech_provider
        self.dialogue = dialogue
        self.settings = settings
        self._stopped = False

    def attach(self):
        self.bus.subscribe("StartJump", self.on_start)

    def stop(self):
        self._stopped = True

    def on_start(self, event=None):
        if self._stopped:
            return
        kind = str((getattr(event, "data", None) or {}).get("JumpType") or "")
        if kind not in ("Hyperspace", "Supercruise"):
            return
        speech = self.speech_provider()
        if speech is None or not self.settings.get("speech.enabled", True):
            return
        key = "Jump_Engage" if kind == "Hyperspace" else "Jump_Engage_Supercruise"
        speech.say(text=self.line(key), priority="normal", event_name="jump_countdown", max_age=MAX_AGE)

    def line(self, key):
        """'Four.||Three.||Two.||One.||<ending>' (each || is one beat). The ending comes from her varied lines."""
        ending = "Engage."
        try:
            dialogue = self.dialogue() if callable(self.dialogue) else self.dialogue
            picked = dialogue.pick(key, "", False, False) if dialogue is not None else None
            if picked is not None and picked.text:
                ending = picked.text.strip()
        except Exception:
            pass
        return "||".join(NUMBER_WORDS + (ending,))
