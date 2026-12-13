"""
Connects the chat sources (Twitch and YouTube) to the rules in streaming/chat.py.

  * a supervisor thread looks at the settings every few seconds: chat on and a channel named -> connect; changed or off -> disconnect
  * a worker thread takes messages from a small queue one at a time (a question can take a few seconds to answer, and
    the chat reader must never wait for that); when the queue is full, extra messages are simply dropped
"""

import queue
import threading
import time

from core.logger import get_logger
from streaming import chat, twitch, youtube
from streaming.feed import ChatFeed
from streaming.events import StreamEvent, StreamRemoval
from streaming.youtube_stats import YouTubeStats
from streaming.twitch_login import TwitchExtras, TokenStore

log = get_logger("chat_bridge")

CHECK_SECONDS = 3.0
QUEUE_SIZE = 12


class ChatBridge:
    def __init__(self, settings, director, source_factory=twitch.TwitchChat, clock=time.monotonic,
                 youtube_factory=youtube.YouTubeChat, stats_factory=YouTubeStats, extras_factory=TwitchExtras):
        self.settings = settings
        self.director = director
        self.source_factory = source_factory
        self.youtube_factory = youtube_factory
        self.stats_factory = stats_factory
        self.extras_factory = extras_factory
        self.stats = None               # the YouTube numbers reader (viewers, likes, subscriber count)
        self.stats_want = None
        self.infos = {}                 # platform -> a short note for the chat window: "YouTube: 12 watching, 5 likes"
        self.login_text = ""            # what the Twitch login is doing ("open twitch.tv/activate and type the code ...")
        self.extras = None              # the opt-in Twitch login reader (follows, hype train, viewers)
        self.on_removed = None          # on_removed(lines): lets the screen pin and anything else drop what a moderator removed
        self.slots = {}
        self.notes = []
        self.clock = clock
        self.queue = queue.Queue(maxsize=QUEUE_SIZE)
        self.feed = ChatFeed()          # every message, in order, for the chat window (the queue below can drop; this never does)
        self.source = None
        self.channel = ""
        self.state_text = "Off"
        self._stop = threading.Event()
        self._threads = []

    @property
    def info(self):
        return "  |  ".join(text for text in (self.infos.get("twitch", ""), self.infos.get("youtube", "")) if text)

    # ---- what the dashboard shows ----
    def status(self):
        return self.state_text

    def recent(self, limit=12):
        """Lines like 'Gav: !lights -> done' (newest last)."""
        lines = []
        for r in list(self.director.log)[-limit:]:
            what = r.text if r.kind == "action" else (r.text[:60] + ("..." if len(r.text) > 60 else ""))
            lines.append("%s: %s -> %s%s" % (r.user, what, r.status, (" (%s)" % r.note) if r.note else ""))
        return lines

    # ---- life ----
    def start(self):
        if self._threads:
            return
        for target, name in ((self._supervise, "chat-supervisor"), (self._work, "chat-worker")):
            thread = threading.Thread(target=target, name=name, daemon=True)
            thread.start()
            self._threads.append(thread)

    def stop(self):
        self._stop.set()
        self._disconnect()

    def _supervise(self):
        while not self._stop.is_set():
            try:
                self.check()
            except Exception:
                log.exception("Chat settings check failed")
            self._stop.wait(CHECK_SECONDS)

    def check(self):
        """Connects, reconnects or disconnects each platform to match the settings. (Called every few seconds; tests call it directly.)"""
        on = bool(self.settings.get("streaming.enabled", False))
        wanted = {"twitch": twitch.channel_name(self.settings.get("streaming.twitch_channel", "")) if on else "",
                  "youtube": ""}
        key = str(self.settings.get("streaming.youtube_key", "") or "").strip()
        video = youtube.video_id(self.settings.get("streaming.youtube_video", ""))
        if on and key and video:
            wanted["youtube"] = (key, video)
        for platform, want in wanted.items():
            slot = self.slots.get(platform)
            if slot is not None and slot["want"] == want:
                continue
            if slot is not None:
                self._stop_source(slot["source"])
                del self.slots[platform]
            if not want:
                continue
            slot = {"want": want, "status": "Connecting...", "source": None}
            self.slots[platform] = slot
            if platform == "twitch":
                slot["status"] = "Connecting to #%s..." % want
                slot["source"] = self.source_factory(want, self.submit, self._status_setter(platform))
            else:
                slot["status"] = "Connecting to YouTube..."
                slot["source"] = self.youtube_factory(want[0], want[1], self.submit, self._status_setter(platform))
            slot["source"].start()
        self._check_stats(on, wanted["youtube"])
        self._check_extras()
        self.source = (self.slots.get("twitch") or {}).get("source")
        self.channel = wanted["twitch"]
        self.notes = self._youtube_notes(on, key, self.settings.get("streaming.youtube_video", ""), video)
        self._write_status(on)

    def _check_stats(self, on, want):
        """The YouTube numbers (viewers, likes, a rising subscriber count) run beside the chat while the YouTube chat is set up."""
        want = want if (on and want and self.settings.get("streaming.yt_stats", True)) else None
        if want == self.stats_want:
            return
        if self.stats is not None:
            self._stop_source(self.stats)
            self.stats = None
            self.infos.pop("youtube", None)
        self.stats_want = want
        if want:
            def set_info(text):
                self.infos["youtube"] = text
            self.stats = self.stats_factory(want[0], want[1], self.submit, set_info)
            self.stats.start()

    def _check_extras(self):
        """The opt-in Twitch login runs while the setting is on (or while a saved login still has to be forgotten after it was switched off)."""
        if self.extras is None and (self.settings.get("streaming.twitch_login", False) or TokenStore(self._token_path()).load()):
            def set_info(text):
                self.infos["twitch"] = text

            def set_text(text):
                self.login_text = text
            self.extras = self.extras_factory(self.settings, TokenStore(self._token_path()), self.submit, set_info, set_text)
            self.extras.start()

    @staticmethod
    def _token_path():
        from core import paths
        return paths.DATA_DIR / "twitch_login.json"

    @staticmethod
    def _youtube_notes(on, key, video_text, video):
        """Plain-words hints when YouTube is half set up, so the Streaming page says what is missing."""
        video_text = str(video_text or "").strip()
        if not on or not (key or video_text):
            return []
        if video_text and not video:
            return ["YouTube: that doesn't look like a live stream link (it needs ...watch?v=... or youtu.be/...)"]
        if video and not key:
            return ["YouTube: add your YouTube API key"]
        if key and not video_text:
            return ["YouTube: paste the link of your live stream"]
        if not youtube.looks_like_key(key):
            return ["YouTube: that doesn't look like an API key (about 39 letters and numbers, starting AIza)"]
        return []

    def _status_setter(self, platform):
        def set_status(text):
            slot = self.slots.get(platform)
            if slot is not None:
                slot["status"] = text
                self._write_status(True)
        return set_status

    def _write_status(self, on):
        parts = []
        if len(self.slots) == 1 and not self.notes:
            parts = [next(iter(self.slots.values()))["status"]]
        else:
            parts = ["%s: %s" % ("Twitch" if name == "twitch" else "YouTube", slot["status"]) for name, slot in self.slots.items()]
            parts += [note for note in self.notes if not note.startswith("YouTube") or "youtube" not in self.slots]
        if not parts:
            text = "Off" if not on else "Chat is on: type your Twitch channel name or add your YouTube key and link"
        else:
            text = " | ".join(parts)
        # YouTube flips between "Looking for the live chat..." and "no live chat right now" every 30 s while you are not live: log that once
        shown = text.replace("Looking for the live chat...", "That video has no live chat right now. Waiting for the stream to go live...")
        if shown != getattr(self, "logged_text", None):
            log.info("Streaming: %s", text)
            self.logged_text = shown
        self.state_text = text

    def _stop_source(self, source):
        if source is not None:
            try:
                source.stop()
            except Exception:
                log.exception("Could not stop the chat reader")

    def _disconnect(self):
        if self.stats is not None:
            self._stop_source(self.stats)
            self.stats, self.stats_want = None, None
            self.infos.pop("youtube", None)
        if self.extras is not None:
            self._stop_source(self.extras)
            self.extras = None
            self.infos.pop("twitch", None)
            self.login_text = ""
        for slot in list(self.slots.values()):
            self._stop_source(slot["source"])
        self.slots = {}
        self.source = None
        self.channel = ""

    # ---- messages ----
    def _remove(self, removal):
        """A moderator removed a message, or a person was timed out or banned: it disappears from the window and nobody answers it."""
        lines = self.feed.remove(removal)
        gone = 0
        with self.queue.mutex:                                   # chat that is still waiting for her
            keep = [m for m in self.queue.queue if not self._matches(removal, m)]
            gone += len(self.queue.queue) - len(keep)
            self.queue.queue.clear()
            self.queue.queue.extend(keep)
        for line in lines:
            gone += self.director.forget(line.user, line.text if removal.what == "message" else "")
            intro = getattr(self, "intro", None)
            if intro is not None and hasattr(intro, "forget"):
                intro.forget(line.user, line.text if removal.what == "message" else "")
        if removal.what == "all":
            gone += self.director.forget("", "")
        if lines and self.on_removed is not None:
            try:
                self.on_removed(lines)
            except Exception:
                log.exception("Could not tell the screen about removed chat")
        log.info("Chat removal (%s on %s): %d line(s) hidden, %d waiting item(s) dropped", removal.what, removal.platform, len(lines), gone)

    @staticmethod
    def _matches(removal, message):
        """Is this waiting queue item something the removal covers?"""
        if not isinstance(message, chat.ChatMessage):
            return False
        if removal.platform and message.platform and removal.platform != message.platform:
            return False
        if removal.what == "all":
            return True
        if removal.what == "message":
            return bool(removal.msg_id) and message.msg_id == removal.msg_id
        same_id = bool(removal.user_id) and message.user_id == removal.user_id
        same_name = bool(removal.user) and chat.clean_name(message.user).lower() == chat.clean_name(removal.user).lower()
        return same_id or same_name

    def submit(self, message):
        if isinstance(message, StreamRemoval):
            try:
                self._remove(message)
            except Exception:
                log.exception("Could not remove a chat line")
            return
        try:
            if isinstance(message, StreamEvent):
                self.feed.add_event(message)
            else:
                self.feed.add_message(message)
        except Exception:
            log.exception("Could not add a line to the chat window feed")
        try:
            self.queue.put_nowait(message)
        except queue.Full:
            pass                                      # a flood: drop it

    def _work(self):
        while not self._stop.is_set():
            try:
                message = self.queue.get(timeout=1.0)
            except queue.Empty:
                self._pump()
                continue
            try:
                if isinstance(message, StreamEvent):
                    self.director.react(message)
                else:
                    intro = getattr(self, "intro", None)
                    if intro is not None and intro.offer(message):
                        self.director.count(message)
                    else:
                        self.director.handle(message)
                self._pump()
            except Exception:
                log.exception("Chat message failed")

    def _pump(self):
        intro = getattr(self, "intro", None)
        if intro is not None:
            try:
                intro.pump()
            except Exception:
                log.exception("The stream intro failed")
        try:
            self.director.pump()
        except Exception:
            log.exception("Answering a held chat question failed")
        try:
            self.director.pump_events()
        except Exception:
            log.exception("Reacting to a stream event failed")
        try:
            self.director.pump_salutes()
        except Exception:
            log.exception("Answering an o7 failed")
        try:
            self.director.pump_chime()
        except Exception:
            log.exception("Chiming in on a chat question failed")

    def pretend(self, user, text, mod=False, sub=False, owner=False, done=None):
        """The dashboard's test box: runs a made-up message through the same rules, even when chat is switched off."""
        def go():
            try:
                result = self.director.handle(chat.ChatMessage("test", user or "Tester", text, mod=mod, sub=sub, owner=owner), test=True)
            except Exception:
                log.exception("The chat test failed")
                result = chat.Result("failed", user=user, note="see the log")
            if done is not None:
                done(result)
        threading.Thread(target=go, name="chat-test", daemon=True).start()
