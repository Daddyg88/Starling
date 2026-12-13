"""
STREAM EVENTS: a new sub, a resub, gifted subs, a raid, a viewer milestone and chat milestones. Plain Python, no network, no game.

Twitch tells every reader about these (even an anonymous one), YouTube has Super Chats and memberships. Each one becomes a StreamEvent,
which the ChatDirector (streaming/chat.py) turns into one of her lines (voicepacks/default/streaming.json, keys StreamEvent_*).

Safety: a viewer picks their own name, so every name goes through clean_name (letters, digits, underscores, spaces only) and every
number is turned into a small whole number. Nothing in an event is ever treated as a command, and events never touch the game.
"""
import re
from dataclasses import dataclass

BIG_CHEER = 500                     # this many bits or more is a big cheer (it has its own, bigger-sounding lines)
MAX_NUMBER = 100000                 # a raid of a million is not something she needs to read out as a million

# the kinds of event, and the line pool each one uses
KINDS = {
    "sub": "StreamEvent_Sub",                  # someone subscribed (or became a member)
    "resub": "StreamEvent_Resub",              # a resub; amount = months
    "gift": "StreamEvent_Gift",                # someone gave subs; amount = how many
    "raid": "StreamEvent_Raid",                # a raid; amount = viewers
    "streak": "StreamEvent_Streak",            # a viewer's watch streak milestone; amount = streams in a row
    "tip": "StreamEvent_Tip",                  # a YouTube Super Chat / Super Sticker (the amount of money is never read out)
    "cheer": "StreamEvent_Cheer",              # a Twitch cheer (bits); amount = bits (0.96.233: she now reacts to it, it was only shown in the chat window before)
    "follow": "StreamEvent_Follow",            # someone followed (needs the Twitch login: amount = how many when a crowd followed at once)
    "hype": "StreamEvent_Hype",                # a hype train started or went up a level (needs the Twitch login); amount = level
    "first": "StreamEvent_First",              # someone's very first message in the channel (Twitch tells us: the first-msg tag)
    "upgrade": "StreamEvent_Upgrade",          # a gifted sub or a Prime sub that the viewer kept going on their own (Twitch)
    "subscriber": "StreamEvent_Subscriber",    # the YouTube channel's public subscriber count went up (amount = by how many; no name is known)
    "chat_messages": "StreamEvent_ChatMessages",     # chat passed a round number of messages this stream; amount = messages
    "chat_people": "StreamEvent_ChatPeople",         # a round number of different people have chatted this stream; amount = people
}

# chat milestones: these round numbers, then every CHAT_STEP after the last one
MESSAGE_MILESTONES = (50, 100, 250, 500, 1000)
PEOPLE_MILESTONES = (5, 10, 25, 50, 100)
CHAT_STEP = {"chat_messages": 500, "chat_people": 100}
MAX_PEOPLE_TRACKED = 3000           # the most different names she remembers this session


@dataclass(frozen=True)
class StreamEvent:
    kind: str                 # one of KINDS
    user: str = ""
    amount: int = 0
    platform: str = ""        # "twitch" or "youtube" ("" for chat milestones, which are counted here)
    detail: str = ""          # a little extra for the chat window only (a Super Chat amount, a member level, a mod announcement): never spoken


@dataclass(frozen=True)
class StreamRemoval:
    """A moderator (or YouTube/Twitch) removed something: one message, everything from one person (a timeout or ban), or the whole chat."""
    platform: str
    what: str                 # "message", "user" or "all"
    msg_id: str = ""
    user: str = ""            # the person's name (what shows in chat)
    user_id: str = ""         # their channel id when the platform gives one (YouTube)


def detail_text(value, limit=40):
    """Text for the chat window only: letters, digits and a few money signs, so a viewer cannot slip anything odd into the window."""
    return re.sub(r"[^A-Za-z0-9_ .,:$\u00a3\u20ac\u00a5+\-]", "", str(value or "")).strip()[:limit]


def whole(value, default=0):
    """Any text or number -> a whole number between 0 and MAX_NUMBER (garbage becomes the default)."""
    try:
        number = int(float(str(value).strip()))
    except (TypeError, ValueError):
        return default
    return max(0, min(MAX_NUMBER, number))


def clean(name):
    """A name that is safe to say out loud (same rule as chat messages)."""
    name = re.sub(r"[^A-Za-z0-9_ ]", "", str(name or "")).strip()
    return name[:25] or "someone"


def from_twitch(parsed):
    """A parsed Twitch USERNOTICE line (see twitch.parse_line) -> StreamEvent, or None when it is not one she reacts to."""
    if parsed.get("command") != "USERNOTICE":
        return None
    tags = parsed.get("tags") or {}
    what = tags.get("msg-id", "")
    name = clean(tags.get("display-name") or tags.get("login") or parsed.get("user"))
    if what == "sub":
        return StreamEvent("sub", name, 0, "twitch")
    if what == "resub":
        return StreamEvent("resub", name, whole(tags.get("msg-param-cumulative-months"), 2), "twitch")
    if what == "subgift":
        return StreamEvent("gift", name, 1, "twitch")
    if what == "anonsubgift":
        return StreamEvent("gift", "an anonymous viewer", 1, "twitch")
    if what == "submysterygift":
        return StreamEvent("gift", name, max(1, whole(tags.get("msg-param-mass-gift-count"), 1)), "twitch")
    if what == "anonsubmysterygift":
        return StreamEvent("gift", "an anonymous viewer", max(1, whole(tags.get("msg-param-mass-gift-count"), 1)), "twitch")
    if what == "raid":
        return StreamEvent("raid", clean(tags.get("msg-param-displayName") or tags.get("display-name") or tags.get("login")),
                           whole(tags.get("msg-param-viewerCount"), 0), "twitch")
    if what in ("giftpaidupgrade", "primepaidupgrade"):
        return StreamEvent("upgrade", name, 0, "twitch")
    if what == "announcement":
        return StreamEvent("announce", name, 0, "twitch", detail_text(parsed.get("text"), 120))
    if what == "viewermilestone" and tags.get("msg-param-category", "watch-streak") == "watch-streak":
        return StreamEvent("streak", name, whole(tags.get("msg-param-value"), 0), "twitch")
    return None


def from_youtube(item):
    """One YouTube liveChat item -> StreamEvent, or None. (Super Chats, Super Stickers, new members, member milestones, gifted memberships.)"""
    snippet = item.get("snippet") or {}
    author = item.get("authorDetails") or {}
    name = clean(author.get("displayName"))
    kind = snippet.get("type")
    if kind in ("superChatEvent", "superStickerEvent"):
        details = snippet.get("superChatDetails") or snippet.get("superStickerDetails") or {}
        return StreamEvent("tip", name, 0, "youtube", detail_text(details.get("amountDisplayString"), 16))
    if kind == "newSponsorEvent":
        return StreamEvent("sub", name, 0, "youtube", detail_text((snippet.get("newSponsorDetails") or {}).get("memberLevelName"), 25))
    if kind == "memberMilestoneChatEvent":
        months = (snippet.get("memberMilestoneChatDetails") or {}).get("memberMonth")
        return StreamEvent("resub", name, whole(months, 2), "youtube")
    if kind == "membershipGiftingEvent":
        count = (snippet.get("membershipGiftingDetails") or {}).get("giftMembershipsCount")
        return StreamEvent("gift", name, max(1, whole(count, 1)), "youtube")
    return None


def next_milestone(kind, count, last):
    """The round number chat has just passed (and not yet been told about), or 0."""
    steps = MESSAGE_MILESTONES if kind == "chat_messages" else PEOPLE_MILESTONES
    every = CHAT_STEP[kind]
    reached = 0
    for step in steps:
        if count >= step:
            reached = step
    if count >= steps[-1]:
        reached = steps[-1] + ((count - steps[-1]) // every) * every
    return reached if reached > last else 0


def hologram_event(event):
    """What the hologram does for this event: 'StreamBig' (a big happy reaction) for big news, 'StreamFlirt' (a flirty look) for the rest."""
    if event.kind == "hype" or (event.kind == "gift" and event.amount >= 10) or (event.kind == "raid" and event.amount >= 50) or (event.kind == "cheer" and event.amount >= BIG_CHEER) \
            or (event.kind == "resub" and event.amount >= 12) or event.kind == "raid":
        return "StreamBig"
    if event.kind in ("sub", "resub", "gift", "tip", "cheer", "first", "upgrade", "subscriber", "follow"):
        return "StreamFlirt"
    return ""


def pick_pool(event):
    """The line pool for an event. Big gifts and big raids have their own, bigger-sounding pools."""
    base = KINDS[event.kind]
    if event.kind == "follow" and event.amount > 1:
        return base + "_Many"
    if event.kind == "gift" and event.amount >= 10:
        return base + "_Big"
    if event.kind == "raid" and event.amount >= 50:
        return base + "_Big"
    if event.kind == "cheer" and event.amount >= BIG_CHEER:
        return base + "_Big"
    if event.kind == "resub" and event.amount >= 12:
        return base + "_Long"
    return base


def removal_from_youtube(item):
    """One YouTube liveChat item -> StreamRemoval (a deleted message or a banned person), or None."""
    snippet = item.get("snippet") or {}
    kind = snippet.get("type")
    if kind == "messageDeletedEvent":
        message_id = str((snippet.get("messageDeletedDetails") or {}).get("deletedMessageId") or "")
        return StreamRemoval("youtube", "message", msg_id=message_id) if message_id else None
    if kind == "userBannedEvent":
        who = (snippet.get("userBannedDetails") or {}).get("bannedUserDetails") or {}
        user, user_id = clean(who.get("displayName")) if who.get("displayName") else "", str(who.get("channelId") or "")
        return StreamRemoval("youtube", "user", user=user, user_id=user_id) if (user or user_id) else None
    return None


def removal_from_twitch(parsed):
    """A parsed Twitch CLEARMSG (one message deleted) or CLEARCHAT (a timeout, a ban, or the whole chat cleared) -> StreamRemoval, or None."""
    tags = parsed.get("tags") or {}
    command = parsed.get("command")
    if command == "CLEARMSG":
        message_id = str(tags.get("target-msg-id") or "")
        return StreamRemoval("twitch", "message", msg_id=message_id, user=clean(tags.get("login"))) if message_id else None
    if command == "CLEARCHAT":
        target = str(parsed.get("text") or "").strip()
        return StreamRemoval("twitch", "user", user=clean(target)) if target else StreamRemoval("twitch", "all")
    return None
