"""The 'Previous Subsystem from nothing' experiment (0.96.287).

Question: when no part of the target is selected yet, "target the power plant" presses Next Subsystem over and over (7 to 13 seconds on a busy ship,
because the game's journal answers about 0.6 s after every key). The game's list wraps round. So does ONE press of Previous Subsystem jump straight
to the END of the list? The earlier logs (91 cycles) show the power plant was the last part reached every time, so it might be close to the end.

She cannot know without trying, so she tries it: one Previous press from "nothing selected", writes down where it landed, and then carries on
normally from there (the walk picks the shorter way round from wherever she is). It costs one extra key press when it does not help. Every try is
written to data/subtarget_experiment.jsonl (it goes into the diagnostics zip) and summed up by tools/review_subtarget.py.
It is OFF by default since 0.96.289: the first real run (12 tries) always landed on the FSD Interdictor, which never helps, and cost about 0.6 s each time. Switch it on with the setting subtarget.try_previous. It never touches key bindings: it only presses the Previous Subsystem key you already bound."""
import json
import time
from datetime import datetime

from core.logger import get_logger

log = get_logger("subtarget_experiment")


def wanted(state, settings, has_previous_key, auto_run=False):
    """True when the experiment should run: switched on, a Previous key is bound, and nothing is selected yet."""
    try:
        if not settings.get("subtarget.try_previous", False) or not has_previous_key:
            return False
    except Exception:
        return False
    return not getattr(state, "target_subsystem", None)


def record(path, wanted_key, landed_raw, landed_readable, seconds, ship=None, answered=True):
    """One line per try. Never raises: a full disk must not stop a command."""
    if not path:
        return
    row = {"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "wanted": wanted_key, "answered": answered,
           "landed": landed_raw or "", "landed_readable": landed_readable or "", "seconds": round(seconds, 2), "ship": ship}
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")
    except OSError:
        log.debug("Could not write the sub-target experiment line", exc_info=True)


def summary(rows):
    """Plain-words summary of the tries: where Previous landed and how often that was already the wanted part."""
    from control import subsystems
    answered = [r for r in rows if r.get("answered")]
    lines = ["%d tries, %d answered by the game." % (len(rows), len(answered))]
    hit = sum(1 for r in answered if subsystems.matches(r.get("wanted"), r.get("landed"), r.get("landed_readable")))
    if answered:
        lines.append("Previous landed straight on the wanted part %d times (%d%%)." % (hit, round(100.0 * hit / len(answered))))
    landed = {}
    for row in answered:
        key = subsystems.which(row.get("landed"), row.get("landed_readable")) or "(other: weapon or unknown)"
        landed[key] = landed.get(key, 0) + 1
    for key, count in sorted(landed.items(), key=lambda kv: -kv[1]):
        lines.append("  landed on %s: %d" % (key, count))
    lines.append("Enough to judge? " + ("yes" if len(answered) >= 20 else "not yet: %d of about 20 needed." % len(answered)))
    return "\n".join(lines)
