"""
The RULES for stream chat. Plain Python, no network, no game: everything here is tested.

A viewer's message is one of three things:
    !starling what is a neutron star?     a question (she answers out loud)
    !lights  /  !starling night vision    one of the few actions on the list below
    anything else                         ignored

Safety, in the order it is checked:
  1. Chat is OFF unless the streamer switched it on.
  2. Only messages that start with the prefix (default !starling) or a ! command from the list below are looked at.
  3. Who may use it: everyone, subscribers or moderators (the streamer always can).
  4. Blocked words, links and very long messages are dropped.
  5. Cooldowns: one thing per viewer every N seconds, and a gap between actions and between questions overall.
  6. Actions must be switched on by the streamer AND safe right now (see action_blocker).
Chat text is NEVER treated as a free-form command. An action only happens when it matches the list exactly.
"""

import random
import re
import unicodedata
from collections import deque
from dataclasses import dataclass

from core.logger import get_logger
from streaming import events as stream_events

log = get_logger("stream_chat")

DEFAULT_PREFIX = "!starling"
MAX_QUESTION = 140
MAX_NAME = 25

# Status.json flag bits (see journal/status_reader.py)
DOCKED, LANDED, SUPERCRUISE, MASS_LOCKED, FSD_CHARGING, LAT_LONG, IN_DANGER, IN_MAIN_SHIP, FSD_JUMP = 0, 1, 4, 16, 17, 21, 22, 24, 30


@dataclass(frozen=True)
class ChatAction:
    key: str                  # also the settings name: streaming.act_<key>
    label: str                # how she says it
    phrase: str               # what is handed to her normal voice-command code (so only the player's own keys are ever pressed)
    aliases: tuple            # what a viewer can type after the !
    default_on: bool
    risky: bool = False       # gets extra checks (see action_blocker)
    help: str = ""


ACTIONS = (
    ChatAction("lights", "the ship lights", "toggle the ship lights", ("lights", "light", "spotlight"), True,
               help="Flips your ship lights"),
    ChatAction("night_vision", "night vision", "toggle night vision", ("nightvision", "night", "nv"), True,
               help="Flips night vision"),
    ChatAction("head_look", "head look", "toggle head look", ("headlook", "look"), False,
               help="Flips head look on or off. Can be annoying if chat spams it"),
    ChatAction("scoop", "the cargo scoop", "toggle the cargo scoop", ("scoop", "cargoscoop"), False,
               help="Opens or closes the cargo scoop"),
    ChatAction("gear", "the landing gear", "toggle the landing gear", ("gear", "wheels", "landinggear"), False, risky=True,
               help="Landing gear. Only works in normal space, away from planets, stations and anything big (mass lock)"),
)
BY_KEY = {a.key: a for a in ACTIONS}
BY_ALIAS = {alias: a for a in ACTIONS for alias in a.aliases}


@dataclass
class ChatMessage:
    platform: str             # "twitch" or "youtube"
    user: str
    text: str
    mod: bool = False
    sub: bool = False
    owner: bool = False
    msg_id: str = ""          # the platform's own id for this message (so a deleted message can be found and removed)
    user_id: str = ""         # the platform's id for the person (YouTube channel id), for bans
    first: bool = False       # their very first message in this channel (Twitch)
    reply_to: str = ""        # the name of the person this message replies to (Twitch)


def clean_name(name):
    """A name that is safe to say out loud: letters, digits, underscores and spaces only."""
    name = re.sub(r"[^A-Za-z0-9_ ]", "", str(name or "")).strip()
    return name[:MAX_NAME] or "someone"


def spoken_name(name):
    """A viewer name the way a person would say it: 'Dark_Wolf99' -> 'Dark Wolf 99', 'xXSpaceCowboyXx' -> 'Space Cowboy',
    'GavTheGreat' -> 'Gav The Great'. Only used for speech; the chat log keeps the real name."""
    name = clean_name(name)
    if re.match(r"^[xX]{2}[A-Z]", name):                          # xXNameXx decoration
        name = name[2:]
    name = re.sub(r"(?<=[a-z])[xX]{2}$", "", name)
    name = name.replace("_", " ")
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)             # camelCase -> words
    name = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", name)        # HTMLFan -> HTML Fan
    name = re.sub(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", name)
    name = re.sub(r"\b(\d{5,})\b", lambda m: " ".join(m.group(1)), name)   # long number runs: digit by digit
    name = re.sub(r"\s+", " ", name).strip()
    return name or "someone"


_EMOTICON = re.compile(r"(?:(?<=\s)|^)[:;=][-']?[)(DPpOo3/\\|]+(?=\s|$)")


def tidy(text):
    """One tidy line: no control characters, no emoji and no :D style faces (she would read them out loud)."""
    text = re.sub(r"[\x00-\x1f\x7f]", " ", str(text or ""))
    text = "".join(ch for ch in text if unicodedata.category(ch) not in ("So", "Cs", "Co", "Cn"))
    text = _EMOTICON.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def parse(text, prefix=DEFAULT_PREFIX):
    """('ask', question) or ('action', key) or None."""
    text = tidy(text)
    prefix = (tidy(prefix) or DEFAULT_PREFIX).lower()
    low = text.lower()
    if low == prefix or low.startswith(prefix + " ") or low.startswith(prefix + ",") or low.startswith(prefix + ":"):
        rest = text[len(prefix):].lstrip(" ,:-")
        if not rest:
            return None
        squashed = re.sub(r"[^a-z]", "", rest.lower())              # "night vision" -> "nightvision"
        if len(rest.split(" ")) <= 2 and squashed in BY_ALIAS:
            return ("action", BY_ALIAS[squashed].key)
        return ("ask", rest)
    if text.startswith("!") and len(text) > 1:
        word = re.sub(r"[^a-z]", "", text[1:].split(" ")[0].lower())
        if word in BY_ALIAS and len(text.split(" ")) <= 3:
            return ("action", BY_ALIAS[word].key)
    return None


QUESTION_WORDS = frozenset("what whats why how hows when where who which can could do does did is are was will would should".split())
CHIME_MIN_WORDS = 4
CHIME_MAX_CANDIDATES = 12


# "can you plot a course", "take me to Colonia", "open the galaxy map": chat may ASK things but may not make her DO things (0.96.260)
ACTION_VERBS = ("plot", "set", "take", "navigate", "fly", "go", "head", "open", "close", "deploy", "retract", "toggle", "turn", "switch", "fire",
                "launch", "dock", "request", "start", "begin", "cancel", "stop", "boost", "jump", "engage", "lower", "raise", "press", "push", "hit",
                "select", "use", "drop", "eject", "scoop", "land", "lift", "buy", "sell", "save", "bookmark", "mark", "send", "call", "hack", "enable", "disable",
                "shut", "activate", "charge", "target", "scan", "honk", "mute", "unmute", "quiet", "reboot", "restart", "reset", "delete", "forget", "remember")
_COURTESY = re.compile(r"^(?:(?:hey|hi|ok|okay|so|and|please|starling|commander|cmdr)[ ,]+)*(?:(?:can|could|would|will) you(?: please)?|i want you to|i need you to|you should|let s|lets|go ahead and|please)?[ ,]*")


def is_action_request(text):
    """True when a chat message is asking her to DO something (plot a course, open a panel, deploy something...). Questions that merely start
    with a courtesy ("can you tell me ...") are not actions. Used only on the free-text question path; the listed ! actions are separate."""
    plain = re.sub(r"[^a-z0-9 ]+", " ", str(text or "").lower().replace("'", ""))
    plain = re.sub(r"\s+", " ", plain).strip()
    plain = _COURTESY.sub("", plain, count=1).strip()
    first = plain.split(" ", 1)[0] if plain else ""
    if first in ("tell", "show", "say", "explain", "describe", "give", "list", "name"):
        return False
    return first in ACTION_VERBS


def looks_like_question(text):
    """True for a normal chat question she could jump in on without being asked: it ends in a question mark, starts with a question
    word, is a sensible length and is not a command, a mention of another viewer or a link."""
    text = tidy(text)
    if not text.endswith("?") or len(text) > MAX_QUESTION or text[:1] in ("!", "@", "/"):
        return False
    if re.search(r"https?://|www\.|\.com\b", text):
        return False
    words = re.sub(r"[^a-z' ]", " ", text.lower()).split()
    return len(words) >= CHIME_MIN_WORDS and words[0].replace("'", "") in QUESTION_WORDS


def is_salute(text):
    """True when the message contains the Elite salute 'o7' as a word, in a message of any length (viewers write it in hellos and goodbyes:
    'o7', 'hi Starling o7', 'great stream everyone o7'). 'go7', '07' and 'o70' do not count."""
    return re.search(r"(?<![a-z0-9])o7(?![a-z0-9])", tidy(text).lower()) is not None


def has_blocked_word(text, blocked):
    low = " " + re.sub(r"[^a-z0-9 ]", " ", str(text or "").lower()) + " "
    low = re.sub(r"\s+", " ", low)
    for word in blocked:
        word = re.sub(r"[^a-z0-9 ]", "", word.lower()).strip()
        if word and (" %s " % word) in low:
            return True
    return False


def split_words(raw):
    return [w.strip() for w in re.split(r"[,;\n]", str(raw or "")) if w.strip()][:100]


def flag(state, bit):
    flags = getattr(state, "status_flags", None)
    return bool(flags is not None and (int(flags) >> bit) & 1)


def action_blocker(action, state):
    """None when it is safe to do this now, otherwise a short reason."""
    if state is None or getattr(state, "game_quit", False):
        return "the game isn't running"
    if getattr(state, "gui_focus", 0):
        return "a menu is open"
    if not flag(state, IN_MAIN_SHIP):
        return "not in the ship"
    if flag(state, FSD_JUMP):
        return "mid-jump"
    if action.risky:
        if flag(state, DOCKED) or flag(state, LANDED):
            return "docked or landed"
        if flag(state, SUPERCRUISE):
            return "in supercruise"
        if flag(state, MASS_LOCKED) or flag(state, LAT_LONG) or getattr(state, "latitude", None) is not None:
            return "too close to something big"
        if flag(state, IN_DANGER):
            return "in danger"
    return None


class Cooldowns:
    def __init__(self, clock):
        self.clock = clock
        self.user = {}
        self.last = {"action": -1e9, "ask": -1e9}

    def wait_user(self, user, seconds):
        left = self.user.get(user, -1e9) + seconds - self.clock()
        return max(0.0, left)

    def wait_kind(self, kind, seconds):
        return max(0.0, self.last[kind] + seconds - self.clock())

    def mark(self, user, kind):
        now = self.clock()
        self.user[user] = now
        self.last[kind] = now
        if len(self.user) > 500:                                   # never grow without limit
            for name in sorted(self.user, key=self.user.get)[:250]:
                del self.user[name]


@dataclass
class Result:
    status: str               # "done", "answered", "ignored", "blocked", "cooldown", "refused", "off", "failed"
    kind: str = ""            # "ask" / "action" / ""
    user: str = ""
    text: str = ""
    note: str = ""


class ChatDirector:
    """Decides what happens to each chat message. The three `do_*` functions are the only things that touch the game or her voice."""

    def __init__(self, settings, state_provider, do_action, do_ask, say, clock, quiet_provider=None, rng=None, free_provider=None):
        self.settings = settings
        self.clock = clock
        self.quiet_provider = quiet_provider    # () -> True when she is not busy (None = never hold anything back)
        self.free_provider = free_provider      # () -> True when she is not TALKING (ignores combat and danger): used for thanks, o7 and direct questions
        self.held = deque()                     # (time, user, question) waiting for a quiet moment
        self.state_provider = state_provider
        self.rng = rng or random.Random()
        self.salutes = deque()          # (time, user) o7s waiting to be answered, oldest first
        self.candidates = deque(maxlen=CHIME_MAX_CANDIDATES)   # (time, user, question): recent chat questions she could answer unasked
        self.chime_due = None                                   # when she may next chime in (set from the first chat message)
        self.do_action = do_action      # (action) -> True when it was done
        self.do_ask = do_ask            # (user, question) -> True when she answered
        self.say = say                  # (key, fields) -> speaks one of her streaming lines
        self.cool = Cooldowns(clock)
        self.log = deque(maxlen=40)     # what happened lately, for the dashboard
        self.asked = {}                 # viewer -> how many of their questions she has answered this session (so she can say 'welcome back')
        self.pending = deque()          # (time, StreamEvent) waiting for a quiet moment to be reacted to
        self.event_last = {}            # kind -> when she last reacted to one
        self.mass_gift = {}             # gifter -> until when the single gift lines that follow a big gift are ignored
        self.chat_messages = 0          # chat messages seen this session (for the chat milestones)
        self.publish = None             # publish(event_name): tells the hologram to look flirty or happy when she thanks a viewer (set in streaming/wiring.py)
        self.chatters = set()           # different people who have chatted this session
        self.told = {"chat_messages": 0, "chat_people": 0}

    def option(self, name, default=None):
        return self.settings.get("streaming." + name, default)

    def _number(self, name, default):
        try:
            return max(0.0, float(self.option(name, default)))
        except (TypeError, ValueError):
            return float(default)

    def handle(self, message, test=False):
        if not test:
            self._count_chat(message)
        result = self._handle(message, test)
        if result.status != "ignored":
            self.log.append(result)
        return result

    def count(self, message):
        """Counts a message the stream intro took over (so milestones like '100 messages' still work)."""
        self._count_chat(message)

    def _handle(self, message, test=False):
        user = clean_name(message.user)
        if not self.option("enabled", False) and not test:
            return Result("ignored", user=user)
        parsed = parse(message.text, self.option("prefix", DEFAULT_PREFIX))
        if parsed is None:
            if self._salute(message, user):
                return Result("reacted", "salute", user, "o7")
            if not test:
                self._note_candidate(message, user)
            return Result("ignored", user=user)
        kind, what = parsed
        text = tidy(message.text)
        if not message.owner:
            who = str(self.option("who", "everyone"))
            if who == "mods" and not message.mod:
                return Result("blocked", kind, user, text, "moderators only")
            if who == "subscribers" and not (message.sub or message.mod):
                return Result("blocked", kind, user, text, "subscribers only")
        if re.search(r"https?://|www\.|\.com\b", what if kind == "ask" else ""):
            return Result("blocked", kind, user, text, "link")
        if kind == "ask":
            if not self.option("ask_enabled", True):
                return Result("blocked", kind, user, text, "questions are off")
            if len(what) > MAX_QUESTION:
                return Result("blocked", kind, user, text, "too long")
            if has_blocked_word(what, split_words(self.option("blocked_words", ""))):
                return Result("blocked", kind, user, text, "blocked word")
        else:
            action = BY_KEY[what]
            if not self.option("act_" + action.key, action.default_on):
                return Result("blocked", kind, user, text, "that action is off")
        # cooldowns (the streamer is not limited per viewer)
        if not message.owner and self.cool.wait_user(user, self._number("user_cooldown", 45)) > 0:
            return Result("cooldown", kind, user, text, "viewer cooldown")
        gap = "action_cooldown" if kind == "action" else "ask_cooldown"
        if self.cool.wait_kind(kind, self._number(gap, 20 if kind == "action" else 10)) > 0:
            return Result("cooldown", kind, user, text, "busy")
        if kind == "ask":
            if self._should_hold():
                limit = int(self._number("hold_max", 4))
                if len(self.held) >= limit:
                    return Result("blocked", kind, user, what, "too many waiting (%d)" % limit)
                self.cool.user[user] = self.cool.clock()           # the viewer's own cooldown starts now
                self.held.append((self.clock(), user, what))
                return Result("held", "ask", user, what, "waiting for a quiet moment (%d waiting)" % len(self.held))
            self.cool.mark(user, "ask")
            ok = self.do_ask(user, what)
            return Result("answered" if ok else "failed", "ask", user, what)
        reason = action_blocker(action, self.state_provider())
        if reason:
            self.say("StreamChat_Refused", {"user": spoken_name(user), "action": action.label, "reason": reason})
            return Result("refused", "action", user, action.label, reason)
        self.cool.mark(user, "action")
        self.say("StreamChat_Action", {"user": spoken_name(user), "action": action.label})
        ok = self.do_action(action)
        return Result("done" if ok else "failed", "action", user, action.label)

    def _free(self):
        """May she talk to chat now (a thank-you, an o7 back, a viewer's own question)? Not while she is speaking, but a fight or danger does NOT
        hold it back (Settings > Streaming > 'She talks to chat during fights', on by default): a streamer in combat for hours would otherwise
        never get a raid thanked. Her own chit-chat-style chime-ins stay with the stricter quiet check."""
        provider = self.free_provider if (self.free_provider is not None and self.option("talk_in_combat", True)) else self.quiet_provider
        if provider is None:
            return True
        try:
            return bool(provider())
        except Exception:
            return False

    # ---- o7: a viewer salutes, she salutes back ----
    SALUTE_MAX_WAITING = 40       # the most o7s kept waiting (a big start or end of stream); more than this are dropped
    SALUTE_MAX_AGE = 900.0        # a waiting o7 is still said up to 15 minutes later (streams start with a countdown)

    def _salute(self, message, user):
        """'o7' anywhere in a chat message gets an 'o7' back. Several people say it together at the start and end of a stream, so they
        are ALL queued and answered one at a time, whenever she is free. One per viewer every few minutes."""
        if not self.option("salute", True) or not is_salute(message.text):
            return False
        key = user.lower()
        if not message.owner:
            if self.cool.wait_user("salute:" + key, self._number("salute_user_gap", 180)) > 0:
                return False
            if any(waiting == user for _t, waiting in self.salutes):
                return False
        if len(self.salutes) >= self.SALUTE_MAX_WAITING:
            return False
        self.cool.user["salute:" + key] = self.clock()
        self.salutes.append((self.clock(), user))
        self.pump_salutes()
        return True

    def pump_salutes(self):
        """Says the OLDEST waiting o7 when she is free, a few seconds after the last one. Called about once a second."""
        if not self.salutes:
            return None
        now = self.clock()
        while self.salutes and now - self.salutes[0][0] > self.SALUTE_MAX_AGE:
            log.info("o7 from %s waited too long and was dropped", self.salutes[0][1])
            self.salutes.popleft()
        if not self.salutes:
            return None
        if not (self.option("enabled", False) and self.option("salute", True)):
            self.salutes.clear()
            return None
        if self.pending or now - self.event_last.get("salute", -1e9) < self._number("salute_gap", 3):
            return None
        if not self._free():
            return None
        _t, user = self.salutes.popleft()
        self.event_last["salute"] = now
        log.info("o7 back to %s", user)
        self.say("StreamChat_Salute", {"user": spoken_name(user)})
        return Result("reacted", "salute", user, "o7")

    # ---- chiming in: now and then she answers an ordinary chat question nobody asked her to ----
    CHIME_FRESH = 150.0        # a question older than this has moved on
    CHIME_AFTER_TALK = 30.0    # she stays out of it for this long after any chat reaction

    def _note_candidate(self, message, user):
        """Keeps a recent chat question as a possible chime-in. Same safety rules as a real question, and never the streamer's own."""
        if not self.option("chime_in", True) or not self.option("ask_enabled", True) or message.owner:
            return
        who = str(self.option("who", "everyone"))
        if (who == "mods" and not message.mod) or (who == "subscribers" and not (message.sub or message.mod)):
            return
        question = tidy(message.text)
        if not looks_like_question(question) or has_blocked_word(question, split_words(self.option("blocked_words", ""))):
            return
        if self.chime_due is None:
            self.chime_due = self.clock() + self._chime_gap()
        self.candidates.append((self.clock(), user, question))

    def _chime_gap(self):
        """How long until the next chime-in: the chosen gap, a little random so it never feels like a timer."""
        return self._number("chime_gap", 600) * self.rng.uniform(0.8, 1.4)

    def pump_chime(self):
        """Called about once a second. Rarely, when it is quiet and nothing else is waiting, answers one fresh chat question."""
        if not self.candidates:
            return None
        now = self.clock()
        while self.candidates and now - self.candidates[0][0] > self.CHIME_FRESH:
            self.candidates.popleft()
        if not self.candidates:
            return None
        if not (self.option("enabled", False) and self.option("chime_in", True) and self.option("ask_enabled", True)):
            self.candidates.clear()
            return None
        if self.chime_due is None or now < self.chime_due or self.held or self.pending:
            return None
        if self.cool.wait_kind("ask", self._number("ask_cooldown", 10)) > 0:
            return None
        if now - max(self.event_last.values(), default=-1e9) < self.CHIME_AFTER_TALK:
            return None
        try:
            if self.quiet_provider is not None and not self.quiet_provider():
                return None
        except Exception:
            return None
        fit = [c for c in self.candidates if self.cool.wait_user(c[1], self._number("user_cooldown", 45)) <= 0]
        if not fit:
            return None
        chosen = self.rng.choice(fit)
        self.candidates.remove(chosen)
        _t, user, question = chosen
        self.cool.mark(user, "ask")
        self.chime_due = now + self._chime_gap()
        ok = self.do_ask(user, question, chime=True)
        result = Result("answered" if ok else "failed", "ask", user, question, "chimed in")
        self.log.append(result)
        return result

    # ---- held questions ----
    def _should_hold(self):
        """True when a question should wait: holding is on, she is busy, or others are already waiting (first come, first served)."""
        if self.quiet_provider is None or not self.option("hold", True):
            return False
        if self.held:
            return True
        return not self._free()

    def pump(self):
        """Called about once a second. When it is quiet, answers the OLDEST held question (one at a time).
        Questions that waited too long (hold_max_age seconds, default 5 minutes) are dropped: the moment has passed."""
        if not self.held:
            return None
        now = self.clock()
        max_age = self._number("hold_max_age", 300)
        while self.held and max_age and now - self.held[0][0] > max_age:
            _t, user, question = self.held.popleft()
            self.log.append(Result("blocked", "ask", user, question, "waited too long"))
        if not self.held:
            return None
        if not self.option("enabled", False):
            self.held.clear()                                    # chat was switched off: forget them
            return None
        if self.cool.wait_kind("ask", self._number("ask_cooldown", 10)) > 0:
            return None
        if not self._free():
            return None
        _t, user, question = self.held.popleft()
        self.cool.last["ask"] = self.clock()
        ok = self.do_ask(user, question)
        result = Result("answered" if ok else "failed", "ask", user, question, "was held")
        self.log.append(result)
        return result


    # ---- subs, raids and milestones (streaming/events.py) ----
    EVENT_GAP = {"sub": 8.0, "resub": 8.0, "gift": 20.0, "raid": 60.0, "streak": 15.0, "tip": 8.0, "cheer": 8.0, "follow": 10.0, "hype": 60.0, "first": 45.0, "upgrade": 10.0, "subscriber": 30.0, "chat_messages": 120.0, "chat_people": 120.0}
    EVENT_MAX_AGE = {"raid": 600.0, "gift": 300.0, "sub": 300.0, "resub": 300.0, "tip": 300.0, "streak": 180.0, "cheer": 300.0, "follow": 300.0, "hype": 120.0, "first": 120.0, "upgrade": 300.0, "subscriber": 300.0,
                     "chat_messages": 180.0, "chat_people": 180.0}      # a milestone that is no longer news is dropped
    MAX_PENDING = 6

    def _count_chat(self, message):
        """Counts every chat message and every different person, and notes when a round number is passed."""
        if not self.option("enabled", False) or not self.option("react_milestones", True):
            return
        self.chat_messages += 1
        user = clean_name(message.user).lower()
        if user not in self.chatters and len(self.chatters) < stream_events.MAX_PEOPLE_TRACKED:
            self.chatters.add(user)
        for kind, count in (("chat_messages", self.chat_messages), ("chat_people", len(self.chatters))):
            reached = stream_events.next_milestone(kind, count, self.told[kind])
            if reached:
                self.told[kind] = reached
                self.react(stream_events.StreamEvent(kind, "", reached))

    def react(self, event, test=False):
        """A sub, raid, gift or milestone happened. She says something when it is quiet (otherwise it waits a little). Returns True if kept."""
        if event.kind not in stream_events.KINDS:
            return False
        if event.kind == "first" and not test and not self.option("welcome_first", True):
            return False
        if not test and not (self.option("enabled", False) and self.option("react", True)):
            return False
        now = self.clock()
        if event.kind == "gift":                                   # a big gift is followed by one line per gifted sub: say it once
            if event.amount > 1:
                self.mass_gift[event.user] = now + 30.0
            elif self.mass_gift.get(event.user, 0.0) > now:
                return False
            if len(self.mass_gift) > 50:
                self.mass_gift = {k: v for k, v in self.mass_gift.items() if v > now}
        if len(self.pending) >= self.MAX_PENDING:
            self.pending.popleft()                                 # the oldest news is the first to go
        self.pending.append((now, event))
        self.pump_events()
        return True

    def forget(self, user="", text=""):
        """A moderator removed a message (text given) or everything from a person (text empty): she must never answer it. Takes it out of every
        waiting list: held questions, questions she might chime in on, and o7s. Returns how many were taken out."""
        who = clean_name(user).lower() if user else ""
        wanted_text = tidy(text) if text else ""
        gone = 0

        def mine(entry_user, entry_text=""):
            if who and clean_name(entry_user).lower() != who:
                return False
            return not wanted_text or tidy(entry_text) == wanted_text or wanted_text.endswith(tidy(entry_text)) or tidy(entry_text) in wanted_text

        for name, position in (("held", 1), ("candidates", 1)):
            queue_ = getattr(self, name)
            keep = [item for item in queue_ if not mine(item[position], item[position + 1])]
            gone += len(queue_) - len(keep)
            queue_.clear()
            queue_.extend(keep)
        keep = [item for item in self.salutes if not (who and clean_name(item[1]).lower() == who)]
        gone += len(self.salutes) - len(keep)
        self.salutes.clear()
        self.salutes.extend(keep)
        if who:
            keep = [item for item in self.pending if clean_name(item[1].user).lower() != who or item[1].kind in ("chat_messages", "chat_people")]
            gone += len(self.pending) - len(keep)
            self.pending.clear()
            self.pending.extend(keep)
        return gone

    def pump_events(self):
        """Says the OLDEST waiting event when she is free. Called about once a second, and whenever one arrives."""
        now = self.clock()
        while self.pending and now - self.pending[0][0] > self.EVENT_MAX_AGE.get(self.pending[0][1].kind, 300.0):
            log.info("%s from %s waited too long and was dropped", self.pending[0][1].kind, self.pending[0][1].user)
            self.log.append(Result("blocked", "event", self.pending[0][1].user, self.pending[0][1].kind, "waited too long"))
            self.pending.popleft()
        if not self.pending:
            return None
        if not self.option("enabled", False) or not self.option("react", True):
            self.pending.clear()
            return None
        _t, event = self.pending[0]
        gap = self.EVENT_GAP.get(event.kind, 10.0)
        if now - self.event_last.get(event.kind, -1e9) < gap:
            return None
        if not self._free():
            return None
        self.pending.popleft()
        log.info("reacting to %s from %s", event.kind, event.user)
        self.event_last[event.kind] = now
        fields = {"user": spoken_name(event.user), "amount": event.amount, "months": event.amount, "viewers": event.amount or "a whole crowd of", "streak": event.amount,
                  "count": event.amount, "people": event.amount, "messages": event.amount, "bits": event.amount, "platform": event.platform}
        pool = stream_events.pick_pool(event)
        if self.say(pool, fields) is False and pool != stream_events.KINDS[event.kind]:
            self.say(stream_events.KINDS[event.kind], fields)       # no bigger-sounding pool: the ordinary one
        result = Result("reacted", "event", event.user, event.kind, str(event.amount) if event.amount else "")
        self.log.append(result)
        look = stream_events.hologram_event(event)
        if look and self.publish is not None:
            try:
                self.publish(look)                                 # a flirty look or a big happy one, played in the quiet after her thank-you
            except Exception:
                log.exception("The hologram could not be told about a stream event")
        return result
