"""YouTube numbers that need no login, only the same API key as the chat (0.96.241).

Every minute it asks YouTube two small questions (1 unit of the daily quota each):
  * the stream: how many are watching now, how many likes, and which channel it belongs to
  * the channel: its public subscriber count

YouTube does not put "someone subscribed" in the live chat, and the real names need a login. But the channel's public count is free, so when it
goes UP she can say that someone just subscribed (no name, and above about 1,000 YouTube rounds the count to 3 digits, so a small rise can be
missed). A count that goes down is ignored. The first reading is only a starting point: nothing is announced for it.

parse_stream() and parse_channel() are plain Python (tested). YouTubeStats is the little polling loop; it never crashes the app.
"""
import threading

from core.logger import get_logger
from streaming import youtube
from streaming.events import StreamEvent

log = get_logger("youtube_stats")

POLL_SECONDS = 60.0
MAX_JUMP = 50                      # a bigger rise than this in one minute is more likely a correction than people: counted as one


def _number(value):
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return None


def parse_stream(page):
    """A videos answer -> {"channel": id, "viewers": n or None, "likes": n or None, "live": bool}."""
    items = (page or {}).get("items") or []
    if not items:
        return {}
    item = items[0]
    live = item.get("liveStreamingDetails") or {}
    return {"channel": str((item.get("snippet") or {}).get("channelId") or ""),
            "viewers": _number(live.get("concurrentViewers")),
            "likes": _number((item.get("statistics") or {}).get("likeCount")),
            "live": bool(live.get("actualStartTime")) and not live.get("actualEndTime")}


def parse_channel(page):
    """A channels answer -> the public subscriber count, or None when the channel hides it."""
    items = (page or {}).get("items") or []
    if not items:
        return None
    stats = items[0].get("statistics") or {}
    if stats.get("hiddenSubscriberCount"):
        return None
    return _number(stats.get("subscriberCount"))


def rise(before, now):
    """How many new subscribers an increase means (0 for no change or a drop)."""
    if before is None or now is None or now <= before:
        return 0
    return min(MAX_JUMP, now - before) if now < 1000 else 1


class YouTubeStats:
    def __init__(self, key, video, on_event, on_info, get=youtube.http_get, sleep=None):
        self.key = str(key or "").strip()
        self.video = youtube.video_id(video)
        self.on_event = on_event
        self.on_info = on_info                 # on_info(text) with something like "YouTube: 12 watching, 5 likes" ("" when nothing is known)
        self._get = get
        self._stop = threading.Event()
        self._sleep = sleep or (lambda seconds: self._stop.wait(seconds))
        self._thread = None
        self.channel = ""
        self.count = None

    def start(self):
        if self._thread is not None or not self.key or not self.video:
            return
        self._thread = threading.Thread(target=self._run, name="youtube-stats", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _url(self, what, **params):
        params["key"] = self.key
        return youtube.API + what + "?" + youtube.urllib.parse.urlencode(params)

    def _run(self):
        wait = 0.0
        while not self._stop.is_set():
            if wait:
                self._sleep(wait)
                if self._stop.is_set():
                    return
            try:
                self.step()
                wait = POLL_SECONDS
            except youtube.ApiError as error:
                wait = 600.0 if error.reason in ("quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded") else 300.0
            except OSError:
                wait = 60.0
            except Exception:
                log.exception("YouTube numbers failed")
                wait = 300.0

    def step(self):
        stream = parse_stream(self._get(self._url("videos", part="snippet,statistics,liveStreamingDetails", id=self.video)))
        if not stream:
            self.on_info("")
            return
        self.channel = stream.get("channel") or self.channel
        parts = []
        if stream.get("live") and stream.get("viewers") is not None:
            parts.append("%d watching" % stream["viewers"])
        if stream.get("likes") is not None:
            parts.append("%d likes" % stream["likes"])
        self.on_info("YouTube: " + ", ".join(parts) if parts else "")
        if self.channel:
            now = parse_channel(self._get(self._url("channels", part="statistics", id=self.channel)))
            added = rise(self.count, now)
            if now is not None:
                self.count = now
            if added:
                log.info("YouTube subscriber count rose by %d (now %s)", added, now)
                self.on_event(StreamEvent("subscriber", "someone", added, "youtube"))
