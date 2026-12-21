"""What she does for each game event (0.96.285): three choices per event, set on the 'What she reacts to' page.

  speak   she says her line (the normal way)
  quiet   she does NOT speak, but the event still goes round inside her, so her mood, memory and the log still notice it
  ignore  the event is not passed on at all (her knowledge of the game still updates, because the ship, system and so on must stay right)

Safety warnings (priority critical) always speak; nothing here can change that. The choices are saved as settings 'events.modes.<EventName>';
an event with no choice speaks."""
import re

MODES = ("speak", "quiet", "ignore")
CHOICES = [("She speaks", "speak"), ("Quiet: remembers it, says nothing", "quiet"), ("Ignore it", "ignore")]


def mode_of(modes, name, critical=False):
    """'speak', 'quiet' or 'ignore' for one event."""
    if critical:
        return "speak"
    value = (modes or {}).get(name) if isinstance(modes, dict) else None
    return value if value in MODES else "speak"


def friendly(name):
    """'DockingDenied' -> 'Docking denied'."""
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", str(name))
    text = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", text)
    words = [w if (w.isupper() and len(w) > 1) else w.lower() for w in text.split(" ")]
    out = " ".join(words)
    return out[:1].upper() + out[1:]


def reaction_list(config, registry):
    """[(event name, label, help)] for every event she can speak about that is not a safety warning, sorted by label."""
    out = []
    for name, info in (config or {}).items():
        handler = (registry or {}).get(name)
        if handler is None or not getattr(handler, "announce", True) or info.get("priority") == "critical":
            continue
        summary = re.sub(r"\{[^}]*\}", "...", getattr(handler, "summary", "") or "")
        out.append((name, friendly(name), summary if summary and summary != name else ""))
    return sorted(out, key=lambda row: row[1].lower())
