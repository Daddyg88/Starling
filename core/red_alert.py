"""RED ALERT: one switch that changes how she behaves and how the screen looks.

While it is on:
  * she stops chatting: no idle chit-chat, no pet names or remarks added to her lines. Safety warnings and the answers to your commands
    are never touched
  * a small RED ALERT at the bottom of the screen (ui/red_alert_overlay.py)
It is NEVER saved: closing her or restarting ends it. It also ends by itself after red_alert.minutes (default 30, 0 = never).
Say "red alert" to start it and "stand down" (or "all clear") to end it.
"""

import re
import time
from core.logger import get_logger
_dbg = get_logger("red_alert")

ON = re.compile(r"\b(?:red alert|battle stations|action stations)\b")
# 0.96.287: "turn off red alert" used to count as ON (the words "red alert" are in it). Every "off" way of saying it is listed here, and OFF is checked first.
OFF = re.compile(r"\b(?:stand down|all clear|stand easy|(?:cancel|end|stop|drop|disable|deactivate|kill) (?:the )?red alert|"
                 r"(?:turn|switch|shut|put|power|take) (?:the )?(?:red alert )?(?:off|down)(?: the)? red alert|"
                 r"(?:turn|switch|shut|put|power|take) red alert (?:off|down)|no more red alert|"
                 r"red alert (?:off|over|cancelled|canceled|ended|finished|clear|down|stop|stopped))\b")


def clean(text):
    text = re.sub(r"[^a-z ]", " ", str(text or "").lower())
    return re.sub(r"\s+", " ", text).strip()


class RedAlert:
    def __init__(self, settings, speech_provider, kokoro_provider, flavour_provider, narrator=None, clock=time.monotonic, combat_mode=None):
        self.settings = settings
        self.speech_provider = speech_provider
        self.kokoro_provider = kokoro_provider
        self.flavour_provider = flavour_provider
        self.narrator = narrator                  # navigation.voice.Narrator: says a line from the voicepack
        self.clock = clock
        self.combat_mode = combat_mode            # () -> switches the HUD to combat mode (a no-op when it already is)
        self.active = False
        self.since = 0.0

    # ---- the switch ----
    def turn_on(self, announce=True):
        if self.active:
            return False
        self.active, self.since = True, self.clock()
        self._apply(True)
        if announce and self.narrator is not None:
            self.narrator.say("RedAlert_On")
        if self.combat_mode is not None and self.settings.get("red_alert.combat_mode", True):
            try:
                self.combat_mode()
            except Exception:
                _dbg.debug("ignored error (line 46)", exc_info=True)
                pass
        return True

    def turn_off(self, announce=True):
        if not self.active:
            return False
        self.active = False
        self._apply(False)
        if announce and self.narrator is not None:
            self.narrator.say("RedAlert_Off")
        return True

    def toggle(self):
        return self.turn_off() if self.active else self.turn_on()

    def _apply(self, on):
        """Hands the changes to the parts that own them. Each part is optional (a part that is not running is skipped)."""
        for provider, name, value in ((self.speech_provider, "alert", on), (self.flavour_provider, "red_alert", on)):
            try:
                target = provider()
                if target is not None:
                    setattr(target, name, value)
            except Exception:
                _dbg.debug("ignored error (line 69)", exc_info=True)
                pass

    # ---- housekeeping, called about once a second ----
    def tick(self):
        if not self.active:
            return
        try:
            minutes = float(self.settings.get("red_alert.minutes", 30) or 0)
        except (TypeError, ValueError):
            minutes = 30.0
        if minutes > 0 and self.clock() - self.since >= minutes * 60.0:
            self.turn_off()
        else:
            self._apply(True)

    # ---- her voice ----
    def try_handle(self, text):
        """The voice helper: returns None when the sentence is not about red alert."""
        said = clean(text)
        if not said:
            return None
        if OFF.search(said):
            return "Standing down." if self.turn_off() else "There is no red alert on."
        if ON.search(said):
            return "Red alert." if self.turn_on() else "Red alert is already on."
        return None
