"""
The chat feed: every Twitch and YouTube chat message (and every sub, raid and gift) in the order it arrived, kept for the chat window.
Plain Python, no network, no screen, so it is tested. The reader threads add lines; the window asks for what is new since the last
look (by number), so nothing is ever read twice and a slow window never makes the chat readers wait.

Names and text are cleaned the same way as everything else from chat (no emoji, no control characters, a sensible length).
"""
import threading
import time
from collections import deque
from dataclasses import dataclass, replace

from streaming.chat import clean_name, tidy

MAX_LINES = 300            # the feed keeps this many; older lines drop off
MAX_TEXT = 300             # a longer message is cut here


@dataclass(frozen=True)
class FeedLine:
    seq: int               # 1, 2, 3 ... in arrival order
    kind: str              # "chat" or "event"
    platform: str          # "twitch" or "youtube" ("" for something else)
    user: str = ""
    text: str = ""
    mod: bool = False
    sub: bool = False
    owner: bool = False
    msg_id: str = ""
    user_id: str = ""
    first: bool = False
    reply_to: str = ""
    removed: bool = False   # a moderator took it away: the window shows 'message removed' and nobody answers it
    when: float = 0.0      # wall-clock time (for a HH:MM stamp)


def describe_event(event):
    """A StreamEvent -> one plain line, e.g. 'Ann subscribed', 'Bob gifted 5 subs', 'Raid from Cy: 30 viewers'. '' if it is not worth a line."""
    who, amount = event.user or "someone", int(event.amount or 0)
    kind = event.kind
    if kind == "sub":
        return "%s subscribed%s" % (who, " (%s)" % event.detail if getattr(event, "detail", "") else "")
    if kind == "resub":
        return "%s resubscribed%s" % (who, " (%d months)" % amount if amount else "")
    if kind == "gift":
        return "%s gifted %d sub%s" % (who, max(1, amount), "" if amount <= 1 else "s")
    if kind == "raid":
        return "Raid from %s%s" % (who, ": %d viewers" % amount if amount else "")
    if kind == "streak":
        return "%s is on a %d stream watch streak" % (who, amount) if amount else ""
    if kind == "tip":
        return "%s sent a Super Chat%s" % (who, " (%s)" % event.detail if getattr(event, "detail", "") else "")
    if kind == "follow":
        return "%s followed" % who if amount <= 1 else "%d new followers" % amount
    if kind == "hype":
        return "Hype train: level %d" % max(1, amount)
    if kind == "upgrade":
        return "%s is keeping their gifted sub going" % who
    if kind == "subscriber":
        return "New YouTube subscriber%s (the channel count went up%s)" % ("s" if amount > 1 else "", " by %d" % amount if amount > 1 else "")
    if kind == "announce":
        return "Announcement from %s: %s" % (who, event.detail) if getattr(event, "detail", "") else ""
    if kind == "first":
        return ""                 # shown as a [first] mark on their message instead
    if kind == "cheer":
        return "%s cheered %d bit%s" % (who, amount, "" if amount == 1 else "s") if amount else "%s cheered" % who
    return ""                 # chat milestones are counted by the director, not shown here


class ChatFeed:
    def __init__(self, clock=time.time, max_lines=MAX_LINES):
        self._lines = deque(maxlen=max_lines)
        self._seq = 0
        self._lock = threading.Lock()
        self._clock = clock
        self.revision = 0              # goes up whenever a line is changed after it was added (a removed message): the window redraws

    def _add(self, **fields):
        with self._lock:
            self._seq += 1
            line = FeedLine(self._seq, when=self._clock(), **fields)
            self._lines.append(line)
            return line

    def add_message(self, message):
        """A chat.ChatMessage. Empty messages are ignored."""
        text = tidy(getattr(message, "text", ""))[:MAX_TEXT]
        if not text:
            return None
        return self._add(kind="chat", platform=str(getattr(message, "platform", "") or ""), user=clean_name(message.user), text=text,
                         mod=bool(getattr(message, "mod", False)), sub=bool(getattr(message, "sub", False)),
                         owner=bool(getattr(message, "owner", False)), msg_id=str(getattr(message, "msg_id", "") or ""),
                         user_id=str(getattr(message, "user_id", "") or ""), first=bool(getattr(message, "first", False)),
                         reply_to=clean_name(getattr(message, "reply_to", "") or "") if getattr(message, "reply_to", "") else "")

    def add_event(self, event):
        """A streaming.events.StreamEvent (sub, raid, gift...)."""
        text = describe_event(event)
        if not text:
            return None
        return self._add(kind="event", platform=str(getattr(event, "platform", "") or ""), user=event.user or "", text=tidy(text)[:MAX_TEXT])

    def remove(self, removal):
        """A StreamRemoval: marks the matching chat lines as removed. Returns the lines that were removed (so nothing else answers them)."""
        what, hit = removal.what, []
        who, who_id = clean_name(removal.user).lower() if removal.user else "", removal.user_id
        with self._lock:
            for index, line in enumerate(self._lines):
                if line.kind != "chat" or line.removed:
                    continue
                if line.platform and removal.platform and line.platform != removal.platform:
                    continue
                if what == "all":
                    match = True
                elif what == "message":
                    match = bool(removal.msg_id) and line.msg_id == removal.msg_id
                else:
                    match = (bool(who_id) and line.user_id == who_id) or (bool(who) and clean_name(line.user).lower() == who)
                if match:
                    changed = replace(line, removed=True)
                    self._lines[index] = changed
                    hit.append(line)
            if hit:
                self.revision += 1
        return hit

    def all(self):
        with self._lock:
            return list(self._lines)

    def since(self, seq=0):
        """Every line newer than `seq`, oldest first (what the window has not drawn yet)."""
        with self._lock:
            return [line for line in self._lines if line.seq > seq]

    def last_seq(self):
        with self._lock:
            return self._seq

    def clear(self):
        with self._lock:
            self._lines.clear()
