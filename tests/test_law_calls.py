import json
import tempfile
import unittest
from pathlib import Path

from core.event_bus import Event, EventBus
from core.settings import Settings
from events.registry import load_registry
from journal.cargo_law import CargoLaw, judge_hold, read_hold, usually_illegal
from journal.game_state import GameState
from journal.processor import EventProcessor
from personality.line_keys import keys_for
from personality.speaker import EventSpeaker
from tests.test_dialogue import FakeSpeech, real_dialogue


def run(entries, silent=False):
    bus, got = EventBus(), []
    bus.subscribe("*", lambda e: got.append((e.name, e.data)))
    state = GameState()
    proc = EventProcessor(bus, {}, state, load_registry())
    for entry in entries:
        proc.handle_entry(entry, silent=silent)
    return got, state


def of(got, name):
    return [data for n, data in got if n == name]


JUMP = {"event": "FSDJump", "StarSystem": "Wolf 359", "JumpDist": 5, "FuelUsed": 1, "FuelLevel": 10, "StarClass": "M"}
CRIME = {"event": "CommitCrime", "CrimeType": "assault", "Jurisdictions": [{"Type": "Faction", "Name": "Wolf Gang", "Bounty": 400, "Confirmed": True}]}


class WantedHereTests(unittest.TestCase):
    def test_arriving_where_you_are_wanted_is_announced_once(self):
        got, state = run([dict(JUMP, Wanted=True)])
        self.assertEqual([d["StarSystem"] for d in of(got, "WantedHere")], ["Wolf 359"])
        self.assertTrue(state.wanted)

    def test_a_clean_arrival_says_nothing(self):
        got, _ = run([JUMP, dict(JUMP, Wanted=False)])
        self.assertEqual(of(got, "WantedHere"), [])

    def test_a_quiet_history_read_never_speaks(self):
        got, _ = run([dict(JUMP, Wanted=True)], silent=True)
        self.assertEqual(of(got, "WantedHere"), [])


class BountyPlacedTests(unittest.TestCase):
    def test_a_confirmed_crime_with_a_bounty_says_so_with_the_amount(self):
        got, state = run([CRIME])
        said = of(got, "BountyPlaced")
        self.assertEqual(len(said), 1)
        self.assertEqual(said[0]["Bounty"], 400)
        self.assertEqual(said[0]["BountyText"], "400 credits")
        self.assertFalse(said[0]["More"])
        self.assertTrue(state.wanted)

    def test_a_second_crime_while_already_wanted_is_the_more_line(self):
        got, _ = run([CRIME, CRIME])
        self.assertEqual([d["More"] for d in of(got, "BountyPlaced")], [False, True])

    def test_an_unconfirmed_crime_or_a_plain_fine_is_not_a_bounty(self):
        unconfirmed = {"event": "CommitCrime", "CrimeType": "assault", "Jurisdictions": [{"Type": "Faction", "Name": "A", "Bounty": 400, "Confirmed": False}]}
        fine = {"event": "CommitCrime", "CrimeType": "dockingMinorBlockage", "Fine": 500, "Faction": "A"}
        got, state = run([unconfirmed, fine])
        self.assertEqual(of(got, "BountyPlaced"), [])
        self.assertFalse(state.wanted)

    def test_the_old_style_bounty_field_still_counts(self):
        got, _ = run([{"event": "CommitCrime", "CrimeType": "murder", "Faction": "A", "Bounty": 5000}])
        self.assertEqual(of(got, "BountyPlaced")[0]["BountyText"], "5,000 credits")


class HoldTests(unittest.TestCase):
    ILLEGAL = {"slaves", "imperialslaves"}

    def test_stolen_goods_are_found_first(self):
        hold = [{"Name": "slaves", "Count": 4, "Stolen": 0}, {"Name": "gold", "Name_Localised": "Gold", "Count": 2, "Stolen": 2}]
        self.assertEqual(judge_hold(hold, self.ILLEGAL), ("stolen", "Gold"))

    def test_a_usually_illegal_good(self):
        hold = [{"Name": "ImperialSlaves", "Name_Localised": "Imperial Slaves", "Count": 4}]
        self.assertEqual(judge_hold(hold, self.ILLEGAL), ("illegal", "Imperial Slaves"))

    def test_an_empty_count_does_not_count(self):
        self.assertIsNone(judge_hold([{"Name": "slaves", "Count": 0}], self.ILLEGAL))

    def test_the_black_market_note_alone_is_contraband(self):
        self.assertEqual(judge_hold([{"Name": "gold", "Count": 1}], self.ILLEGAL, contraband_flag=True), ("contraband", ""))

    def test_a_clean_hold(self):
        self.assertIsNone(judge_hold([{"Name": "gold", "Count": 5, "Stolen": 0}], self.ILLEGAL))

    def test_the_real_list_names_the_usual_suspects(self):
        self.assertIn("slaves", usually_illegal())

    def test_an_unreadable_file_is_an_empty_hold(self):
        self.assertEqual(read_hold(None), [])
        self.assertEqual(read_hold(tempfile.gettempdir() + "/no_such_folder_here"), [])


class CargoLawTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.settings = Settings(self.folder / "s.json").load()
        self.bus = EventBus()
        self.got = []
        self.bus.subscribe("IllegalCargoHere", lambda e: self.got.append(e.data))
        self.flag = [False]
        self.law = CargoLaw(self.bus, self.settings, lambda: self.folder, lambda: self.flag[0])
        self.law.attach()

    def tearDown(self):
        self.tmp.cleanup()

    def hold(self, *items):
        (self.folder / "Cargo.json").write_text(json.dumps({"Inventory": list(items)}), encoding="utf-8")

    def jump(self, system):
        self.bus.publish("FSDJump", {"StarSystem": system}, "normal")

    def test_stolen_cargo_is_called_out_on_arrival(self):
        self.hold({"Name": "gold", "Name_Localised": "Gold", "Count": 3, "Stolen": 3})
        self.jump("Wolf 359")
        self.assertEqual(self.got, [{"StarSystem": "Wolf 359", "Item": "Gold", "Kind": "stolen"}])

    def test_the_same_system_is_not_repeated_but_a_new_one_is(self):
        self.hold({"Name": "gold", "Count": 3, "Stolen": 3})
        self.jump("A")
        self.jump("A")
        self.jump("B")
        self.assertEqual([d["StarSystem"] for d in self.got], ["A", "B"])

    def test_a_clean_hold_says_nothing_and_resets(self):
        self.hold({"Name": "gold", "Count": 3, "Stolen": 0})
        self.jump("A")
        self.assertEqual(self.got, [])
        self.hold({"Name": "gold", "Count": 3, "Stolen": 3})
        self.jump("A")
        self.assertEqual(len(self.got), 1)

    def test_the_switch_turns_it_off(self):
        self.settings.set("personality.law_calls", False)
        self.hold({"Name": "gold", "Count": 3, "Stolen": 3})
        self.jump("A")
        self.assertEqual(self.got, [])

    def test_a_broken_cargo_file_never_breaks_the_jump(self):
        (self.folder / "Cargo.json").write_text("{nope", encoding="utf-8")
        self.jump("A")
        self.assertEqual(self.got, [])

    def test_the_black_market_note_is_used(self):
        self.hold({"Name": "gold", "Count": 1})
        self.flag[0] = True
        self.jump("A")
        self.assertEqual(self.got[0]["Kind"], "contraband")


class SayingTests(unittest.TestCase):
    def make(self):
        settings = Settings(Path(tempfile.gettempdir()) / "nope.json").load()
        speech = FakeSpeech()
        rules = {"default_cooldown_seconds": 0, "cooldown_seconds": {}, "max_age_seconds": {}}
        return EventSpeaker(None, speech, real_dialogue(), settings, rules, clock=lambda: 0.0), speech, settings

    def test_the_keys(self):
        self.assertEqual(keys_for(Event(name="BountyPlaced", data={"More": True}, priority="normal")), ["BountyPlaced_More"])
        self.assertEqual(keys_for(Event(name="BountyPlaced", data={}, priority="normal")), ["BountyPlaced"])
        self.assertEqual(keys_for(Event(name="IllegalCargoHere", data={"Kind": "stolen"}, priority="normal")), ["IllegalCargoHere_stolen", "IllegalCargoHere"])

    def test_she_says_each_one_and_fills_in_the_details(self):
        speaker, speech, _ = self.make()
        speaker.on_event(Event(name="WantedHere", data={"StarSystem": "Wolf 359"}, priority="normal"))
        speaker.on_event(Event(name="BountyPlaced", data={"Bounty": 400, "BountyText": "400 credits", "More": False}, priority="normal"))
        speaker.on_event(Event(name="IllegalCargoHere", data={"StarSystem": "Wolf 359", "Item": "Gold", "Kind": "stolen"}, priority="normal"))
        self.assertEqual(len(speech.said), 3)
        for item in speech.said:
            self.assertNotIn("{", item["text"])

    def test_the_switch_silences_all_three(self):
        speaker, speech, settings = self.make()
        settings.set("personality.law_calls", False)
        speaker.on_event(Event(name="WantedHere", data={"StarSystem": "X"}, priority="normal"))
        speaker.on_event(Event(name="BountyPlaced", data={"BountyText": "1 credits", "More": False}, priority="normal"))
        self.assertEqual(speech.said, [])

    def test_a_dashboard_tab_does_not_silence_them(self):
        speaker, speech, settings = self.make()
        settings.set("combat.comment", False)
        speaker.on_event(Event(name="WantedHere", data={"StarSystem": "X"}, priority="normal"))
        self.assertEqual(len(speech.said), 1)

    def test_every_line_formats_with_the_fields_it_gets(self):
        data = json.loads(Path("voicepacks/default/crime.json").read_text(encoding="utf-8"))
        fields = {"StarSystem": "Wolf 359", "BountyText": "400 credits", "Item": "Gold", "CostText": "10000 credits"}
        for key, lines in data.items():
            self.assertTrue(lines, key)
            for text in lines:
                text.format(**fields)

    def test_wiring(self):
        events = json.loads(Path("config/events.json").read_text(encoding="utf-8"))["events"]
        speech = json.loads(Path("config/speech.json").read_text(encoding="utf-8"))["cooldown_seconds"]
        registry = load_registry()
        for name in ("WantedHere", "BountyPlaced", "IllegalCargoHere"):
            self.assertIn(name, events)
            self.assertIn(name, speech)
            self.assertIn(name, registry)


class NoDoubleLineTests(unittest.TestCase):
    def test_the_mood_react_stays_quiet_when_the_bounty_line_will_speak(self):
        from tests.test_mood import MoodBase
        base = MoodBase("setUp")
        base.setUp()
        try:
            base.send("CommitCrime", {"CrimeType": "assault", "Bounty": 400, "confirmed": True}, "normal")
            self.assertEqual(base.said, [])
            base.settings.set("personality.law_calls", False)
            base.clock.wait(1)
            base.send("CommitCrime", {"CrimeType": "assault", "Bounty": 400, "confirmed": True}, "normal")
            self.assertEqual(len(base.said), 1)                 # with the law calls off she keeps her old reaction
        finally:
            base.tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
