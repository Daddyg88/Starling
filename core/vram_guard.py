"""The memory guardian: when the graphics card's memory runs low, her AI chat steps back so the game keeps the room.

Why: with Elite, OBS and Starling all on an 8 GB card the memory sits at 7.3 to 8 GB. When it is full, Windows spills the game's textures
into ordinary memory and the game (and her listening) stutters. Her chat model holds about 1.6 GB of the card, so it is the one thing she can give back.

How it works (it is fed one reading every 30 seconds by core/gpu_watch.py):
  * level 0 = normal (the share of the model the 'Graphics card limit' says goes on the card),
  * level 1 = half of that share, level 2 = the chat engine on the processor (no card memory at all);
  * free memory under LOW_FREE_MB for 2 readings in a row (about 60 s) = one level down (the chat engine restarts, 3 to 5 s, and the next
    answer may use her normal lines meanwhile);
  * when there is room again (what that step gave back PLUS a safety margin) for 10 readings (about 5 min), and enough time has passed, one level up;
  * if it keeps going down and up, the waiting time before going up doubles (up to 2 hours), so she never flaps about;
  * it never restarts the engine in the middle of an answer: it waits for the next reading.
Nothing leaves the PC. With no NVIDIA card, or the chat not on the card, it does nothing."""
import time

from core.logger import get_logger

log = get_logger("vram_guard")

LOW_FREE_MB = 900            # less free than this is "tight" (was 500: at a station the game needs room for its hangar scene BEFORE it is nearly full)
LOW_READINGS = 2             # ...for this many readings in a row (about 60 s)
CHANGE_COOLDOWN = 180.0      # seconds after any change before the next one
RESTORE_MARGIN_MB = 700      # to go back up there must be this much free ON TOP of what that step gave back
RESTORE_READINGS = 10        # ...for this many readings in a row
RESTORE_WAIT = 900.0         # and this many seconds since the step down (doubles when she flaps)
RESTORE_WAIT_MAX = 7200.0
FLAP_WINDOW = 1800.0         # stepping down again within this long of a step up counts as flapping
MEASURE_AFTER = 45.0         # seconds after a step down to measure how much memory it really gave back
DEFAULT_GIVEN_MB = 800       # used when it could not be measured
MAX_GIVEN_MB = 2000          # the chat model cannot have given back more than this: a bigger drop means the game closed, not that her step did it
MAX_LEVEL = 2


class VramGuard:
    def __init__(self, apply, busy=lambda: False, enabled=lambda: True, possible=lambda: True, clock=time.monotonic):
        self.apply = apply                  # apply(level) -> True when the change was made
        self.busy = busy                    # True while the chat is in the middle of an answer
        self.enabled = enabled
        self.possible = possible            # True when her chat could be on the card at all
        self.clock = clock
        self.level = 0
        self._low = 0
        self._room = 0
        self._changed = -CHANGE_COOLDOWN
        self._given = []                    # per level stepped down: the MB it gave back (None until measured)
        self._measure = None                # (when, used MB before the step)
        self._restored_at = None
        self.restore_wait = RESTORE_WAIT

    def feed(self, used_mb, total_mb):
        """One reading of the card's memory (MB). May change the chat engine's level."""
        if not self.enabled() or not self.possible():
            self._low = self._room = 0
            return
        now = self.clock()
        free = total_mb - used_mb
        if self._measure is not None and now >= self._measure[0]:
            before = self._measure[1]
            self._measure = None
            if self._given:
                self._given[-1] = min(MAX_GIVEN_MB, max(0, before - used_mb))
                log.info("Stepping back her AI chat gave the card %d MB back (now %d MB free).", self._given[-1], free)
        self._low = self._low + 1 if free < LOW_FREE_MB else 0
        need = max(self._given[-1] if self._given and self._given[-1] is not None else DEFAULT_GIVEN_MB, 300) + RESTORE_MARGIN_MB if self.level > 0 else 0
        self._room = self._room + 1 if (self.level > 0 and free >= need) else 0
        calm = now - self._changed >= CHANGE_COOLDOWN
        if self._low >= LOW_READINGS and self.level < MAX_LEVEL and calm:
            self._step_down(used_mb, free, now)
        elif self.level > 0 and self._room >= RESTORE_READINGS and calm and now - self._changed >= self.restore_wait:
            self._step_up(free, now)

    def _step_down(self, used_mb, free, now):
        if self.busy():
            return                                              # in the middle of an answer: the next reading tries again
        target = self.level + 1
        if self._restored_at is not None and now - self._restored_at < FLAP_WINDOW:
            self.restore_wait = min(self.restore_wait * 2, RESTORE_WAIT_MAX)        # she went back up too soon last time: wait longer next time
        elif self._restored_at is not None:
            self.restore_wait = RESTORE_WAIT
        log.info("The graphics card has only %d MB free (for about %d s): her AI chat steps back to level %d (%s) to leave the room to the game.",
                 free, int(LOW_READINGS * 30), target, self.describe(target))
        if self._do(target):
            self._given.append(None)
            self._measure = (now + MEASURE_AFTER, used_mb)

    def _step_up(self, free, now):
        if self.busy():
            return
        target = self.level - 1
        log.info("The graphics card has %d MB free again: her AI chat goes back to level %d (%s).", free, target, self.describe(target))
        if self._do(target):
            if self._given:
                self._given.pop()
            self._restored_at = now

    def _do(self, target):
        try:
            done = self.apply(target)
        except Exception:
            log.exception("The memory guardian could not change her AI chat")
            done = False
        if done:
            self.level = target
            self._changed = self.clock()
            self._low = self._room = 0
        return bool(done)

    @staticmethod
    def describe(level):
        return {0: "the normal share on the card", 1: "half of that on the card", 2: "on the processor"}.get(level, "?")
