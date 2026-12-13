"""0.96.241: removed messages, first-time chatters, upgrades, YouTube numbers and the subscriber watcher."""
import unittest

from streaming import chat, events, twitch, youtube
from streaming.bridge import ChatBridge
from streaming.feed import ChatFeed, describe_event
from streaming.youtube_stats import YouTubeStats, parse_channel, parse_stream, rise
from tests.test_stream_events import make, notice
from tests.test_streaming import msg


class Quiet:
    def __init__(self, *a): pass
    def start(self): pass
    def stop(self): pass


def bridge_for(director):
    return ChatBridge(director.settings, director, source_factory=Quiet, youtube_factory=Quiet, stats_factory=Quiet)


class TwitchReading(unittest.TestCase):
    def line(self, text):
        return twitch.parse_line(text)

    def test_ids_first_and_reply_are_read(self):
        parsed = self.line("@id=abc-1;first-msg=1;reply-parent-display-name=Cy;display-name=Gav :gav!gav@gav.tmi.twitch.tv PRIVMSG #daddyg88 :hello")
        m = twitch.message_from(parsed, "daddyg88")
        self.assertEqual((m.msg_id, m.first, m.reply_to), ("abc-1", True, "Cy"))

    def test_a_first_message_makes_a_first_event_then_the_message(self):
        got = []
        t = twitch.TwitchChat("daddyg88", got.append, lambda s: None)
        t._handle("@id=1;first-msg=1;display-name=Gav :gav!gav@gav.tmi.twitch.tv PRIVMSG #daddyg88 :hello", None)
        self.assertEqual([getattr(x, "kind", "message") for x in got], ["first", "message"])

    def test_removals(self):
        one = events.removal_from_twitch(self.line("@login=gav;target-msg-id=abc-1 :tmi.twitch.tv CLEARMSG #daddyg88 :bad words"))
        self.assertEqual((one.what, one.msg_id), ("message", "abc-1"))
        ban = events.removal_from_twitch(self.line("@ban-duration=600 :tmi.twitch.tv CLEARCHAT #daddyg88 :Gav"))
        self.assertEqual((ban.what, ban.user), ("user", "Gav"))
        self.assertEqual(events.removal_from_twitch(self.line(":tmi.twitch.tv CLEARCHAT #daddyg88")).what, "all")

    def test_upgrade_and_announcement(self):
        self.assertEqual(events.from_twitch(self.line(notice("giftpaidupgrade", display_name="Gav"))).kind, "upgrade")
        self.assertEqual(events.from_twitch(self.line(notice("primepaidupgrade", display_name="Gav"))).kind, "upgrade")
        a = events.from_twitch(self.line(notice("announcement", display_name="Mod")))
        self.assertEqual(a.kind, "announce")
        self.assertNotIn("announce", events.KINDS)


class YouTubeReading(unittest.TestCase):
    def test_ids_removals_and_details(self):
        page = {"items": [
            {"id": "m1", "snippet": {"type": "textMessageEvent", "textMessageDetails": {"messageText": "hi"}}, "authorDetails": {"displayName": "Ann", "channelId": "UC1"}},
            {"snippet": {"type": "messageDeletedEvent", "messageDeletedDetails": {"deletedMessageId": "m1"}}},
            {"snippet": {"type": "userBannedEvent", "userBannedDetails": {"bannedUserDetails": {"displayName": "Ann", "channelId": "UC1"}}}},
            {"snippet": {"type": "newSponsorEvent", "newSponsorDetails": {"memberLevelName": "Crew"}}, "authorDetails": {"displayName": "Ben"}},
        ]}
        m = youtube.parse_messages(page)[0]
        self.assertEqual((m.msg_id, m.user_id), ("m1", "UC1"))
        got = youtube.parse_events(page)
        self.assertEqual([getattr(e, "what", getattr(e, "kind", "")) for e in got], ["message", "user", "sub"])
        self.assertEqual(got[2].detail, "Crew")
        self.assertEqual(got[1].user_id, "UC1")


class RemovingMessages(unittest.TestCase):
    def test_feed_hides_a_removed_message_and_bumps_revision(self):
        feed = ChatFeed()
        feed.add_message(chat.ChatMessage("twitch", "Gav", "bad words", msg_id="x1"))
        feed.add_message(chat.ChatMessage("twitch", "Ann", "fine", msg_id="x2"))
        before = feed.revision
        hit = feed.remove(events.StreamRemoval("twitch", "message", msg_id="x1"))
        self.assertEqual(len(hit), 1)
        self.assertGreater(feed.revision, before)
        lines = feed.all()
        self.assertTrue(lines[0].removed)
        self.assertFalse(lines[1].removed)
        from ui.chat_window import pieces
        shown = "".join(piece for _tag, piece in pieces(lines[0]))
        self.assertNotIn("bad words", shown)
        self.assertIn("removed", shown)

    def test_a_ban_hides_everything_from_that_person_only(self):
        feed = ChatFeed()
        feed.add_message(chat.ChatMessage("youtube", "Ann", "one", user_id="UC1"))
        feed.add_message(chat.ChatMessage("youtube", "Ann", "two", user_id="UC1"))
        feed.add_message(chat.ChatMessage("youtube", "Ben", "three", user_id="UC2"))
        feed.remove(events.StreamRemoval("youtube", "user", user_id="UC1"))
        self.assertEqual([l.removed for l in feed.all()], [True, True, False])

    def test_a_removed_question_is_never_answered(self):
        director, clock, said, state = make(quiet=False)
        bridge = bridge_for(director)
        m = chat.ChatMessage("twitch", "Gav", "!starling what is a boolean", msg_id="q1")
        bridge.submit(m)
        director.handle(m)                                       # busy: it is held for a quiet moment
        self.assertEqual(len(director.held), 1)
        bridge.submit(events.StreamRemoval("twitch", "message", msg_id="q1"))
        self.assertEqual(len(director.held), 0)

    def test_queued_messages_from_a_banned_person_are_dropped(self):
        director, clock, said, state = make()
        bridge = bridge_for(director)
        bridge.submit(chat.ChatMessage("twitch", "Gav", "one"))
        bridge.submit(chat.ChatMessage("twitch", "Ann", "two"))
        bridge.submit(events.StreamRemoval("twitch", "user", user="Gav"))
        left = [m.user for m in bridge.queue.queue]
        self.assertEqual(left, ["Ann"])

    def test_director_forget_clears_chimes_and_salutes(self):
        director, clock, said, state = make()
        director.candidates.append((clock(), "Gav", "what is a boolean"))
        director.salutes.append((clock(), "Gav"))
        director.candidates.append((clock(), "Ann", "how far"))
        self.assertGreaterEqual(director.forget("Gav", ""), 2)
        self.assertEqual([c[1] for c in director.candidates], ["Ann"])
        self.assertEqual(len(director.salutes), 0)


class FirstAndUpgrade(unittest.TestCase):
    def test_welcome_first_can_be_switched_off(self):
        director, clock, said, state = make()
        self.assertTrue(director.react(events.StreamEvent("first", "Gav", 0, "twitch")))
        self.assertEqual(said[-1][0], "StreamEvent_First")
        director2, _c, said2, _s = make(welcome_first=False)
        self.assertFalse(director2.react(events.StreamEvent("first", "Gav", 0, "twitch")))
        self.assertEqual(said2, [])

    def test_upgrade_and_subscriber_have_lines(self):
        director, clock, said, state = make()
        director.react(events.StreamEvent("upgrade", "Gav", 0, "twitch"))
        self.assertEqual(said[-1][0], "StreamEvent_Upgrade")
        clock.now += 60
        director.react(events.StreamEvent("subscriber", "someone", 1, "youtube"))
        self.assertEqual(said[-1][0], "StreamEvent_Subscriber")

    def test_window_texts(self):
        self.assertEqual(describe_event(events.StreamEvent("first", "Gav")), "")
        self.assertIn("(Crew)", describe_event(events.StreamEvent("sub", "Ben", 0, "youtube", "Crew")))
        self.assertIn("Super Chat (£5.00)", describe_event(events.StreamEvent("tip", "Ann", 0, "youtube", "£5.00")))
        self.assertIn("subscriber", describe_event(events.StreamEvent("subscriber", "someone", 1, "youtube")))


class YouTubeNumbers(unittest.TestCase):
    def test_parsers(self):
        s = parse_stream({"items": [{"snippet": {"channelId": "UCx"}, "statistics": {"likeCount": "12"},
                                     "liveStreamingDetails": {"concurrentViewers": "7", "actualStartTime": "t"}}]})
        self.assertEqual((s["channel"], s["viewers"], s["likes"], s["live"]), ("UCx", 7, 12, True))
        self.assertEqual(parse_channel({"items": [{"statistics": {"subscriberCount": "250"}}]}), 250)
        self.assertIsNone(parse_channel({"items": [{"statistics": {"hiddenSubscriberCount": True, "subscriberCount": "5"}}]}))

    def test_rise(self):
        self.assertEqual(rise(None, 10), 0)
        self.assertEqual(rise(10, 10), 0)
        self.assertEqual(rise(10, 9), 0)
        self.assertEqual(rise(10, 13), 3)
        self.assertEqual(rise(10, 900), 50)
        self.assertEqual(rise(1200, 1230), 1)

    def test_first_reading_is_a_baseline_then_a_rise_is_announced(self):
        counts = iter([100, 100, 102])
        got, info = [], []

        def get(url):
            if "/videos" in url:
                return {"items": [{"snippet": {"channelId": "UCx"}, "liveStreamingDetails": {"concurrentViewers": "5", "actualStartTime": "t"}}]}
            return {"items": [{"statistics": {"subscriberCount": str(next(counts))}}]}

        stats = YouTubeStats("K" * 39, "abcdefghijk", got.append, info.append, get=get)
        stats.step()
        self.assertEqual(got, [])
        stats.step()
        self.assertEqual(got, [])
        stats.step()
        self.assertEqual([(e.kind, e.amount) for e in got], [("subscriber", 2)])
        self.assertIn("5 watching", info[-1])


if __name__ == "__main__":
    unittest.main()
