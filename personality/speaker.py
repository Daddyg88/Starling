"""
The EventSpeaker: listens to game events and decides what STARLING says.

For each event she:
  1. checks she hasn't just spoken about it (cooldowns in config/speech.json),
  2. finds the right dialogue key and picks a line that suits her mood,
  3. hands it to the SpeechManager.

SAFETY RULE: if a critical event has no dialogue line at all, she speaks the
event's own summary instead, so a warning is never silent.
"""

import re
import json
import random
import time
from collections import defaultdict, deque

from core.logger import get_logger
from personality.mood_engine import effective_mood
from core import paths
from core.identity import personalise
from personality import categories, line_keys
from personality.australian import australian_on

log = get_logger("speaker")

REACTION_CHANCE = 0.12             # how often a small 'Hm.' / 'Oh.' comes before an ordinary line
REPEAT_CHANCE = 0.30               # ... and how often 'Again.' comes before a line about something that keeps happening
REPEAT_AFTER = 4                   # this many of the same event within REPEAT_WINDOW seconds counts as 'keeps happening'
REPEAT_WINDOW = 600.0
POWER_EVENTS = ("PowerplayJoin", "PowerplayDefect", "PowerplayLeave", "PowerplayMerits", "PowerplayRank", "PowerplayCollect", "PowerplayDeliver", "PowerSystem")
LAW_EVENTS = ("WantedHere", "BountyPlaced", "IllegalCargoHere", "CriminalSystemHere")
COMPLETION_MAX_AGE = 45.0          # "that's all three: you carry X credits" is worth waiting for behind the long third-sample line (normal lines go stale after 8 s)
REACTION_REST = 90.0               # at least this long between two reactions

_SKIP_PREFIXES = ("app.", "journal.", "speech.", "voice.", "personality.", "ask.")

DEFAULT_RULES = {
    "default_cooldown_seconds": 2.5,
    "cooldown_seconds": {},
    "max_age_seconds": {"critical": 30, "normal": 8, "low": 4},
}


def load_rules(path=None):
    """Read config/speech.json. Falls back to safe defaults if it is missing or damaged."""
    rules = json.loads(json.dumps(DEFAULT_RULES))
    path = path or (paths.CONFIG_DIR / "speech.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            saved = json.load(handle)
        for key in rules:
            if key in saved and isinstance(saved[key], type(rules[key])):
                rules[key] = saved[key]
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as error:
        log.error("Could not read speech.json (%s); using defaults", error)
    return rules



def fix_articles(text, data):
    """'a Eagle' -> 'an Eagle' when the line was filled in with a name that starts with a vowel sound (ships, materials)."""
    for value in set(v for v in data.values() if isinstance(v, str) and len(v) > 2):
        if value[0] in "AEIOaeio" and not value.lower().startswith(("eu", "one")) and value in text:
            text = re.sub(r"\b([Aa]) (?=%s)" % re.escape(value), lambda m: m.group(1) + "n ", text)
    return text


DIDGERIDOO_CHANCE = 0.2          # one time in five that you step out of the Nomad (Australian voice only)


class EventSpeaker:
    def __init__(self, bus, speech, dialogue, settings, rules=None, clock=time.monotonic, flavour=None, echo=None, rng=None):
        self.bus = bus
        self.speech = speech
        self.dialogue = dialogue
        self.settings = settings
        self.rules = rules or DEFAULT_RULES
        self.clock = clock
        self._last_spoken = {}
        self.echo = echo            # optional: control/echo.py, skips events caused by her own voice commands
        self.flavour = flavour      # optional: adds pet names and remarks (personality style only)
        self.rng = rng                # None = no little reactions (the tests); the app passes a real generator
        self._times = defaultdict(lambda: deque(maxlen=12))      # event name -> when it was spoken about lately
        self._last_reaction = -REACTION_REST
        self.interest = None          # personality/interest.py: her judgement about what is worth saying (set by the app)

    def attach(self):
        self.bus.subscribe("*", self.on_event)

    def _cooldown_for(self, name):
        return float(self.rules["cooldown_seconds"].get(name, self.rules["default_cooldown_seconds"]))

    def on_event(self, event):
        if event.name.startswith(_SKIP_PREFIXES):
            return
        if not self.settings.get("speech.enabled", True):
            return
        if isinstance(event.data, dict) and event.data.get("quiet") and event.priority != "critical":
            return          # 'Quiet' on the 'What she reacts to' page: remembered, not spoken (core/event_modes.py)
        if self.echo is not None and self.echo.consume(event):
            return          # she has just told you she did this herself
        if not categories.allowed(event, self.settings):
            return          # that dashboard tab's "She comments on ..." switch is off (safety warnings are never affected)

        if event.name in LAW_EVENTS and not self.settings.get("personality.law_calls", True):
            return          # 'She warns me about the law' is off (events/crime_law.py)
        if event.name in POWER_EVENTS and not self.settings.get("personality.powerplay_calls", True):
            return          # 'She reacts to Powerplay' is off (events/powerplay.py)
        if event.name == "CleanGuess" and not self.settings.get("personality.clean_guess", True):
            return          # 'She notices a Record Cleaner herself' is off (journal/clean_watch.py)
        if event.name == "SystemFactions" and not self.settings.get("personality.bgs_calls", True):
            return          # 'She tells me about the factions' is off (journal/bgs.py)
        if event.name == "ActivityGuess" and not self.settings.get("personality.activity_guess", True):
            return          # 'She guesses what I am doing' is off (personality/activity.py)

        if event.name == "LoadGame" and self.settings.get("personality.login_greeting", True):
            return          # the login greeting (personality/greeter.py) says hello instead
        now = self.clock()
        last = self._last_spoken.get(event.name)
        if last is not None and now - last < self._cooldown_for(event.name):
            return

        if self.interest is not None and self.settings.get("personality.judgement", True) and not self.interest.should_say(event, now):
            return          # she decided this one is not worth saying again (only commentary that keeps repeating: personality/interest.py)

        mood = effective_mood(self.settings)
        if self.settings.get("personality.style", "personality") == "info":
            mood = ""            # info style: plain, neutral lines only
        allow_mature = bool(self.settings.get("speech.allow_mature", False))
        prefer_recorded = bool(self.settings.get("speech.use_recordings", True))

        line = None
        keys = line_keys.keys_for(event)
        if event.name == "NomadLeft" and self.rng is not None and australian_on(self.settings) and self.rng.random() < DIDGERIDOO_CHANCE:
            keys = ["NomadDidgeridoo"] + list(keys)          # Australian voice only, one time in five: "don't forget your didgeridoo, mate"
        for key in keys:
            line = self.dialogue.pick(key, mood, allow_mature, prefer_recorded)
            if line is not None:
                break

        if line is None:
            if event.priority != "critical":
                return  # nothing to say about this one
            summary = event.data.get("summary")
            if not summary:
                return
            self._last_spoken[event.name] = now
            self.speech.say(text=summary, priority="critical", event_name=event.name)
            return

        max_age = COMPLETION_MAX_AGE if (event.name == "ScanOrganic" and event.data.get("Complete") and event.priority == "normal") else None
        priority = event.priority
        if event.name == "Scan" and priority == "low":
            priority = "normal"     # only interesting bodies get this far, so let them be heard
        text = personalise(self._fill_in(line.text, event), self.settings)
        if self.flavour is not None and not line.audio:
            text = self.flavour.apply(text, priority)
        text = self._with_reaction(text, event, line, priority, mood, allow_mature, now)
        after = personalise(self._fill_in(line.after_text, event, use_summary=False), self.settings) if line.after_text else None
        self._last_spoken[event.name] = now
        if self.interest is not None:
            self.interest.spoke(event, now)
        self.speech.say(
            text=text,
            audio_path=self.dialogue.audio_path(line) if prefer_recorded else None,
            speak_text_after=line.then_speak,
            after_text=after or None,
            priority=priority,
            event_name=event.name,
            max_age=max_age,
        )

    def _with_reaction(self, text, event, line, priority, mood, allow_mature, now):
        """A small human touch: now and then a short reaction comes first ('Hm.', 'Oh.'), and a line about something that keeps happening
        gets an 'Again.' Never before warnings, recorded voice lines, two-part lines, in a fight or in red alert, and never twice in 90 s."""
        if self.rng is None:
            return text
        times = self._times[event.name]
        times.append(now)
        recent = sum(1 for t in times if now - t <= REPEAT_WINDOW)
        if (priority == "critical" or line.audio or line.then_speak or line.after_text
                or not self.settings.get("personality.reactions", True)
                or self.settings.get("personality.style", "personality") != "personality"
                or now - self._last_reaction < REACTION_REST):
            return text
        if self.flavour is not None and self.flavour.quiet_now():
            return text
        repeating = recent >= REPEAT_AFTER
        if self.rng.random() >= (REPEAT_CHANCE if repeating else REACTION_CHANCE):
            return text
        opener = self.dialogue.pick("Opener_Repeat" if repeating else "Opener_General", mood, allow_mature, False)
        if opener is None:
            return text
        self._last_reaction = now
        return "%s %s" % (opener.text.strip(), text)

    @staticmethod
    def _fill_in(text, event, use_summary=True):
        """Put event details into a line, e.g. {fuel_percent}. Falls back to the summary."""
        if "{" not in text:
            return text
        try:
            return fix_articles(text.format(**event.data), event.data)
        except (KeyError, IndexError, ValueError):
            return (event.data.get("summary") or text) if use_summary else None
