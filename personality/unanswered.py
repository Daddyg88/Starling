"""
THE UNANSWERED LIST - questions she could not answer.

Every time she says "I don't know that one" (or the AI chat has to make an answer up, or an internet lookup finds nothing), the
question is counted in data/unanswered_questions.json (on your PC only). Send me that file with your logs and the common ones
become facts she knows. Say "what couldn't you answer?" and she reads out the three she has been asked most.

It cannot grow: at most MAX_QUESTIONS are kept, a question asked once is dropped after ONCE_DAYS days and any question after
OLD_DAYS days, and at start-up a question she can answer now (she learned the fact) is dropped. "Clear the questions you couldn't
answer" empties it.
"""

import json
import os
import re
import tempfile
import threading
from datetime import date

from core.logger import get_logger

log = get_logger("unanswered")

MAX_QUESTIONS = 200
ONCE_DAYS = 30                 # a question asked only once is forgotten after this many days
OLD_DAYS = 120                 # any question is forgotten this long after it was last asked
CLEAR = re.compile(r"\b(?:clear|empty|wipe|delete|reset|forget|erase)\b.*\b(?:(?:questions?|things?|list)\b.*\b(?:you )?(?:could ?n.?t|couldnt|can.?t|cant|did ?n.?t|didnt) (?:answer|know)|unanswered)\b")
ASK = re.compile(r"\b(?:what|which)(?: questions?| things?)? (?:could ?n.?t|can.?t|did ?n.?t|couldnt|cant|didnt) (?:you )?(?:answer|know)\b|"
                 r"\bwhat (?:have )?(?:i|we|people|chat) asked (?:you )?(?:that )?(?:you )?(?:could ?n.?t|didnt|did not) (?:answer|know)\b|"
                 r"\bwhat do you not know\b|\bwhat (?:are )?(?:the )?(?:questions )?you (?:do ?n.?t|dont|do not) know\b")


class Unanswered:
    def __init__(self, path):
        self.path = path
        self.items = {}
        self._lock = threading.Lock()
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            if isinstance(data, dict):
                self.items = {str(k): v for k, v in data.items() if isinstance(v, dict) and v.get("n")}
        except FileNotFoundError:
            pass
        except Exception:
            log.warning("Could not read %s; starting an empty list", path)

    def add(self, question):
        key = re.sub(r"\s+", " ", str(question or "").lower()).strip()
        if len(key) < 6 or len(key) > 120:
            return
        with self._lock:
            item = self.items.setdefault(key, {"n": 0, "last": ""})
            item["n"] += 1
            item["last"] = date.today().isoformat()
            while len(self.items) > MAX_QUESTIONS:          # forget the least asked, oldest first (never the one just added)
                oldest = min((k for k in self.items if k != key), key=lambda k: (self.items[k]["n"], self.items[k]["last"]), default=None)
                if oldest is None:
                    break
                self.items.pop(oldest, None)
            self._save()

    def prune(self, answered=None, today=None):
        """Tidy the list. answered(question) -> True when she can answer it now. Returns how many were dropped."""
        today = today or date.today()
        dropped = []
        with self._lock:
            for key, item in list(self.items.items()):
                try:
                    age = (today - date.fromisoformat(item.get("last") or today.isoformat())).days
                except ValueError:
                    age = 0
                old = age > OLD_DAYS or (item["n"] <= 1 and age > ONCE_DAYS)
                try:
                    learned = bool(answered and answered(key))
                except Exception:
                    learned = False
                if old or learned:
                    dropped.append(key)
            for key in dropped:
                self.items.pop(key, None)
            if dropped:
                self._save()
        return len(dropped)

    def top(self, count=3):
        ranked = sorted(self.items.items(), key=lambda pair: (-pair[1]["n"], pair[1]["last"]))
        return [question for question, _ in ranked[:count]]

    def clear(self):
        with self._lock:
            self.items = {}
            try:
                os.remove(self.path)
            except OSError:
                pass

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handle, temp = tempfile.mkstemp(dir=str(self.path.parent), suffix=".tmp")
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                json.dump(self.items, out, indent=1, ensure_ascii=False)
            os.replace(temp, self.path)
        except OSError:
            log.exception("Could not save the unanswered list")
