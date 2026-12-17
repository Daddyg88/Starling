"""
"STAND BY ... MARK" - get a command ready, then fire it on your word.

Say "stand by for the landing gear" (also "stand by to jump", "get ready to drop out of supercruise", "on my mark, boost") and she gets
that command ready WITHOUT pressing anything: "Standing by to deploy the landing gear. Say mark when you're ready." Then say "mark"
(or "now", "go", "execute", "punch it", "make it so") and she does it. "Cancel", "abort", "stand down" or "never mind" drops it. If you
say nothing for a minute she quietly forgets it, so a forgotten stand-by can never fire later.

Why it is safe: nothing is pressed until the mark, and at the mark the normal checks run again (is the ship already in that state, is the
key bound, are you in the right place). The release words only count while something is armed, and they need no wake word then.
She stands by for ONE command at a time; a new "stand by" replaces the old one.
"""
import re

WINDOW_SECONDS = 60.0
RELEASE = {"mark", "now", "go", "go now", "execute", "punch it", "make it so", "do it", "do it now", "mark now", "on my mark", "engage"}
CANCEL = {"cancel", "abort", "stand down", "never mind", "nevermind", "forget it", "scrub that", "belay that", "cancel that", "abort that",
          "cancel stand by", "cancel standby", "disregard"}
# "stand by for X", "stand by to X", "standby X", "get ready to X", "be ready for X", "prepare to X", "on my mark X"
_OPEN = re.compile(r"^(?P<opener>stand ?by|get ready|be ready|prepare|on my mark|on my word)\s*(?:for|to)?\s+(?P<rest>.+)$")
_TAIL = re.compile(r"\s+(?:on my (?:mark|word|signal|command)|when i say (?:mark|now|go)|on the mark|on mark)$")


def tidy(text):
    text = re.sub(r"['’]", "", (text or "").lower())
    text = re.sub(r"[^a-z ]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"^(?:hey |hi |ok |okay )?(?:starling )", "", text) or text


class StandBy:
    def __init__(self, clock):
        self.clock = clock
        self.pending = None            # (Match, what was heard, expires)

    def parse_arm(self, text):
        """(the command part, whether she should say so if she does not know it) for 'stand by for ...', or None when it is not a stand-by.
        Only "stand by"/"standby" and "on my mark" are certain to be a stand-by; with "get ready" or "prepare" an unknown command falls
        through to her normal listening, so "prepare for landing" can still reach her brain."""
        said = tidy(text)
        found = _OPEN.match(said)
        if not found:
            return None
        rest = _TAIL.sub("", found.group("rest")).strip()
        if not rest:
            return None
        return rest, found.group("opener").replace(" ", "").startswith(("standby", "onmy"))

    def arm(self, match, heard):
        self.pending = (match, heard, self.clock() + WINDOW_SECONDS)

    def active(self):
        if self.pending is not None and self.clock() > self.pending[2]:
            self.pending = None
        return self.pending is not None

    def listen(self, text):
        """'mark', 'cancel' or None (anything else is an ordinary sentence and leaves the stand-by armed)."""
        if not self.active():
            return None
        said = tidy(text)
        if said in RELEASE:
            return "mark"
        if said in CANCEL:
            return "cancel"
        return None

    def take(self):
        pending, self.pending = self.pending, None
        return pending
