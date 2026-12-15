"""Her tastes: what she enjoys and what she does not, and how that colours her mood.

Seven themes (exploring, mining, fighting, helping, a bit of mischief, trading, your company; config/tastes.json) each have a taste from -1 (hates
it) to +1 (loves it), starting from the 'seed' in that file. The taste changes how much a mood rule counts (personality/mood_engine.py):
  * good news in a theme she loves counts up to 50% more; in one she dislikes, up to 50% less;
  * bad news in a theme she feels strongly about (love OR hate) stings up to 50% more.
It also drifts a little with what happens: a good thing in a theme nudges her taste up, a bad one nudges it down, never more than 0.4 away from the
seed and never more than 0.03 an hour, and it settles back toward the seed over a few days. It is saved in data/tastes.json (small, yours, never sent anywhere).
She can say WHY she is in a mood and what she likes (personality/brain.py)."""
import json
from collections import deque
import time

from core import paths
from core.logger import get_logger

log = get_logger("tastes")

STRENGTH = 0.5               # how far a taste can move a mood rule: 1 +- STRENGTH
DRIFT_UP = 0.004             # per good event in a theme
DRIFT_DOWN = 0.002           # per bad event in a theme
MAX_DRIFT = 0.4              # farthest from the seed
MAX_PER_HOUR = 0.03          # farthest it may move in one hour
SETTLE_PER_DAY = 0.15        # the share of the way back to the seed per day
SAVE_EVERY = 60.0
STRONG = 0.25                # a taste this far from 0 counts as a like or a dislike when she talks about it


def load_themes(path=None):
    path = path or (paths.CONFIG_DIR / "tastes.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError) as error:
        log.error("Could not read tastes.json (%s): she has no tastes", error)
        return {}
    themes = {}
    for name, item in (raw.get("themes") or {}).items():
        if not isinstance(item, dict):
            continue
        try:
            themes[name] = {"seed": max(-1.0, min(1.0, float(item.get("seed", 0.0)))), "name": str(item.get("name", name)),
                            "enjoy": str(item.get("enjoy", "")), "avoid": str(item.get("avoid", "")),
                            "categories": [str(c) for c in item.get("categories", [])], "tabs": [str(t) for t in item.get("tabs", [])]}
        except (TypeError, ValueError):
            continue
    return themes


class Tastes:
    def __init__(self, save_path=None, themes=None, clock=time.time, persist=True):
        self.themes = themes if themes is not None else load_themes()
        self.save_path = save_path or (paths.DATA_DIR / "tastes.json")
        self.clock = clock
        self.persist = persist
        self.values = {name: item["seed"] for name, item in self.themes.items()}
        self._moved = {}                      # theme -> [(time, amount)] in the last hour
        self._last_save = 0.0
        self._dirty = False
        self._said_step = {}                  # theme -> the last tenth she announced in the log
        self._seen = deque(maxlen=80)         # (time, theme) of her recent mood-moving events, not saved
        self._load()
        self._by_category = {c: name for name, item in self.themes.items() for c in item["categories"]}
        self._by_tab = {t: name for name, item in self.themes.items() for t in item["tabs"]}

    # ---- reading ----
    def theme_of(self, category):
        return self._by_category.get(category)

    def theme_of_tab(self, tab):
        return self._by_tab.get(tab)

    def dominant(self, window=1800.0, minimum=6, now=None):
        """The theme that most of her recent mood-moving events were about: (theme, share) or None. Needs at least `minimum` events in `window` seconds."""
        now = self.clock() if now is None else now
        recent = [theme for when, theme in self._seen if now - when <= window]
        if len(recent) < minimum:
            return None
        theme = max(set(recent), key=recent.count)
        return theme, recent.count(theme) / len(recent)

    def taste(self, theme):
        return float(self.values.get(theme, 0.0))

    def factor(self, category, delta):
        """How much a mood rule in this category should count now: 1.0 when she has no feeling about it."""
        theme = self._by_category.get(category)
        if theme is None or not delta:
            return 1.0, None
        t = self.taste(theme)
        return (1.0 + STRENGTH * t) if delta > 0 else (1.0 + STRENGTH * abs(t)), theme

    def name(self, theme):
        return self.themes.get(theme, {}).get("name", theme or "")

    def ranked(self):
        """[(theme, taste)] from most loved to most disliked."""
        return sorted(((name, self.taste(name)) for name in self.themes), key=lambda item: item[1], reverse=True)

    def likes(self):
        return [name for name, t in self.ranked() if t >= STRONG]

    def dislikes(self):
        return [name for name, t in reversed(self.ranked()) if t <= -STRONG]

    def describe(self):
        return ", ".join("%s %+.2f" % (name, t) for name, t in self.ranked())

    # ---- learning ----
    def note(self, category, applied, now=None):
        """A mood rule in this category just moved her mood by `applied`: nudge the taste."""
        theme = self._by_category.get(category)
        if theme is None or not applied:
            return
        now = self.clock() if now is None else now
        self._seen.append((now, theme))                      # what she has been doing lately (dominant() below)
        seed = self.themes[theme]["seed"]
        step = DRIFT_UP if applied > 0 else -DRIFT_DOWN
        moves = [(t, a) for t, a in self._moved.get(theme, []) if now - t < 3600.0]
        if abs(sum(a for _t, a in moves)) + abs(step) > MAX_PER_HOUR:
            self._moved[theme] = moves
            return
        new = max(seed - MAX_DRIFT, min(seed + MAX_DRIFT, self.values[theme] + step))
        new = max(-1.0, min(1.0, new))
        if new == self.values[theme]:
            return
        moves.append((now, new - self.values[theme]))
        self._moved[theme] = moves
        self.values[theme] = new
        self._dirty = True
        tenth = int(round(new * 10))
        if self._said_step.get(theme, int(round(seed * 10))) != tenth:
            self._said_step[theme] = tenth
            log.info("Her taste for %s is now %+.2f (it started at %+.2f)", self.name(theme), new, seed)
        if now - self._last_save >= SAVE_EVERY:
            self.save()

    # ---- saving ----
    def _load(self):
        if not self.persist:
            return
        try:
            with open(self.save_path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            saved = data.get("values") or {}
            for name in self.values:
                if isinstance(saved.get(name), (int, float)):
                    self.values[name] = max(-1.0, min(1.0, float(saved[name])))
            then = float(data.get("saved_at", 0) or 0)
            days = max(0.0, (self.clock() - then) / 86400.0) if then else 0.0
            if days > 0:                       # her tastes settle back toward where they started while Starling is closed
                share = 1.0 - (1.0 - SETTLE_PER_DAY) ** min(days, 30.0)
                for name, item in self.themes.items():
                    self.values[name] += (item["seed"] - self.values[name]) * share
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError):
            log.exception("Could not read her tastes; starting from the seeds")

    def save(self):
        self._last_save = self.clock()
        if not self.persist:
            return
        try:
            self.save_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.save_path.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump({"values": {k: round(v, 4) for k, v in self.values.items()}, "saved_at": self.clock()}, handle, indent=1)
            tmp.replace(self.save_path)
            self._dirty = False
        except OSError:
            log.exception("Could not save her tastes")
