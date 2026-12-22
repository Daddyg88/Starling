"""Lets you talk the way people really talk: "Ok so what factions are here?", "right then, lower the landing gear", "who controls this system then?" (0.96.292).

Words people put at the START of a sentence ("ok so", "right then", "well", "and", "alright") and at the END ("then", "mate", "please", "cheers") do not
change what they mean, so they are taken off before she works out what you said. One place does it for everything she hears (key commands, her
questions, red alert and so on), so a new command never needs its own list.

Careful by design:
- "right" only counts as a lead-in in "right so / right then / right ok / right now / right well / right and", never on its own: "right panel" and
  "right alert" are real commands.
- Words that answer her ("yes", "yeah", "no", "nope", "mark") are never taken off.
- Something that is only a lead-in ("well", "right then") is left alone, and so is a short phrase where the lead-in IS the meaning ("well done", "so what").
  The leftover must be at least two words, except after a pure hesitation (um, uh, er, hmm, oh, ah, ok, okay), where one word is enough.
"""
import re

_HESITATION = {"um", "uh", "er", "erm", "hm", "hmm", "mm", "oh", "ah", "ok", "okay"}
_LEAD_WORD = (r"(?:ok|okay|alright|all right|so|well|and|then|now|um+|uh+|er+m?|hm+|mm+|oh|ah|"
              r"right(?=[\s,]+(?:so|then|ok|okay|now|well|and)\b))")
_LEAD = re.compile(r"^\s*(?:%s\b[\s,.!?;:\-]*)+" % _LEAD_WORD, re.IGNORECASE)
_LEAD_ONE = re.compile(r"(%s)\b[\s,.!?;:\-]*" % _LEAD_WORD, re.IGNORECASE)
_TAIL = re.compile(r"(?:[\s,.!?;:\-]+(?:then|mate|matey|please|thanks|thank you|cheers|buddy|pal|for me|yeah|eh|ok|okay|now|ta))+[\s.!?]*$", re.IGNORECASE)
_WORDS = re.compile(r"[a-z0-9']+", re.IGNORECASE)


def _count(text):
    return len(_WORDS.findall(text))


def trim(text):
    """The sentence without its lead-in and tail words. Returns the text unchanged when trimming would leave too little."""
    original = text
    if not text or not isinstance(text, str):
        return original
    found = _LEAD.match(text)
    if found:
        words = [w.lower() for w in _LEAD_ONE.findall(found.group(0))]
        rest = text[found.end():]
        needed = 1 if words and all(w in _HESITATION for w in words) else 2
        if _count(rest) >= needed:
            text = rest
    tail = _TAIL.search(text)
    if tail:
        rest = text[:tail.start()]
        if _count(rest) >= 2:
            text = rest
    text = text.strip()
    return text or original
