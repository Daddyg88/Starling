"""
THE QUIZ - "ask me a quiz question", "quiz me".

  "Starling, ask me a quiz question"   one question about Elite or space
  "Starling, quiz me"                  a round of five, with a score at the end
  (then just say the answer: no need for her name while a question is open)
  "hint"            she rules out one wrong answer      "skip" / "I don't know"   she tells you the answer and moves on
  "repeat the question"                                 "stop the quiz"           ends it
  "what's my quiz score"                                "ask me another"          one more question

Each question has three answers and she reads them out. You can say the answer, part of it ("full spectrum"), or "the first one", "number two",
"B". Questions are our own (config/quiz.json), the lines she says are in voicepacks/default/quiz.json. Nothing is pressed and nothing is sent anywhere.
Only short sentences count as an answer while a question is open, and a sentence that matches none of the answers is ignored, so ordinary
talk or a normal command is never taken for a wrong answer. An open question is dropped after ten minutes of quiet.
"""
import json
import random
import re
import time

from core.identity import personalise
from core.logger import get_logger
from personality.mood_engine import effective_mood

log = get_logger("quiz")

ROUND = 5
IDLE_SECONDS = 600.0
MAX_WORDS = 8
STOP_WORDS = {"the", "a", "an", "of", "is", "it", "its", "its", "and", "that", "this", "i", "think", "guess", "maybe", "say", "answer", "be",
              "would", "its", "so", "um", "uh", "hmm", "well", "probably", "pick", "go", "with", "for", "my", "to", "in", "on"}
ORDINALS = [("first", "one", "1", "a", "ay", "number one", "option one", "option a", "the first one", "first one"),
            ("second", "two", "2", "b", "bee", "be", "number two", "option two", "option b", "the second one", "second one"),
            ("third", "three", "3", "c", "see", "sea", "number three", "option three", "option c", "the third one", "third one")]
START = re.compile(r"^(?:(?:please )?(?:ask me|give me|hit me with|got|have you got|do you have) (?:a|another|one more|one|an?other|some) (?:quiz |trivia )?(?:question|one)(?: please)?|"
                   r"ask me (?:another|one more)(?: one)?(?: please)?|(?:another|one more|next) (?:quiz |trivia )?(?:question|one)(?: please)?|(?:quiz|test) me(?: again)?|quiz time|(?:lets |let us |i want to |i want a |can we |can i )?(?:play|do|have|start|try)(?: a| another| the)? (?:quiz|trivia)(?: game)?|"
                   r"start (?:a |the )?(?:quiz|trivia)|test my knowledge|trivia time|quiz question|give me a quiz)$")
ROUND_WORDS = re.compile(r"^(?:quiz me(?: again)?|quiz time|(?:lets |let us |i want to |i want a |can we |can i )?(?:play|do|have|start|try)(?: a| another| the)? (?:quiz|trivia)(?: game)?|start (?:a |the )?(?:quiz|trivia)|test my knowledge|trivia time|give me a quiz)$")
STOP = re.compile(r"^(?:(?:stop|end|quit|cancel|finish|leave) (?:the )?(?:quiz|trivia|game|questions)|no more (?:quiz|questions)|thats enough(?: questions)?|enough (?:questions|quiz)|im done with the quiz)$")
SCORE = re.compile(r"^(?:whats|what is|how(?:s| is)) my (?:quiz )?(?:score|total|record)|^how (?:many|am i doing).{0,24}(?:quiz|questions|right)|^whats the score$")
HINT = re.compile(r"^(?:(?:give me |can i have |i need |any |got )?(?:a )?(?:hint|clue)(?: please)?|help me|a little help)$")
SKIP = re.compile(r"^(?:skip(?: it| this| that| this one| that one| the question)?|pass|i (?:dont|do not) know(?: that| this)?|no idea|i give up|dunno|next(?: question| one)?|tell me the answer|whats the answer|what is the answer|reveal it|give me the answer)$")
REPEAT = re.compile(r"^(?:repeat(?: that| it| the question| the answers)?|say (?:that|it) again|(?:what was|whats) the question|again|one more time|read it again)$")


def clean(text):
    text = re.sub(r"['’]", "", (text or "").lower())
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"^(?:hey |hi |ok |okay )?(?:starling )", "", text) or text


def words_of(text):
    found = []
    for word in clean(text).split():
        if word in STOP_WORDS:
            continue
        found.append(word[:-1] if len(word) > 3 and word.endswith("s") else word)
    return found


def spoken(option):
    return option["text"] if isinstance(option, dict) else str(option)


def forms(option):
    """Every way of saying an option, as lists of words."""
    out = [words_of(spoken(option))]
    if isinstance(option, dict):
        out.extend(words_of(a) for a in option.get("alts", []))
    return [w for w in out if w]


def best_option(heard, options):
    """The index of the option the sentence names, or None. A tie or a weak match is None (she never guesses what you meant)."""
    tidy = clean(heard)
    for index, names in enumerate(ORDINALS):
        if tidy in names:
            return index
    got = set(words_of(heard))
    if not got:
        return None
    scores = []
    for option in options:
        top = 0.0
        for form in forms(option):
            top = max(top, sum(1 for w in form if w in got) / len(form))
        scores.append(top)
    best = max(scores)
    if best < 0.5 or scores.count(best) > 1:
        return None
    return scores.index(best)


class Quiz:
    speaks_reply = True

    def __init__(self, dialogue, settings, bank_path, clock=time.monotonic, rng=None):
        self.dialogue = dialogue
        self.settings = settings
        self.bank_path = bank_path
        self.clock = clock
        self.rng = rng or random.Random()
        self._bank = None
        self._order = []
        self.current = None            # {"q", "options" (shuffled), "answer", "fact", "hinted"}
        self.remaining = 0             # questions left after the open one (a round)
        self.round_total = 0
        self.round_right = 0
        self.right = 0                 # this session
        self.asked = 0
        self.touched = 0.0

    # ---- questions ----
    def bank(self):
        if self._bank is None:
            self._bank = []
            try:
                with open(self.bank_path, encoding="utf-8") as handle:
                    for item in json.load(handle).get("questions", []):
                        options = item.get("options") or []
                        if item.get("q") and len(options) == 3 and item.get("answer") in (0, 1, 2):
                            self._bank.append(item)
            except (OSError, ValueError):
                log.warning("No quiz questions found")
        return self._bank

    def _next_question(self):
        bank = self.bank()
        if not bank:
            return None
        if not self._order:
            self._order = list(range(len(bank)))
            self.rng.shuffle(self._order)
        item = bank[self._order.pop()]
        options = list(item["options"])
        right = options[item["answer"]]
        self.rng.shuffle(options)
        return {"q": item["q"], "options": options, "answer": options.index(right), "fact": item.get("fact", ""), "hinted": False}

    # ---- state ----
    def enabled(self):
        return self.settings is None or bool(self.settings.get("quiz.enabled", True))

    def active(self):
        if self.current is not None and self.clock() - self.touched > IDLE_SECONDS:
            self._drop()
        return self.current is not None

    def _drop(self):
        self.current = None
        self.remaining = 0

    # ---- her words ----
    def line(self, key, **fields):
        text = None
        if self.dialogue is not None:
            mood = effective_mood(self.settings) if self.settings is not None else ""
            found = self.dialogue.pick(key, mood, bool(self.settings.get("speech.allow_mature", False)) if self.settings is not None else False, False)
            if found is not None:
                try:
                    text = found.text.format(**fields)
                except (KeyError, IndexError, ValueError):
                    text = None
        text = text or ""
        return personalise(text, self.settings)

    def _ask(self):
        question = self._next_question()
        if question is None:
            self._drop()
            return ""
        self.current = question
        self.touched = self.clock()
        a, b, c = (spoken(o) for o in question["options"])
        return "%s %s" % (question["q"], self.line("Quiz_Options", a=a, b=b, c=c))

    # ---- hearing ----
    def try_handle(self, text):
        """For a sentence addressed to her. Returns what she says, or None when it is not for the quiz."""
        tidy = clean(text)
        if not tidy:
            return None
        if self.active():
            reply = self._while_open(tidy, text)
            if reply is not None:
                return reply
            return self._maybe_start(tidy)               # "ask me another" while one is open: she says one at a time
        if STOP.match(tidy):
            return self.line("Quiz_StopEmpty")
        if SCORE.search(tidy):
            return self._total()
        return self._maybe_start(tidy)

    def listen(self, text):
        """For a sentence NOT addressed to her while a question is open: only an answer (or hint, skip, repeat, stop) counts."""
        if not self.active():
            return None
        return self._while_open(clean(text), text)

    def _maybe_start(self, tidy):
        if not START.match(tidy):
            return None
        if not self.enabled():
            return self.line("Quiz_Disabled")
        if self.active():
            return self.line("Quiz_Again")
        if not self.bank():
            return None
        self.round_total = self.round_right = 0
        if ROUND_WORDS.match(tidy):
            self.remaining = ROUND - 1
            self.round_total = ROUND
            intro = self.line("Quiz_StartRound")
        else:
            self.remaining = 0
            self.round_total = 1
            intro = self.line("Quiz_StartOne")
        first = self._ask()
        return ("%s %s" % (intro, first)).strip() if first else None

    def _total(self):
        if not self.asked:
            return self.line("Quiz_NoneYet")
        return self.line("Quiz_Total", right=self.right, asked=self.asked)

    def _while_open(self, tidy, text):
        if not tidy:
            return None
        self.touched = self.clock()
        if STOP.match(tidy):
            return self._stop()
        if SCORE.search(tidy):
            return self._total()
        if len(tidy.split()) > MAX_WORDS:
            return None
        if HINT.match(tidy):
            return self._hint()
        if REPEAT.match(tidy):
            a, b, c = (spoken(o) for o in self.current["options"])
            return "%s %s" % (self.current["q"], self.line("Quiz_Options", a=a, b=b, c=c))
        if SKIP.match(tidy):
            return self._finish_question(None)
        picked = best_option(text, self.current["options"])
        if picked is None:
            return None
        return self._finish_question(picked)

    def _hint(self):
        if self.current["hinted"]:
            return self.line("Quiz_HintUsed")
        self.current["hinted"] = True
        wrong = [i for i in range(3) if i != self.current["answer"]]
        return self.line("Quiz_Hint", option=spoken(self.current["options"][self.rng.choice(wrong)]))

    def _finish_question(self, picked):
        current = self.current
        answer = spoken(current["options"][current["answer"]])
        self.asked += 1
        if picked is None:
            first = self.line("Quiz_Skip", answer=answer)
        elif picked == current["answer"]:
            self.right += 1
            self.round_right += 1
            first = self.line("Quiz_Right")
        else:
            first = self.line("Quiz_Wrong", answer=answer)
        parts = [first, current["fact"]]
        if self.remaining > 0:
            self.remaining -= 1
            parts.append(self.line("Quiz_Next"))
            parts.append(self._ask())
        else:
            self._drop()
            if self.round_total > 1:
                parts.append(self.line("Quiz_RoundScore", score=self.round_right, total=self.round_total))
                share = self.round_right / float(self.round_total)
                grade = "Quiz_GradeTop" if share == 1 else "Quiz_GradeGood" if share >= 0.6 else "Quiz_GradeOk" if share >= 0.4 else "Quiz_GradeLow"
                parts.append(self.line(grade))
        return " ".join(p for p in parts if p)

    def _stop(self):
        done = self.round_total - self.remaining - 1
        self._drop()
        if self.round_total > 1 and done > 0:
            return self.line("Quiz_Stop", score=self.round_right, total=done)
        return self.line("Quiz_StopEmpty")
