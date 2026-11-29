"""Twitch cheers (bits) get their own line in the chat window; she does not talk about them."""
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

    def test_she_does_not_speak_about_a_cheer(self):
        self.assertNotIn("cheer", stream_events.KINDS)
        self.assertEqual(describe_event(StreamEvent("cheer", "Ann", 5)), "Ann cheered 5 bits")

    def test_a_nonsense_bits_tag_is_ignored(self):
        got = handle(CHEER.replace("bits=100", "bits=lots"))
        self.assertEqual(len(got), 1)


if __name__ == "__main__":
    unittest.main()
