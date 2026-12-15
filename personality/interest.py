"""Her judgement about what is worth saying.

Until now she spoke about an event whenever the cooldown allowed. Now, for ORDINARY events that keep repeating (never safety warnings, never replies
to you, never the first mention in a while), she decides whether this one is worth saying, from:
  * how interesting that topic has proved to be: each topic (an event name) has a score from 0 to 1, starting at 0.6;
  * how she feels about the theme it belongs to (personality/tastes.py): she says more about what she loves;
  * how much she has already said about it lately.
She learns from you: a thank you or a compliment within 30 seconds of a line makes the topics she just spoke about a little more interesting;
"be quiet" within a minute of one makes them less so. The score settles back toward 0.6 over a few days, and the chance of speaking never drops
below 30%, so she never goes silent about something for good. A first mention (nothing said about it in the last 15 minutes) is always spoken.
Saved in data/interest.json; nothing leaves the PC."""
import json
import time
from collections import deque

from core import paths
from core.logger import get_logger

log = get_logger("interest")

START = 0.6
FLOOR = 0.3                  # she always speaks at least this often about a repeating topic
NOVELTY_SECONDS = 900.0      # nothing said about it for this long = it is new again: always spoken
TASTE_WEIGHT = 0.15          # how far a love or a dislike of the theme moves the score
CROWDING = 0.92              # each mention in the window beyond the second multiplies the chance by this
PRAISE_WINDOW = 30.0
QUIET_WINDOW = 60.0
PRAISE_STEP = 0.06
QUIET_STEP = 0.10
SETTLE_PER_DAY = 0.2
SAVE_EVERY = 60.0
KEEP = 400                   # topics remembered


def load_judged(path=None):
    """The event names she may be selective about (config/interest.json)."""
    path = path or (paths.CONFIG_DIR / "interest.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return frozenset(str(n) for n in (json.load(handle).get("judge") or []))
    except (OSError, ValueError, AttributeError):
        log.error("Could not read interest.json: she speaks about everything as before")
        return frozenset()


class Interest:
    def __init__(self, tastes=None, save_path=None, clock=time.monotonic, wall=time.time, rng=None, persist=True, category_of=None, judged=None):
        self.tastes = tastes
        self.save_path = save_path or (paths.DATA_DIR / "interest.json")
        self.clock, self.wall = clock, wall
        self.rng = rng
        self.persist = persist
        self.judged = load_judged() if judged is None else frozenset(judged)
        self.category_of = category_of          # (event name, data) -> dashboard tab name or None
        self.scores = {}                        # topic -> score 0..1
        self._spoken = deque(maxlen=60)         # (time, topic) of lines she has said
        self._recent = {}                       # topic -> deque of the times she spoke about it
        self._credited = set()
        self._last_save = 0.0
        self._dirty = False
        self._load()

    # ---- deciding ----
    def score(self, topic):
        return float(self.scores.get(topic, START))

    def chance(self, event, now=None):
        """The chance (0..1) that she speaks about this event now."""
        now = self.clock() if now is None else now
        topic = event.name
        times = self._recent.get(topic)
        if not times or now - times[-1] >= NOVELTY_SECONDS:
            return 1.0
        score = self.score(topic)
        if self.tastes is not None and self.category_of is not None:
            theme = self.tastes.theme_of_tab(self.category_of(event.name, event.data or {}))
            if theme is not None:
                score += TASTE_WEIGHT * self.tastes.taste(theme)
        score = max(0.0, min(1.0, score))
        recent = sum(1 for t in times if now - t < NOVELTY_SECONDS)
        crowd = CROWDING ** max(0, recent - 2)
        return max(FLOOR, min(1.0, (FLOOR + (1.0 - FLOOR) * score) * crowd))

    def should_say(self, event, now=None):
        """True when she should speak about this event. Safety warnings and replies are never asked."""
        if getattr(event, "priority", "") == "critical" or self.rng is None or event.name not in self.judged:
            return True
        chance = self.chance(event, now)
        if chance >= 1.0 or self.rng.random() < chance:
            return True
        log.debug("She decided %s was not worth saying again (chance %.2f)", event.name, chance)
        return False

    def spoke(self, event, now=None):
        """She has just said a line about this event."""
        now = self.clock() if now is None else now
        self._recent.setdefault(event.name, deque(maxlen=12)).append(now)
        self._spoken.append((now, event.name))
        self._credited.discard(event.name)

    # ---- learning from you ----
    def _nudge(self, window, step, now, why):
        now = self.clock() if now is None else now
        topics = {}
        for when, topic in self._spoken:
            if now - when <= window:
                topics[topic] = True
        for topic in topics:
            before = self.score(topic)
            after = max(0.05, min(1.0, before + step))
            if after != before:
                self.scores[topic] = after
                self._dirty = True
                log.info("%s: she finds %s %s (%.2f -> %.2f)", why, topic, "more interesting" if step > 0 else "less interesting", before, after)
        if topics and self._dirty and self.wall() - self._last_save >= SAVE_EVERY:
            self.save()
        return list(topics)

    def praised(self, now=None):
        """You said thank you or paid a compliment: what she just said was welcome."""
        return self._nudge(PRAISE_WINDOW, PRAISE_STEP, now, "You were pleased")

    def silenced(self, now=None):
        """You told her to be quiet: what she just said was not wanted."""
        return self._nudge(QUIET_WINDOW, -QUIET_STEP, now, "You asked for quiet")

    # ---- saving ----
    def _load(self):
        if not self.persist:
            return
        try:
            with open(self.save_path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            self.scores = {str(k): max(0.05, min(1.0, float(v))) for k, v in (data.get("scores") or {}).items()}
            then = float(data.get("saved_at", 0) or 0)
            days = max(0.0, (self.wall() - then) / 86400.0) if then else 0.0
            if days > 0:
                share = 1.0 - (1.0 - SETTLE_PER_DAY) ** min(days, 30.0)
                self.scores = {k: v + (START - v) * share for k, v in self.scores.items()}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError, TypeError):
            log.exception("Could not read what she finds interesting; starting fresh")

    def save(self):
        self._last_save = self.wall()
        if not self.persist:
            return
        try:
            keep = sorted(self.scores.items(), key=lambda item: abs(item[1] - START), reverse=True)[:KEEP]
            self.save_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.save_path.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump({"scores": {k: round(v, 3) for k, v in keep}, "saved_at": self.wall()}, handle, indent=1)
            tmp.replace(self.save_path)
            self._dirty = False
        except OSError:
            log.exception("Could not save what she finds interesting")
