"""She guesses what you are doing from the ship, what is fitted and what you have done in it (0.96.262)."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from core.event_bus import Event, EventBus
from core.settings import Settings
from journal.notoriety import NotoriousShips
from personality import activity
from personality.activity import ActivityGuess, ShipHistory, fitted, load_roles, prior
from personality.line_keys import keys_for
from personality.tastes import Tastes
from tests.test_brain import Base
from tests.test_mood import MoodBase

ROLES = load_roles()


def state(ship="python", ship_id=7, modules=None, slot_fit=None):
    return SimpleNamespace(ship=ship, ship_id=ship_id, ship_model=None, modules=modules or [], slot_fit=slot_fit)


class TableTests(unittest.TestCase):
    def test_the_table_is_real_and_the_longest_key_wins(self):
        self.assertGreater(len(ROLES), 20)
        self.assertEqual(prior(ROLES, "type9_military"), {"fighting": 1.0})
        self.assertIn("trading", prior(ROLES, "type9"))
        self.assertEqual(prior(ROLES, "lakonminer"), {"mining": 2.0})
        self.assertEqual(prior(ROLES, "some_new_ship"), {})

    def test_fittings(self):
        miner = fitted(["hpt_mininglaser_fixed_medium", "hpt_mininglaser_fixed_medium", "int_refinery_size3_class1", "int_dronecontrol_prospector_size3_class1"])
        self.assertGreater(miner["mining"], 1.5)
        self.assertEqual(miner["fighting"], 0.0)
        self.assertGreater(fitted(["int_detailedsurfacescanner_tiny", "int_fuelscoop_size5_class5"])["exploring"], 1.0)
        hauler = fitted(["int_cargorack_size6_class1"] * 6)
        self.assertGreater(hauler["trading"], 0.6)
        guns = fitted([], {"weapons": {"large": 2, "medium": 4}})
        self.assertGreater(guns["fighting"], 1.0)
        self.assertEqual(fitted(None)["mining"], 0.0)


class GuessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings = Settings(Path(self.tmp.name) / "s.json").load()
        self.bus = EventBus()
        self.state = state()
        self.history = ShipHistory(Path(self.tmp.name) / "h.json", persist=True)
        self.book = NotoriousShips()
        self.fav = SimpleNamespace(is_favourite=lambda code: code == "lakonminer")
        self.guesser = ActivityGuess(self.bus, self.settings, lambda: self.state, history=self.history, roles=ROLES,
                                     notoriety_provider=lambda: self.book, favourite=self.fav, tastes=Tastes(persist=False))
        self.guesser.attach()

    def test_a_type_11_means_mining(self):
        self.state = state("lakonminer", 3)
        found = self.guesser.guess()
        self.assertEqual(found["activity"], "mining")
        self.assertEqual(found["doing"], "mining")
        self.assertTrue(found["favourite"])

    def test_an_ordinary_ship_with_no_history_is_not_guessed(self):
        self.state = state("cobramkiii", 4)
        self.assertIsNone(self.guesser.guess())

    def test_kills_in_a_ship_mean_hunting(self):
        self.state = state("cobramkiii", 4)
        for _ in range(16):
            self.bus.publish("Bounty", {"TotalReward": 5000}, "normal")
        found = self.guesser.guess()
        self.assertEqual(found["activity"], "fighting")
        self.assertEqual(found["doing"], "hunting bounties")
        self.assertEqual(self.history.get(4)["kills"], 16)

    def test_what_you_did_in_another_ship_does_not_count_here(self):
        self.state = state("cobramkiii", 4)
        for _ in range(16):
            self.bus.publish("Bounty", {}, "normal")
        self.state = state("cobramkiii", 5)
        self.assertIsNone(self.guesser.guess())

    def test_a_notorious_ship_is_up_to_mischief(self):
        self.state = state("cobramkiii", 4)
        self.book.mark(4, 20000)           # level 2
        found = self.guesser.guess()
        self.assertEqual(found["activity"], "mischief")
        self.assertEqual(found["notoriety"], 2)

    def test_a_clear_lead_is_needed(self):
        self.state = state("anaconda", 9)           # a bit of everything: she says she is not sure
        self.assertIsNone(self.guesser.guess())

    def test_vehicles_are_never_guessed(self):
        self.state = state("testbuggy", 1)
        self.assertIsNone(self.guesser.guess())

    def test_her_taste_is_reported(self):
        self.state = state("lakonminer", 3)
        self.guesser.tastes.values["mining"] = 0.5
        self.assertEqual(self.guesser.guess()["taste"], "love")
        self.guesser.tastes.values["mining"] = -0.5
        self.assertEqual(self.guesser.guess()["taste"], "dislike")

    def test_history_is_saved_and_read_back(self):
        self.history.add(4, "mined", 12)
        self.history.save()
        again = ShipHistory(Path(self.tmp.name) / "h.json")
        self.assertEqual(again.get(4)["mined"], 12)
        self.assertEqual(again.get(99)["kills"], 0)

    def test_junk_in_the_history_file_is_ignored(self):
        path = Path(self.tmp.name) / "bad.json"
        path.write_text("{not json", encoding="utf-8")
        self.assertEqual(ShipHistory(path).counts, {})

    def test_the_ship_count_is_limited(self):
        for ship in range(activity.MAX_SHIPS + 20):
            self.history.add(ship, "kills")
        self.assertLessEqual(len(self.history.counts), activity.MAX_SHIPS)


class ProfessionTests(GuessTests):
    """Colonising, passengers, rescue, Thargoids, exobiology and Powerplay (0.96.263)."""

    def setUp(self):
        super().setUp()
        self.state = state("cobramkiii", 4)

    def test_colony_deliveries_mean_colonising(self):
        for _ in range(4):
            self.guesser.on_entry({"event": "ColonisationContribution", "Contributions": []})
        self.assertEqual(self.guesser.guess()["activity"], "colonising")
        self.assertEqual(self.guesser.guess()["doing"], "hauling for a colony build")

    def test_passenger_missions_mean_passengers(self):
        for _ in range(4):
            self.guesser.on_entry({"event": "MissionAccepted", "Name": "Mission_PassengerBulk_name", "PassengerCount": 12})
        for _ in range(2):
            self.guesser.on_entry({"event": "MissionCompleted", "Name": "Mission_PassengerBulk_name"})
        self.assertEqual(self.guesser.guess()["activity"], "passengers")

    def test_a_passenger_count_alone_is_enough(self):
        for _ in range(4):
            self.guesser.on_entry({"event": "MissionCompleted", "Name": "Mission_Something", "PassengerCount": 5})
        self.assertEqual(self.guesser.guess()["activity"], "passengers")

    def test_a_beluga_with_cabins_is_passengers_with_no_history(self):
        self.state = state("belugaliner", 6, modules=["int_passengercabin_size6_class3"] * 3)
        self.assertEqual(self.guesser.guess()["activity"], "passengers")

    def test_rescue_and_salvage_mean_helping(self):
        for _ in range(3):
            self.guesser.on_entry({"event": "SearchAndRescue", "Name": "occupiedcryopod", "Count": 2})
        self.assertEqual(self.guesser.guess()["activity"], "helping")

    def test_a_massacre_mission_counts_as_fighting(self):
        for _ in range(3):
            self.guesser.on_entry({"event": "MissionCompleted", "Name": "Mission_Massacre_Illegal"})
        self.assertEqual(self.guesser.guess()["activity"], "fighting")

    def test_thargoid_kills_are_not_bounty_hunting(self):
        for _ in range(8):
            self.bus.publish("Bounty", {"VictimFaction": "$faction_Thargoid;"}, "normal")
        self.assertEqual(self.history.get(4)["kills"], 0)
        self.assertEqual(self.guesser.guess()["activity"], "thargoid")

    def test_an_anti_xeno_fit_means_thargoids(self):
        self.state = state("python", 2, modules=["hpt_xenoscanner_basic_tiny", "hpt_atmulticannon_gimbal_large", "hpt_atdumbfiremissile_fixed_large"])
        self.assertEqual(self.guesser.guess()["activity"], "thargoid")

    def test_organic_scans_mean_exobiology(self):
        for _ in range(36):
            self.bus.publish("ScanOrganic", {}, "normal")
        self.assertEqual(self.guesser.guess()["activity"], "exobiology")

    def test_powerplay_goods_mean_powerplay_and_it_has_no_taste(self):
        for _ in range(12):
            self.guesser.on_entry({"event": "PowerplayDeliver", "Power": "x"})
        found = self.guesser.guess()
        self.assertEqual(found["activity"], "powerplay")
        self.assertEqual(found["taste"], "ok")

    def test_old_history_files_without_the_new_counters_still_load(self):
        path = Path(self.tmp.name) / "old.json"
        path.write_text('{"4": {"kills": 3, "mined": 0, "scans": 0, "sold": 1}}', encoding="utf-8")
        old = ShipHistory(path)
        self.assertEqual(old.get(4)["kills"], 3)
        self.assertEqual(old.get(4)["build"], 0)

    def test_silent_replay_is_not_counted(self):
        self.guesser.on_entry({"event": "ColonisationContribution"}, silent=True)
        self.assertEqual(self.history.get(4)["build"], 0)

    def test_building_is_a_taste_she_likes(self):
        self.assertGreater(Tastes(persist=False).taste("building"), 0)

    def test_every_job_has_a_theme_a_phrase_and_a_line(self):
        for job in activity.JOBS:
            self.assertIn(job, activity.THEME)
            self.assertIn(job, activity.DOING)


class SpeakingTests(GuessTests):
    def setUp(self):
        super().setUp()
        self.heard = []
        self.bus.subscribe("ActivityGuess", self.heard.append)

    def test_she_says_it_once_when_the_ship_changes(self):
        self.state = state("lakonminer", 3)
        self.guesser.on_entry({"event": "Loadout"})
        self.guesser.on_entry({"event": "Loadout"})                # a module change in the same ship
        self.assertEqual(len(self.heard), 1)
        self.assertEqual(self.heard[0].data["Activity"], "mining")
        self.state = state("lakonminer", 3)
        self.state = state("vulture", 8)
        self.guesser.on_entry({"event": "Loadout"})
        self.assertEqual(len(self.heard), 2)

    def test_silent_lines_and_other_events_do_nothing(self):
        self.state = state("lakonminer", 3)
        self.guesser.on_entry({"event": "Loadout"}, silent=True)
        self.guesser.on_entry({"event": "FSDJump"})
        self.assertEqual(self.heard, [])

    def test_the_switch_turns_it_off(self):
        self.settings.set("personality.activity_guess", False)
        self.state = state("lakonminer", 3)
        self.guesser.on_entry({"event": "Loadout"})
        self.assertEqual(self.heard, [])

    def test_a_ship_she_is_unsure_about_is_not_announced(self):
        self.state = state("cobramkiii", 4)
        self.guesser.on_entry({"event": "Loadout"})
        self.assertEqual(self.heard, [])

    def test_the_lines_exist_for_every_job_and_the_favourite(self):
        from tests.test_dialogue import real_dialogue
        dialogue = real_dialogue()
        for job in activity.JOBS:
            for fav in (False, True):
                keys = keys_for(Event(name="ActivityGuess", data={"Activity": job, "Favourite": fav}))
                self.assertTrue(any(dialogue.pool(k, "", True, False) for k in keys), (job, fav))
        self.assertEqual(keys_for(Event(name="ActivityGuess", data={})), [])


class SpeakerTests(unittest.TestCase):
    def make(self):
        from personality.speaker import EventSpeaker
        from tests.test_dialogue import FakeSpeech, real_dialogue
        settings = Settings(Path(tempfile.gettempdir()) / "nope-activity.json").load()
        speech = FakeSpeech()
        rules = {"default_cooldown_seconds": 0, "cooldown_seconds": {}, "max_age_seconds": {}}
        return EventSpeaker(None, speech, real_dialogue(), settings, rules, clock=lambda: 100.0), speech, settings

    def test_she_speaks_her_guess_with_the_ship_in_it(self):
        speaker, speech, _settings = self.make()
        speaker.on_event(Event(name="ActivityGuess", data={"Activity": "mining", "Ship": "Type-11 Prospector", "Doing": "mining"}, priority="low"))
        self.assertEqual(len(speech.said), 1)
        self.assertIn("Type-11 Prospector", str(speech.said[0]))

    def test_the_switch_silences_it(self):
        speaker, speech, settings = self.make()
        settings.set("personality.activity_guess", False)
        speaker.on_event(Event(name="ActivityGuess", data={"Activity": "mining", "Ship": "Type-11 Prospector", "Doing": "mining"}, priority="low"))
        self.assertEqual(speech.said, [])


class MoodTests(MoodBase):
    def test_a_loved_job_lifts_her_a_little_and_a_disliked_one_lowers_it(self):
        self.send("ActivityGuess", {"Activity": "mining", "Taste": "ok"}, "low")
        self.assertEqual(self.engine.score, 0)
        self.send("ActivityGuess", {"Activity": "mining", "Taste": "love"}, "low")
        up = self.engine.score
        self.assertGreater(up, 0)
        self.send("ActivityGuess", {"Activity": "fighting", "Taste": "dislike"}, "low")
        self.assertLess(self.engine.score, up)


class BrainTests(Base):
    def setUp(self):
        super().setUp()
        self.state = state("lakonminer", 3)
        self.state.wanted = False
        self.guesser = ActivityGuess(EventBus(), self.settings, lambda: self.state, roles=ROLES)
        self.brain.activity = self.guesser

    def test_what_do_you_think_we_are_doing(self):
        for text in ("what do you think we're doing", "Starling guess what we are doing", "what do you reckon I'm up to"):
            self.speech.said.clear() if hasattr(self.speech, "said") else None
            reply = self.ask(text)
            self.assertTrue(reply, text)
            self.assertEqual(self.topic(), "Brain_Activity", text)
            self.assertIn("mining", reply.lower(), text)

    def test_not_sure_says_so(self):
        self.state = state("cobramkiii", 4)
        reply = self.ask("what do you think we're doing")
        self.assertTrue(reply)
        self.assertNotIn("mining", reply.lower())

    def test_no_guesser_or_switch_off_is_not_sure(self):
        self.settings.set("personality.activity_guess", False)
        self.assertTrue(self.ask("what do you think we're doing"))

    def test_the_plans_question_is_still_the_plans_question(self):
        self.ask("what are we doing today")
        self.assertNotEqual(self.topic(), "Brain_Activity")

    def test_a_notorious_ship_gets_a_warning_word(self):
        book = NotoriousShips()
        book.mark(3, 20000)
        self.guesser.notoriety_provider = lambda: book
        reply = self.ask("what do you think we're doing")
        self.assertTrue(reply)


if __name__ == "__main__":
    unittest.main()
