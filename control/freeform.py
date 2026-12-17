"""
FREE-FORM COMMANDS, SHADOW MODE (0.96.268): she guesses what you meant, writes the guess down, and does NOTHING with it.

The problem: her command list only knows the wordings somebody wrote ("lower the landing gear"). Say it your own way ("get the wheels
down, I'm coming in") and she misses it. A person never has to learn a script for a human copilot, so she should not need one either.

How it works, in four small steps (all on your PC, nothing is sent anywhere):
  1. Her normal matching runs first. Only a sentence she could NOT turn into a command (and her brain had no answer for) comes here.
  2. She picks the 12 to 24 commands whose words are closest to what you said (the words in her phrases, plus everyday words from
     config/freeform_hints.json). A small model cannot choose well from 173 commands, but it can from a short list.
  3. She asks her local chat model: "which of these did the pilot mean? Answer with the number." The answer must be a number from the list
     (or 0 for "none"). The model can never make up a command.
  4. She writes the guess to data/freeform_shadow.jsonl and goes no further. SHADOW MODE: no key is pressed and nothing is spoken.

Why shadow first: a wrong guess that presses a key is worse than a miss. After a few streams the log (it goes into the diagnostics zip)
shows how often the guess was right, and which words need adding to the hints, before she is ever allowed to act on one.

Safety:
  * It never presses a key, never speaks, never changes a setting. The worst it can do is write a wrong line in a log.
  * It runs on its own thread, one guess at a time, with a pause between guesses and a cap per session, and only when the chat model
    is already switched on and ready (it never switches it on, or downloads anything).
  * What you said is saved on your PC only, and only goes anywhere if you send a diagnostics zip yourself.
"""

import json
import math
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from core.logger import get_logger

log = get_logger("freeform")

MIN_WORDS = 2
MAX_WORDS = 12
MAX_OPTIONS = 24                 # the longest list the model is shown
MIN_OPTIONS = 12                 # padded up to this with her most common commands, so a sentence with no matching word still gets a fair list
GAP_SECONDS = 6.0                # a pause between guesses, so a run of misses cannot keep the chat model busy
MAX_PER_SESSION = 150
REMEMBER = 20                    # the same sentence is not guessed twice in a row of this many
LOG_LIMIT_BYTES = 300_000
LOG_KEEP_LINES = 400
INTENT_WORDS = ("on", "off", "toggle")

# Words that carry no meaning for finding a command (the matcher's own tidy-up has already removed please, the, my ...)
STOP = frozenset("i you we us it to is are do get here there what how with and or in at for be am im its thats into that this "
                 "of can need want going got have has just now then".split())

SYSTEM = ("You are the helper inside a spaceship's computer. The pilot said something. Choose the ONE command from the list that they most "
          "likely meant. Answer with its number, then one word from its brackets if it has brackets (for example: 3 on). If nothing in "
          "the list fits, answer 0. Answer with nothing else.")


def load_hints(path=None):
    """{command id: [extra words]} from config/freeform_hints.json (empty if the file is missing or broken)."""
    from core import paths
    path = Path(path) if path else paths.CONFIG_DIR / "freeform_hints.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        hints = data.get("hints", {})
        return {str(k): [str(w).lower() for w in v] for k, v in hints.items() if isinstance(v, list)}
    except FileNotFoundError:
        return {}
    except Exception:
        log.warning("Could not read %s; shadow mode goes on without hints.", path)
        return {}


def words_of(text):
    return [w for w in re.findall(r"[a-z]+", (text or "").lower()) if w not in STOP]


def load_cheat_words(path=None):
    """{command id: [words]} from config/cheat_sheet.json (made by tools/build_cheat_sheet.py): the plain description of each key-press command
    and its example phrase, so the guess has a second description to match against. Empty if the file is missing or broken."""
    from core import paths
    path = Path(path) if path else paths.CONFIG_DIR / "cheat_sheet.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        found = {}
        for row in data.get("rows", []):
            if row.get("id"):
                found.setdefault(str(row["id"]), []).extend(words_of(str(row.get("what", "")) + " " + str(row.get("say", ""))))
        return found
    except (OSError, ValueError, AttributeError):
        return {}


class Options:
    """The commands as short numbered options, and a way to find the closest ones to a sentence. No model in here: plain and testable."""

    def __init__(self, matcher, hints=None, cheat=None):
        from control.matcher import expand
        self.matcher = matcher
        self.hints = hints or {}
        self.cheat = load_cheat_words() if cheat is None else cheat
        self.commands = list(matcher.commands)
        self.vocab = {}                   # command id -> set of words
        self.example = {}                 # command id -> one example sentence
        for command in self.commands:
            bag = set(words_of(command.label)) | set(words_of(command.id.replace("_", " ")))
            for intent, specs in command.phrases.items():
                for spec in specs:
                    for sentence in expand(spec):
                        bag.update(words_of(sentence))
            bag.update(self.hints.get(command.id, ()))
            bag.update(w for w in self.cheat.get(command.id, ()) if w not in STOP)
            self.vocab[command.id] = bag
            first = next(iter(command.phrases.values()), None)
            sentences = expand(first[0]) if first else []
            self.example[command.id] = sentences[0] if sentences else command.label
        count = len(self.commands) or 1
        frequency = {}
        for bag in self.vocab.values():
            for word in bag:
                frequency[word] = frequency.get(word, 0) + 1
        self.weight = {w: math.log(1 + count / n) for w, n in frequency.items()}

    def score(self, command, words):
        bag = self.vocab[command.id]
        total = 0.0
        for word in words:
            if word in bag:
                total += self.weight.get(word, 1.0)
            elif len(word) >= 5:
                for known in bag:
                    if len(known) >= 5 and known[0] == word[0] and abs(len(known) - len(word)) <= 2 and _close(word, known):
                        total += 0.5 * self.weight.get(known, 1.0)
                        break
        return total

    def candidates(self, text):
        """The commands to show the model, closest first, between MIN_OPTIONS and MAX_OPTIONS of them."""
        from control.matcher import normalise
        words = words_of(normalise(text))
        scored = [(self.score(c, words), index, c) for index, c in enumerate(self.commands)]
        scored.sort(key=lambda row: (-row[0], row[1]))
        chosen = [c for score, _, c in scored if score > 0][:MAX_OPTIONS]
        for command in self.commands:                         # pad with her first (most common) commands
            if len(chosen) >= MIN_OPTIONS:
                break
            if command not in chosen:
                chosen.append(command)
        return chosen

    @staticmethod
    def intents(command):
        return list(command.phrases)

    def line(self, number, command):
        intents = self.intents(command)
        shown = "" if intents == ["press"] else " [%s]" % "/".join(intents)
        return '%d. %s%s, for example "%s"' % (number, command.label.strip(), shown, self.example[command.id])


def _close(a, b):
    import difflib
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.86


def build_messages(options, candidates, heard):
    lines = [options.line(i, c) for i, c in enumerate(candidates, 1)]
    user = "Commands:\n%s\n\nThe pilot said: \"%s\"\nAnswer:" % ("\n".join(lines), heard.strip())
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def parse_answer(answer, candidates):
    """(command, intent) from the model's words ("3 on"), or None for 0 / nonsense / a number that is not on the list. The model can only
    ever choose a command she showed it."""
    found = re.match(r"\s*(\d{1,3})\b[\s.:)\-]*([a-z]+)?", (answer or "").lower())
    if not found:
        return None
    number = int(found.group(1))
    if number < 1 or number > len(candidates):
        return None
    command = candidates[number - 1]
    intents = list(command.phrases)
    word = found.group(2)
    if word in intents:
        intent = word
    elif len(intents) == 1:
        intent = intents[0]
    elif "toggle" in intents:
        intent = "toggle"
    else:
        intent = None
    return command, intent


class Freeform:
    def __init__(self, settings, llm, matcher, path, clock=time.monotonic, wall=time.time, hints=None, spawn=None):
        self.settings = settings
        self.llm = llm
        self.matcher = matcher
        self.path = Path(path)
        self.clock = clock
        self.wall = wall
        self.hints = load_hints() if hints is None else hints
        self.spawn = spawn or self._spawn_thread
        self._options = None
        self._command_count = -1
        self._working = False
        self._last_run = None
        self._recent = []
        self._count = 0
        self._writes = 0
        self.guesses = []              # the last few guesses (newest last), for a later "what did you think I meant?"
        self._lock = threading.Lock()

    @staticmethod
    def _spawn_thread(work):
        threading.Thread(target=work, name="freeform", daemon=True).start()

    def enabled(self):
        return bool(self.settings.get("commands.freeform_shadow", True))

    def _ready(self):
        try:
            return bool(self.llm is not None and self.llm.ready() and not getattr(self.llm, "_busy", False))
        except Exception:
            return False

    def consider(self, text):
        """Called for a sentence she could not turn into a command. Cheap checks first; the guess itself runs on its own thread.
        Returns True if a guess was started (tests use that)."""
        if not self.enabled():
            return False
        heard = " ".join((text or "").split())
        count = len(heard.split())
        if count < MIN_WORDS or count > MAX_WORDS:
            return False
        key = heard.lower()
        with self._lock:
            now = self.clock()
            if (self._working or self._count >= MAX_PER_SESSION or key in self._recent
                    or (self._last_run is not None and now - self._last_run < GAP_SECONDS)):
                return False
            if not self._ready():
                return False
            self._working = True
            self._last_run = now
            self._count += 1
            self._recent = (self._recent + [key])[-REMEMBER:]
        self.spawn(lambda: self._guess(heard))
        return True

    def _the_options(self):
        if self._options is None or self._command_count != len(self.matcher.commands):
            self._options = Options(self.matcher, self.hints)
            self._command_count = len(self.matcher.commands)
        return self._options

    def _guess(self, heard):
        record = {"time": datetime.fromtimestamp(self.wall()).strftime("%Y-%m-%d %H:%M:%S"), "heard": heard, "pick": None}
        try:
            options = self._the_options()
            candidates = options.candidates(heard)
            started = self.clock()
            answer = self.llm.pick(build_messages(options, candidates, heard))
            record["seconds"] = round(self.clock() - started, 1)
            record["answer"] = answer
            record["shown"] = [c.id for c in candidates]
            chosen = parse_answer(answer, candidates)
            if chosen is not None:
                command, intent = chosen
                record["pick"] = {"id": command.id, "intent": intent, "example": options.example[command.id], "big_action": bool(command.strict)}
        except Exception:
            log.exception("A shadow guess failed")
            record["error"] = True
        finally:
            with self._lock:
                self._working = False
        self.guesses = (self.guesses + [record])[-10:]
        self._write(record)
        return record

    def _write(self, record):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            self._writes += 1
            if self._writes % 25 == 0 and self.path.stat().st_size > LOG_LIMIT_BYTES:
                lines = self.path.read_text(encoding="utf-8").splitlines()[-LOG_KEEP_LINES:]
                self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        except Exception:
            log.warning("Could not write %s", self.path)
