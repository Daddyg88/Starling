"""
THE BRAIN - she answers things you were never "supposed" to ask, without any AI model.

How it works (all of it is plain text files, tiny and instant):
  * config/brain_intents.json says which sentences mean what ("what's your favourite colour" -> Brain_FavColour).
  * voicepacks/default/brain.json holds her answers, one pool per topic, with mood variants (_Friendly, _Close,
    _Sarcastic, _Frustrated) like every other line she has. A topic can also have _More and _Why pools.
  * Some answers use the REAL game: where you are, your ship, hull and shields, how long you have been playing, the time.
  * She remembers the last topic for a couple of minutes, so "why?", "tell me more", "really?" and "what about you?" work.
  * Riddles: she asks one, waits for your guess, and tells you the answer if you give up (voicepacks/default/riddles.json).

She only uses this when you are talking to HER (wake word or push-to-talk) AND the sentence is not a game command, so it can
never steal a command. If nothing here fits, the normal "I didn't catch that" happens.
"""
import json
import random
import re
import threading
import time
from datetime import datetime

from core import lead_in, paths
from core.identity import personalise
from core.logger import get_logger
from core.ships import ship_name
from mining import commodities, minerals
from personality import freechat
from personality.knowledge import Knowledge, convert, maths
from personality.live_answers import LiveAnswers
from personality.meaning import load_meaning
from personality.mood_engine import effective_mood
from personality.smalltalk import clean
from personality.unanswered import ASK as ASK_UNANSWERED, CLEAR as CLEAR_UNANSWERED
from personality import context

log = get_logger("brain")

TOPIC_SECONDS = 150.0          # how long "why?" and "tell me more" still refer to the last answer
RIDDLE_SECONDS = 120.0
TELL_ABOUT = re.compile(r"^(?:tell me about|explain|describe|what do you know about) ")        # these are also questions for a look-up
FOLLOW_UPS = ("why", "more", "you", "really")
HISTORY_SIZE = 6               # how many of the last answers she remembers (for "say that again", "what were we talking about")
HISTORY_SECONDS = 900.0        # and for how long
HARDPOINTS_BIT = 6


def load_intents(path=None):
    """[(intent dict, [compiled patterns])]. A broken pattern is skipped (and logged), never fatal."""
    path = path or (paths.CONFIG_DIR / "brain_intents.json")
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError):
        log.exception("Could not read %s", path)
        return []
    intents = []
    for item in raw.get("intents", []):
        compiled = []
        for pattern in item.get("patterns", []):
            try:
                compiled.append(re.compile(pattern))
            except re.error:
                log.warning("Bad brain pattern for %s: %s", item.get("key"), pattern)
        if item.get("key") and compiled:
            intents.append((item, compiled))
    return intents


def strip_address(tidy):
    """Take 'hey starling,' off the front, and the lead-in and tail words people add ('ok so ... then', core/lead_in.py)."""
    tidy = re.sub(r"^(?:hey |hi |ok |okay |oi )?(?:starling )", "", tidy) or tidy
    return lead_in.trim(tidy)


ANSWER_MAX_AGE = 45.0     # an answer to a person must not go stale behind her reading their question aloud (normal lines are dropped after 8 s)

class Brain:
    def __init__(self, speech, dialogue, settings, state_provider=None, chitchat=None, facts=None, intents=None,
                 clock=time.monotonic, rng=None, now=datetime.now, mining=None, prices=None, ask=None, merit=None, services=None, stats=None, meaning=None, profile=None, llm=None, knowledge=None, lookup=None, unanswered=None, people=None, ships=None):
        self.speech = speech
        self.dialogue = dialogue
        self.settings = settings
        self.thinking = 0                         # above 0 while the AI chat is working (the hologram goes amber)
        self._ai_spoken = False                   # True when the AI answer was already said sentence by sentence
        self.state_provider = state_provider or (lambda: None)
        self.chitchat = chitchat
        self.mining = mining         # mining/tracker.py: what you have refined this session
        self.prices = prices         # mining/prices.py: where to sell it
        self.stats = stats           # memory/stats.py: visits, kills, jumps, terraformables
        self.services = services     # mining/services.py: nearest black market
        self.merit = merit           # mining/merit.py: pristine metallic rings in your Power's systems
        self.ask = ask               # personality/ask.py: asks 'the first one or the second one?' and 'shall I plot a route?'
        self.facts = facts
        self.intents = intents if intents is not None else load_intents()
        self.by_key = {item["key"]: item for item, _patterns in self.intents}
        self.meaning = meaning if meaning is not None else (load_meaning() if intents is None else None)   # rephrased questions
        self.history = []            # [(time, key, what you said, what she said)], newest last
        self.knowledge = knowledge if knowledge is not None else (Knowledge() if intents is None else None)   # personality/knowledge.py
        self.ships = ships           # personality/ships_info.py: ship stats she knows offline
        self.live = LiveAnswers()   # personality/live_answers.py: your fuel, hull, cargo... and biology payouts
        self.ship_topic = None       # (ship name, time) of the last ship she talked about
        self.people = people  # personality/people.py: friends and family she has been told about (private)
        self.unanswered = unanswered  # personality/unanswered.py: the questions she could not answer, counted
        self._tidy_unanswered()
        self.lookup = lookup         # personality/lookup.py: optional Wikipedia lookup for questions she cannot answer (off by default)
        self.llm = llm               # personality/llm.py: optional small local AI model for open chat (off by default)
        self.profile = profile       # memory/profile.py: what you have told her about yourself (likes, pets...)
        self.share_money = True      # False for the stream-chat brain: a viewer is never told the Commander's credits
        self.eoc = None              # personality/eoc.py: the squad / the East Orion Company (set by the app and the chat brain)
        self.activity = None         # personality/activity.py: her guess at what you are doing (set by the app and the chat brain)
        self.tastes = None           # personality/tastes.py: what she enjoys (set by the app), for 'what do you like?'
        self.mood_engine = None      # personality/mood_engine.py: for 'why are you in a mood?' (set by the app)
        self.topics = freechat.load_topics() if intents is None else freechat.Topics({})   # what a chatty sentence is about
        self.ai_until = 0.0          # AI chat mode (the hologram turns purple) until then
        self.chat_until = 0.0        # free chat: until when you can answer her question without saying her name
        self.chat_turns = 0          # and how many exchanges the chat has had
        self.command_vocab = None    # set of words her game commands use (so a garbled command is never answered with chat)
        self.clock = clock
        self.rng = rng or random.Random()
        self.now = now
        self.topic = None            # (key, time) of the last thing she talked about
        self.riddle = None           # (answers, text, time)
        self._riddles = None
        self._riddle_order = []

    # ---- what the runner asks ----
    def waiting(self):
        """True while she is waiting for a riddle answer (so a guess works without her name)."""
        return self.riddle is not None and self.clock() - self.riddle[2] < RIDDLE_SECONDS

    def recognises(self, text):
        """True if the sentence is one of her chat or question intents ("tell me more", "why", "where are we"). Used so a game
        command guessed from a sound-alike ("tell me more" -> "tool mode") never wins over something she can simply answer."""
        tidy = strip_address(clean(text))
        return bool(tidy) and any(pattern.search(tidy) for _item, patterns in self.intents for pattern in patterns)

    def try_handle(self, text, deliberate=True):
        """Answer. Returns what she said, or None when this wasn't something she can answer."""
        if self.dialogue is None or not self.settings.get("brain.enabled", True):
            return None
        tidy = strip_address(clean(text))
        if not tidy:
            return None
        if deliberate and freechat.is_crisis(tidy):
            return self._say_pool("Chat_Concern", {})            # someone talking about hurting themselves gets care, never banter
        if deliberate and self.eoc is not None:
            try:
                reply = self.eoc.try_handle(text)               # "tell me about the squad", "who is the EOC": her own facts, never the encyclopedia
            except Exception:
                log.exception("The company answer failed")
                reply = None
            if reply is not None:
                return reply
        if deliberate and self.profile is not None and self.settings.get("brain.profile", True):
            reply = self._profile_turn(tidy)
            if reply is not None:
                return reply
        if deliberate and self.people is not None:
            reply = self._people_turn(tidy, text)
            if reply is not None:
                return reply
        if self.waiting():
            reply = self._riddle_guess(tidy)
            if reply is not None:
                return reply
        if not deliberate:
            return None
        reply = self._self_turn(tidy)
        if reply is not None:
            return reply
        reply = self._know_first(tidy)
        if reply is not None:
            return reply
        reply = self._unanswered_report(tidy)
        if reply is not None:
            return reply
        reply = self._storage_turn(tidy)
        if reply is not None:
            return reply
        reply = self._trade_turn(tidy)
        if reply is not None:
            return reply
        reply = self._ship_turn(tidy)
        if reply is not None:
            return reply
        reply = self._live_turn(tidy)
        if reply is not None:
            return reply
        reply = self._follow_context(tidy)
        if reply is not None:
            return reply
        spoke_for = False                      # a follow-up ("tell me more") with nothing to follow up must not turn into chat
        fact_ready = self._fact_ready(tidy)    # a real fact for this question beats her chatty opinions ("what is a fleet carrier" is not "carriers are lovely")
        for item, patterns in self.intents:
            if fact_ready and not item.get("kind"):
                continue
            for pattern in patterns:
                found = pattern.search(tidy)
                if found:
                    reply = self._answer(item, found, tidy)
                    if reply is not None:
                        return reply
                    if item.get("kind") in FOLLOW_UPS + ("riddle_answer", "repeat", "recap"):
                        spoke_for = True
                    break                      # that topic had nothing to say: try the next topic
        if spoke_for:
            return None
        return self._know(tidy, text) or self._by_meaning(tidy) or self._look_up(tidy) or (self._free_chat(tidy) if deliberate else None)

    def _fact_ready(self, tidy):
        """True when this is a question and her library has a fact for it."""
        library = self.knowledge
        if library is None or not self.settings.get("brain.knowledge", True):
            return False
        try:
            from personality.knowledge import DEFINE
            if library.looks_like_question(tidy) != "question" and not DEFINE.match(tidy):
                return False
            hit = library.lookup(tidy)
            return bool(hit and hit[0] == "fact")
        except Exception:
            log.exception("Checking her facts failed")
            return False

    def _people_turn(self, tidy, raw):
        """'My friend Andrew is from Germany' (learn), 'who is Andrew?', 'where is Andrew from?', 'who do you know?', 'forget Andrew'."""
        try:
            learned = self.people.learn(tidy, raw)
            if learned is not None:
                name, relation, place, new = learned
                pool = ("people_learned_place" if place else "people_learned") if new else "people_known"
                reply = self._say(self._style_pick(pool, "{name}.").format(name=name, relation=relation, place=place))
                self._remember("People", tidy, reply)
                log.info("People: %s %s", "learned" if new else "already knew", relation)
                return reply
            hello = self.people.greet(tidy, raw)
            if hello is not None:
                if hello["name"]:
                    pool = "people_greet_again" if hello["known"] else "people_greet_name"
                else:
                    pool = "people_greet_plain"
                reply = self._say(self._style_pick(pool, "Hello.").format(name=hello["name"], relation=hello["relation"]))
                self._remember("People", tidy, reply)
                return reply
            asked = self.people.who(tidy)
            if asked is None:
                return None
            kind, data = asked
            if kind in ("who", "where"):
                if kind == "where" and not data["place"]:
                    pool = "people_where_none"
                elif kind == "where":
                    pool = "people_where"
                else:
                    pool = "people_who_place" if data["place"] else "people_who"
                text = self._style_pick(pool, "{name}.").format(**data)
            elif kind == "all":
                if not data:
                    text = self._style_pick("people_none", "Nobody yet.")
                else:
                    bits = ["%s (%s)" % (d["name"], d["relation"]) for d in data[:6]]
                    listed = bits[0] if len(bits) == 1 else ", ".join(bits[:-1]) + " and " + bits[-1]
                    text = self._style_pick("people_all", "{list}.").format(list=listed)
            elif kind == "forgot":
                text = self._style_pick("people_forgot", "Forgotten.").format(name=data)
            else:
                text = self._style_pick("people_forgot_all" if data else "people_forgot_none", "Forgotten.")
            reply = self._say(text)
            self._remember("People", tidy, reply)
            return reply
        except Exception:
            log.exception("The address book failed; carrying on")
            return None

    def _ship_turn(self, tidy):
        """'How many hardpoints does the Anaconda have?', 'which ship has the biggest cargo?' (personality/ships_info.py)."""
        if self.ships is None or not self.ships.available() or not self.settings.get("brain.knowledge", True):
            return None
        try:
            now = self.clock()
            last = self.ship_topic[0] if self.ship_topic and now - self.ship_topic[1] <= TOPIC_SECONDS else None
            state = self._state()
            current = ship_name(getattr(state, "ship", None)) if getattr(state, "ship", None) else None
            found = self.ships.answer(tidy, current=current, last=last)
            if found is None or not found[0]:
                return None
            text, ship = found
            if ship:
                self.ship_topic = (ship, now)
            reply = self._say(text)
            self._remember("Ship", tidy, reply)
            return reply
        except Exception:
            log.exception("Ship notes failed; carrying on")
            return None

    MONEY_WORDS = frozenset({"balance", "credits", "money", "cash", "rich", "wealth", "wealthy", "funds", "broke", "bank"})
    MONEY_NOT = frozenset({"price", "prices", "cost", "costs", "worth", "pays", "pay", "paid", "sell", "sells", "buy", "buys", "payout", "payouts", "per",
                           "each", "tonne", "ton", "tonnes", "value", "afford", "earn", "earned", "make", "made", "enough", "carrier"})
    SELF_WORDS = frozenset({"my", "our", "i", "we", "me", "us", "am", "commander"})
    SQUAD_WORDS = frozenset({"squad", "squadron", "eoc", "company", "wing"})
    RANK_NOT = frozenset({"engineer", "engineers", "merits", "merit", "power", "powerplay", "pledge", "pledged", "bio", "species", "planet", "star"})

    def _self_turn(self, tidy):
        """'What is my rank?' and 'how many credits do I have?': her notes of YOU (0.96.261). They used to fall through to the ship and chat
        answers ('what is my balance' got a Fer-de-Lance). Credits are never told to stream chat (share_money)."""
        try:
            words = set(tidy.split())
            if not (words & self.SELF_WORDS):
                return None
            state = self._state()
            if "rank" in words or "ranks" in words:
                if words & self.RANK_NOT:
                    return None
                if words & self.SQUAD_WORDS:
                    if self.eoc is None:
                        return None
                    rank = self.eoc.rank_of(getattr(state, "commander", None)) if getattr(state, "commander", None) else None
                    return self._say_pool("Brain_Rank_Company" if rank else "Brain_Rank_Company_Unknown", {"rank": rank or ""}, remember=True)
                from personality import ranks as rank_names
                ranks = getattr(state, "ranks", None) or {}
                asked = next((rank_names.WORDS[w] for w in tidy.split() if w in rank_names.WORDS), None)
                if asked:
                    name = rank_names.one(ranks, asked)
                    if name is None:
                        return self._say_pool("Brain_Rank_Unknown", {}, remember=True)
                    which = {"Explore": "exploration", "Soldier": "on-foot", "Exobiologist": "exobiology"}.get(asked, asked.lower() if asked != "CQC" else "CQC")
                    return self._say_pool("Brain_Rank_One", {"which": which, "rank": name}, remember=True)
                combat, trade, explore = rank_names.main_three(ranks)
                parts = [text for text in (combat and "%s in combat" % combat, trade and "%s in trade" % trade, explore and "%s in exploration" % explore) if text]
                if not parts:
                    return self._say_pool("Brain_Rank_Unknown", {}, remember=True)
                summary = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
                return self._say_pool("Brain_Rank", {"summary": summary}, remember=True)
            if (words & self.MONEY_WORDS) and not (words & self.MONEY_NOT) and (words & {"how", "what", "whats", "do", "have", "got", "am", "check", "tell", "show"}):
                if not self.share_money:
                    return self._say_pool("Brain_Balance_Private", {}, remember=True)
                balance = getattr(state, "balance", None)
                if not isinstance(balance, (int, float)):
                    return self._say_pool("Brain_Balance_Unknown", {}, remember=True)
                from personality.ships_info import say_credits
                return self._say_pool("Brain_Balance", {"credits": say_credits(int(balance))}, remember=True)
        except Exception:
            log.exception("The answer about you failed; carrying on")
        return None

    def _live_turn(self, tidy):
        """'How much fuel do I have left?', 'what's the highest exobiology payout?' (personality/live_answers.py)."""
        if self.live is None or not self.settings.get("brain.knowledge", True):
            return None
        try:
            found = self.live.answer(tidy, self._state())
            if found is None:
                return None
            key, values = found
            reply = self._say_pool(key, values, remember=True)
            if reply is not None:
                self._remember("Live", tidy, reply)
            return reply
        except Exception:
            log.exception("Live answers failed; carrying on")
            return None

    def _follow_context(self, tidy):
        """'And in Vienna?' / 'no, I meant Austria': rebuild the question before it with the new piece (personality/context.py)."""
        try:
            piece = context.piece_of(tidy)
            if piece is None:
                return None
            now = self.clock()
            last = self.history[-1] if self.history else None
            if last is None or last[1] != "Know" or now - last[0] > TOPIC_SECONDS:
                return None
            rebuilt = context.rewrite(last[2], piece)
            if rebuilt is None or rebuilt == last[2]:
                return None
            reply = self._know_first(rebuilt) or self._know(rebuilt, rebuilt)
            if reply is not None:
                log.info("Brain: follow-up %r became %r", tidy, rebuilt)
            return reply
        except Exception:
            log.exception("Follow-up failed; carrying on")
            return None

    def _tidy_unanswered(self):
        """At start-up: drop old questions, and ones she can answer now."""
        try:
            if self.unanswered is None:
                return
            library = self.knowledge
            self.unanswered.prune((lambda q: library.lookup(q) is not None) if library is not None else None)
        except Exception:
            log.exception("Could not tidy the unanswered list")

    def _note_unanswered(self, tidy):
        if self.unanswered is not None:
            try:
                self.unanswered.add(tidy)
            except Exception:
                log.exception("Could not note the unanswered question")

    def _unanswered_report(self, tidy):
        """'What couldn't you answer?' She reads out the three questions she has been asked most that she did not know."""
        if self.unanswered is not None and CLEAR_UNANSWERED.search(tidy):
            self.unanswered.clear()
            return self._say(self._style_pick("unanswered_cleared", "Done. The list of questions I couldn't answer is empty."))
        if self.unanswered is None or not ASK_UNANSWERED.search(tidy):
            return None
        top = self.unanswered.top(3)
        if not top:
            return self._say(self._style_pick("unanswered_none", "Nothing yet. I've answered everything you've asked."))
        listed = "; ".join(top)
        return self._say(self._style_pick("unanswered_some", "The ones I couldn't answer: {list}.").format(list=listed))

    def _know(self, tidy, raw):
        """Sums, conversions and facts she is SURE about (personality/knowledge.py). Nothing is ever guessed."""
        library = self.knowledge
        if self.lookup is not None and self.lookup.handle_forget(tidy) is not None:
            return self._say(self._style_pick("forgot", "I've forgotten what I looked up."))
        if library is None or not self.settings.get("brain.knowledge", True):
            return None
        try:
            style, rng = library.style, self.rng
            for work, pool in ((maths, "maths"), (convert, "units")):
                found = work(raw)
                if found is None:
                    continue
                sentence, problem = found if isinstance(found, tuple) else (found, None)
                if problem == "zero":
                    reply = self._say(rng.choice(style.get("maths_zero", ["I can't divide by zero."])))
                else:
                    reply = self._say(rng.choice(style.get(pool, ["{sum}."])).format(sum=sentence))
                self._remember("Know", tidy, reply)
                return reply
            hit = library.lookup(tidy)
            if hit is None:
                return None
            kind, data = hit
            if kind == "capital":
                mode, place, city = data
                if mode == "C":
                    text = rng.choice(library.capital_answers or ["{capital}."]).format(place=place, capital=city)
                else:
                    text = "%s is the capital of %s." % (city, place)
            elif kind == "language":
                lang, word, spoken = data
                text = rng.choice(library.lang_answers or ["{x}."]).format(lang=lang, word=word, x=spoken)
            else:
                text = data
            mood = self.mood()
            leads = style.get("leads_" + mood) or style.get("leads") or [""]
            text = rng.choice(leads) + text
            reply = self._say(text)
            self._remember("Know", tidy, reply)
            log.info("Brain: answered from what she knows (%s) %r", kind, tidy)
            return reply
        except Exception:
            log.exception("Her knowledge failed; carrying on")
            return None

    _FAVOURITE = re.compile(r"^(?:what(?:s| is)|tell me) your (?:favou?rite|fave) (?P<x>[a-z ]{2,24})$")

    def _know_first(self, tidy):
        """Things that must beat her general patterns: the time somewhere else, and her favourites."""
        library = self.knowledge
        if library is None or not self.settings.get("brain.knowledge", True):
            return None
        try:
            elsewhere = library.time_in(tidy, self.now())
            if elsewhere is not None:
                text = elsewhere[0] or self._style_pick("time_unknown", "I can't work out the time there.")
                reply = self._say(text)
                self._remember("Know", tidy, reply)
                return reply
            found = self._FAVOURITE.match(tidy)
            if found:
                mine = library.favourite(found.group("x"))
                if mine:
                    reply = self._say(mine + " " + self._style_pick("favourite_ask", "What about you?"))
                    self.chat_until = self.clock() + freechat.CHAT_WINDOW_SECONDS            # so your answer needs no name
                    self.chat_turns = 1
                    self._remember("Know", tidy, reply)
                    return reply
        except Exception:
            log.exception("Her knowledge failed; carrying on")
        return None

    def _style_pick(self, name, fallback):
        pool = (self.knowledge.style.get(name) if self.knowledge is not None else None) or [fallback]
        return self.rng.choice(pool)

    def _look_up(self, tidy):
        """A question she has no answer for: a fact saved earlier, or (if switched on) ask Wikipedia and remember the answer."""
        look = self.lookup
        if look is None:
            return None
        try:
            known = look.known(tidy)
            if known is not None:
                reply = self._say(self._style_pick("remembered", "{text}").format(text=known[1]))
                self._remember("Know", tidy, reply)
                return reply
            if self.knowledge is None or (self.knowledge.looks_like_question(tidy) != "question" and not TELL_ABOUT.match(tidy)):
                return None
            found = look.should_try(tidy)
            if found is None:
                return None
            kind, subject = found

            def work():
                try:
                    result = look.find(kind, subject)
                    if result == "offline":
                        text = self._style_pick("offline", "I can't reach the internet right now.")
                    elif result is None:
                        text = self._style_pick("not_found", "I couldn't find anything reliable on that.")
                        self._note_unanswered(tidy)
                    else:
                        title, body = result
                        text = self._style_pick("found_" + kind, "{text}").format(title=title, text=body)
                    spoken = self._say(text)
                    self._remember("Know", tidy, spoken)
                    log.info("Brain: looked up %r (%s): %s", subject, kind, "found" if isinstance(result, tuple) else result)
                    return spoken
                except Exception:
                    log.exception("The online lookup failed")
                    return None

            filler = self._style_pick("looking_ship" if kind == "ship" else "looking", "Let me look that up.")
            if look.background:
                self._say(filler)
                threading.Thread(target=work, name="lookup", daemon=True).start()
                return filler
            return work()
        except Exception:
            log.exception("Looking things up failed; carrying on")
            return None

    def _by_meaning(self, tidy):
        """No pattern fitted: is the sentence clearly a rephrasing of one of the chatty topics? (personality/meaning.py)"""
        if self.meaning is None:
            return None
        try:
            hit = self.meaning.best(tidy)
        except Exception:
            log.exception("Meaning matching failed")
            return None
        item = self.by_key.get(hit[0]) if hit else None
        if item is None or item.get("kind", "line") != "line":
            return None
        log.info("Brain: %r understood by meaning as %s (%.2f)", tidy, item["key"], hit[1])
        return self._answer(item, None, tidy)

    # ---- what you have told her about yourself (memory/profile.py) ----
    _ASK_ALL = re.compile(r"^(?:what do you know about me|what do you know of me|what can you tell me about me|do you know anything about me|what have you learned about me|what did i tell you about myself|"
                          r"what do you remember about me|what have i told you|tell me what you know about me|what do you know)$")
    _ASK_LIKES = re.compile(r"^(?:what do i (?:like|love|enjoy)|what things do i like|what am i into)$")
    _ASK_DISLIKES = re.compile(r"^(?:what do i (?:hate|dislike)|what dont i like|what things do i hate)$")
    _PET_WORDS = (r"dog|cat|puppy|kitten|hamster|rabbit|parrot|horse|bird|tortoise|guinea pig|goldfish|snake|lizard|budgie|ferret|"
                  r"dogs|cats|puppies|kittens|hamsters|rabbits|parrots|horses|birds|tortoises|guinea pigs|goldfish|snakes|lizards|budgies|ferrets|pets?")
    _ASK_PET = re.compile(r"^(?:(?:can|could) you )?(?:whats|what is|what are|whats|do you remember|do you know|remember|recall|tell me|what were) "
                          r"(?:my|the names of my|the name of my) (?:" + _PET_WORDS + r")(?:s? names?| called| named|s called)?(?: again)?$|"
                          r"^what(?:s| is| are) my pets? (?:names?|called)$|^what(?:s| is| are) (?:the )?names? of my (?:" + _PET_WORDS + r")$")
    _ASK_FAV = re.compile(r"^(?:whats|what is|do you remember) my (?:favou?rite|fave) (?P<cat>[a-z ]{3,24})$")

    @staticmethod
    def _cap(values):
        """Adds {X}: the same thing with a capital letter, for the start of a sentence."""
        values = dict(values)
        if values.get("x"):
            values["X"] = values["x"][:1].upper() + values["x"][1:]
        return values

    def _profile_turn(self, tidy):
        """Forget, recall and learn: 'forget that I like pizza', 'what do you know about me', 'I love pizza'."""
        profile = self.profile
        gone = profile.forget(tidy)
        if gone:
            return self._say_pool("Profile_ForgotAll" if gone == "all" else "Profile_ForgotOne", {})
        if self._ASK_ALL.match(tidy):
            values = profile.summary_values()
            if not values:
                return self._say_pool("Profile_Empty", {})
            texts = [self._format("Profile_Sum_" + name, values) for name in ("Likes", "Dislikes", "Pets", "Favs")
                     if name.lower() in values]
            texts = [t for t in texts if t]
            return self._say("||".join(texts)) if texts else self._say_pool("Profile_Empty", {})
        if self._ASK_LIKES.match(tidy):
            values = profile.summary_values()
            return self._say_pool("Profile_Sum_Likes", values) if "likes" in values else self._say_pool("Profile_NoLikes", {})
        if self._ASK_DISLIKES.match(tidy):
            values = profile.summary_values()
            return self._say_pool("Profile_Sum_Dislikes", values) if "dislikes" in values else self._say_pool("Profile_NoDislikes", {})
        if self._ASK_PET.match(tidy):
            if profile.pets:
                asked = re.search(r"\bmy (" + self._PET_WORDS + r")", tidy)
                word = asked.group(1).rstrip("s") if asked and asked.group(1) not in ("pet", "pets") else ""
                same = [p for p in profile.pets if not word or p["kind"].startswith(word[:3])] or list(profile.pets)
                if not any(p["name"] for p in same):
                    return self._say("You told me you have a %s, but not what it's called yet, Commander." % same[-1]["kind"])
                same = [p for p in same if p["name"]]
                if len(same) > 1:
                    names = [p["name"].capitalize() for p in same]
                    return self._say("You told me about %s and %s." % (", ".join(names[:-1]), names[-1]))
                pet = same[-1]
                return self._say_pool("Profile_PetName", {"kind": pet["kind"], "name": pet["name"].capitalize()})
            return self._say("You haven't told me their names yet, Commander. Tell me, and I'll remember them.")
        found = self._ASK_FAV.match(tidy)
        if found:
            category = found.group("cat").strip()
            if category in profile.favourites:
                return self._say_pool("Profile_FavIs", {"cat": category, "x": profile.favourites[category]})
            return self._say_pool("Profile_NoFav", {})
        learned = profile.learn(tidy)
        if learned is None:
            return None
        kind, values, new = learned
        values = self._cap(values)
        name = {"like": "Like", "dislike": "Dislike", "pet": "Pet", "fav": "Fav"}[kind]
        nameless = kind == "pet" and not values.get("name")              # 'I have a dog': she asks what it is called
        if nameless:
            name = "PetNoName"
        texts = [self._format("Profile_%s_%s" % ("Learned" if new else "Known", name), values)]
        for extra in getattr(profile, "extra_pets", []):               # 'two cats called Milo and Luna': all of them, in one go
            texts.append(self._format("Profile_Learned_PetMore", self._cap(extra)))
        if nameless:
            self.chat_until = self.clock() + freechat.CHAT_WINDOW_SECONDS      # she asked: the name can be said without her name
            self.chat_turns = 1
        elif new and self.rng.random() < 0.5:
            texts.append(self._format("Profile_Follow_" + name, values))
            self.chat_until = self.clock() + freechat.CHAT_WINDOW_SECONDS      # she asked: you can answer without her name
            self.chat_turns = 1
        texts = [t for t in texts if t]
        if not texts:
            return None
        log.info("Profile: %s %s (%s)", "learned" if new else "already knew", kind, values)
        reply = self._say("||".join(texts))
        self._remember("Profile", tidy, reply)
        return reply

    # ---- free chat (personality/freechat.py) ----
    def in_conversation(self):
        """True for a short while after she asked you something: you can answer without saying her name."""
        return (self.clock() < self.chat_until and bool(self.settings.get("brain.chat_followups", True))
                and bool(self.settings.get("brain.freechat", True)))

    def ai_mode(self):
        """True while the AI chat is the one she is talking with: she listens for your answer without her name (hologram purple)."""
        return self.clock() < self.ai_until and self.in_conversation()

    def end_ai_mode(self):
        """Back to normal: she stops waiting for chat answers. Returns True if AI chat mode was on."""
        was = self.ai_mode()
        self.ai_until = 0.0
        self.chat_until = 0.0
        self.chat_turns = 0
        return was

    def chat_window_turn(self, text):
        """Something said WITHOUT her name while she waits for an answer. Never a command. None = say nothing."""
        if not self.in_conversation() or self.dialogue is None or not self.settings.get("brain.enabled", True):
            return None
        tidy = strip_address(clean(text))
        words = freechat.words_of(tidy)
        if not words or freechat.looks_like_command(words, self._vocab()):
            return None
        return self.try_handle(text, deliberate=True)

    def _vocab(self):
        if self.command_vocab is None:
            try:
                from control.matcher import Matcher
                self.command_vocab = set(Matcher()._vocab)
            except Exception:
                log.exception("Could not load the command words for free chat")
                self.command_vocab = set()
        return self.command_vocab

    SHORT_YES = {"yes", "yeah", "yep", "yup", "sure", "definitely", "absolutely", "ok", "okay", "fine", "good", "great", "lovely"}
    SHORT_NO = {"no", "nope", "nah", "not really", "no thanks"}

    def _free_chat(self, tidy):
        """No pattern and no topic fitted: just talk. A reaction, sometimes your own words, a remark and a question back."""
        if not self.settings.get("brain.freechat", True):
            return None
        answering = self.in_conversation()
        words = freechat.words_of(tidy)
        if len(words) < (1 if answering else freechat.MIN_WORDS):
            return None
        if freechat.looks_like_command(words, self._vocab()):
            return None
        turns = self.chat_turns + 1 if answering else 1
        closing = turns > freechat.MAX_EXCHANGES
        rng, topic = self.rng, self.topics.find(tidy)
        sent = freechat.sentiment(words)
        if len(words) <= 2 and tidy in self.SHORT_YES:
            sent = 1
        parts, asked = [], False
        shaped = freechat.shape(tidy)
        ai = None if (shaped or (answering and turns > freechat.AI_MAX_EXCHANGES)) else self._ai_reply(tidy, words)
        if ai:
            self.chat_turns = turns
            self.chat_until = self.clock() + freechat.AI_WINDOW_SECONDS
            self.ai_until = self.chat_until
            self.topic = ("Chat_Generic", self.clock())
            if freechat.is_question(words):
                self._note_unanswered(tidy)                           # no fact of hers answered it: the AI made something up
            reply = ai if self._ai_spoken else self._say(ai)         # a streamed answer has already been said, sentence by sentence
            self._remember("Chat", tidy, reply)
            log.info("Brain: AI chat reply to %r (exchange %d)", tidy, turns)
            return reply
        if shaped:
            parts.append(shaped)
            asked = True
        elif freechat.is_question(words):
            parts.append(("Chat_Question_Unknown", {}))
            self._note_unanswered(tidy)
            asked = True
        else:
            word = {1: "Pos", -1: "Neg", 0: "Neu"}[sent]
            parts.append(("Chat_%s_%s" % ("Answer" if answering else "Ack", word), {}))
            if len(words) >= freechat.LONG_WORDS and not answering:
                parts[0] = ("Chat_Long", {})
            elif freechat.can_reflect(words) and not answering and rng.random() < 0.5:
                echo = freechat.flip(words)
                parts.append(("Chat_Reflect", {"echo": echo, "Echo": echo[:1].upper() + echo[1:]}))
            elif self.profile is not None and self.settings.get("brain.profile", True) and not answering and self.profile.mentions(tidy) \
                    and rng.random() < 0.6:
                kind, known = self.profile.mentions(tidy)
                parts.append(("Chat_Known_%s" % kind.capitalize(), self._cap(known)))        # "Is that Rex? Give the dog my regards."
            elif topic and rng.random() < (0.7 if sent >= 0 else 0.4):
                parts.append(("Chat_%s_Own" % topic.capitalize(), {}))
            elif rng.random() < 0.35:
                parts.append(("Chat_Own_Generic", {}))
            if not closing:
                ask = "Chat_%s_Ask" % topic.capitalize() if topic and rng.random() < 0.8 else "Chat_Ask_Generic"
                parts.append((ask, {}))
                asked = True
        if closing:
            parts = parts[:2] if len(parts) > 2 else parts
            parts.append(("Chat_Close", {}))
            asked = False
        texts = []
        values = self._values()
        for key, extra in parts:
            text = self._format(key, dict(values, **extra))
            if text:
                texts.append(text)
        if not texts:
            return None
        self.chat_turns = turns if asked else 0
        self.ai_until = 0.0
        self.chat_until = self.clock() + freechat.CHAT_WINDOW_SECONDS if asked else 0.0
        self.topic = ("Chat_%s" % (topic.capitalize() if topic else "Generic"), self.clock())
        reply = self._say("||".join(texts))
        self._remember("Chat", tidy, reply)
        log.info("Brain: free chat reply to %r (topic=%s, feeling=%d, exchange %d)", tidy, topic, sent, turns)
        return reply

    def _ai_reply(self, tidy, words):
        """The optional small local AI model. None unless it is switched on, ready and gave a clean answer."""
        llm = self.llm
        self._ai_spoken = False
        if llm is None or len(words) < 3:
            return None
        try:
            if not llm.ready():
                return None
            state = self.state_provider()
            likes, pets = None, None
            if self.profile is not None and self.settings.get("brain.profile", True):
                likes = [str(x) for x in list(getattr(self.profile, "likes", []))[-5:]] or None
                pets = [("%s the %s" % (p["name"].capitalize(), p["kind"])) if p["name"] else "a %s" % p["kind"]
                        for p in list(getattr(self.profile, "pets", []))[:6]] or None
            from personality.llm import build_messages
            situation = ""
            if self.settings.get("llm.situation", True):
                from personality.situation import situation_line
                situation = situation_line(state)                  # what is happening in the game, so her answers are grounded
            company = ""
            if self.eoc is not None:
                try:
                    company = self.eoc.summary()
                except Exception:
                    log.exception("The company summary failed")
            history = [(h[2], h[3]) for h in self._recent() if h[1] == "Chat"]
            sentences = max(1, min(4, int(self.settings.get("llm.max_sentences", 3) or 3)))
            messages = build_messages(tidy, self.mood(), getattr(state, "system", "") or "", getattr(state, "ship_model", "") or "",
                                      likes, history, pets=pets, sentences=sentences,
                                      innuendo=bool(self.settings.get("personality.innuendo", False)), mature=self._allow(),
                                      dark=bool(self.settings.get("personality.dark_humour", True)),
                                      banter=str(self.settings.get("llm.banter", "gentle") or "gentle"),
                                      glitch=self._dark_level(), situation=situation, company=company)
            on_wait = self._thinking_line if self.settings.get("brain.thinking_lines", True) else None
            self.thinking += 1
            try:
                wait_after = float(self.settings.get("brain.thinking_after", 1.5) or 1.5)
                if sentences > 1 and hasattr(llm, "reply_stream"):
                    self._ai_spoken = True                           # each sentence is said as soon as the model has written it
                    said = llm.reply_stream(messages, self._say, allow_mature=self._allow(), max_sentences=sentences,
                                            max_tokens=40 * sentences + 20, on_wait=on_wait, wait_after=wait_after,
                                            fast_start=bool(self.settings.get("llm.fast_start", True)))
                    if said is None:
                        self._ai_spoken = False
                    return said
                return llm.reply(messages, allow_mature=self._allow(), on_wait=on_wait, wait_after=wait_after)
            finally:
                self.thinking = max(0, self.thinking - 1)
        except Exception:
            log.exception("The AI chat failed; using her normal chat lines")
            return None

    def _thinking_line(self):
        """A short 'give me a second' line while the chat model works. Fights and danger do not matter: she says it anyway."""
        text = self._format("Brain_Thinking", {})
        if text is not None:
            log.info("Brain: thinking line (the chat model is taking a while)")
            self._say(text)

    # ---- answering ----
    def mood(self):
        if self.settings.get("personality.style", "personality") != "personality":
            return ""
        return effective_mood(self.settings) or ""

    def _owns_carrier(self):
        """True once the journal has shown that the Commander has a fleet carrier of their own."""
        try:
            state = self.state_provider()
            return bool(getattr(state, "fleet_carrier_callsign", None) or getattr(state, "fleet_carrier_name", None))
        except Exception:
            return False

    def _allow(self):
        return bool(self.settings.get("speech.allow_mature", False))

    def _answer(self, item, found, tidy):
        key, kind = item["key"], item.get("kind", "line")
        if kind in FOLLOW_UPS:
            return self._follow_up(kind)
        handler = getattr(self, "_do_" + kind, None)
        if handler is None:
            if key == "Brain_Carriers" and self._owns_carrier():
                key = "Brain_Carriers_Own"                  # you have one: she loves being there, she does not wish for one
            reply = self._say_pool(key, {}, remember=True)
        else:
            reply = handler(item, found, tidy)
        if reply and kind not in ("repeat", "recap"):
            self._remember(key, tidy, reply)
        return reply

    # ---- the last few things said ----
    def _remember(self, key, tidy, reply):
        now = self.clock()
        self.history = [h for h in self.history if now - h[0] < HISTORY_SECONDS][-(HISTORY_SIZE - 1):]
        self.history.append((now, key, tidy, reply))

    def _recent(self):
        now = self.clock()
        return [h for h in self.history if now - h[0] < HISTORY_SECONDS]

    def _do_repeat(self, item, found, tidy):
        """'Say that again' / 'what did you say'."""
        recent = self._recent()
        if not recent:
            return self._say_pool("Brain_Repeat_Nothing", {})
        return self._say(self._format("Brain_Repeat", {"last": recent[-1][3]}) or recent[-1][3])

    @staticmethod
    def topic_name(key):
        """'Brain_FavColour' -> 'your favourite colour'; kept simple: split the capital letters."""
        words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", key.replace("Brain_", "")).lower().split()
        words = ["favourite" if w == "fav" else w for w in words]
        return " ".join(words)

    def _do_recap(self, item, found, tidy):
        """'What were we talking about?'"""
        topics = []
        for _t, key, _said, _reply in reversed(self._recent()):
            name = self.topic_name(key)
            if name not in topics:
                topics.append(name)
        if not topics:
            return self._say_pool("Brain_Recap_None", {})
        if len(topics) == 1:
            listing = topics[0]
        else:
            listing = ", ".join(topics[:3][:-1]) + " and " + topics[:3][-1]
        return self._say_pool("Brain_Recap", {"topics": listing})

    def _format(self, key, values, mood=None):
        """A line from the pool that she has every value for (None if there isn't one)."""
        mood = self.mood() if mood is None else mood
        for _ in range(10):
            line = self.dialogue.pick(key, mood, self._allow(), False)
            if line is None:
                return None
            try:
                return line.text.format(**values)
            except (KeyError, IndexError, ValueError):
                continue
        return None

    def _say(self, text):
        text = personalise(text.replace("{name}", "Starling"), self.settings)
        if self.speech is not None and self.settings.get("speech.enabled", True):
            self.speech.say(text=text, priority="normal", event_name="brain", max_age=ANSWER_MAX_AGE)
        return text.replace("||", " ")

    def _say_pool(self, key, values, remember=False):
        text = self._format(key, values)
        if text is None:
            return None
        if remember:
            self.topic = (key, self.clock())
        return self._say(text)

    def _follow_up(self, kind):
        if self.topic is None or self.clock() - self.topic[1] > TOPIC_SECONDS:
            return None
        key = self.topic[0]
        suffix = {"why": "_Why", "more": "_More", "you": "_You", "really": "_Really"}[kind]
        generic = {"why": "Brain_WhyGeneric", "more": "Brain_MoreGeneric", "you": "Brain_YouGeneric",
                   "really": "Brain_ReallyGeneric"}[kind]
        text = self._format(key + suffix, {}) or self._format(generic, {})
        if text is None:
            return None
        self.topic = (key, self.clock())
        return self._say(text)

    # ---- the real game ----
    def _state(self):
        return self.state_provider()

    def _values(self):
        """Real things she can mention. Missing ones are left out, so a line needing them is never used."""
        state = self._state()
        values = {}
        ship = getattr(state, "ship", None)
        if ship:
            values["ship"] = ship_name(ship)
        if getattr(state, "ship_name", None):
            values["shipname"] = state.ship_name
        if getattr(state, "system", None):
            values["system"] = state.system
        if getattr(state, "docked", False) and getattr(state, "station", None):
            values["station"] = state.station
        if getattr(state, "commander", None):
            values["commander"] = state.commander
        if self.chitchat is not None:
            try:
                values.update({k: v for k, v in self.chitchat.context().items() if k in ("jumps", "distance", "minutes")})
            except Exception:
                log.exception("Could not read the trip details")
        return values

    def _do_game(self, item, found, tidy):
        """Any answer built from the game: tries <Key>_Docked first when she is docked."""
        key = item["key"]
        values = self._values()
        if item.get("needs") and any(need not in values for need in item["needs"]):
            return self._say_pool(key + "_Unknown", {}, remember=False)
        if "station" in values and self._format_exists(key + "_Docked"):
            text = self._format(key + "_Docked", values)
            if text:
                self.topic = (key, self.clock())
                return self._say(text)
        text = self._format(key, values)
        if text is None:
            return self._say_pool(key + "_Unknown", {}, remember=False)
        self.topic = (key, self.clock())
        return self._say(text)

    def _format_exists(self, key):
        return bool(self.dialogue.pool(key, "", self._allow(), False))

    # ---- mining ----
    def _do_mined(self, item, found, tidy):
        tracker = self.mining
        if tracker is None or tracker.total() == 0:
            return self._say_pool("Brain_Mined_None", {}, remember=True)
        values = {"total": tracker.total(), "best_text": tracker.best_text()}
        return self._say_pool("Brain_Mined", values, remember=True)

    @staticmethod
    def _order(tidy):
        """'nearest' when she was asked for the closest place, otherwise 'best' (highest to sell, cheapest to buy)."""
        return "nearest" if re.search(r"\b(nearest|closest|near|nearby|close by|around here|local|handy|quickest)\b", tidy) else "best"

    def _do_sellprice(self, item, found, tidy):
        """'Where should I sell the platinum?' Looks up the best nearby buyers in the background and says the answer."""
        if self.prices is None or not self.prices.enabled():
            return self._say_pool("Price_Disabled", {}, remember=False)
        trade = None if minerals.from_speech(tidy) else commodities.from_speech(tidy)
        commodity = minerals.from_speech(tidy) or (trade[0] if trade else None) or (self.mining.to_sell() if self.mining is not None else None)
        if not commodity:
            return self._say_pool("Price_Which", {}, remember=False)
        system = getattr(self._state(), "system", None)
        if not system:
            return self._say_pool("Price_NoSystem", {}, remember=False)
        material = trade[1] if trade else minerals.spoken(commodity)
        first = self._say_pool("Price_Looking", {}, remember=False)

        order = self._order(tidy)

        def done(results, ok):
            self._say_prices(material, results, ok, order)
        self.prices.lookup_async(system, commodity, done, order=order)
        return first

    _WANT_TO_BUY = re.compile(r"\b(?:buy|find|get|need|want|locate|purchase|source|stock|looking for|look for|search for|pick up|sells?|selling|cheapest|nearest|closest)\b")
    _WANT_TO_SELL = re.compile(r"\b(?:sell|offload|off load|unload|dump|get rid of)\b")

    def _trade_turn(self, tidy):
        """'find me narcotics', 'I want to buy battle weapons', 'where can I sell slaves': a trade good plus a wish to buy or sell.
        This must come before the chatty topics, or "I want to buy" is taken for a question about carriers."""
        if self.prices is None or not commodities.from_speech(tidy):
            return None
        if self._WANT_TO_SELL.search(tidy):
            return self._do_sellprice({}, None, tidy)
        if self._WANT_TO_BUY.search(tidy):
            return self._do_buyprice({}, None, tidy)
        return None

    @staticmethod
    def _commodity_from(tidy):
        """'where can i buy some liquid oxygen' -> ('liquidoxygen', 'Liquid Oxygen'). Minerals use their known names."""
        known = minerals.from_speech(tidy)
        if known:
            return known, minerals.spoken(known)
        trade = commodities.from_speech(tidy)
        if trade:
            return trade
        found = re.search(r"\b(?:buy|get|find|purchase|sells?|selling|cheapest|pick up|priced?)\s+(?:some |any |the |a |an |more |lowest |best )*([a-z ]{3,30}?)(?: near| around| close| here| nearby| in | for | at | from | please|$)", tidy)
        if not found:
            return None, ""
        words = [w for w in found.group(1).split() if w not in ("some", "any", "the", "a", "an", "my", "our", "price", "prices", "priced")]
        if not words:
            return None, ""
        return "".join(words), " ".join(w.capitalize() for w in words)

    def _do_stats(self, item, found, tidy):
        """'How many kills have I got?', 'how many times have I been here?': answers from her own counts."""
        keeper = self.stats
        if item.get("topic") == "system_finds":
            return self._system_finds()                   # from the Scan events, not from her counts
        if keeper is None or not self.settings.get("stats.enabled", True):
            return self._say_pool("Stats_Off", {}, remember=False)
        topic = item.get("topic")
        if topic == "visits":
            system = getattr(self._state(), "system", None)
            if not system:
                return self._say_pool("Service_NoSystem", {}, remember=False)
            count, last = keeper.visit_info(system)
            if count <= 1:
                return self._say_pool("Stats_VisitFirst", {"System": system}, remember=True)
            return self._say_pool("Stats_Visits", {"System": system, "Count": count,
                                                   "Last": (" The last time was on %s." % last) if last else ""}, remember=True)
        if topic == "kills":
            if keeper.kills_total == 0:
                return self._say_pool("Stats_KillsNone", {}, remember=True)
            return self._say_pool("Stats_Kills", {"Today": keeper.kills_today(), "Total": "{:,}".format(keeper.kills_total)}, remember=True)
        if topic == "jumps":
            if keeper.jumps_total == 0:
                return self._say_pool("Stats_JumpsNone", {}, remember=True)
            return self._say_pool("Stats_Jumps", {"Today": keeper.jumps_today(), "Total": "{:,}".format(keeper.jumps_total)}, remember=True)
        if topic == "terra":
            count = len(keeper.terraformable)
            return self._say_pool("Stats_Terra" if count else "Stats_TerraNone", {"Count": count}, remember=True)
        return None

    def _system_finds(self):
        """'What was the terraformable world in this system?': from the bodies she was told about by the Scan events."""
        state = self._state()
        system = getattr(state, "system", "") or ""
        here = [(name, info["kind"]) for name, info in (getattr(state, "notable", None) or {}).items() if info.get("system", "") == system]
        if not here:
            return self._say("Nothing worth a mention scanned in this system yet, Commander. I only know what the scanner has shown me.")
        from journal.bio_predict import short_body
        spoken = ["%s, %s %s" % (short_body(name, system), "an" if kind[0] in "aeiou" else "a", kind) for name, kind in here[:4]]
        more = len(here) - len(spoken)
        text = "Worth remembering here: " + "; ".join(spoken) + ("; and %d more." % more if more > 0 else ".")
        return self._say(text)

    def _dark_level(self):
        try:
            if not self.settings.get("personality.dark_side", True):
                return 0
            from journal.notoriety import ship_level
            return ship_level(self._state())
        except Exception:
            return 0

    def _do_notcleaned(self, item, found, tidy):
        """'My ship is not clean': she guessed a Record Cleaner wrongly (journal/clean_watch.py), or you never cleaned it. The mark goes back."""
        from journal.notoriety import undo_clean_current_ship
        restored = undo_clean_current_ship(self._state())
        callback = getattr(self, "on_not_cleaned", None)
        if callback is not None:
            try:
                callback()
            except Exception:
                log.debug("ignored error (line 1098)", exc_info=True)
                pass
        return self._say_pool("Brain_NotCleaned" if restored else "Brain_NotCleaned_Fresh", {}, remember=False)

    _STORE_ASK = re.compile(r"^(?:where (?:did i (?:park|store|leave|put|keep)|have i (?:parked|stored|left|put|kept)|is|are|s) )(?:my |the |our )(.+)$")
    _STORE_VERB = re.compile(r"\b(?:park|parked|store|stored|leave|left|put|keep|kept)\b")

    def _storage_turn(self, tidy):
        """'Where did I park my Python?' / 'where is my frame shift drive?': from the ships and modules the game listed the last time you opened
        those screens (journal/storage.py). A question about something else ('where is my carrier') is left alone."""
        match = self._STORE_ASK.match(tidy)
        if not match:
            return None
        book = getattr(self._state(), "storage", None)
        asked_to_find_stored = bool(self._STORE_VERB.search(tidy))
        ships = book.find_ships(match.group(1)) if book is not None else []
        modules = [] if ships or book is None else book.find_modules(match.group(1))
        if not ships and not modules:
            if not asked_to_find_stored:
                return None
            return self._say_pool("Brain_Store_Unknown" if book is None or not book.seen else "Brain_Store_NotFound", {}, remember=False)
        if ships:
            def show(ship):
                label = ship.get("name") or ship.get("type")
                where = book.where(ship)
                if not ship.get("here") and ship.get("price"):
                    where += ", transfer %s credits" % "{:,}".format(int(ship["price"])) + (", about %d minutes" % ship["minutes"] if ship.get("minutes") else "")
                return label, where
            if len(ships) == 1:
                label, where = show(ships[0])
                return self._say_pool("Brain_Store_Ship", {"ship": label, "where": where}, remember=False)
            parts = ["%s: %s" % show(s) for s in ships[:4]]
            return self._say_pool("Brain_Store_Ship_Many", {"count": len(ships), "list": "; ".join(parts)}, remember=False)
        if len(modules) == 1:
            return self._say_pool("Brain_Store_Module", {"module": modules[0]["name"], "where": "in storage " + book.where(modules[0])}, remember=False)
        parts = ["%s %s" % (m["name"], book.where(m)) for m in modules[:4]]
        return self._say_pool("Brain_Store_Module_Many", {"count": len(modules), "list": "; ".join(parts)}, remember=False)

    def _carrier_label(self):
        state = self._state()
        return getattr(state, "fleet_carrier_name", None) or "Your carrier"

    def _do_carrierfuel(self, item, found, tidy):
        fuel = getattr(self._state(), "carrier_fuel", None)
        if fuel is None:
            return self._say_pool("Brain_Carrier_Fuel_Unknown", {}, remember=False)
        return self._say_pool("Brain_Carrier_Fuel", {"carrier": self._carrier_label(), "fuel": "{:,}".format(fuel)}, remember=False)

    def _do_carriermoney(self, item, found, tidy):
        balance = getattr(self._state(), "carrier_balance", None)
        if balance is None:
            return self._say_pool("Brain_Carrier_Money_Unknown", {}, remember=False)
        return self._say_pool("Brain_Carrier_Money", {"carrier": self._carrier_label(), "balance": "{:,}".format(balance)}, remember=False)

    def _do_goals(self, item, found, tidy):
        goals = [g for g in (getattr(self._state(), "community_goals", None) or []) if not g.get("complete")]
        if not goals:
            return self._say_pool("Brain_Goals_None", {}, remember=False)
        parts = []
        for goal in goals[:4]:
            text = goal["title"] + (" in %s" % goal["system"] if goal.get("system") else "")
            text += ", you've given %s" % "{:,}".format(goal["contributed"]) if goal.get("contributed") else ", you haven't joined"
            parts.append(text)
        return self._say_pool("Brain_Goals", {"list": "; ".join(parts)}, remember=False)

    def _do_notoriety(self, item, found, tidy):
        """'How notorious is my ship?' Notoriety is never in the journal, so every answer says how sure she is (journal/notoriety.py how_sure):
        what she counted herself is 'I think', what she only guessed is 'I'm guessing', and with no ship number yet she says she does not know."""
        from journal.notoriety import how_sure, ship_level
        state = self._state()
        sure = how_sure(state)
        level = ship_level(state)
        if sure == "unknown":
            key = "Brain_Noto_Unknown"
        elif sure == "guess":
            key = "Brain_Noto_Guess_Marked" if level > 0 else "Brain_Noto_Guess_Clean"
        elif level > 0:
            key = "Brain_Noto_Seen"
        else:
            key = "Brain_Noto_Clean"
        return self._say_pool(key, {"level": level}, remember=False)

    def _do_cleaned(self, item, found, tidy):
        """'I cleaned my ship': the game writes nothing to the journal when a Record Cleaner works, so this is how she finds out. It ends the
        'being wanted' mood drain for the ship you are flying (journal/notoriety.py)."""
        from journal.notoriety import clear_current_ship, ship_is_wanted
        state = self._state()
        was_wanted = ship_is_wanted(state)
        clear_current_ship(state)
        callback = getattr(self, "on_cleaned", None)
        if was_wanted and callback is not None:
            try:
                callback()                       # the mood engine counts it as relief (event ShipCleaned)
            except Exception:
                log.debug("ignored error (line 1113)", exc_info=True)
                pass
        return self._say_pool("Brain_Cleaned", {}, remember=False)

    def _do_service(self, item, found, tidy):
        """'Where is the nearest material trader / black market / tech broker?' Looks it up on Spansh in the background."""
        if item.get("service") == "Interstellar Factors Contact":
            return self._say_pool("Service_Removed", {}, remember=False)       # taken out of the game in Law and Disorder
        if self.services is None or not self.services.enabled():
            return self._say_pool("Service_Disabled", {}, remember=False)
        system = getattr(self._state(), "system", None)
        if not system:
            return self._say_pool("Service_NoSystem", {}, remember=False)
        service, spoken = item.get("service"), item.get("spoken") or "place"
        if not service:
            return None
        first = self._say_pool("Service_Looking", {"Service": spoken}, remember=False)
        from mining.services import names_for
        if service == "Record Cleaner":
            self.services.lookup_async(system, lambda stations, ok: self._say_record_cleaner(spoken, stations, ok), names_for(service))
            return first
        self.services.lookup_async(system, lambda stations, ok: self._say_service(spoken, stations, ok), names_for(service))
        return first

    def _say_record_cleaner(self, spoken, stations, ok):
        """Record Cleaners are new and the service name is not certain, so when Spansh has none she says what she knows instead of 'nothing'."""
        if not ok or stations:
            return self._say_service(spoken, stations, ok)
        from navigation.record_cleaners import nearest_known
        state = self._state()
        options = nearest_known(getattr(state, "star_pos", None), getattr(state, "system", "") or "")
        if options:
            self._say_pool("Cleaner_FromList", {}, remember=False)                # "Spansh has none yet, so this is from my own list"
            if self.ask is not None and hasattr(self.ask, "offer_sale"):
                said = self.ask.offer_sale(spoken, options, "best", "service")      # "the first one or the second one?" then the route
                if said:
                    return said
            best = options[0]
            return self._say_pool("Cleaner_SeenBefore", {"Station": best["station"], "System": best["system"]})
        return self._say_pool("Cleaner_None", {})

    def _say_service(self, spoken, stations, ok):
        if not ok:
            return self._say_pool("Service_Offline", {})
        if not stations:
            return self._say_pool("Service_None", {"Service": spoken})
        if self.ask is not None and hasattr(self.ask, "offer_sale"):
            said = self.ask.offer_sale(spoken, stations[:2], "best", "service")      # "the first one or the second one?" then the route
            if said:
                return said
        best = stations[0]
        values = {"Service": spoken, "Station": best["station"], "Where": self._where(best), "Arrival": ""}
        if best.get("arrival"):
            values["Arrival"] = "||It is %s light seconds from the star." % "{:,}".format(best["arrival"])
        text = self._format("Service_Found", values)
        if text is None:
            return None
        if len(stations) > 1:
            second = stations[1]
            more = self._format("Service_Second", {"Station2": second["station"], "Where2": self._where(second)})
            if more:
                text += "||" + more
        return self._say(text)

    def _do_meritmining(self, item, found, tidy):
        """'I want to go merit mining': systems your Power controls with a pristine metallic ring and a station wanting 2000+ tonnes."""
        if self.merit is None or not self.merit.enabled():
            return self._say_pool("Merit_Disabled", {}, remember=False)
        state = self._state()
        power = self.merit.power(state)
        if not power:
            return self._say_pool("Merit_NoPower", {}, remember=False)
        system = getattr(state, "system", None)
        if not system:
            return self._say_pool("Merit_NoSystem", {}, remember=False)
        first = self._say_pool("Merit_Looking", {"Power": power}, remember=False)
        self.merit.lookup_async(system, power, lambda options, ok: self._say_merit(power, options, ok))
        return first

    def _say_merit(self, power, options, ok):
        if not ok:
            return self._say_pool("Merit_Offline", {})
        if not options:
            return self._say_pool("Merit_None", {"Power": power})
        if self.ask is not None and hasattr(self.ask, "offer_sale"):
            said = self.ask.offer_sale("", options[:2], "best", "merit")
            if said:
                return said
        from personality.ask import AskManager
        values = {"Power": power}
        values.update(AskManager._option_values(options[0]))
        if len(options) > 1:
            values.update(AskManager._option_values(options[1], "2"))
        text = self._format("Merit_Options" if len(options) > 1 else "Merit_OneOption", values)
        return self._say(text) if text else None

    def _do_buyprice(self, item, found, tidy):
        """'Where can I buy tritium?' Looks up the cheapest nearby sellers in the background and says the answer."""
        if self.prices is None or not self.prices.enabled():
            return self._say_pool("Price_Disabled", {}, remember=False)
        commodity, material = self._commodity_from(tidy)
        if not commodity:
            return self._say_pool("Buy_Which", {}, remember=False)
        system = getattr(self._state(), "system", None)
        if not system:
            return self._say_pool("Price_NoSystem", {}, remember=False)
        first = self._say_pool("Buy_Looking", {}, remember=False)
        order = self._order(tidy)
        self.prices.lookup_async(system, commodity, lambda results, ok: self._say_buy(material, results, ok, order),
                                 mode="buy", order=order)
        return first

    def _say_buy(self, material, results, ok, order="best"):
        if not ok:
            return self._say_pool("Price_Offline", {})
        if not results:
            return self._say_pool("Buy_None", {"Material": material})
        if self.ask is not None and hasattr(self.ask, "offer_sale"):
            said = self.ask.offer_sale(material, results[:2], order, "buy")
            if said:
                return said
        best = results[0]
        values = {"Material": material, "Price": "{:,}".format(best["price"]), "Station": best["station"],
                  "Where": self._where(best), "Stock": "{:,}".format(best.get("stock") or 0)}
        text = self._format("Buy_Found", values)
        if text is None:
            return None
        if best.get("pad"):
            text += "||%s landing pads." % best["pad"].capitalize()
        if len(results) > 1:
            second = results[1]
            more = self._format("Buy_Second", {"Price2": "{:,}".format(second["price"]), "Station2": second["station"],
                                               "Where2": self._where(second)})
            if more:
                text += "||" + more
        return self._say(text)

    @staticmethod
    def _where(result):
        distance = result.get("distance")
        if isinstance(distance, (int, float)) and distance >= 0.5:
            return "in %s, %s light years away" % (result["system"], int(round(distance)))
        return "in %s" % result["system"]

    def _say_prices(self, material, results, ok, order="best"):
        if not ok:
            return self._say_pool("Price_Offline", {})
        if not results:
            return self._say_pool("Price_None", {"Material": material})
        if self.ask is not None and hasattr(self.ask, "offer_sale"):
            said = self.ask.offer_sale(material, results[:2], order, "sell")
            if said:
                return said
        best = results[0]
        values = {"Material": material, "Price": "{:,}".format(best["price"]), "Station": best["station"],
                  "Where": self._where(best)}
        text = self._format("Price_Found", values)
        if text is None:
            return None
        if best.get("pad"):
            text += "||%s landing pads." % best["pad"].capitalize()
        if len(results) > 1:
            second = results[1]
            more = self._format("Price_Second", {"Price2": "{:,}".format(second["price"]), "Station2": second["station"],
                                                  "Where2": self._where(second)})
            if more:
                text += "||" + more
        return self._say(text)

    def _do_status(self, item, found, tidy):
        state = self._state()
        if state is None:
            return self._say_pool("Brain_Status_Unknown", {})
        hull = int(round(float(getattr(state, "hull_health", 1.0) or 0) * 100))
        values = {"hull": hull, "shields": "up" if getattr(state, "shields_up", True) else "down"}
        key = "Brain_Status_Low" if hull < 50 else ("Brain_Status_Down" if values["shields"] == "down" else "Brain_Status")
        text = self._format(key, values) or self._format("Brain_Status", values)
        if text is None:
            return None
        if getattr(state, "wanted", False):
            extra = self._format("Brain_Status_Wanted", {})
            if extra:
                text += "||" + extra
        self.topic = ("Brain_Status", self.clock())
        return self._say(text)

    def _do_whymood(self, item, found, tidy):
        """'Why are you in a mood?': what moved her mood the most lately, and whether her tastes made it count for more or less."""
        engine = self.mood_engine
        reason = engine.explain() if engine is not None and hasattr(engine, "explain") else None
        if reason is None:
            return self._say_pool("Brain_Mood_Why_Nothing", {}, remember=True)
        text = self._format("Brain_Mood_Why", {"reason": str(reason["label"]).strip().rstrip(".")})
        if text is None:
            return None
        theme = reason.get("theme")
        if theme and self.tastes is not None and self.settings.get("personality.tastes", True):
            factor, positive = float(reason.get("factor", 1.0)), float(reason.get("applied", 0)) > 0
            key = None
            if abs(factor - 1.0) >= 0.1:
                key = ("Brain_Mood_Taste_Up" if factor > 1 else "Brain_Mood_Taste_Down") if positive else ("Brain_Mood_Taste_Care" if factor > 1 else None)
            if key:
                extra = self._format(key, {"theme": self.tastes.name(theme)})
                if extra:
                    text += "||" + extra
        self.topic = ("Brain_Mood_Why", self.clock())
        return self._say(text)

    def _do_power(self, item, found, tidy):
        """Powerplay questions: which Power, your merits and rank, whose space this is, how merits are earned (events/powerplay.py)."""
        state = self._state()
        key = item["key"]
        power = getattr(state, "power", None)
        if key == "Brain_PP_How":
            return self._say_pool("Brain_PP_How", {}, remember=True)
        if key == "Brain_PP_Here":
            here = getattr(state, "system_power", None)
            system = str(getattr(state, "system", "") or "this system")
            if not here or not here.get("power"):
                return self._say_pool("Brain_PP_Here_None", {"system": system}, remember=True)
            return self._say_pool("Brain_PP_Here", {"system": system, "controlling": here["power"], "pstate": (here.get("state") or "controlled").lower()}, remember=True)
        if not power:
            return self._say_pool("Brain_PP_None", {}, remember=True)
        rank, merits, session = getattr(state, "power_rank", None), getattr(state, "power_merits", None), int(getattr(state, "merits_session", 0) or 0)
        if key == "Brain_PP_Which":
            if rank is None or merits is None:
                return self._say_pool("Brain_PP_Which_Plain", {"power": power}, remember=True)
            return self._say_pool("Brain_PP_Which", {"power": power, "rank": rank, "merits": "{:,}".format(merits)}, remember=True)
        if key == "Brain_PP_Rank":
            if rank is None:
                return self._say_pool("Brain_PP_Rank_Unknown", {}, remember=True)
            return self._say_pool("Brain_PP_Rank", {"power": power, "rank": rank}, remember=True)
        if merits is None:                                              # Brain_PP_Merits
            return self._say_pool("Brain_PP_Merits_Session" if session else "Brain_PP_Merits_Unknown", {"session": session}, remember=True)
        return self._say_pool("Brain_PP_Merits", {"power": power, "merits": "{:,}".format(merits), "session": session}, remember=True)

    def _do_bgs(self, item, found, tidy):
        """Questions about the factions of the system you are in (journal/bgs.py): who leads, who is here, wars, and how to help or hurt one."""
        from journal import bgs
        state = self._state()
        key, system = item["key"], str(getattr(state, "system", "") or "this system")
        stand = bgs.standing(state)
        if stand is None:
            return self._say_pool("Brain_BGS_None", {}, remember=True)
        leader, second = stand["leader"], stand["second"]
        base = {"system": system, "leader": leader["name"], "pct": bgs.percent(leader["influence"]),
                "second": second["name"] if second else "", "secondpct": bgs.percent(second["influence"]) if second else 0}
        if key == "Brain_BGS_Leader":
            control = stand["controlling"]
            if control and control.lower() != leader["name"].lower():
                return self._say_pool("Brain_BGS_Leader_Differs", dict(base, faction=control), remember=True)
            if second is not None and stand["gap"] < bgs.CLOSE_GAP:
                return self._say_pool("Brain_BGS_Leader_Close", dict(base, faction=leader["name"]), remember=True)
            return self._say_pool("Brain_BGS_Leader", dict(base, faction=leader["name"]), remember=True)
        if key == "Brain_BGS_List":
            top = (getattr(state, "factions", None) or [])[:4]
            parts = ["%s at %d percent" % (f["name"], bgs.percent(f["influence"])) for f in top]
            listing = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
            return self._say_pool("Brain_BGS_List", dict(base, list=listing), remember=True)
        if key == "Brain_BGS_Conflict":
            war = bgs.conflict_of(state)
            if war is None:
                return self._say_pool("Brain_BGS_Conflict_None", {}, remember=True)
            return self._say_pool("Brain_BGS_Conflict", dict(base, war=bgs.war_phrase(war["type"]), a=war["a"], b=war["b"]), remember=True)
        if key == "Brain_BGS_Flip":
            if second is None:
                return self._say_pool("Brain_BGS_Flip_None", {}, remember=True)
            return self._say_pool("Brain_BGS_Flip", base, remember=True)
        # help and hurt: which faction? 'my' = yours, else the one that owns the station you are docked at, else yours, else the leader
        words = set(tidy.split())
        mine = stand["mine"]
        docked_at = bgs.find(state, getattr(state, "station_faction", None)) if getattr(state, "docked", False) else None
        target = mine if (mine is not None and words & {"my", "our", "mine"}) else (docked_at or mine or leader)
        values = dict(base, faction=target["name"], pct=bgs.percent(target["influence"]))
        if key == "Brain_BGS_Hurt":
            return self._say_pool("Brain_BGS_Hurt", values, remember=True)
        text = self._format("Brain_BGS_Help", values)
        if text is None:
            return None
        states = {s.replace(" ", "").lower() for s in [target["state"]] + target["active"]}
        extra = None
        if target["influence"] < bgs.DANGER:
            extra = "Brain_BGS_Help_Low"
        elif states & {"war", "civilwar"}:
            extra = "Brain_BGS_Help_War"
        elif "election" in states:
            extra = "Brain_BGS_Help_Election"
        if extra:
            more = self._format(extra, values)
            if more:
                text += "||" + more
        self.topic = (key, self.clock())
        return self._say(text)

    def _do_activity(self, item, found, tidy):
        """'What do you think we're doing?': her guess from the ship, its fittings and what you have done in it (personality/activity.py)."""
        guess = self.activity.guess() if self.activity is not None and self.settings.get("personality.activity_guess", True) else None
        if guess is None:
            return self._say_pool("Brain_Activity_Unsure", {}, remember=True)
        text = self._format("Brain_Activity", {"doing": guess["doing"], "ship": guess["ship"]})
        if text is None:
            return None
        if guess["notoriety"] >= 2:
            extra = self._format("Brain_Activity_Noto", {})
            if extra:
                text += "||" + extra
        self.topic = (item["key"], self.clock())
        return self._say(text)

    def _do_likes(self, item, found, tidy):
        """'What do you like?': her real tastes (personality/tastes.py). 'What do you like about me?' keeps the old lines."""
        tastes = self.tastes
        likes = tastes.likes()[:2] if tastes is not None and self.settings.get("personality.tastes", True) else []
        if not likes or "about me" in tidy:
            return self._say_pool("Brain_GoodAt", {}, remember=True)
        values = {"likes": " and ".join(tastes.name(t) for t in likes)}
        text = self._format("Brain_Likes", values)
        if text is None:
            return None
        dislikes = tastes.dislikes()[:1]
        if dislikes:
            extra = self._format("Brain_Likes_Not", {"dislikes": tastes.name(dislikes[0])})
            if extra:
                text += "||" + extra
        self.topic = (item["key"], self.clock())
        return self._say(text)

    def _do_wanted(self, item, found, tidy):
        state = self._state()
        key = "Brain_Wanted_Yes" if getattr(state, "wanted", False) else "Brain_Wanted_No"
        return self._say_pool(key, {}, remember=True)

    def _do_time(self, item, found, tidy):
        moment = self.now()
        hour = moment.hour
        period = "morning" if 5 <= hour < 12 else "afternoon" if 12 <= hour < 17 else "evening" if 17 <= hour < 22 else "night"
        values = {"time": moment.strftime("%H:%M"), "period": period}
        return self._say_pool("Brain_Time", values, remember=True)

    def _do_date(self, item, found, tidy):
        moment = self.now()
        day = moment.day
        suffix = "th" if 10 <= day % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
        values = {"date": "%s the %d%s of %s" % (moment.strftime("%A"), day, suffix, moment.strftime("%B"))}
        return self._say_pool("Brain_Date", values, remember=True)

    def _do_suggest(self, item, found, tidy):
        state = self._state()
        flags = getattr(state, "status_flags", 0) or 0
        if float(getattr(state, "hull_health", 1.0) or 1.0) < 0.5:
            key = "Brain_Suggest_Repair"
        elif getattr(state, "wanted", False):
            key = "Brain_Suggest_Wanted"
        elif (flags >> HARDPOINTS_BIT) & 1:
            key = "Brain_Suggest_Combat"
        elif getattr(state, "docked", False):
            key = "Brain_Suggest_Docked"
        elif getattr(state, "in_supercruise", False):
            key = "Brain_Suggest_Supercruise"
        else:
            key = "Brain_Suggest_Flying"
        text = self._format(key, self._values()) or self._format("Brain_Suggest", self._values())
        if text is None:
            return None
        self.topic = ("Brain_Suggest", self.clock())
        return self._say(text)

    # ---- dice and decisions ----
    def _do_coin(self, item, found, tidy):
        return self._say_pool("Brain_Coin", {"result": self.rng.choice(["Heads", "Tails"])}, remember=True)

    def _do_dice(self, item, found, tidy):
        sides = 6
        match = re.search(r"\bd(\d{1,3})\b|(\d{1,3}) sided", tidy)
        if match:
            sides = int(match.group(1) or match.group(2))
        sides = min(max(sides, 2), 100)
        return self._say_pool("Brain_Dice", {"result": self.rng.randint(1, sides), "sides": sides}, remember=True)

    def _do_number(self, item, found, tidy):
        low, high = 1, 10
        match = re.search(r"between (\d{1,6}) and (\d{1,6})", tidy)
        if match:
            low, high = sorted((int(match.group(1)), int(match.group(2))))
        return self._say_pool("Brain_Number", {"result": self.rng.randint(low, high), "low": low, "high": high}, remember=True)

    def _do_opinion(self, item, found, tidy):
        thing = (found.groupdict().get("t") or "").strip()
        if thing in ("it", "that", "this", "them", "that one", "this one"):
            # "do you like it?" means the thing she just said; with nothing just said there is nothing to have an opinion on
            return self._say_pool("Brain_OpinionIt", {}, remember=True) if self._recent() else None
        thing = re.sub(r"^(?:the|a|an|my|your|this|that) ", "", thing)
        if not thing or len(thing) > 40 or len(thing.split()) > 5:
            return None
        return self._say_pool("Brain_Opinion", {"topic": thing}, remember=True)

    def _do_fact(self, item, found, tidy):
        if self.facts is None:
            return None
        fact = self.facts.next(str(self.settings.get("facts.topics", "all")))
        if not fact:
            return None
        intro = self._format("Brain_FactIntro", {}) or ""
        self.topic = ("Brain_Fact", self.clock())
        return self._say((intro + "||" if intro else "") + fact)

    def _do_name(self, item, found, tidy):
        return self._do_game(item, found, tidy)

    # ---- riddles ----
    def _load_riddles(self):
        if self._riddles is None:
            self._riddles = []
            folder = getattr(self.dialogue, "pack_dir", None)
            if folder is not None:
                try:
                    with open(folder / "riddles.json", encoding="utf-8") as handle:
                        self._riddles = [r for r in json.load(handle).get("riddles", []) if r.get("q") and r.get("answers")]
                except (OSError, ValueError):
                    log.warning("No riddles file found")
        return self._riddles

    def _do_riddle(self, item, found, tidy):
        riddles = self._load_riddles()
        if not riddles:
            return None
        if not self._riddle_order:
            self._riddle_order = list(range(len(riddles)))
            self.rng.shuffle(self._riddle_order)
        riddle = riddles[self._riddle_order.pop()]
        answers = [clean(a) for a in riddle["answers"]]
        intro = self._format("Brain_RiddleIntro", {}) or ""
        self.riddle = (answers, riddle.get("a") or riddle["answers"][0], self.clock())
        self.topic = ("Brain_Riddle", self.clock())
        return self._say((intro + "||" if intro else "") + riddle["q"])

    def _do_riddle_answer(self, item, found, tidy):
        """'I give up' / 'what's the answer'."""
        if self.riddle is None:
            return None
        text = self.riddle[1]
        self.riddle = None
        return self._say_pool("Brain_RiddleReveal", {"answer": text})

    def _riddle_guess(self, tidy):
        answers = self.riddle[0]
        words = " %s " % tidy
        if any((" %s " % answer) in words for answer in answers):
            self.riddle = None
            return self._say_pool("Brain_RiddleRight", {})
        return None
