import random
import unittest

from streaming import intro as I
from streaming.chat import ChatMessage


class Settings(dict):
    def get(self, key, default=None):
        return dict.get(self, key, default)


class Rig:
    def __init__(self, ai=None, enabled=True, free=True):
        self.t = 0.0
        self.keys, self.texts, self.events = [], [], []
        self.is_free = free
        s = Settings({"streaming.enabled": enabled, "streaming.intro_wait": 60, "streaming.intro_minutes": 10})
        self.intro = I.StreamIntro(s, lambda k, f=None: self.keys.append((k, f)), self.texts.append, ai, lambda: self.is_free,
                                   self.events.append, lambda: self.t, random.Random(1))

    def msg(self, text, user="Gav"):
        return self.intro.offer(ChatMessage("twitch", user, text))

    def run(self, seconds):
        out = []
        end = self.t + seconds
        while self.t < end:
            self.t += 1.0
            r = self.intro.pump()
            if r:
                out.append(r)
        return out


class IntroTests(unittest.TestCase):
    def test_needs_chat_on(self):
        self.assertEqual(Rig(enabled=False).intro.start(), "off")

    def test_start_twice(self):
        r = Rig()
        self.assertEqual(r.intro.start(), "started")
        self.assertEqual(r.intro.start(), "running")

    def test_quiet_minute_then_begin(self):
        r = Rig()
        r.intro.start()
        self.msg = r.msg
        r.msg("hello there")
        self.assertEqual(r.run(55), [])
        self.assertEqual(r.keys, [])
        self.assertIn("began", r.run(10))
        self.assertTrue(r.keys[0][0].startswith("StreamIntro_Begin_"))

    def test_answers_with_ai_and_adds_name(self):
        r = Rig(ai=lambda m: "welcome to the show")
        r.intro.start()
        r.run(61)
        r.msg("hi starling")
        r.run(10)
        self.assertTrue(r.texts and r.texts[0].lower().startswith("gav"))

    def test_every_reply_mentions_what_she_is_doing_and_acts_it(self):
        seen = []
        r = Rig(ai=lambda m: seen.append(m[0]["content"]) or "hello")
        r.intro.start()
        r.run(61)
        before = len(r.events)
        r.msg("hi starling")
        r.run(12)
        self.assertEqual(len(seen), 1)
        self.assertIn(r.intro.activity, seen[0])
        self.assertIn("ALWAYS", seen[0])
        self.assertGreater(len(r.events), before)           # the hologram was told to play a clip

    def test_falls_back_to_lines(self):
        r = Rig(ai=lambda m: None)
        r.intro.start()
        r.run(61)
        r.msg("hi starling")
        r.run(10)
        self.assertEqual(r.texts, [])
        self.assertTrue(any(k.startswith(("StreamIntro_Reply", "StreamIntro_Flirt")) for k, _ in r.keys))

    def test_commands_not_taken(self):
        r = Rig()
        r.intro.start()
        self.assertFalse(r.msg("!starling what is a neutron star"))

    def test_o7_goes_to_the_normal_salute_rules(self):
        r = Rig()
        r.intro.start()
        r.run(61)
        self.assertFalse(r.msg("o7"))
        self.assertFalse(r.msg("hi Starling o7"))
        self.assertEqual(len(r.intro.queue), 0)

    def test_she_is_a_covas_who_loves_exploring(self):
        seen = []
        r = Rig(ai=lambda m: seen.append(m[0]["content"]) or "hello")
        r.intro.start()
        r.run(61)
        r.msg("hi starling")
        r.run(12)
        self.assertIn("COVAS", seen[0])
        self.assertIn("exploring", seen[0])
        self.assertIn("Never say you are 'just an AI'", seen[0])

    def test_filters(self):
        r = Rig()
        r.intro.start()
        r.run(61)
        r.msg("look http://spam.com")
        r.msg("x" * 300)
        r.msg("hi", user="Nightbot")
        self.assertEqual(len(r.intro.queue), 0)

    def test_waits_when_busy(self):
        r = Rig(ai=lambda m: "hello")
        r.intro.start()
        r.run(61)
        r.is_free = False
        r.msg("hi")
        r.run(20)
        self.assertEqual(r.texts, [])
        r.is_free = True
        r.run(10)
        self.assertEqual(len(r.texts), 1)

    def test_filler_when_quiet(self):
        r = Rig()
        r.intro.start()
        r.run(61)
        r.run(120)
        self.assertTrue(any(k.startswith("StreamIntro_Filler") for k, _ in r.keys))

    def test_ends_and_stops_answering(self):
        r = Rig()
        r.intro.start()
        out = r.run(600)
        self.assertIn("ended", out)
        self.assertFalse(r.intro.running)
        self.assertFalse(r.msg("hi"))
        self.assertEqual(r.keys[-1][0], "StreamIntro_End")

    def test_cancel(self):
        r = Rig()
        self.assertFalse(r.intro.cancel())
        r.intro.start()
        self.assertTrue(r.intro.cancel())
        self.assertEqual(r.run(100), [])


class VoiceTests(unittest.TestCase):
    def make(self):
        r = Rig()
        said = []

        class N:
            def say(self, key, fields=None):
                said.append(key)
        return r, I.IntroVoice(lambda: r.intro, N()), said

    def test_minutes(self):
        self.assertEqual(I.minutes_in("start a five minute intro"), 5)
        self.assertEqual(I.minutes_in("start ten minit intro"), 10)
        self.assertIsNone(I.minutes_in("start the intro"))

    def test_start_and_stop(self):
        r, v, said = self.make()
        self.assertIsNotNone(v.try_handle("Start ten minute intro"))
        self.assertTrue(r.intro.running)
        self.assertEqual(said[-1], "StreamIntro_Start")
        v.try_handle("start the intro")
        self.assertEqual(said[-1], "StreamIntro_Already")
        self.assertIsNotNone(v.try_handle("I'm ready"))
        self.assertFalse(r.intro.running)

    def test_ordinary_talk_ignored(self):
        r, v, said = self.make()
        for s in ("i'm ready", "stop the intro", "start a timer for ten minutes", "what is the intro cost", "start my ten minute stream"):
            self.assertIsNone(v.try_handle(s), s)
        self.assertEqual(said, [])

    def test_chat_off(self):
        r = Rig(enabled=False)
        said = []

        class N:
            def say(self, key, fields=None):
                said.append(key)
        v = I.IntroVoice(lambda: r.intro, N())
        v.try_handle("start ten minute intro")
        self.assertEqual(said, ["StreamIntro_NoChat"])


if __name__ == "__main__":
    unittest.main()


class MatchesTheHologramTests(unittest.TestCase):
    """0.96.233: what she says she is doing is the clip that plays (hair -> hair clips, mirror -> check_mirror, collar -> adjust_suit)."""

    def test_begin_and_filler_match_the_event_that_follows(self):
        want = {"Hair": "IntroHair", "Mirror": "IntroMirror", "Suit": "IntroSuit"}
        for seed in range(12):
            r = Rig()
            r.intro.rng = random.Random(seed)
            r.intro.start()
            r.run(61)
            r.run(300)
            pools = [k for k, _ in r.keys if k.startswith(("StreamIntro_Begin_", "StreamIntro_Filler_"))]
            self.assertTrue(pools)
            events = [e for e in r.events if e.startswith("Intro") and e != "IntroFlirt"]
            self.assertEqual(len(pools), len(events))
            for pool, event in zip(pools, events):
                self.assertEqual(want[pool.rsplit("_", 1)[1]], event)

    def test_what_she_says_is_one_of_that_groups_phrases(self):
        r = Rig()
        r.intro.start()
        r.run(61)
        r.run(300)
        for key, fields in r.keys:
            if key.startswith("StreamIntro_Filler_") or key.startswith("StreamIntro_Begin_"):
                group = key.rsplit("_", 1)[1].lower()
                self.assertIn(fields["activity"], I.GROUPS[group][1])

    def test_ai_reply_plays_the_clip_for_the_activity_in_the_prompt(self):
        seen = []

        def ai(messages):
            seen.append(messages[0]["content"])
            return "hello there"
        r = Rig(ai=ai)
        r.intro.start()
        r.run(61)
        before = len(r.events)
        r.msg("hi starling")
        r.run(10)
        group = [g for g, (event, acts) in I.GROUPS.items() if r.events[-1] == event]
        self.assertEqual(len(group), 1)
        self.assertTrue(any(a in seen[-1] for a in I.GROUPS[group[0]][1]))
        self.assertGreater(len(r.events), before)

    def test_flirty_reply_plays_a_flirty_look(self):
        r = Rig(ai=lambda m: None)
        r.intro.rng = random.Random(3)
        r.intro.start()
        r.run(61)
        flirty = 0
        for n in range(40):
            r.msg("hi starling", user="U%d" % n)
            r.run(10)
        flirts = [k for k, _ in r.keys if k == "StreamIntro_Flirt"]
        self.assertTrue(flirts)
        self.assertGreaterEqual(r.events.count(I.FLIRT_EVENT), len(flirts))

    def test_the_end_line_gets_a_flirty_look(self):
        r = Rig()
        r.intro.start()
        r.run(600)
        self.assertEqual(r.keys[-1][0], "StreamIntro_End")
        self.assertEqual(r.events[-1], I.FLIRT_EVENT)

    def test_every_pool_and_clip_exists(self):
        import json
        import os
        from ui import hologram
        pack = json.load(open("voicepacks/default/streaming.json"))
        for group, (event, acts) in I.GROUPS.items():
            for base in ("StreamIntro_Begin_", "StreamIntro_Reply_", "StreamIntro_Filler_"):
                lines = pack[base + group.capitalize()]
                self.assertGreaterEqual(len(lines), 6)
                for line in lines:
                    self.assertIn("{activity}", line)
            kind = hologram.REACTIONS[event][0]
            for clip in hologram.REACTION_GROUPS[kind]:
                self.assertTrue(os.path.isdir("ui/assets/hologram/clips/" + clip), clip)
        for clip in hologram.REACTION_GROUPS["flirt"]:
            self.assertTrue(os.path.isdir("ui/assets/hologram/clips/" + clip), clip)
            self.assertNotIn(clip, hologram.NAUGHTY_CLIPS)
        self.assertGreaterEqual(len(pack["StreamIntro_Flirt"]), 10)
        self.assertGreaterEqual(len(pack["StreamIntro_End"]), 6)


class TidbitTests(unittest.TestCase):
    """0.96.233: when chat is quiet she sometimes tells an Elite fact or bit of lore while she 'gets ready'."""

    def rig(self, tidbit, **extra):
        r = Rig()
        r.intro.tidbit = tidbit
        for key, value in extra.items():
            r.intro.settings[key] = value
        r.intro.rng = random.Random(5)
        return r

    def test_a_filler_can_be_a_fact_with_a_lead_in_about_what_she_is_doing(self):
        r = self.rig(lambda: "Beagle Point is far away.")
        r.intro.start()
        r.run(61)
        r.run(900)
        self.assertIn("Beagle Point is far away.", r.texts)
        leads = [f for k, f in r.keys if k == "StreamIntro_Tidbit"]
        self.assertTrue(leads)
        self.assertTrue(all(f["activity"] in I.ACTIVITIES for f in leads))
        self.assertTrue(any(k.startswith("StreamIntro_Filler_") for k, _ in r.keys))      # and still some ordinary getting-ready lines
        self.assertEqual(len([e for e in r.events if e in ("IntroHair", "IntroMirror", "IntroSuit")]) >= len(leads), True)

    def test_the_lead_in_comes_before_the_fact(self):
        order = []
        r = Rig()
        r.intro.tidbit = lambda: "A fact."
        r.intro.say_key = lambda k, f=None: order.append(k)
        r.intro.say_text = lambda t: order.append("text:" + t)
        r.intro.rng = random.Random(5)
        r.intro.start()
        r.run(61)
        r.run(900)
        i = order.index("text:A fact.")
        self.assertEqual(order[i - 1], "StreamIntro_Tidbit")

    def test_switched_off_or_nothing_to_say_means_only_getting_ready_lines(self):
        for r in (self.rig(lambda: "A fact.", **{"streaming.intro_facts": False}), self.rig(lambda: None), self.rig(None)):
            r.intro.start()
            r.run(61)
            r.run(600)
            self.assertEqual(r.texts, [])
            self.assertFalse(any(k == "StreamIntro_Tidbit" for k, _ in r.keys))

    def test_a_broken_fact_source_never_stops_the_intro(self):
        def boom():
            raise RuntimeError("no facts")
        r = self.rig(boom)
        r.intro.start()
        r.run(61)
        self.assertIn("ended", r.run(600))

    def test_the_real_fact_source(self):
        import json
        from streaming import wiring
        from tests.test_dialogue import real_dialogue

        class App:
            dialogue = real_dialogue()
        tidbit = wiring.make_tidbit(App())
        seen = set()
        for _ in range(60):
            text = tidbit()
            self.assertTrue(text)
            self.assertLessEqual(len(text), wiring.TIDBIT_MAX)
            self.assertNotIn("{", text)
            seen.add(text)
        self.assertGreater(len(seen), 30)                       # plenty of different ones, not the same few
        with open("voicepacks/default/streaming.json") as f:
            lead = json.load(f)["StreamIntro_Tidbit"]
        self.assertGreaterEqual(len(lead), 6)
        self.assertTrue(all("{activity}" in line for line in lead))
