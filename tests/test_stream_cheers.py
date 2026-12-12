"""Twitch cheers (bits) get their own line in the chat window, and (0.96.233) she thanks the viewer out loud."""
import unittest

from streaming import events as stream_events
from streaming.events import StreamEvent
from streaming.feed import ChatFeed, describe_event
from streaming.twitch import TwitchChat

CHEER = "@badges=bits/100;bits=100;display-name=Ann;mod=0 :ann!ann@ann.tmi.twitch.tv PRIVMSG #chan :Cheer100 lovely stream"
PLAIN = "@badges=;display-name=Ann;mod=0 :ann!ann@ann.tmi.twitch.tv PRIVMSG #chan :hello there"


def handle(line):
    got = []
    TwitchChat("chan", got.append, lambda text: None)._handle(line, None)
    return got


class CheerTests(unittest.TestCase):
    def test_a_cheer_gives_an_event_line_and_then_the_message(self):
        got = handle(CHEER)
        self.assertEqual(len(got), 2)
        self.assertEqual((got[0].kind, got[0].user, got[0].amount, got[0].platform), ("cheer", "Ann", 100, "twitch"))
        self.assertEqual(got[1].text, "Cheer100 lovely stream")

    def test_an_ordinary_message_gives_only_the_message(self):
        got = handle(PLAIN)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0].text, "hello there")

    def test_the_chat_window_line_and_one_bit(self):
        feed = ChatFeed()
        feed.add_event(StreamEvent("cheer", "Ann", 100, "twitch"))
        feed.add_event(StreamEvent("cheer", "Bob", 1, "twitch"))
        feed.add_event(StreamEvent("cheer", "Cy", 0, "twitch"))
        self.assertEqual([line.text for line in feed.since(0)], ["Ann cheered 100 bits", "Bob cheered 1 bit", "Cy cheered"])

    def test_she_thanks_a_cheer_out_loud(self):
        self.assertEqual(stream_events.KINDS["cheer"], "StreamEvent_Cheer")
        self.assertEqual(describe_event(StreamEvent("cheer", "Ann", 5)), "Ann cheered 5 bits")
        self.assertEqual(stream_events.pick_pool(StreamEvent("cheer", "Ann", 100)), "StreamEvent_Cheer")
        self.assertEqual(stream_events.pick_pool(StreamEvent("cheer", "Ann", 500)), "StreamEvent_Cheer_Big")

    def test_the_director_says_the_cheer_and_tells_the_hologram(self):
        from tests.test_stream_events import make
        director, clock, said, state = make()
        looks = []
        director.publish = looks.append
        director.react(StreamEvent("cheer", "Ann", 100, "twitch"))
        self.assertEqual(said[-1][0], "StreamEvent_Cheer")
        self.assertEqual(said[-1][1]["bits"], 100)
        self.assertEqual(looks, ["StreamFlirt"])
        clock.now += 30
        director.react(StreamEvent("cheer", "Bob", 1000, "twitch"))
        self.assertEqual(said[-1][0], "StreamEvent_Cheer_Big")
        self.assertEqual(looks[-1], "StreamBig")

    def test_which_look_goes_with_which_event(self):
        look = stream_events.hologram_event
        self.assertEqual(look(StreamEvent("sub", "A")), "StreamFlirt")
        self.assertEqual(look(StreamEvent("tip", "A")), "StreamFlirt")
        self.assertEqual(look(StreamEvent("gift", "A", 3)), "StreamFlirt")
        self.assertEqual(look(StreamEvent("gift", "A", 10)), "StreamBig")
        self.assertEqual(look(StreamEvent("raid", "A", 5)), "StreamBig")
        self.assertEqual(look(StreamEvent("streak", "A", 5)), "")
        self.assertEqual(look(StreamEvent("chat_messages", "", 50)), "")

    def test_a_broken_hologram_hook_never_stops_her_speaking(self):
        from tests.test_stream_events import make
        director, clock, said, state = make()

        def boom(name):
            raise RuntimeError("no hologram")
        director.publish = boom
        director.react(StreamEvent("sub", "Ann", 0, "twitch"))
        self.assertEqual(said[-1][0], "StreamEvent_Sub")

    def test_the_hologram_has_a_clip_group_for_each_look(self):
        import os
        from ui import hologram
        for name in ("StreamFlirt", "StreamBig", "IntroFlirt"):
            self.assertIn(name, hologram.REACTIONS)
        for clip in hologram.REACTION_GROUPS["flirt"] + hologram.REACTION_GROUPS["happy"]:
            self.assertTrue(os.path.isdir("ui/assets/hologram/clips/" + clip), clip)

    def test_every_event_pool_has_lines_and_the_new_ones_are_plenty(self):
        import json
        with open("voicepacks/default/streaming.json") as f:
            pack = json.load(f)
        for kind, pool in stream_events.KINDS.items():
            self.assertIn(pool, pack)
        for pool, least in (("StreamEvent_Sub", 20), ("StreamEvent_Resub", 15), ("StreamEvent_Gift", 12), ("StreamEvent_Tip", 10), ("StreamEvent_Cheer", 8),
                            ("StreamEvent_Cheer_Big", 4), ("StreamEvent_Raid", 12)):
            self.assertGreaterEqual(len(pack[pool]), least, pool)


if __name__ == "__main__":
    unittest.main()
