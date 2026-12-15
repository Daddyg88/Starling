"""
Voice control for the neutron plotter.

    "Plot a neutron route to Colonia"           works out the route and puts the first waypoint on your clipboard
    "Plot a neutron route to my destination"    uses the Destination box on the Navigation page
    "Where's the next waypoint?"                says it again and copies it again
    "How far is left?"                          jumps and neutron stops remaining
    "Replot the route"                          new route from where you are now, same destination
    "Cancel the route"

Destinations: a short list of famous ones is built in (and you can add your own in settings.json under
neutron.favourites), because a microphone is bad at "Sagittarius A star". Anything else is looked up on Spansh,
and she tells you the name she found so you can cancel if it is wrong.
"""

import json
import os
import re
import threading
import time

from core import paths
from core.identity import personalise
from core.logger import get_logger
from navigation.known_positions import KnownPositions
from navigation.visited_stars import VisitedStars
from navigation.famous_places import ALIASES
from navigation.fuel_stops import Edsm, EdsmError, plan_stops
from navigation.fuel_watch import LOW_PERCENT as FUEL_LOW_PERCENT, SCOOPABLE as FUEL_SCOOPABLE
from navigation.fuel_watch import FuelWatch
from navigation.edastro import EdAstro, EdAstroError, distance
from navigation.engineers import EngineerBook, distance as engineer_distance
from navigation import dssa, guardian, titans
from navigation.spansh import SpanshError
from personality.mood_engine import effective_mood

log = get_logger("route.voice")

FAVOURITES = {
    "colonia": "Colonia",
    "sol": "Sol",
    "the bubble": "Sol",
    "earth": "Sol",
    "sagittarius a": "Sagittarius A*",
    "sagittarius a star": "Sagittarius A*",
    "sag a": "Sagittarius A*",
    "the galactic centre": "Sagittarius A*",
    "the galactic center": "Sagittarius A*",
    "galactic centre": "Sagittarius A*",
    "galactic center": "Sagittarius A*",
    "beagle point": "Beagle Point",
    "jaques": "Colonia",
}

_FILLER = re.compile(r"\b(please|starling|commander|cmdr|could you|can you|would you|will you|for me|hey|ok|okay|now|just|quickly)\b")
_PLOT = re.compile(r"\b(plot|set|work out|find|calculate|create|make|give me|get me|map out|lay in|plan|chart)\b"
                   r".*?\b(neutron|route|course|highway|trail)\b.*?\b(?:to|2|too)\b\s+(?P<dest>.+)$")      # the microphone often writes "to" as "2"
# "plot a neutron route" with no place named: use the destination set in the game
_PLOT_BARE = re.compile(r"^(?:\w+ ){0,3}?(plot|set|work out|find|calculate|create|make|give me|get me|map out|lay in|plan|chart|start|use|run|do)\b"
                        r".*\bneutron\b.*\b(route|course|highway|trail|plotter|plot)\b(?!.*\bto\b)|^neutron (route|course|plotter|plot|highway)$|^(plot|start) neutron$")
# "emergency protocol": Spansh does not know where I am, find a known landmark nearby and get me there
_EMERGENCY = re.compile(r"\b(emergency (protocol|route|plot|plotter)|(i m|i am|we re|we are) lost|spansh (can t|cannot|doesn t) find me|"
                        r"get me out of here)\b")
# "take me to the nearest point of interest": a normal galaxy map course, NO neutron route afterwards
_NEAREST_POI = re.compile(r"\b(nearest|closest|near by|nearby)\b.*\b(poi|point of interest|points of interest|landmark|beacon|nav marker|navigation beacon)\b|"
                          r"\b(poi|point of interest|landmark)\b.*\b(nearest|closest|near me|near by|nearby)\b")
# Simple things to say once a star is picked in the galaxy map: "take me there", "go here", "plot it". The 1500 ly rule decides
# between a normal route and a neutron route (unless the word neutron was said).
_TARGET_WORDS = (r"(?:here|there|that star|that system|this star|this system|the target|my target|the destination|my destination|"
                 r"the target star|the target system|the selected (?:star|system)|my selected (?:star|system)|the (?:star|system) (?:i|we) "
                 r"(?:picked|selected|chose|set|targeted)|where (?:i|we) (?:picked|selected|chose|set))")
_GO_TARGET = re.compile(r"^(?:let s )?(?:\w+ ){0,2}?(?:take|bring|fly|lead|guide|navigate|head|go|travel|plot|route|set a course|lay in a course)(?: me| us)?"
                        r"(?: a (?:route|course))?(?: over| out)?(?: to| for| towards?)? " + _TARGET_WORDS + "$")
# "take us home" / "go home" / "head home" / "plot a route home" / "get me home": the Home bookmark (or your carrier if Home is empty)
_HOME_WORDS = r"(?:home|back home|my home|our home|home base|the home system|my home system|our home system|home system|back to base)"
_GO_HOME = re.compile(r"^(?:let s |can we |can you |please )?(?:\w+ ){0,2}?(?:take|bring|fly|lead|guide|navigate|head|go|travel|plot|route|get|set a course|lay in a course|"
                      r"carry|run|jump|make our way|make my way|start)(?: me| us)?(?: a (?:neutron )?(?:route|course))?(?: over| out| straight| back)?"
                      r"(?: to| for| towards?)? " + _HOME_WORDS + r"$")
_GO_IT = re.compile(r"^(?:\w+ ){0,2}?(?:plot|route|navigate|set a course for|lay in a course for) (?:it|that|that one|this one)$")
_HOW_FAR_TARGET = re.compile(r"^how far (?:away )?(?:is|s) (?:it|that|there|that star|that system|the target|my target|the destination|my destination)(?: away)?$|"
                             r"^how far (?:is it )?(?:to|from here to) (?:the )?(?:target|destination|there)$|"
                             r"^what s the distance to (?:the )?(?:target|destination)$")
_FORCE_NEUTRON = re.compile(r"\b(neutron|highway|trail)\b")
_NEXT = re.compile(r"\b(next (waypoint|stop|neutron|neutron star|star)|where (to )?next|where s the next|waypoint again|repeat the waypoint)\b")
_STATUS = re.compile(r"\b(how far|how much (further|farther|left)|how many (jumps|stops|neutron).*left|route status|how s the route|jumps left|stops left)\b")
_CANCEL = re.compile(r"\b(cancel|clear|stop|abandon|forget|scrap|delete|drop|reset|remove)\b.*\b(neutron route|the route|my route|route|root|course|plot|neutron plotter|emergency)\b")
_REPLOT = re.compile(r"\b(re ?plot|plot (it )?again|redo the route|new route from here|recalculate)\b")
# "plot the next waypoint" is the hands-free galaxy map macro (control/catalog.py), not a question about the route
_PLOT_NEXT = re.compile(r"\b(plot|set|put in|enter|load|lay in|select)\b.*\b(next|waypoint)\b|\bnext waypoint in\b")
# "take us to my carrier" / "set a course for the squad carrier": no word like route needed
_CARRIER_GO = re.compile(r"\b(plot|set|lay in|navigate|take (me|us)|head|fly|go|route|course)\b.*\b(to|for)\b (?P<dest>(?:(?:my|the|our) )?"
                         r"(?:(?:squad|squadron|wing) (?:fleet )?carrier|(?:fleet |home )?carrier))$")
# "take me to Felicity Farseer": only counts when the name really is an engineer (navigation/engineers.py)
_GO_ENGINEER = re.compile(r"^(?:\w+ ){0,2}?(?:take|bring|fly|get|navigate|head|go|plot|set|lay in|route|lead|find)\b.*?\b(?:to|for|towards?)\b\s+(?P<who>.+)$")
_WHERE_ENGINEER = re.compile(r"^where (?:is|s|does) (?P<who>.+?)(?: live| based| located)?$")
# "how far is my carrier" / "where is the squad carrier" / "which system is my carrier in" / "distance to my carrier"
_CARRIER_NOUN = r"(?:(?:squad|squadron|wing) (?:fleet )?carrier|(?:fleet |home )?carrier)"
_CARRIER_WHERE = re.compile(
    r"^(?:how far (?:away )?(?:is|s) (?:my |the |our )?" + _CARRIER_NOUN + r"(?: away)?"
    r"|how far (?:away )?(?:am i|are we|is it) (?:from|to) (?:my |the |our )?" + _CARRIER_NOUN +
    r"|(?:what s|what is|how long is) the distance (?:to|from here to|between us and) (?:my |the |our )?" + _CARRIER_NOUN +
    r"|how far (?:to|from here to) (?:my |the |our )?" + _CARRIER_NOUN +
    r"|where (?:is|s) (?:my |the |our )?" + _CARRIER_NOUN + r"(?: parked| now| at)?"
    r"|(?:which|what) system (?:is|s) (?:my |the |our )?" + _CARRIER_NOUN + r" in"
    r"|where did i (?:park|leave) (?:my |the |our )?" + _CARRIER_NOUN + r")$")
# "what's our fleet carrier" / "do you know the name of our fleet carrier" / "what is my carrier called" / "where is home" (home is the carrier, once she knows it)
_CARRIER_ASK = re.compile(
    r"^(?:(?:do you know|can you tell me|tell me) )?(?:(?:what s|what is|whats) (?:the name of )?(?:my |the |our )" + _CARRIER_NOUN + r"(?: called| named| s name)?"
    r"|(?:what s|what is|whats) (?:my|our) " + _CARRIER_NOUN + r" s name"
    r"|(?:the )?name of (?:my |the |our )" + _CARRIER_NOUN + r"|what (?:is|s) (?:my |the |our )" + _CARRIER_NOUN + r" called"
    r"|what do we call (?:my |the |our )" + _CARRIER_NOUN + r")$")
_HOME_WHERE = re.compile(r"^(?:where (?:is|s) (?:our |my |the )?home(?: now| parked)?|how far (?:away )?(?:is|s) (?:our |my )?home(?: away)?|how far (?:am i|are we) from home)$")
_TAIL = re.compile(r"\b(using|via|by|with|through)\b.*\bneutron.*$|\bneutron (route|stars?)\b$")


_NEUTRON_WORD = re.compile(r"\b(neutrons?|neutral|neatron|neotron|newtron|nutron|nuetron|neutrino|new tron|new trunk|neutro)\b")
_MISHEARD = (
    (re.compile(r"\b(platter|plotta|plota|plodder|plot her|plot are)\b"), "plotter"),
    (re.compile(r"\b(root|rout|rote|route s)\b"), "route"),
    (re.compile(r"\b(cores|coarse|cors|chorus|horse|course s)\b"), "course"),
    (re.compile(r"^(touch|blot|plod|plots|plat|lot|clot|pilot|plant|flat|plug|plop) "), "plot "),
    (re.compile(r"\byour neutron\b"), "a neutron"),
)


# Catalogue names that are written in capitals in system names ("LFT 509", "HIP 50045"). "col" and "wolf" are not: they are words.
CATALOGUE_PREFIXES = frozenset({"lft", "hip", "lhs", "lp", "gj", "hd", "ltt", "nltt", "tyc", "hr", "bd", "cd", "cpd", "ngc", "ic", "tic"})


def tidy_system_name(spoken):
    """'lft 509' -> 'LFT 509', 'sector xy z' keeps its words. Only the leading catalogue letters are put in capitals."""
    words = str(spoken or "").split()
    out = []
    for index, word in enumerate(words):
        if index == 0 and word in CATALOGUE_PREFIXES:
            out.append(word.upper())
        elif word.isupper():
            out.append(word)
        else:
            out.append(word.capitalize())
    return " ".join(out)


def is_bare_catalogue(spoken):
    """True for 'lft' or 'hip' said with no number, which is not a system."""
    words = str(spoken or "").split()
    return len(words) == 1 and words[0] in CATALOGUE_PREFIXES


def fix_neutron_mishearings(said):
    """The microphone often hears 'neutron' as neutral, platter, cores, root... Fix those, but only in a sentence about neutrons."""
    if not _NEUTRON_WORD.search(said):
        return said
    said = _NEUTRON_WORD.sub("neutron", said)
    for pattern, replacement in _MISHEARD:
        said = pattern.sub(replacement, said)
    return " ".join(said.split())


def clean(text):
    text = re.sub(r"[^a-z0-9*\s]", " ", str(text or "").lower().replace("*", " star "))
    text = _FILLER.sub(" ", text)
    return " ".join(text.split())


for _spoken, _system in ALIASES.items():                      # the famous ones (navigation/famous_places.py), said the way clean() leaves a sentence
    FAVOURITES.setdefault(clean(_spoken), _system)


_NUMBER_WORDS = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
                 "nine": "9", "ten": "10", "won": "1", "to": "2", "too": "2", "for": "4", "tin": "10"}
_SLOT = re.compile(r"^(?:my |the |our )?(?:(?P<squad>(?:squad|squadron|wing) (?:fleet )?carrier)|(?P<fleet>(?:(?:fleet|home) )?carrier)|(?P<home>home(?: system| base| star)?)|book ?mark(?: number| no)? (?P<n>\w+))$")
_SAVE = re.compile(r"\b(save|store|remember|bookmark|mark|set|put|keep|file)\b (?:this|the current|current|our current|my current|here)?\s*"
                   r"(?:system|location|place|star|here)?\s*\b(as|in|into|to|under|for)\b\s+(?P<slot>.+)$")
_SAVE_SLOT_FIRST = re.compile(r"\b(set|make)\b (?P<slot>.+?) (?:to|as|equal to) (?:here|this system|the current system|where we are|where i am)$")


def slot_key(text):
    """'home' -> 'home', 'bookmark three' -> 'b3', anything else -> None."""
    found = _SLOT.match(clean(text))
    if not found:
        return None
    if found.group("squad"):
        return "squad"
    if found.group("fleet"):
        return "fleet"
    if found.group("home"):
        return "home"
    number = _NUMBER_WORDS.get(found.group("n"), found.group("n"))
    return "b%s" % number if number.isdigit() and 1 <= int(number) <= 10 else None


def slot_name(key):
    return {"home": "Home", "fleet": "Fleet carrier", "squad": "Squad carrier"}.get(key) or "Bookmark %s" % key[1:]


class Narrator:
    """Says route lines in her current mood (voicepacks/default/route.json). Plain facts are always in the line."""

    def __init__(self, speech_provider, dialogue, settings):
        self.speech_provider = speech_provider
        self.dialogue = dialogue
        self.settings = settings

    def say(self, key, fields=None):
        speech = self.speech_provider()
        dialogue = self.dialogue() if callable(self.dialogue) else self.dialogue
        if speech is None or not self.settings.get("speech.enabled", True) or dialogue is None:
            return False
        info = self.settings.get("personality.style", "personality") == "info"
        mood = "" if info else effective_mood(self.settings)
        line = dialogue.pick(key, mood, bool(self.settings.get("speech.allow_mature", False)), False)
        if line is None:
            return False
        text = line.text
        try:
            text = text.format_map(_Quiet(fields or {}))
        except (ValueError, IndexError):
            pass
        text = re.sub(r"\b1 (neutron stop|jump|waypoint|star|light year)s\b", r"1 \1", text)         # "1 neutron stops" -> "1 neutron stop"
        return bool(speech.say(text=personalise(text, self.settings), priority="normal", event_name="personality.route"))


class _Quiet(dict):
    def __missing__(self, key):
        return ""


def is_caspian(state):
    """True when the ship you are flying is the Caspian Explorer (journal name explorer_nx)."""
    for text in (getattr(state, "ship", None), getattr(state, "ship_model", None)):
        low = str(text or "").lower()
        if low == "explorer_nx" or "caspian" in low:
            return True
    return False


class RouteVoice:
    def __init__(self, follower, spansh, narrator, settings, state_provider, spawn=None):
        self.follower = follower
        self.spansh = spansh
        self.narrator = narrator
        self.settings = settings
        self.state_provider = state_provider
        self.spawn = spawn or self._thread
        self._busy = False
        self._route_note = None            # set by a DSSA request: the carrier the route is for, so the 'route ready' line can name it
        self.target_override = None
        self.sleep = time.sleep
        self.clock = time.monotonic
        self._home_said = None
        self.fuel = FuelWatch()
        self._edsm = Edsm()
        self.working = 0                 # above 0 while she is plotting a route (hologram: amber)
        self._replanned_at = -1e9
        self._companion_said = ""
        self.known = KnownPositions(paths.DATA_DIR / "known_positions.json")    # where systems are, remembered for her own plotter
        self.visited = VisitedStars(paths.DATA_DIR / "visited_stars.json")      # the stars you have been to, and where you scooped fuel
        self.known.fallback = self.visited.get                                  # so "take me to <a star I have been to>" works offline
        self._arrivals = 0
        self.edastro = EdAstro(cache_file=paths.DATA_DIR / "poi_cache.json")
        self.emergency_file = paths.DATA_DIR / "emergency_route.json"
        self._emergency = self._load_emergency()
        self.engineers = EngineerBook()
        self.guardian_sites = guardian.load()
        self.vessel_stage = 0            # 0 = not started, 1 = on the way to the beacon (waiting for the ancient key), 2 = key aboard, structure next
        self.titans = titans.load()
        self.dssa = dssa.Dssa(paths.DATA_DIR / "dssa_cache.json", spansh)
        self.titan_goal = None           # the Titan she is taking you to (she tells the war story on the way)
        self.titan_told = 0              # how many pieces of the story she has told
        self.titan_last = -1e9
        self._titan_pos = {}
        self.key_delay = 6.0             # seconds she waits after the key arrives before telling you
        self.plot_macro = None           # the app sets this: plots a system with the galaxy map macro (the "auto plotter"): (system) -> (ok, reason)
        self.game_target = None          # the app sets this: a function giving the destination picked in the game's galaxy map

    def _target_in_game(self):
        try:
            name = str(self.game_target() or "").strip() if self.game_target else ""
            log.info("The destination set in the game's galaxy map: %s", name or "(none: no plotted course and no target set)")
            self._learn_target_position(name)
            return name
        except Exception:
            log.exception("Could not read the game's route")
            return ""

    def _learn_target_position(self, name):
        """The star picked in the galaxy map: the game's number for it (FSDTarget) says exactly where it is, so 'take me there' knows the
        distance even when the name alone cannot tell (small size codes) and Spansh has never heard of it."""
        try:
            state = self.state_provider()
            address = getattr(state, "fsd_target_address", None)
            picked = str(getattr(state, "fsd_target", "") or "")
            if not name or not address or picked.casefold() != str(name).casefold() or self.known.get(name):
                return
            from navigation.system_address import decode_address
            from navigation.system_names import SPOKEN
            if not SPOKEN.match(" ".join(str(name).split())):
                return                                   # hand-named systems (Colonia, Sol) do not follow the numbering
            found = decode_address(address)
            if found:
                self.known.learn(name, found[0])
        except Exception:
            log.exception("Could not read the position of the selected star")

    def supercharge(self):
        """x6 in the Caspian Explorer (the only ship that gets it), otherwise whatever the dashboard says."""
        if self.settings.get("neutron.auto_x6", True) and is_caspian(self.state_provider()):
            return 6
        return self.settings.get("neutron.supercharge", 4)

    @staticmethod
    def _thread(function):
        threading.Thread(target=function, name="plot-route", daemon=True).start()

    def enabled(self):
        return bool(self.settings.get("neutron.enabled", True))

    # ---- what was said? returns a sentence for the log, or None if this wasn't about routes ----
    def try_handle(self, text):
        if not self.enabled():
            return None
        said = fix_neutron_mishearings(clean(text))
        if not said:
            return None
        if _PLOT_NEXT.search(said):
            return None
        saved = self._save_bookmark(said)
        if saved is not None:
            return saved
        if _GO_HOME.match(said):
            return self.go_home(neutron=bool(_FORCE_NEUTRON.search(said)))
        if _GO_TARGET.match(said) or _GO_IT.match(said):         # before the engineers: 'the target' sounds a bit like 'The Sarge'
            return self.plot("my target", neutron=False)             # the star picked in the galaxy map
        asked_titan = titans.parse(self.titans, said)
        if asked_titan is not None:
            return self.titan_asked(*asked_titan)
        engineer = self._engineer_asked(said)
        if engineer is not None:
            return engineer
        asked_dssa = dssa.parse_request(said)
        if asked_dssa is not None:
            return self.dssa_asked(asked_dssa)
        asked = guardian.parse(said)
        if asked is not None:
            return self.guardian_asked(asked[0], asked[1], guardian.wants_alternative(said))
        if _NEAREST_POI.search(said):
            return self.nearest_poi()
        if _CARRIER_ASK.match(said):
            return self.where_is_carrier("squad" if re.search(r"squad|wing", said) else "fleet")
        if _HOME_WHERE.match(said) and self.carrier_system("fleet"):           # home is the fleet carrier, once she knows where it is
            return self.where_is_carrier("fleet")
        found = _CARRIER_WHERE.match(said)
        if found:
            return self.where_is_carrier("squad" if re.search(r"squad|wing", said) else "fleet")
        found = _CARRIER_GO.search(said)
        if found:
            return self.plot(found.group("dest"))
        if _HOW_FAR_TARGET.match(said) and (not self.follower.active or "target" in said or "destination" in said):
            return self.distance_to_target()
        found = _PLOT.search(said)
        if found:
            return self.plot(found.group("dest"), neutron=bool(_FORCE_NEUTRON.search(said)))
        if _PLOT_BARE.search(said) and not _PLOT_NEXT.search(said):
            return self.plot("my target")
        if _EMERGENCY.search(said):
            return self.start_emergency()
        if _REPLOT.search(said):
            return self.plot(self.follower.destination or str(self.settings.get("neutron.destination", "")), neutron=True)
        if _CANCEL.search(said) and (self.follower.active or self._emergency or re.search(r"\b(route|root|course|emergency)\b", said)):
            self.titan_goal = None
            had = self.follower.active or bool(self._emergency)
            self.follower.clear()
            self._set_emergency(None)
            self.target_override = None
            self.narrator.say("RouteCancelled" if had else "RouteNone")
            return "Route cancelled." if had else "There was no route."
        if _NEXT.search(said) and (self.follower.active or "waypoint" in said or "route" in said):
            return self.next_waypoint()
        if _STATUS.search(said) and ("route" in said or self.follower.active):
            return self.status()
        return None

    def info_only(self, text):
        """The read-only part of try_handle, for stream chat (0.96.260). Answers questions about places and the route (where a Titan, an
        engineer or a Guardian site is, where the carrier is, how far the target is, how many jumps are left) and NEVER plots, cancels, saves,
        copies to the clipboard or presses a key. Returns what she said, or None when the sentence was not one of these questions."""
        if not self.enabled():
            return None
        said = fix_neutron_mishearings(clean(text))
        if not said or _PLOT_NEXT.search(said):
            return None
        asked_titan = titans.parse(self.titans, said)
        if asked_titan is not None:
            return self.titan_asked(*asked_titan) if asked_titan[1] in ("story", "where") else None
        found = _WHERE_ENGINEER.search(said)
        if found and not _CARRIER_WHERE.match(said) and not _HOME_WHERE.match(said):
            engineer = self.engineers.find(found.group("who"))
            if engineer is not None:
                return self.where_is_engineer(engineer)
        asked = guardian.parse(said)
        if asked is not None:
            return self.guardian_asked(asked[0], asked[1], guardian.wants_alternative(said)) if asked[1] in ("where", "guide") else None
        if self.settings.get("streaming.share_carrier", True):
            if _CARRIER_ASK.match(said) or _CARRIER_WHERE.match(said):
                return self.where_is_carrier("squad" if re.search(r"squad|wing", said) else "fleet")
            if _HOME_WHERE.match(said) and self.carrier_system("fleet"):
                return self.where_is_carrier("fleet")
        if _HOW_FAR_TARGET.match(said) and (not self.follower.active or "target" in said or "destination" in said):
            return self.distance_to_target()
        if _STATUS.search(said) and ("route" in said or self.follower.active):
            return self.status()
        return None

    def _save_bookmark(self, said):
        """'Save this system as bookmark 3' / 'set home to here'. Returns a sentence, or None if it wasn't that."""
        found = _SAVE_SLOT_FIRST.search(said) or _SAVE.search(said)
        key = slot_key(found.group("slot")) if found else None
        if key is None:
            return None
        state = self.state_provider()
        here = getattr(state, "system", None) if state is not None else None
        if not here:
            self.narrator.say("RouteNoLocation")
            return "I don't know where we are yet."
        self.settings.set("bookmarks." + key, here)
        try:
            self.settings.save()
        except OSError:
            log.exception("Could not save the bookmark")
        self.narrator.say("RouteBookmarkSaved", {"slot": slot_name(key), "system": here})
        return "Saved %s as %s" % (here, slot_name(key))

    def set_target(self, system_name):
        """The next run of the galaxy map macro pastes THIS system (copied to the clipboard) instead of the next waypoint.
        Used when she finds a place to sell: no route is worked out, only the macro runs."""
        self.target_override = str(system_name or "").strip() or None

    def prepare_plot(self):
        """Runs just before the 'plot the next waypoint' macro: is there something to paste?"""
        if self.target_override:
            name, self.target_override = self.target_override, None
            if self.follower.copier(name):
                return True, ""
            return False, "I couldn't copy %s to your clipboard." % name
        if not self.follower.active:
            self.narrator.say("RouteNone")
            return False, "There is no route plotted."
        if not self.settings.get("neutron.clipboard", True):
            return False, "Switch on 'Copy the next waypoint to my clipboard' so I have something to paste."
        if not self.follower.copy_next():
            return False, "I couldn't copy the waypoint to your clipboard."
        return True, ""

    def next_waypoint(self):
        if not self.follower.active:
            self.narrator.say("RouteNone")
            return "No route plotted."
        self.follower.copy_next()
        self.narrator.say("RouteNextAgain", self.follower.fields())
        return "Next waypoint: %s" % self.follower.next_waypoint()["system"]

    def status(self):
        if not self.follower.active:
            self.narrator.say("RouteNone")
            return "No route plotted."
        self.narrator.say("RouteStatus", self.follower.fields())
        return "%d jumps left" % self.follower.total_jumps_left()

    # ---- plotting (on its own thread: Spansh can take a while) ----
    def plot(self, destination_text, neutron=True):
        """neutron=True always plots a neutron route. neutron=False applies the distance rule: under neutron.normal_under_ly
        (1500) she plots a normal route in the game's galaxy map, over it a neutron route."""
        self.titan_goal = None            # a different destination: the Titan story stops
        spoken = _TAIL.sub("", clean(destination_text)).strip()
        key = None if spoken in self._my_favourites() else slot_key(spoken)
        if key in ("fleet", "squad"):
            return self._plot_carrier(key)
        if key is not None and not str(self.settings.get("bookmarks." + key, "") or "").strip():
            self.narrator.say("RouteBookmarkEmpty", {"slot": slot_name(key)})
            return "%s is empty." % slot_name(key)
        name = self._destination_name(destination_text)
        if not name:
            self.narrator.say("RouteNoDestination")
            return "No destination."
        if is_bare_catalogue(spoken):
            self.narrator.say("RouteNeedNumber", {"destination": name})
            return "Which %s? Say the whole name, with the number." % name
        if self._busy:
            return "Already plotting."
        self._busy = True
        if neutron:
            self.narrator.say("RoutePlotting", {"destination": name})          # with the rule on, she says what she plots once she knows the distance
        self.spawn(lambda: self._plot_now(name, rule=not neutron))
        return ("Plotting a neutron route to %s" if neutron else "Plotting a route to %s") % name

    # ---- the 1500 ly rule: how far is it, and so which kind of route ----
    def normal_limit(self):
        try:
            return float(self.settings.get("neutron.normal_under_ly", 1500) or 0)
        except (TypeError, ValueError):
            return 1500.0

    def _distance_to(self, name):
        """Light years from here to a system, or None when we can't tell. Uses what she has: remembered positions, the route
        plotted in the game, her neutron list (and the name itself), and last of all Spansh."""
        state = self.state_provider()
        start = getattr(state, "star_pos", None)
        if not start:
            return None
        goal = self.known.get(name)
        if goal is None:
            try:
                provider = getattr(self, "journal_folder_provider", None)
                from navigation.game_target import read_positions
                goal = read_positions(provider() if provider else None).get(str(name).casefold())
            except Exception:
                goal = None
        if goal is None:
            try:
                from navigation import neutron_router
                if os.path.exists(str(neutron_router.LIST_FILE)):
                    goal = neutron_router.shared_router().locate(name)
            except Exception:
                log.exception("Could not look the destination up in her own list")
        if goal is None:
            try:
                goal = self.spansh.coordinates(name)
            except Exception:
                goal = None
        if goal is None:
            return None
        self.known.learn(name, goal)
        return distance(tuple(start), tuple(goal))

    def distance_to_target(self):
        """'How far is it?' for the star picked in the galaxy map."""
        name = self._target_in_game() or str(self.settings.get("neutron.destination", "") or "").strip()
        if not name:
            self.narrator.say("RouteNoDestination")
            return "No destination."
        miles = self._distance_to(name)
        if miles is None:
            self.narrator.say("RouteFailed", {"reason": "I don't know where %s is." % name})
            return "Don't know where %s is." % name
        kind = "That's a normal route." if miles < self.normal_limit() else "That's far enough for a neutron route."
        self.narrator.say("RouteDistance", {"destination": name, "distance": round(miles), "kind": kind})
        return "%s is %d light years away." % (name, round(miles))

    def _plot_normal(self, name, miles):
        """Close by: an ordinary route in the game's galaxy map (her galaxy map macro), no neutron stops."""
        self.follower.clear()                                  # an old neutron route would only get in the way
        provider = getattr(self, "journal_folder_provider", None)
        try:
            from navigation.game_target import read_target
            already = bool(provider) and read_target(provider()).casefold() == name.casefold()
        except Exception:
            already = False
        if not already:
            ok, reason = self.plot_macro(name)
            if not ok:
                self.narrator.say("RouteFailed", {"reason": reason or "I couldn't plot it."})
                return
        self.narrator.say("RoutePlotted", {"destination": name, "distance": round(miles)})

    # ---- "take me to Felicity Farseer" ----
    def _engineer_asked(self, said):
        found = _GO_ENGINEER.search(said)
        if found:
            engineer = self.engineers.find(found.group("who"))
            if engineer is not None:
                return self.go_to_engineer(engineer)
        found = _WHERE_ENGINEER.search(said)
        if found:
            engineer = self.engineers.find(found.group("who"))
            if engineer is not None:
                return self.where_is_engineer(engineer)
        return None

    def _engineer_fields(self, engineer):
        state = self.state_provider()
        miles = engineer_distance(getattr(state, "star_pos", None), engineer.pos)
        return {"engineer": engineer.spoken(), "system": engineer.system, "station": engineer.station,
                "distance": "{:,}".format(int(round(miles))) if miles is not None else "an unknown number of", "ly": miles}

    def where_is_engineer(self, engineer):
        fields = self._engineer_fields(engineer)
        self.narrator.say("EngineerWhere", fields)
        return "%s is at %s in %s" % (engineer.name, engineer.station, engineer.system)

    def go_to_engineer(self, engineer):
        """Close (1000 light years or less): the galaxy map macro. Far away (or distance unknown): a neutron route from Spansh."""
        state = self.state_provider()
        fields = self._engineer_fields(engineer)
        here = str(getattr(state, "system", "") or "")
        if here.casefold() == engineer.system.casefold():
            self.narrator.say("EngineerHere", fields)
            return "%s is right here in %s" % (engineer.name, here)
        limit = self._engineer_limit()
        miles = fields["ly"]
        if miles is not None and miles <= limit and self.plot_macro is not None:
            ok, reason = self.plot_macro(engineer.system)
            if not ok:
                fields["reason"] = reason or "the galaxy map macro is not available"
                self.narrator.say("EngineerPlotOff", fields)
                return "Could not plot: %s" % fields["reason"]
            self.narrator.say("EngineerNear", fields)
            return "Plotting %s in %s with the galaxy map" % (engineer.name, engineer.system)
        if self._busy:
            return "Already plotting."
        self._busy = True
        self.narrator.say("EngineerFar" if miles is not None else "EngineerFarUnknown", fields)
        self.spawn(lambda: self._plot_now(engineer.system))
        return "Plotting a neutron route to %s in %s" % (engineer.name, engineer.system)

    # ---- the Deep Space Support Array ----
    def _dssa_limit(self):
        try:
            return float(self.settings.get("dssa.neutron_over_ly", 1500))
        except (TypeError, ValueError):
            return 1500.0

    def dssa_asked(self, region_words):
        """'Plot me a route to the nearest DSSA (in the Norma Expanse)'. The search runs in the background (it needs the internet)."""
        region = None
        if region_words:
            region = dssa.find_region_named(region_words)
            if region is None:
                self.narrator.say("DssaRegionUnknown", {"region": region_words})
                return "I don't know a region called %s." % region_words
        if self._busy:
            return "Already plotting."
        self.narrator.say("DssaLooking", {"region": region or "the galaxy"})
        self.spawn(lambda: self._dssa_go(region))
        return "Looking for the nearest DSSA carrier%s" % (" in %s" % region if region else "")

    def _dssa_go(self, region):
        try:
            state = self.state_provider()
            here_pos = getattr(state, "star_pos", None)
            here = str(getattr(state, "system", "") or "")
            if here_pos is None:
                self.narrator.say("RouteNoLocation")
                return
            if not self.dssa.refresh():
                self.narrator.say("DssaUnavailable")
                return
            found = self.dssa.nearest(here_pos, region)
            if found is None:
                self.narrator.say("DssaNone", {"region": region or "the galaxy"})
                return
            carrier, miles = found
            fields = {"carrier": carrier["name"], "system": carrier["system"], "ly": miles,
                      "distance": "{:,}".format(int(round(miles))), "region": region or "the galaxy"}
            if here.casefold() == carrier["system"].casefold():
                self.narrator.say("DssaHere", fields)
                return
            if miles <= self._dssa_limit() and self.plot_macro is not None:
                ok, reason = self.plot_macro(carrier["system"])
                if not ok:
                    fields["reason"] = reason or "the galaxy map macro is not available"
                    self.narrator.say("DssaPlotOff", fields)
                    return
                self.narrator.say("DssaNear", fields)
                return
            if self._busy:
                return
            self._busy = True
            self.narrator.say("DssaFar", fields)
            self._route_note = fields
            self._plot_now(carrier["system"])         # clears the busy flag itself
        except Exception:
            self._busy = False
            log.exception("The DSSA route failed")
            self.narrator.say("RouteFailed", {"reason": "Something went wrong. The log has the details."})

    # ---- guardian blueprints ----
    def guardian_asked(self, kind, intent, alternative=False):
        site = self.guardian_sites.get(kind)
        if not site:
            return None
        if intent == "guide":
            for number in range(1, 20):
                if not self.narrator.say("GuardianGuide_%s_%d" % (kind.capitalize(), number)):
                    break
            return "Told the guide for the %s" % site["title"]
        steps = site["alt"] if alternative and site.get("alt") else site["steps"]
        index = 0
        if kind == "vessel":
            has_key = self.vessel_stage >= 2 or guardian_key_in_cargo(getattr(self, "journal_folder_provider", lambda: None)())
            index = 1 if has_key and len(steps) > 1 else 0
            self.vessel_stage = 2 if index else 1
        step = steps[min(index, len(steps) - 1)]
        if intent == "where":
            self.narrator.say("GuardianWhere", self._guardian_fields(site, step, index))
            return "%s: %s in %s" % (site["title"], step["body"], step["system"])
        return self.go_to_guardian(site, step, index)

    def _guardian_fields(self, site, step, index, pos=None):
        state = self.state_provider()
        miles = engineer_distance(getattr(state, "star_pos", None), pos) if pos else None
        body = step.get("body") or ""
        return {"title": site["title"], "system": step["system"], "body": body, "what": step.get("what", ""),
                "place": ("%s in %s" % (body, step["system"])) if body else step["system"], "step": index + 1,
                "distance": "{:,}".format(int(round(miles))) if miles is not None else "an unknown number of", "ly": miles}

    def go_to_guardian(self, site, step, index, prefix="Guardian"):
        """Same rule as the engineers: 1000 light years or less = galaxy map macro, farther (or unknown) = Spansh neutron route."""
        state = self.state_provider()
        here = str(getattr(state, "system", "") or "")
        try:
            pos = self.spansh.coordinates(step["system"])
        except Exception:
            pos = None
        fields = self._guardian_fields(site, step, index, pos)
        if here.casefold() == step["system"].casefold():
            self.narrator.say(prefix + "Here", fields)
            return "Already in %s" % here
        miles = fields["ly"]
        if miles is not None and miles <= self._engineer_limit() and self.plot_macro is not None:
            ok, reason = self.plot_macro(step["system"])
            if not ok:
                fields["reason"] = reason or "the galaxy map macro is not available"
                self.narrator.say(prefix + "PlotOff", fields)
                return "Could not plot: %s" % fields["reason"]
            self.narrator.say(prefix + "Near", fields)
            return "Plotting %s with the galaxy map" % step["system"]
        if self._busy:
            return "Already plotting."
        self._busy = True
        self.narrator.say(prefix + ("Far" if miles is not None else "FarUnknown"), fields)
        self.spawn(lambda: self._plot_now(step["system"]))
        return "Plotting a neutron route to %s" % step["system"]

    # ---- thargoid titans ----
    def _titan_position(self, titan):
        if titan.name not in self._titan_pos:
            try:
                self._titan_pos[titan.name] = self.spansh.coordinates(titan.system)
            except Exception:
                self._titan_pos[titan.name] = None
        return self._titan_pos[titan.name]

    def nearest_titan(self):
        """The Titan closest to you (needs your position and Spansh's coordinates), or None."""
        here = getattr(self.state_provider(), "star_pos", None)
        best, best_distance = None, None
        for titan in self.titans:
            miles = engineer_distance(here, self._titan_position(titan))
            if miles is not None and (best_distance is None or miles < best_distance):
                best, best_distance = titan, miles
        return best

    def titan_asked(self, who, intent):
        if who == "nearest":
            titan = self.nearest_titan()
            if titan is None:
                self.narrator.say("TitanNearestUnknown")
                return "I can't work out which Titan is nearest."
        else:
            titan = who
        fields = titan.fields()
        if intent == "story":
            self.narrator.say("TitanArrive_" + titan.name, fields)
            return "%s was destroyed %s" % (titan.name, titan.destroyed)
        if intent == "where":
            self.narrator.say("TitanWhere", fields)
            return "%s: %s" % (titan.name, fields["place"])
        step = {"system": titan.system, "body": titan.body, "what": "Titan %s's system" % titan.name}
        result = self.go_to_guardian({"title": "Thargoid Titan " + titan.name}, step, 0, prefix="Titan")
        if str(result).startswith(("Plotting", "Already in")) and not str(result).startswith("Already plotting"):
            self.titan_goal, self.titan_told, self.titan_last = titan, 0, -1e9
        return result

    def _titan_tour(self, system):
        """On each jump while heading for a Titan: the next piece of the war story (at most one every 40 seconds); on the last jump, its fate."""
        titan = self.titan_goal
        if titan is None:
            return
        if system and system.casefold() == titan.system.casefold():
            self.titan_goal = None
            fields = titan.fields()
            self.narrator.say("TitanArrive_" + titan.name, fields)
            return
        if not self.settings.get("titans.talk", True) or self.clock() - self.titan_last < 40:
            return
        sequence = ["TitanTour_War_1", "TitanTour_War_2", "TitanTour_Intro_" + titan.name] + ["TitanTour_War_%d" % n for n in range(3, 9)]
        if self.titan_told >= len(sequence):
            return
        key = sequence[self.titan_told]
        self.titan_told += 1
        self.titan_last = self.clock()
        self.narrator.say(key, titan.fields())

    def on_cargo(self, event):
        """CollectCargo: the ancient key came aboard on the way to the beacon. A few seconds later she says where to take it, and plots it."""
        if self.vessel_stage != 1 or not guardian.is_key((getattr(event, "data", None) or {}).get("Type")):
            return
        self.vessel_stage = 2
        self.spawn(self._key_aboard)

    def _key_aboard(self):
        self.sleep(self.key_delay)
        site = self.guardian_sites.get("vessel")
        if not site or len(site["steps"]) < 2:
            return
        step = site["steps"][1]
        fields = self._guardian_fields(site, step, 1)
        self.narrator.say("GuardianKeyAboard", fields)
        if self.settings.get("guardian.auto_plot_key", True):
            self.go_to_guardian(site, step, 1)

    def _engineer_limit(self):
        try:
            return float(self.settings.get("engineers.neutron_over_ly", 1000))
        except (TypeError, ValueError):
            return 1000.0

    def carrier_system(self, key):
        """Where is the carrier? Your own: what the journal says, else the 'Fleet carrier' bookmark. The squad's: the 'Squad carrier' bookmark."""
        state = self.state_provider()
        if key == "fleet":
            seen = str(getattr(state, "fleet_carrier_system", "") or "").strip()
            if seen:
                return seen
        return str(self.settings.get("bookmarks." + key, "") or "").strip()

    def where_is_carrier(self, key):
        """'How far is my carrier?' She says its NAME, the system it is in and how many light years away. Never the serial."""
        state = self.state_provider()
        system = self.carrier_system(key)
        name = (str(getattr(state, "fleet_carrier_name", "") or "").strip() if key == "fleet" else "") or slot_name(key).lower()
        if not system:
            return self._carrier_unknown(key)
        here = str(getattr(state, "system", "") or "")
        fields = {"carrier": name, "system": system, "distance": "", "ly": None}
        if here and here.casefold() == system.casefold():
            self.narrator.say("CarrierWhereHere", fields)
            return "%s is in this system, %s." % (name, system)
        pos = getattr(state, "fleet_carrier_pos", None) if key == "fleet" else None
        if pos is None:
            pos = self.spansh.coordinates(system)          # one quick lookup; None means the distance stays unknown
        miles = engineer_distance(getattr(state, "star_pos", None), pos)
        if miles is None:
            self.narrator.say("CarrierWhereNoDistance", fields)
            return "%s is in %s." % (name, system)
        fields["ly"] = miles
        fields["distance"] = "{:,}".format(int(round(miles))) if miles >= 10 else "{:.1f}".format(miles)
        self.narrator.say("CarrierWhere", fields)
        return "%s is in %s, %s light years away." % (name, system, fields["distance"])

    def _carrier_unknown(self, key):
        state = self.state_provider()
        if key == "fleet":
            self.narrator.say("CarrierFleetUnknown")
            return "I don't know where your fleet carrier is."
        squad = str(getattr(state, "squadron", "") or "").strip()
        self.narrator.say("CarrierSquadUnknown" if squad else "CarrierNoSquad", {"squadron": squad})
        return "I don't know where the squad carrier is."

    def go_home(self, neutron=False):
        """'Take us home': the Home bookmark, plotted with the 1500 ly rule. Home empty but you own a carrier: home is the carrier."""
        if not str(self.settings.get("bookmarks.home", "") or "").strip() and self.carrier_system("fleet"):
            return self._plot_carrier("fleet", neutron=neutron)
        return self.plot("home", neutron=neutron)

    def _plot_carrier(self, key, neutron=False):
        name = self.carrier_system(key)
        state = self.state_provider()
        if not name:
            if key == "fleet":
                self.narrator.say("CarrierFleetUnknown")
                return "I don't know where your fleet carrier is."
            squad = str(getattr(state, "squadron", "") or "").strip()
            if squad:
                self.narrator.say("CarrierSquadUnknown", {"squadron": squad})
                return "I don't know where the squad carrier is."
            self.narrator.say("CarrierNoSquad")
            return "No squad carrier saved, and no squadron known."
        here = str(getattr(state, "system", "") or "")
        if here and here.casefold() == name.casefold():
            self.narrator.say("CarrierHere", {"system": name, "carrier": (str(getattr(state, "fleet_carrier_name", "") or "").strip() if key == "fleet" else "") or slot_name(key).lower()})
            return "We are already in %s." % name
        if self._busy:
            return "Already plotting."
        self._busy = True
        label = (str(getattr(state, "fleet_carrier_name", "") or "").strip() if key == "fleet" else "") or slot_name(key).lower()
        self.narrator.say("CarrierPlotting", {"destination": name, "carrier": label})
        self.spawn(lambda: self._plot_now(name, rule=not neutron))
        return "Plotting a route to the %s in %s" % (slot_name(key).lower(), name)

    def _my_favourites(self):
        return {clean(k): v for k, v in (self.settings.get("neutron.favourites", {}) or {}).items()}

    def _destination_name(self, spoken):
        spoken = _TAIL.sub("", clean(spoken)).strip()
        if spoken.startswith("the ") and spoken not in FAVOURITES:
            spoken = spoken[4:]
        if spoken in ("my target", "the target", "target", "my target destination", "target destination", "where i am going", "where i m going"):
            return self._target_in_game() or str(self.settings.get("neutron.destination", "") or "").strip()
        if spoken in ("my destination", "destination", "the destination", "my saved destination", "my usual destination"):
            return self._target_in_game() or str(self.settings.get("neutron.destination", "") or "").strip()
        mine = self._my_favourites()
        if spoken in mine:
            return mine[spoken]
        key = slot_key(spoken)
        if key in ("fleet", "squad"):
            return self.carrier_system(key)
        if key is not None:
            return str(self.settings.get("bookmarks." + key, "") or "").strip()
        return FAVOURITES.get(spoken) or tidy_system_name(spoken)

    def jump_range(self):
        try:
            manual = float(str(self.settings.get("neutron.jump_range", 0) or 0).strip())
        except ValueError:
            manual = 0.0
        if manual > 0:
            return manual
        state = self.state_provider()
        own = getattr(state, "max_jump_range", None) if state is not None else None
        if not own:
            return 0.0
        try:
            margin = float(self.settings.get("neutron.range_margin", 0.9))
        except (TypeError, ValueError):
            margin = 0.9
        return round(float(own) * margin, 2)

    def _warm_list(self):
        """Start reading her neutron list now, so it is ready while Spansh is still thinking."""
        try:
            from navigation import neutron_router
            if os.path.exists(str(neutron_router.LIST_FILE)):
                neutron_router.warm_up()
        except Exception:
            log.exception("Could not start reading the neutron list")

    def _local_route(self, here, target, rng, why="Spansh failed, so Starling's own neutron list is plotting the route"):
        """Our own neutron route. None when there is no list, no position, or no way found."""
        if not self.settings.get("neutron.local_backup", True):
            return None
        try:
            from navigation.neutron_router import shared_router
            router = shared_router()
            if not router.ready:
                return None
            state = self.state_provider()
            start = getattr(state, "star_pos", None) or self.known.get(here) or router.locate(here)
            goal = self.known.get(target) or router.locate(target)    # remembered, in the list, or worked out from the name (no internet)
            if goal is not None and not self.known.get(target):
                from navigation.system_names import canonical
                target = canonical(target, router.sectors()) or target        # "cq y f9" said aloud -> "CQ-Y f9", the way the game spells it
            if goal is None:
                try:
                    goal = self.spansh.coordinates(target)
                except Exception:
                    goal = None
            if not start or not goal:
                return None
            log.info(why)
            began = self.clock()
            route = router.route(here, tuple(start), target, tuple(goal), rng, self.supercharge())
            log.info("Her own plotter: %d jumps in %d stops, worked out in %.1f s (%s)", sum(w["jumps"] for w in route), len(route) - 1,
                     self.clock() - began, router.last_stats)
            return route
        except Exception:
            log.exception("The backup neutron plotter failed")
            return None

    def _compare_later(self, here, start, waypoints, target, rng):
        """When Spansh has answered, plot the same trip with her own list and write both jump counts to the log. Sends nothing anywhere."""
        if not self.settings.get("neutron.compare_log", True) or not start or not waypoints:
            return
        last = waypoints[-1]
        if "x" not in last:
            return
        goal, supercharge = (last["x"], last["y"], last["z"]), self.supercharge()

        def work():
            try:
                from navigation.neutron_router import shared_router
                router = shared_router()
                if not router.ready:
                    return
                began = self.clock()
                mine = router.route(here, tuple(start), target, goal, rng, supercharge)
                log.info("Plot compare: Spansh %d jumps in %d stops; her own list %d jumps in %d stops (%.1f s). Same trip, range %.1f",
                         sum(w["jumps"] for w in waypoints), len(waypoints) - 1, sum(w["jumps"] for w in mine), len(mine) - 1,
                         self.clock() - began, rng)
            except Exception as error:
                log.info("Plot compare: her own plotter could not do this trip (%s)", error)
        self.spawn(work)

    def _fuel_on_arrival(self, event):
        """Fuel watch: learns what a jump costs, and speaks up (scoop here / careful) while one of her routes is active."""
        try:
            if not self.settings.get("neutron.fuel_watch", True):
                return
            state = self.state_provider()
            left = self.follower.total_jumps_left() if self.follower.active else None
            data = dict(getattr(event, "data", None) or {})
            if not data.get("StarClass"):               # the game's FSDJump has no star class: take it from the StartJump of this jump
                charged = getattr(state, "jump_star", None)
                if charged and str(charged[0]).casefold() == str(data.get("StarSystem") or "").casefold():
                    data["StarClass"] = charged[1]
            said = self.fuel.on_jump(data, getattr(state, "fuel_capacity", None), left)
            self._companion_say(data)                    # a scoopable star in this very system (her list knows)
            if said:
                self.narrator.say(said[0], said[1])
                if said[0] in ("FuelWatchHalf", "FuelWatchNoScoop") and self.settings.get("neutron.fuel_stops", True) \
                        and self.clock() - self._replanned_at > 45:
                    self._replanned_at = self.clock()
                    self.spawn(lambda: self._replan_fuel(data))      # the warning is not enough: find a star to scoop and plot it
        except Exception:
            log.exception("Fuel watch failed")

    def _replan_fuel(self, data):
        """Mid-route: the tank is getting low and this is not a scoopable star. Put a fuel star into what is left of the route."""
        try:
            follower = self.follower
            if not follower.active:
                return
            state = self.state_provider()
            pos = data.get("StarPos") or getattr(state, "star_pos", None)    # the jump event itself carries no position: the journal state has it
            if not (isinstance(pos, (list, tuple)) and len(pos) == 3):
                log.info("Fuel re-plan: no position for %s, so no fuel stop could be worked out", data.get("StarSystem"))
                return
            level, capacity = data.get("FuelLevel"), getattr(state, "fuel_capacity", None)
            if level is None or not capacity:
                log.info("Fuel re-plan: the tank size or level is not known")
                return
            log.info("Fuel re-plan at %s: %.0f%% of the tank", data.get("StarSystem"), 100.0 * float(level) / float(capacity))
            ahead = [dict(w) for w in follower.waypoints[follower.index:]]
            here = {"system": str(data.get("StarSystem") or "here"), "jumps": 0, "x": float(pos[0]), "y": float(pos[1]), "z": float(pos[2]),
                    "neutron": str(data.get("StarClass") or "") == "N"}
            if ahead and ahead[0]["system"].casefold() == here["system"].casefold():
                ahead = ahead[1:]
            if not ahead:
                return
            mult = 6 if int(self.supercharge()) == 6 else 4
            new, added, why = plan_stops([here] + ahead, level, capacity, self.fuel.per_jump(), self.jump_range(), mult,
                                         self._fuel_finder, companion=self._companion())
            free = [w["system"] for w in new if w.get("scoop_ls")]
            if why:
                log.info("Fuel stops on the way: %s", why)
            if not added and not free:
                log.info("Fuel re-plan: no fuel stop found for the rest of the route")
                return
            self._mark_scoops(new)
            if follower.replace_tail(new[1:]):
                log.info("Fuel stops on the way: %d extra jump stop(s) %s; %d free companion scoop(s)", len(added), ", ".join(added), len(free))
                if added:
                    self.narrator.say("RouteFuelStops", {"count": len(added), "s": "" if len(added) == 1 else "s", "first": added[0]})
                follower.copy_next()
                follower.maybe_auto_plot(reason="fuel stop")
        except Exception:
            log.exception("Re-planning the fuel stops failed; the route stays as it was")

    FAR_LS = 30000           # a neutron star whose scoopable companion is this close (light seconds) is an offline fuel stop
    SAY_LS = 30000           # ...and she mentions a companion up to this far when you arrive low on fuel
    EDSM_REST = 120.0        # after EDSM fails (503, timeout) she does not ask it again for this many seconds: her own list is used
    _edsm_down_until = 0.0
    _visits = 0

    def on_scoop(self, event):
        """You really scooped fuel here: the star is proven, so it can be used as a fuel stop later (no internet needed)."""
        try:
            data = getattr(event, "data", None) or {}
            system = getattr(self.state_provider(), "system", None)
            if system and (data.get("Scooped") or 0) > 0 and self.visited.scooped(system):
                self._visits += 1
                if self._visits >= 25:
                    self._visits = 0
                    self.visited.save()
        except Exception:
            log.exception("Remembering a fuel scoop failed")

    def visited_scoop_stars(self, pos, radius):
        try:
            return self.visited.scoop_stars_near(pos, radius)
        except Exception:
            return []

    def _fuel_finder(self, pos, radius):
        """Scoopable stars near pos: EDSM (any scoopable main star), plus neutron stars from her own list that have a close
        scoopable companion. When EDSM cannot be reached her own list is used alone, so a fuel stop is still found offline."""
        found, trouble = [], None
        if self.clock() < self._edsm_down_until:
            trouble = EdsmError("EDSM is not answering right now")
        else:
            try:
                found = self._edsm.scoopable_near(pos, radius)
            except EdsmError as error:
                trouble = error
                self._edsm_down_until = self.clock() + self.EDSM_REST
        local = []
        try:
            from navigation.neutron_router import shared_router
            router = shared_router()
            if router.ready and router.has_scoop_data:
                local = router.companions_near(pos, radius, self.FAR_LS)
        except Exception:
            log.exception("Could not look in her own list for fuel stops")
        if trouble is not None:
            if not local and not self.visited_scoop_stars(pos, radius):
                raise trouble
            log.info("Fuel stops: EDSM did not answer (%s); using her own list", trouble)
        have = {c["system"].casefold() for c in found + local}
        proven = [c for c in self.visited_scoop_stars(pos, radius) if c["system"].casefold() not in have]
        if trouble is not None and not local and not proven:
            raise trouble
        return found + local + proven

    def _companion_say(self, data):
        """Arriving low on fuel at a star you cannot scoop, in a system her list says has a scoopable star: tell the Commander."""
        state = self.state_provider()
        capacity, level = getattr(state, "fuel_capacity", None), data.get("FuelLevel")
        star, system = str(data.get("StarClass") or "").strip(), str(data.get("StarSystem") or "")
        if not capacity or not isinstance(level, (int, float)) or not system or star in FUEL_SCOOPABLE:
            return
        percent = int(round(100.0 * level / float(capacity)))
        if percent >= FUEL_LOW_PERCENT or system == self._companion_said:
            return
        try:
            from navigation.neutron_router import shared_router
            router = shared_router()
        except Exception:
            return
        if not (router.ready and router.has_scoop_data):
            return
        ls = router.scoop_ls_of(system)
        if not ls or ls > self.SAY_LS:
            return
        if any(w["system"].casefold() == system.casefold() and w.get("scoop_ls") for w in self.follower.waypoints):
            return                                           # the route already says it (RouteNeutronScoop)
        self._companion_said = system
        self.narrator.say("FuelWatchCompanion", {"ls": ls, "percent": percent})

    def _companion(self):
        try:
            from navigation.neutron_router import shared_router
            router = shared_router()
            return router.scoop_ls_of if router.ready and router.has_scoop_data else None
        except Exception:
            return None

    def _add_fuel_stops(self, waypoints, rng):
        new, added = self._plan_fuel_stops(waypoints, rng)
        self._mark_scoops(new)
        return new, added

    def _mark_scoops(self, waypoints):
        """Every neutron stop whose list entry has a scoopable star close by gets "scoop_near" (light seconds), so the route map can
        show it as a small green dot. Only a picture: it changes no plan and no spoken line."""
        try:
            from navigation.neutron_router import shared_router
            router = shared_router()
            if not (router.ready and router.has_scoop_data):
                return
            for waypoint in waypoints:
                if not waypoint.get("neutron") or waypoint.get("scoop") or waypoint.get("scoop_ls"):
                    continue
                ls = router.scoop_ls_of(waypoint["system"])
                if ls and ls <= self.FAR_LS:
                    waypoint["scoop_near"] = int(ls)
        except Exception:
            log.exception("Could not mark the scoopable stars on the route")

    def _plan_fuel_stops(self, waypoints, rng):
        """Puts a scoopable fuel star in front of any neutron star the tank could not reach. (waypoints, [names added]).
        Any trouble (no internet, EDSM down, nothing found) leaves the route as it was."""
        try:
            if not self.settings.get("neutron.fuel_stops", True):
                return waypoints, []
            state = self.state_provider()
            level, capacity = getattr(state, "fuel_main", None), getattr(state, "fuel_capacity", None)
            if level is None or not capacity:
                return waypoints, []
            mult = 6 if int(self.supercharge()) == 6 else 4
            companion = None
            try:
                from navigation.neutron_router import shared_router
                router = shared_router()
                if router.ready and router.has_scoop_data:
                    companion = router.scoop_ls_of          # a neutron star with a close scoopable companion is a free stop
            except Exception:
                log.exception("Could not read the scoop column")
            new, added, why = plan_stops(waypoints, level, capacity, self.fuel.per_jump(), rng, mult, self._fuel_finder,
                                         companion=companion)
            free = [w["system"] for w in new if w.get("scoop_ls")]
            if why:
                log.info("Fuel stops: %s", why)
            if added or free:
                log.info("Fuel stops: %d extra jump stop(s) %s; %d free companion scoop(s) %s", len(added), ", ".join(added), len(free), ", ".join(free))
            return new, added + free
        except Exception:
            log.exception("Fuel stops failed; the route stays as it was")
            return waypoints, []

    def _fuel_plan(self):
        """At plot time: does the tank cover the route? Says so only when it does not."""
        try:
            if not self.settings.get("neutron.fuel_watch", True) or not self.follower.active:
                return
            state = self.state_provider()
            said = self.fuel.plan(getattr(state, "fuel_main", None), getattr(state, "fuel_capacity", None), self.follower.total_jumps_left())
            if said:
                self.narrator.say(said[0], said[1])
        except Exception:
            log.exception("Fuel plan failed")

    def _remember_arrival(self, event):
        data = getattr(event, "data", None) or {}
        system, pos = data.get("StarSystem"), data.get("StarPos")
        if system and pos and len(pos) == 3 and self.visited.learn(system, pos):
            self._visits += 1
            if self._visits >= 25:
                self._visits = 0
                self.visited.save()
        if system and pos and len(pos) == 3 and self.known.learn(system, pos):
            self._arrivals += 1
            if self._arrivals >= 25:                    # write to disk now and then, not on every jump
                self._arrivals = 0
                self.known.save()

    def _plot_now(self, name, rule=False):
        self.working += 1                                  # the hologram turns amber while she works a route out (the first one can take a while)
        try:
            self._plot_now_inner(name, rule)
        finally:
            self.working = max(0, self.working - 1)

    def _plot_now_inner(self, name, rule=False):
        try:
            state = self.state_provider()
            here = getattr(state, "system", None) if state is not None else None
            rng = self.jump_range()
            if not here:
                self.narrator.say("RouteNoLocation")
                return
            if rule:                                    # 'take me there': near = a normal route, far = neutron
                miles = self._distance_to(name) if self.plot_macro is not None else None
                if miles is not None and miles < self.normal_limit():
                    return self._plot_normal(name, miles)
                self.narrator.say("RoutePlotting", {"destination": name})
            if rng <= 0:
                self.narrator.say("RouteNoRange")
                return
            self._warm_list()
            waypoints, target, source = None, None, "spansh"
            if self.settings.get("neutron.local_first", True):
                spoken = " ".join(str(name or "").split())
                waypoints = self._local_route(here, spoken, rng, "Plotting with Starling's own neutron list first (you switched that on)")
                if waypoints is not None:
                    target, source = spoken, "own"
            if waypoints is None:
                try:
                    target = self.spansh.find_system(name)
                except SpanshError as error:
                    # Spansh is down, or has never heard of this system (nobody has been there): try our own list and the
                    # name itself, which says roughly where a system is.
                    target = " ".join(str(name or "").split())
                    waypoints = self._local_route(here, target, rng)
                    source = "own"
                    if waypoints is None:
                        raise error
                else:
                    try:
                        waypoints = self.spansh.neutron_route(
                            here, target, rng, self.settings.get("neutron.efficiency", 60), self.supercharge())
                    except SpanshError as error:
                        waypoints = self._local_route(here, target, rng)          # backup: our own list, if there is one
                        source = "own"
                        if waypoints is None:
                            raise error
            start_pos = getattr(state, "star_pos", None)
            if source == "spansh":
                self.known.learn_route(waypoints)             # every stop's position, for next time
                self._compare_later(here, start_pos, waypoints, target, rng)
            if start_pos:
                self.known.learn(here, start_pos)
            self.known.save()
            waypoints, stops = self._add_fuel_stops(waypoints, rng)
            self.follower.set_route(waypoints, target, here)
            if not self.follower.active:
                self.narrator.say("RouteArrived", {"destination": target})
                return
            self.follower.copy_next()
            note, self._route_note = self._route_note, None
            if note:                            # she was asked for a DSSA carrier: say which one (the first line may have been dropped)
                self.narrator.say("RouteReadyDssa", {**self.follower.fields(), "carrier": note["carrier"], "system": note["system"]})
            else:
                self.narrator.say("RouteReady", self.follower.fields())
            if stops:
                self.narrator.say("RouteFuelStops", {"count": len(stops), "s": "" if len(stops) == 1 else "s", "first": stops[0]})
            else:
                self._fuel_plan()
            self.follower.maybe_auto_plot()
        except SpanshError as error:
            self._route_note = None
            lost = "starting system" in str(error).lower() or self._spansh_does_not_know(here)       # Spansh can't start a route from here
            if lost and self.settings.get("neutron.emergency", True):
                self.emergency(name)
            else:
                self.narrator.say("RouteFailed", {"reason": str(error)})
        except Exception:
            log.exception("Plotting the route failed")
            self.narrator.say("RouteFailed", {"reason": "Something went wrong. The log has the details."})
        finally:
            self._busy = False

    # ---- the emergency protocol ----
    def _spansh_does_not_know(self, system):
        """True when Spansh answers that it has never heard of this system (so no route can start from here)."""
        try:
            self.spansh.find_system(system)
            return False
        except SpanshError as error:
            return str(error).startswith(("Spansh doesn't know", "I couldn't find a system like"))
        except Exception:
            return False

    def start_emergency(self):
        """'Emergency protocol': works out where you want to go (the target set in the game) and finds a way."""
        destination = self._target_in_game() or str(self.settings.get("neutron.destination", "") or "").strip()
        if not destination:
            return self.nearest_poi()          # nowhere to go yet: just get me to the nearest point of interest
        if self._busy:
            return "Already plotting."
        self._busy = True

        def work():
            try:
                self.emergency(self.spansh.find_system(destination))
            except SpanshError as error:
                self.narrator.say("RouteFailed", {"reason": str(error)})
            except Exception:
                log.exception("The emergency protocol failed")
                self.narrator.say("RouteFailed", {"reason": "Something went wrong. The log has the details."})
            finally:
                self._busy = False
        self.spawn(work)
        return "Emergency protocol: finding a known place near us."

    def nearest_poi(self):
        """'I'm lost' / 'take me to the nearest point of interest': a normal galaxy map course to the nearest known place
        (EDAstro). No neutron route is plotted from there; it is a way out of nowhere, and it works with no destination."""
        state = self.state_provider()
        position = getattr(state, "star_pos", None)
        if not position:
            self.narrator.say("EmergencyNoPosition")
            return "No position yet."
        if self._busy:
            return "Already plotting."
        self._busy = True

        def work():
            try:
                place = self.edastro.nearest(position)
                if place is None:
                    self.narrator.say("EmergencyNone")
                    return
                miles = round(distance(position, place["coords"])) if place.get("coords") else 0
                fields = {"poi": place["system"], "place": place.get("poi") or place["system"], "distance": miles or "?"}
                self.set_target(place["system"])
                plot = getattr(self.follower, "auto_plot", None)
                if plot is not None and self.settings.get("neutron.auto_plot", False):
                    self.narrator.say("PoiPlotting", fields)
                    self.schedule_plot(plot)
                else:
                    self.follower.copier(place["system"])
                    self.narrator.say("PoiManual", fields)
            except EdAstroError as error:
                self.narrator.say("RouteFailed", {"reason": str(error)})
            except Exception:
                log.exception("Finding the nearest point of interest failed")
                self.narrator.say("RouteFailed", {"reason": "Something went wrong. The log has the details."})
            finally:
                self._busy = False
        self.spawn(work)
        return "Finding the nearest point of interest."

    def emergency(self, destination):
        """Spansh can't start a route from here. Find the nearest landmark that Spansh DOES know, plot a course to it in
        the game, and (on arrival, see on_arrival) plot the neutron route from there to `destination`."""
        state = self.state_provider()
        position = getattr(state, "star_pos", None)
        if not position:
            self.narrator.say("EmergencyNoPosition")
            return False
        self.narrator.say("EmergencyStart", {"destination": destination})
        found = self._nearest_known_place(position)
        if found is None:
            self.narrator.say("EmergencyNone")
            return False
        miles = round(distance(position, found["coords"])) if found.get("coords") else 0
        self._set_emergency({"poi": found["system"], "destination": destination})
        fields = {"poi": found["system"], "place": found.get("poi") or found["system"], "distance": miles or "",
                  "destination": destination}
        self.set_target(found["system"])
        plot = getattr(self.follower, "auto_plot", None)
        if plot is not None and self.settings.get("neutron.auto_plot", False):
            self.narrator.say("EmergencyPlotting", fields)
            self.schedule_plot(plot)
        else:
            self.follower.copier(found["system"])
            self.narrator.say("EmergencyManual", fields)
        return True

    def schedule_plot(self, plot):
        threading.Timer(3.0, plot).start()

    def _nearest_known_place(self, position):
        """Ask EDAstro for the nearest landmark, then for better-rated ones, until Spansh knows the system by that exact name."""
        tried = set()
        many = getattr(self.edastro, "nearest_many", None)
        for place in (many(position) if many else []):          # the downloaded list: nearest first, so walk it in order
            if place["system"].casefold() in tried:
                continue
            tried.add(place["system"].casefold())
            try:
                exact = self.spansh.find_system(place["system"])
            except SpanshError:
                continue
            if exact.casefold() == place["system"].casefold():
                place["system"] = exact
                return place
        for rating in (None, 2, 3, 4, 5):
            try:
                place = self.edastro.nearest(position, rating)
            except EdAstroError as error:
                self.narrator.say("RouteFailed", {"reason": str(error)})
                return None
            if not place or place["system"].casefold() in tried:
                continue
            tried.add(place["system"].casefold())
            try:
                exact = self.spansh.find_system(place["system"])
            except SpanshError:
                continue
            if exact.casefold() == place["system"].casefold():
                place["system"] = exact
                return place
        return None

    def on_arrival(self, event):
        """Arrived somewhere: if it is the landmark from the emergency protocol, plot the neutron route to the real destination."""
        self._remember_arrival(event)
        self._fuel_on_arrival(event)
        waiting = self._emergency
        system = str((getattr(event, "data", None) or {}).get("StarSystem") or "")
        self._welcome_home(system)
        self._titan_tour(system)
        if not waiting or not system or system.casefold() != str(waiting.get("poi", "")).casefold():
            return
        self._set_emergency(None)
        self.narrator.say("EmergencyArrived", {"destination": waiting["destination"], "poi": system})
        if not self._busy:
            self._busy = True
            self.spawn(lambda: self._plot_now(waiting["destination"]))

    def _welcome_home(self, system):
        """Arriving in the system saved as Home (Navigation page > Bookmarks): she welcomes you back, at most once every 20 minutes."""
        home = str(self.settings.get("bookmarks.home", "") or "").strip()
        if not home or not system or home.casefold() != system.casefold():
            return
        now = self.clock()
        if self._home_said is not None and now - self._home_said < 1200:
            return
        self._home_said = now
        self.narrator.say("WelcomeHome", {"system": system})

    def _set_emergency(self, value):
        self._emergency = value
        try:
            if value:
                self.emergency_file.parent.mkdir(parents=True, exist_ok=True)
                self.emergency_file.write_text(json.dumps(value), encoding="utf-8")
            elif self.emergency_file.exists():
                self.emergency_file.unlink()
        except OSError:
            log.exception("Could not save the emergency route")

    def _load_emergency(self):
        try:
            data = json.loads(self.emergency_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) and data.get("poi") and data.get("destination") else None
        except (OSError, ValueError):
            return None


def guardian_key_in_cargo(folder):
    """True when Cargo.json (in the journal folder) lists an Ancient Key."""
    if not folder:
        return False
    try:
        from pathlib import Path
        data = json.loads((Path(folder) / "Cargo.json").read_text(encoding="utf-8", errors="ignore"))
    except (OSError, ValueError):
        return False
    return any(guardian.is_key(item.get("Name")) and int(item.get("Count", 0) or 0) > 0
               for item in data.get("Inventory") or [] if isinstance(item, dict))
