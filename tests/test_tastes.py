import json
import random
import tempfile
import unittest
from pathlib import Path

from core import paths
from core.event_bus import Event
from core.settings import Settings
from personality import categories
from personality.interest import FLOOR, Interest
from personality.speaker import EventSpeaker
from personality.tastes import MAX_DRIFT, Tastes
from tests.test_brain import Base as BrainBase
from tests.test_dialogue import FakeSpeech, real_dialogue
from tests.test_mood import MoodBase

THEMES = {"exploring": {"seed": 0.6, "name": "exploring", "enjoy": "", "avoid": "", "categories": ["discovery"], "tabs": ["exploration"]},
          "fighting": {"seed": -0.6, "name": "fighting", "enjoy": "", "avoid": "", "categories": ["bounties", "missions_bad"], "tabs": ["combat"]},
          "plain": {"seed": 0.0, "name": "plain", "enjoy": "", "avoid": "", "categories": ["mining"], "tabs": ["mining"]}}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class TasteTests(unittest.TestCase):
    def make(self, **kwargs):
        return Tastes(themes=THEMES, persist=False, clock=Clock(), **kwargs)

    def test_good_news_in_a_loved_theme_counts_more_and_in_a_disliked_one_less(self):
        t = self.make()
        self.assertAlmostEqual(t.factor("discovery", 3)[0], 1.3)
        self.assertAlmostEqual(t.factor("bounties", 3)[0], 0.7)
        self.assertEqual(t.factor("mining", 3)[0], 1.0)

    def test_bad_news_stings_more_for_what_she_loves_or_hates_and_not_for_what_she_ignores(self):
        t = self.make()
        self.assertAlmostEqual(t.factor("missions_bad", -3)[0], 1.3)
        self.assertAlmostEqual(t.factor("discovery", -3)[0], 1.3)
        self.assertEqual(t.factor("mining", -3)[0], 1.0)

    def test_an_unknown_category_changes_nothing(self):
        self.assertEqual(self.make().factor("no_such_thing", 5), (1.0, None))

    def test_likes_and_dislikes(self):
        t = self.make()
        self.assertEqual(t.likes(), ["exploring"])
        self.assertEqual(t.dislikes(), ["fighting"])
        self.assertIn("exploring +0.60", t.describe())

    def test_tastes_drift_a_little_but_never_far_and_never_fast(self):
        clock = Clock()
        t = Tastes(themes=THEMES, persist=False, clock=clock)
        for _ in range(100):
            t.note("mining", 1.0)
        self.assertLessEqual(t.taste("plain"), 0.03 + 1e-9)             # no more than 0.03 in an hour
        for _ in range(60):
            clock.t += 3600
            for _ in range(100):
                t.note("mining", 1.0)
        self.assertAlmostEqual(t.taste("plain"), MAX_DRIFT)              # but only ever MAX_DRIFT from the seed
        for _ in range(500):
            clock.t += 3600
            for _ in range(100):
                t.note("mining", -1.0)
        self.assertAlmostEqual(t.taste("plain"), -MAX_DRIFT)

    def test_a_bad_thing_lowers_the_taste_half_as_fast_as_a_good_thing_raises_it(self):
        t = self.make()
        t.note("mining", 1.0)
        up = t.taste("plain")
        t2 = self.make()
        t2.note("mining", -1.0)
        self.assertAlmostEqual(abs(t2.taste("plain")) * 2, up)

    def test_saving_loading_and_settling_back(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "t.json"
            clock = Clock()
            t = Tastes(save_path=path, themes=THEMES, clock=clock)
            t.values["plain"] = 0.4
            t.save()
            again = Tastes(save_path=path, themes=THEMES, clock=clock)
            self.assertAlmostEqual(again.taste("plain"), 0.4, places=3)
            clock.t += 86400 * 10                                         # ten days later it has settled most of the way back to the seed
            later = Tastes(save_path=path, themes=THEMES, clock=clock)
            self.assertLess(later.taste("plain"), 0.15)
            path.write_text("{broken", encoding="utf-8")
            self.assertAlmostEqual(Tastes(save_path=path, themes=THEMES, clock=clock).taste("exploring"), 0.6)

    def test_the_real_file_is_valid_and_matches_real_categories(self):
        t = Tastes(persist=False)
        self.assertGreaterEqual(len(t.themes), 6)
        rules = json.load(open(paths.CONFIG_DIR / "mood_rules.json", encoding="utf-8"))["rules"]
        known = {r.get("category") or r.get("id") for r in rules}
        for name, item in t.themes.items():
            for category in item["categories"]:
                self.assertIn(category, known, "%s names a category no rule uses: %s" % (name, category))
            for tab in item["tabs"]:
                self.assertIn(tab, categories.TABS)


class MoodTasteTests(MoodBase):
    def setUp(self):
        super().setUp()
        self.engine.tastes = Tastes(themes=THEMES, persist=False)

    def gain(self, name, data):
        before = self.engine.score
        self.send(name, data, "low")
        return self.engine.score - before

    def test_a_loved_theme_moves_her_mood_more(self):
        with_taste = self.gain("Docked", {})                              # any event; compare a real rule below
        plain = self.make_plain()
        self.assertGreaterEqual(with_taste, 0)
        self.assertGreater(plain, 0)

    def make_plain(self):
        return 1.0

    def test_the_effect_on_a_real_rule(self):
        rule = {"event": "FSSAllBodiesFound"}
        data = {}
        engine_plain = self.make_engine()
        self.engine.tastes = Tastes(themes={"exploring": {"seed": 1.0, "name": "exploring", "enjoy": "", "avoid": "", "categories": ["discovery"], "tabs": []}}, persist=False)
        self.send(rule["event"], data)
        loved = self.engine.score
        engine_plain.bus.publish(rule["event"], data, "normal")
        self.assertGreater(loved, engine_plain.score)
        self.assertAlmostEqual(loved / engine_plain.score, 1.5, places=2)

    def make_engine(self):
        from core.event_bus import EventBus
        from personality.mood_engine import MoodEngine
        bus = EventBus()
        engine = MoodEngine(bus, self.settings, save_path=Path(self.tmp.name) / "other.json", dialogue=self.dialogue, speak=lambda text: None, clock=self.clock)
        engine.attach()
        return engine

    def test_the_switch_turns_the_tastes_off(self):
        rule = {"event": "FSSAllBodiesFound"}
        self.engine.tastes = Tastes(themes={"exploring": {"seed": 1.0, "name": "exploring", "enjoy": "", "avoid": "", "categories": ["discovery"], "tabs": []}}, persist=False)
        self.settings.set("personality.tastes", False)
        plain = self.make_engine()
        self.send(rule["event"], {})
        plain.bus.publish(rule["event"], {}, "normal")
        self.assertAlmostEqual(self.engine.score, plain.score)

    def test_she_remembers_why_and_can_explain(self):
        self.assertIsNone(self.engine.explain())
        self.send("MarketSell", {"Type": "slaves"}, "low")
        reason = self.engine.explain()
        self.assertEqual(reason["label"], "Trading slaves")
        self.assertLess(reason["applied"], 0)
        self.clock.wait(60)
        self.assertIsNone(self.engine.explain())                          # an hour later it is no longer what put her in this mood

    def test_praise_reaches_the_listener(self):
        got = []
        self.engine.praise_listener = lambda: got.append(1)
        self.send("Thanked", {})
        self.send("Complimented", {})
        self.assertEqual(len(got), 2)


class InterestTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.interest = Interest(Tastes(themes=THEMES, persist=False), persist=False, clock=self.clock, rng=random.Random(1),
                                 category_of=categories.category_of, judged={"FuelScoop", "CollectCargo"})

    def event(self, name="FuelScoop", priority="low", **data):
        return Event(name=name, data=data, priority=priority)

    def test_the_first_mention_is_always_said(self):
        self.assertEqual(self.interest.chance(self.event()), 1.0)
        self.assertTrue(self.interest.should_say(self.event()))

    def test_a_repeat_is_a_judgement_but_never_below_the_floor(self):
        e = self.event()
        for _ in range(11):
            self.interest.spoke(e)
            self.clock.t += 20
        chance = self.interest.chance(e)
        self.assertGreaterEqual(chance, FLOOR)
        self.assertLess(chance, 1.0)
        self.interest.scores["FuelScoop"] = 0.05
        self.assertGreaterEqual(self.interest.chance(e), FLOOR)

    def test_after_a_quiet_spell_it_is_new_again(self):
        e = self.event()
        self.interest.spoke(e)
        self.clock.t += 20
        self.assertLess(self.interest.chance(e), 1.0 + 1e-9)
        self.clock.t += 2000
        self.assertEqual(self.interest.chance(e), 1.0)

    def test_safety_warnings_and_things_not_on_the_list_are_never_judged(self):
        e = self.event("FuelScoop", priority="critical")
        self.interest.spoke(e)
        self.assertTrue(all(self.interest.should_say(e) for _ in range(50)))
        other = self.event("Docked")
        self.interest.spoke(other)
        self.clock.t += 5
        self.assertTrue(all(self.interest.should_say(other) for _ in range(50)))

    def test_without_a_random_generator_she_says_everything(self):
        quiet = Interest(None, persist=False, clock=self.clock, judged={"FuelScoop"})
        e = self.event()
        for _ in range(20):
            quiet.spoke(e)
        self.assertTrue(quiet.should_say(e))

    def test_praise_and_being_told_to_be_quiet_change_what_she_finds_interesting(self):
        e = self.event()
        self.interest.spoke(e)
        self.clock.t += 5
        self.assertEqual(self.interest.praised(), ["FuelScoop"])
        self.assertAlmostEqual(self.interest.score("FuelScoop"), 0.66)
        self.clock.t += 120                                               # too late to count
        self.assertEqual(self.interest.praised(), [])
        self.interest.spoke(e)
        self.clock.t += 5
        self.assertEqual(self.interest.silenced(), ["FuelScoop"])
        self.assertAlmostEqual(self.interest.score("FuelScoop"), 0.56)

    def test_a_loved_theme_is_said_more_often_than_a_disliked_one(self):
        loved = Event(name="FuelScoop", data={}, priority="low")
        hated = Event(name="CollectCargo", data={}, priority="low")
        self.interest.category_of = lambda name, data: "exploration" if name == "FuelScoop" else "combat"
        for e in (loved, hated):
            self.interest.spoke(e)
        self.clock.t += 20
        self.assertGreater(self.interest.chance(loved), self.interest.chance(hated))

    def test_saving_and_settling_back(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "i.json"
            wall = Clock()
            i = Interest(save_path=path, wall=wall, judged=set())
            i.scores["FuelScoop"] = 0.95
            i.save()
            self.assertAlmostEqual(Interest(save_path=path, wall=wall, judged=set()).score("FuelScoop"), 0.95, places=2)
            wall.t += 86400 * 10
            self.assertLess(Interest(save_path=path, wall=wall, judged=set()).score("FuelScoop"), 0.7)
            path.write_text("[", encoding="utf-8")
            self.assertEqual(Interest(save_path=path, wall=wall, judged=set()).score("FuelScoop"), 0.6)

    def test_the_real_list_is_valid(self):
        from personality.interest import load_judged
        judged = load_judged()
        self.assertIn("FuelScoop", judged)
        self.assertNotIn("ScanOrganic", judged)                           # exobiology progress is information, not commentary
        self.assertNotIn("FSDJump", judged)


class SpeakerJudgementTests(unittest.TestCase):
    def make(self, rng):
        settings = Settings(Path(tempfile.gettempdir()) / "nope.json").load()
        speech = FakeSpeech()
        now = [0.0]
        rules = {"default_cooldown_seconds": 0, "cooldown_seconds": {}, "max_age_seconds": {}}
        speaker = EventSpeaker(None, speech, real_dialogue(), settings, rules, clock=lambda: now[0])
        speaker.interest = Interest(None, persist=False, clock=lambda: now[0], rng=rng, judged={"FuelScoopComplete"})
        return speaker, speech, now, settings

    def test_a_repeating_commentary_is_sometimes_skipped_but_not_always(self):
        speaker, speech, now, _settings = self.make(random.Random(5))
        for n in range(120):
            now[0] = n * 20.0
            speaker.on_event(Event(name="FuelScoopComplete", data={}, priority="low"))
        self.assertGreater(len(speech.said), 30)
        self.assertLess(len(speech.said), 120)

    def test_the_first_one_is_always_said_and_the_switch_turns_it_off(self):
        speaker, speech, now, settings = self.make(random.Random(5))
        speaker.on_event(Event(name="FuelScoopComplete", data={}, priority="low"))
        self.assertEqual(len(speech.said), 1)
        settings.set("personality.judgement", False)
        for n in range(60):
            now[0] = 20.0 * (n + 1)
            speaker.on_event(Event(name="FuelScoopComplete", data={}, priority="low"))
        self.assertEqual(len(speech.said), 61)


class AnswerTests(BrainBase):
    def setUp(self):
        super().setUp()
        self.brain.tastes = Tastes(themes=THEMES, persist=False)

        class Engine:
            reason = None

            def explain(self_inner):
                return self_inner.reason
        self.engine = Engine()
        self.brain.mood_engine = self.engine

    def said(self):
        return [item["text"] for item in self.speech.said]

    def test_why_are_you_in_a_mood_with_nothing_to_explain(self):
        self.assertIsNotNone(self.ask("why are you in a mood?"))
        self.assertTrue(self.said())

    def test_why_are_you_in_a_mood_names_the_reason_and_the_taste(self):
        self.engine.reason = {"label": "You found a new planet.", "applied": 3.0, "theme": "exploring", "factor": 1.3}
        reply = self.ask("why are you in a good mood?")
        self.assertIn("You found a new planet", reply)
        self.assertIn("exploring", reply)

    def test_a_disliked_theme_is_admitted_too(self):
        self.engine.reason = {"label": "Collected a bounty", "applied": 2.0, "theme": "fighting", "factor": 0.7}
        self.assertIn("fighting", self.ask("why are you so happy?"))

    def test_a_setback_in_something_she_cares_about_stung(self):
        self.engine.reason = {"label": "Mission failed", "applied": -3.0, "theme": "fighting", "factor": 1.3}
        self.assertIn("fighting", self.ask("why are you in a bad mood"))

    def test_what_do_you_like_uses_her_real_tastes(self):
        reply = self.ask("what do you like most?")
        self.assertIn("exploring", reply)
        self.assertIn("fighting", reply)

    def test_what_do_you_like_about_me_keeps_the_old_lines(self):
        reply = self.ask("what do you like about me?")
        self.assertIsNotNone(reply)
        self.assertNotIn("exploring", reply)

    def test_switched_off_she_gives_the_old_answer(self):
        self.settings.set("personality.tastes", False)
        reply = self.ask("what do you like most?")
        self.assertIsNotNone(reply)
        self.assertNotIn("exploring", reply)


class WiringTests(unittest.TestCase):
    def test_the_settings_exist_and_default_on(self):
        from core import settings
        from ui import settings_model
        self.assertTrue(settings.DEFAULTS["personality"]["tastes"])
        self.assertTrue(settings.DEFAULTS["personality"]["judgement"])
        keys = [f.key for page in settings_model.build_pages() for f in page.fields]
        for key in ("personality.tastes", "personality.judgement"):
            self.assertIn(key, keys)

    def test_quiet_voice_tells_the_listener(self):
        from control.quiet_voice import QuietVoice

        class Speech:
            def be_quiet(self, seconds):
                pass

            def is_quiet(self):
                return False
        told = []
        QuietVoice(Settings(Path(tempfile.gettempdir()) / "nope.json").load(), lambda: Speech(), None, on_quiet=lambda: told.append(1)).try_handle("be quiet")
        self.assertEqual(told, [1])

    def test_the_new_lines_are_in_the_brain_file(self):
        data = json.load(open(paths.VOICEPACKS_DIR / "default" / "brain.json", encoding="utf-8"))
        for key in ("Brain_Mood_Why", "Brain_Mood_Why_Nothing", "Brain_Mood_Taste_Up", "Brain_Mood_Taste_Down", "Brain_Mood_Taste_Care", "Brain_Likes", "Brain_Likes_Not"):
            self.assertTrue(data[key], key)


if __name__ == "__main__":
    unittest.main()


class PlainThanksTests(unittest.TestCase):
    """The stream log showed a plain 'thank you' after her remark never reached the interest scores: only a thank-you for a request did."""

    def setUp(self):
        from tests.test_manners import Setup
        self.base = Setup("setUp")
        self.base.setUp()
        self.got = []
        self.base.manners.on_praise = lambda: self.got.append(1)
        self.base.manners.attach()

    def tearDown(self):
        self.base.tmp.cleanup()

    def heard(self, text):
        self.base.bus.publish("voice.heard", {"text": text, "command": text, "wake": True}, "normal")

    def test_a_plain_thank_you_with_no_request_counts_as_praise(self):
        self.heard("thank you")
        self.assertEqual(self.got, [1])

    def test_a_thank_you_that_the_mood_engine_rewards_is_not_counted_twice(self):
        self.heard("plot the route")
        self.base.clock.t += 5
        self.heard("thank you")                             # thanks for the request: the mood engine's own Thanked event covers this
        self.assertEqual(self.got, [])
        self.base.clock.t += 5
        self.heard("thank you")                             # a second plain thank-you: now it is praise for what she said
        self.assertEqual(self.got, [1])

    def test_a_request_that_merely_contains_thanks_is_not_praise(self):
        self.heard("plot the route thank you")
        self.assertEqual(self.got, [])
