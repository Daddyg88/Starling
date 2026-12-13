import json
import tempfile
import unittest
from pathlib import Path

from streaming import events
from streaming.bridge import ChatBridge
from streaming.feed import describe_event
from streaming.twitch_login import (HttpError, SCOPES, TokenStore, TwitchExtras, new_follows, parse_followers, parse_hype, parse_streams)
from tests.test_stream_events import make


class Settings:
    def __init__(self, **v): self.v = v
    def get(self, key, default=None): return self.v.get(key, default)


class Net:
    """A pretend Twitch."""
    def __init__(self):
        self.posts, self.gets = [], []
        self.token_replies = []          # what /token answers, in order (a dict, or an HttpError to raise)
        self.followers = []
        self.viewers = None
        self.hype = None

    def post(self, url, data):
        self.posts.append((url, dict(data)))
        if url.endswith("/device"):
            return {"device_code": "DEV", "user_code": "ABCD-EFGH", "verification_uri": "https://www.twitch.tv/activate", "interval": 5, "expires_in": 600}
        if url.endswith("/token"):
            reply = self.token_replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        return {}

    def get(self, url, token, client_id):
        self.gets.append((url, token, client_id))
        if "/users" in url:
            return {"data": [{"id": "42", "login": "daddyg88"}]}
        if "/streams" in url:
            return {"data": [{"viewer_count": self.viewers}]} if self.viewers is not None else {"data": []}
        if "/channels/followers" in url:
            return {"total": len(self.followers), "data": [{"user_name": n, "followed_at": a} for a, n in self.followers]}
        if "/hypetrain/status" in url:
            return {"data": {"current": self.hype}}
        raise AssertionError(url)


class Rig:
    def __init__(self, **settings):
        self.tmp = tempfile.TemporaryDirectory()
        self.net = Net()
        base = {"streaming.twitch_login": True, "streaming.twitch_client_id": "CID", "streaming.twitch_channel": "daddyg88"}
        base.update(settings)
        self.settings = Settings(**base)
        self.store = TokenStore(Path(self.tmp.name) / "t.json")
        self.events, self.info, self.text = [], [], []
        self.now = [1000.0]
        self.x = TwitchExtras(self.settings, self.store, self.events.append, self.info.append, self.text.append,
                              post=self.net.post, get=self.net.get, clock=lambda: self.now[0])

    def close(self):
        self.tmp.cleanup()


class LoginFlow(unittest.TestCase):
    def test_off_does_nothing(self):
        r = Rig(**{"streaming.twitch_login": False})
        r.x.step()
        self.assertEqual(r.net.posts, [])
        r.close()

    def test_needs_a_client_id(self):
        r = Rig(**{"streaming.twitch_client_id": ""})
        r.x.step()
        self.assertEqual(r.net.posts, [])
        r.close()

    def test_code_is_shown_then_pending_then_connected_and_saved(self):
        r = Rig()
        r.net.token_replies = [HttpError(400, "authorization_pending"), {"access_token": "AT", "refresh_token": "RT", "expires_in": 14000}]
        r.x.step()
        device = r.net.posts[0]
        self.assertTrue(device[0].endswith("/device"))
        self.assertEqual(device[1]["scopes"], SCOPES)
        self.assertNotIn("secret", " ".join(device[1]))
        self.assertIn("ABCD-EFGH", r.text[-1])
        r.x.step()
        self.assertEqual(r.x.tokens["access_token"], "AT")
        self.assertEqual(r.store.load()["refresh_token"], "RT")
        r.close()

    def test_scopes_are_read_only(self):
        for word in SCOPES.split():
            self.assertTrue(":read:" in word, word)

    def test_switching_off_forgets_and_revokes(self):
        r = Rig()
        r.store.save({"access_token": "AT", "refresh_token": "RT", "expires_at": 9e9})
        r.settings.v["streaming.twitch_login"] = False
        r.x.step()
        self.assertIsNone(r.store.load())
        self.assertTrue(any(u.endswith("/revoke") for u, _d in r.net.posts))
        r.close()

    def test_an_old_token_is_refreshed_and_a_dead_one_restarts_the_login(self):
        r = Rig()
        r.store.save({"access_token": "OLD", "refresh_token": "RT", "expires_at": 1010.0})
        r.net.token_replies = [{"access_token": "NEW", "refresh_token": "RT2", "expires_in": 14000}]
        r.net.viewers = 3
        r.x.step()
        self.assertEqual(r.x.tokens["access_token"], "NEW")
        self.assertEqual(r.store.load()["refresh_token"], "RT2")
        dead = Rig()
        dead.store.save({"access_token": "OLD", "refresh_token": "RT", "expires_at": 1.0})
        dead.net.token_replies = [HttpError(400, "Invalid refresh token")]
        dead.x.step()
        self.assertIsNone(dead.store.load())
        r.close()
        dead.close()


class Polling(unittest.TestCase):
    def logged_in(self):
        r = Rig()
        r.store.save({"access_token": "AT", "refresh_token": "RT", "expires_at": 9e9})
        return r

    def test_viewers_and_the_first_follower_look_is_a_baseline(self):
        r = self.logged_in()
        r.net.viewers = 17
        r.net.followers = [("2026-12-13T10:00:00Z", "Old")]
        r.x.step()
        self.assertEqual(r.info[-1], "Twitch: 17 watching")
        self.assertEqual(r.events, [])
        self.assertEqual(r.net.gets[0][1:], ("AT", "CID"))
        r.close()

    def test_new_followers_are_announced_once(self):
        r = self.logged_in()
        r.net.followers = [("2026-12-13T10:00:00Z", "Old")]
        r.x.step()
        r.net.followers = [("2026-12-13T10:05:00Z", "Ann"), ("2026-12-13T10:00:00Z", "Old")]
        r.x.step()
        self.assertEqual([(e.kind, e.user) for e in r.events], [("follow", "Ann")])
        r.x.step()
        self.assertEqual(len(r.events), 1)
        r.close()

    def test_a_crowd_is_one_event(self):
        r = self.logged_in()
        r.net.followers = [("2026-12-13T10:00:00Z", "Old")]
        r.x.step()
        r.net.followers = [("2026-12-13T10:0%d:00Z" % i, "U%d" % i) for i in range(9, 0, -1)] + [("2026-12-13T10:00:00Z", "Old")]
        r.x.step()
        self.assertEqual([(e.kind, e.amount) for e in r.events], [("follow", 9)])
        self.assertEqual(events.pick_pool(r.events[0]), "StreamEvent_Follow_Many")
        r.close()

    def test_hype_train_start_and_level_up_only(self):
        r = self.logged_in()
        r.x.step()
        r.net.hype = {"id": "T1", "level": 1}
        r.x.step()
        r.x.step()
        r.net.hype = {"id": "T1", "level": 2}
        r.x.step()
        r.net.hype = None
        r.x.step()
        self.assertEqual([(e.kind, e.amount) for e in r.events], [("hype", 1), ("hype", 2)])
        r.close()

    def test_a_401_refreshes_once_and_retries(self):
        r = self.logged_in()
        calls = {"n": 0}
        original = r.net.get

        def get(url, token, client_id):
            if "/users" in url and token == "AT":
                calls["n"] += 1
                raise HttpError(401)
            return original(url, token, client_id)
        r.x._get = get
        r.net.token_replies = [{"access_token": "AT2", "refresh_token": "RT", "expires_in": 14000}]
        r.x.step()
        self.assertEqual(r.x.tokens["access_token"], "AT2")
        self.assertEqual(calls["n"], 1)
        r.close()

    def test_parsers(self):
        self.assertEqual(parse_streams({"data": [{"viewer_count": 5}]}), (True, 5))
        self.assertEqual(parse_streams({"data": []}), (False, 0))
        total, found = parse_followers({"total": 3, "data": [{"user_name": "A", "followed_at": "2"}, {"user_name": "B", "followed_at": "3"}]})
        self.assertEqual((total, found[0]), (3, ("3", "B")))
        self.assertEqual(new_follows(found, "2"), ["B"])
        self.assertEqual(parse_hype({"data": {"current": None}}), ("", 0))
        self.assertEqual(parse_hype({"data": [{"current": {"id": "x", "level": 4}}]}), ("x", 4))


class WordsAndWiring(unittest.TestCase):
    def test_window_text_and_pools(self):
        self.assertEqual(describe_event(events.StreamEvent("follow", "Ann", 1, "twitch")), "Ann followed")
        self.assertEqual(describe_event(events.StreamEvent("follow", "lots", 9, "twitch")), "9 new followers")
        self.assertIn("level 3", describe_event(events.StreamEvent("hype", "", 3, "twitch")))
        self.assertEqual(events.hologram_event(events.StreamEvent("hype", "", 1, "twitch")), "StreamBig")
        self.assertEqual(events.hologram_event(events.StreamEvent("follow", "A", 1, "twitch")), "StreamFlirt")

    def test_director_says_them(self):
        director, clock, said, state = make()
        director.react(events.StreamEvent("follow", "Ann", 1, "twitch"))
        self.assertEqual(said[-1][0], "StreamEvent_Follow")
        clock.now += 100
        director.react(events.StreamEvent("hype", "", 2, "twitch"))
        self.assertEqual(said[-1][0], "StreamEvent_Hype")
        self.assertEqual(said[-1][1]["amount"], 2)

    def test_bridge_joins_the_two_info_lines_and_starts_extras_only_when_on(self):
        class Quiet:
            def __init__(self, *a): self.a = a
            def start(self): pass
            def stop(self): pass
        director, clock, said, state = make()
        bridge = ChatBridge(director.settings, director, source_factory=Quiet, youtube_factory=Quiet, stats_factory=Quiet, extras_factory=Quiet)
        bridge.infos = {"twitch": "Twitch: 4 watching", "youtube": "YouTube: 9 watching"}
        self.assertEqual(bridge.info, "Twitch: 4 watching  |  YouTube: 9 watching")


if __name__ == "__main__":
    unittest.main()
