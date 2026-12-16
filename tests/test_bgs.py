"""The background simulation: factions of a system, calls on arrival, and her answers (0.96.264)."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from core.event_bus import Event, EventBus
from core.settings import Settings
from events.registry import load_registry
from journal import bgs
from journal.game_state import GameState
from journal.processor import EventProcessor
from personality.line_keys import keys_for
from tests.test_brain import Base
from tests.test_dialogue import FakeSpeech, real_dialogue


def faction(name, influence, state="None", rep=None, active=None, gov="Democracy"):
    item = {"Name": name, "Influence": influence, "FactionState": state, "Government": "$government_%s;" % gov, "Government_Localised": gov,
            "Allegiance": "Federation", "ActiveStates": [{"State": s} for s in (active or [])]}
    if rep is not None:
        item["MyReputation"] = rep
    return item


def jump(system, factions, **extra):
    entry = {"event": "FSDJump", "StarSystem": system, "SystemAddress": 1, "StarPos": [0, 0, 0], "JumpDist": 8.0, "FuelUsed": 1.0, "FuelLevel": 20.0,
             "Population": 1000, "SystemAllegiance": "Federation", "Factions": factions}
    entry.update(extra)
    return entry


def play(entries, mine="", registry=None):
    bus = EventBus()
    heard = []
    bus.subscribe("*", heard.append)
    state = GameState()
    state.my_faction_provider = lambda: mine
    from core.settings import load_event_config
    config = load_event_config()
    proc = EventProcessor(bus, config, state, load_registry())
    for entry in entries:
        proc.handle_entry(entry)
    return state, heard


class ReadingTests(unittest.TestCase):
    def test_factions_are_kept_strongest_first(self):
        state, _ = play([jump("Sol", [faction("Small", 0.1), faction("Big", 0.6, "Boom"), faction("Mid", 0.3)], SystemFaction={"Name": "Big"})])
        self.assertEqual([f["name"] for f in state.factions], ["Big", "Mid", "Small"])
        self.assertEqual(state.controlling_faction, "Big")
        self.assertEqual(state.factions[0]["state"], "Boom")

    def test_junk_factions_are_ignored_and_a_strange_list_is_harmless(self):
        state, _ = play([jump("Sol", [{"Name": ""}, {"Influence": 0.5}, "junk", {"Name": "Ok", "Influence": "high"}, faction("Real", 0.4)])])
        self.assertEqual([f["name"] for f in state.factions], ["Real"])
        state, _ = play([jump("Sol", "nothing")])
        self.assertEqual(state.factions, [])

    def test_an_empty_system_clears_the_old_list(self):
        state, _ = play([jump("Sol", [faction("A", 0.5)]), jump("Empty", None)])
        self.assertEqual(state.factions, [])

    def test_conflicts_and_station_faction(self):
        state, _ = play([jump("Sol", [faction("A", 0.5), faction("B", 0.4)],
                              Conflicts=[{"WarType": "civilwar", "Status": "active", "Faction1": {"Name": "A"}, "Faction2": {"Name": "B"}}])])
        self.assertEqual(state.conflicts[0]["type"], "civil war")
        self.assertEqual(bgs.war_phrase(state.conflicts[0]["type"]), "a civil war")
        state, _ = play([{"event": "Docked", "StationName": "X", "StationType": "Coriolis", "StarSystem": "Sol", "MarketID": 1, "StationFaction": {"Name": "Station Co"}}])
        self.assertEqual(state.station_faction, "Station Co")

    def test_location_also_reads_them(self):
        state, _ = play([{"event": "Location", "StarSystem": "Sol", "Docked": False, "Factions": [faction("Here", 0.7)]}])
        self.assertEqual(state.factions[0]["name"], "Here")


class ArrivalTests(unittest.TestCase):
    def says(self, entries, mine=""):
        _, heard = play(entries, mine)
        return [e for e in heard if e.name == "SystemFactions"]

    def test_an_ordinary_system_is_silent(self):
        self.assertEqual(self.says([jump("Sol", [faction("A", 0.6), faction("B", 0.2)])]), [])

    def test_a_close_race_is_called(self):
        got = self.says([jump("Sol", [faction("A", 0.40), faction("B", 0.37)])])
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0].data["Kind"], "Close")
        self.assertEqual(got[0].data["LeaderPct"], 40)

    def test_a_tiny_system_race_is_not_worth_it(self):
        self.assertEqual(self.says([jump("Sol", [faction("A", 0.10), faction("B", 0.09)])]), [])

    def test_a_war_is_called(self):
        got = self.says([jump("Sol", [faction("A", 0.5, "War"), faction("B", 0.3, "War"), faction("C", 0.2)])])
        self.assertEqual(got[0].data["Kind"], "Conflict")
        self.assertEqual(got[0].data["WarType"], "a war")

    def test_an_election_reads_properly(self):
        got = self.says([jump("Sol", [faction("A", 0.5, "Election"), faction("B", 0.3, "Election")])])
        self.assertEqual(got[0].data["WarType"], "an election")

    def test_your_faction_leading_behind_and_in_danger(self):
        lead = self.says([jump("Sol", [faction("Mine", 0.6), faction("B", 0.2)])], "mine")
        self.assertEqual(lead[0].data["Kind"], "Mine_Leading")
        behind = self.says([jump("Sol", [faction("B", 0.6), faction("Mine", 0.2)])], "MINE")
        self.assertEqual(behind[0].data["Kind"], "Mine_Behind")
        danger = self.says([jump("Sol", [faction("B", 0.9), faction("Mine", 0.03)])], "mine")
        self.assertEqual(danger[0].data["Kind"], "Mine_Danger")

    def test_your_faction_at_war(self):
        got = self.says([jump("Sol", [faction("Mine", 0.5, "War"), faction("B", 0.4, "War")])], "mine")
        self.assertEqual(got[0].data["Kind"], "Mine_Conflict")

    def test_once_per_system_per_half_hour(self):
        state, heard = play([jump("Sol", [faction("A", 0.40), faction("B", 0.37)]), jump("Sol", [faction("A", 0.40), faction("B", 0.37)])])
        self.assertEqual(len([e for e in heard if e.name == "SystemFactions"]), 1)
        self.assertIsNotNone(bgs.arrival_event(state, now=10 ** 12))

    def test_every_kind_has_lines_that_fill_in(self):
        dialogue = real_dialogue()
        data = {"StarSystem": "Sol", "Leader": "A", "LeaderPct": 40, "Second": "B", "SecondPct": 37, "Mine": "M", "MinePct": 20, "A": "A", "B": "B", "WarType": "a war"}
        for kind in ("Conflict", "Mine_Conflict", "Mine_Leading", "Mine_Behind", "Mine_Danger", "Close"):
            keys = keys_for(Event(name="SystemFactions", data=dict(data, Kind=kind)))
            pool = dialogue.pool(keys[0], "", True, False)
            self.assertTrue(pool, kind)
            for line in pool:
                line.text.format(**data)


class SpeakerTests(unittest.TestCase):
    def test_the_switch_silences_it(self):
        from personality.speaker import EventSpeaker
        settings = Settings(Path(tempfile.gettempdir()) / "nope-bgs.json").load()
        speech = FakeSpeech()
        speaker = EventSpeaker(None, speech, real_dialogue(), settings, {"default_cooldown_seconds": 0, "cooldown_seconds": {}, "max_age_seconds": {}}, clock=lambda: 5.0)
        data = {"Kind": "Close", "StarSystem": "Sol", "Leader": "A", "LeaderPct": 40, "Second": "B", "SecondPct": 37}
        speaker.on_event(Event(name="SystemFactions", data=data, priority="normal"))
        self.assertEqual(len(speech.said), 1)
        settings.set("personality.bgs_calls", False)
        speaker.on_event(Event(name="SystemFactions", data=data, priority="normal"))
        self.assertEqual(len(speech.said), 1)


class AnswerTests(Base):
    def setUp(self):
        super().setUp()
        self.state = GameState()
        self.state.system = "Sol"
        self.state.my_faction_provider = lambda: "Mine"
        self.brain.state_provider = lambda: self.state
        bgs.remember_factions({"Factions": [faction("Big", 0.5, "Boom"), faction("Mine", 0.3), faction("Other", 0.1)], "SystemFaction": {"Name": "Big"}}, self.state)

    def test_who_controls_the_system(self):
        for text in ("who controls this system", "which faction is leading", "who is in charge here"):
            reply = self.ask(text)
            self.assertIn("Big", reply or "", text)
            self.assertIn("50", reply)

    def test_a_close_race_is_mentioned(self):
        bgs.remember_factions({"Factions": [faction("Big", 0.41), faction("Mine", 0.38)]}, self.state)
        self.assertIn("Mine", self.ask("who controls this system"))

    def test_control_and_influence_can_differ(self):
        bgs.remember_factions({"Factions": [faction("Big", 0.5), faction("Mine", 0.3)], "SystemFaction": {"Name": "Mine"}}, self.state)
        reply = self.ask("who controls this system")
        self.assertIn("Mine controls", reply)

    def test_the_list(self):
        reply = self.ask("what factions are in this system")
        for name in ("Big", "Mine", "Other"):
            self.assertIn(name, reply)

    def test_no_wars_then_a_war(self):
        self.assertIn("can't see any", self.ask("is there a war here"))
        bgs.remember_factions({"Factions": [faction("Big", 0.5, "War"), faction("Mine", 0.3, "War")]}, self.state)
        reply = self.ask("is there a war here")
        self.assertIn("Big", reply)
        self.assertIn("Mine", reply)

    def test_how_to_help_my_faction(self):
        reply = self.ask("how do I help my faction")
        self.assertIn("Mine", reply)
        self.assertIn("missions", reply)

    def test_how_to_help_uses_the_station_you_are_docked_at(self):
        self.state.docked = True
        self.state.station_faction = "Other"
        self.assertIn("Other", self.ask("how can I help this faction"))

    def test_war_and_low_influence_add_a_word(self):
        bgs.remember_factions({"Factions": [faction("Mine", 0.5, "War"), faction("B", 0.4, "War")]}, self.state)
        self.assertIn("conflict zones", self.ask("how do I help my faction"))
        bgs.remember_factions({"Factions": [faction("B", 0.9), faction("Mine", 0.03)]}, self.state)
        self.assertIn("forced out", self.ask("how do I help my faction"))

    def test_how_to_hurt_and_flip(self):
        self.assertIn("rival", self.ask("how do I hurt this faction"))
        flip = self.ask("how do I take over this system")
        self.assertIn("Mine", flip)
        self.assertIn("Big", flip)

    def test_an_empty_system_says_so(self):
        self.state.factions = []
        self.assertIn("no faction details", self.ask("who controls this system"))

    def test_nothing_else_is_stolen(self):
        for text in ("who is the ceo", "what is my rank", "how do I help the faction of my squad"):
            self.ask(text)
            self.assertNotIn(self.topic(), ("Brain_BGS_Leader", "Brain_BGS_List"), text)

    def test_the_settings_page_has_the_new_fields(self):
        from ui.settings_model import build_pages
        keys = {f.key for page in build_pages() for f in page.fields}
        self.assertIn("bgs.my_faction", keys)
        self.assertIn("personality.bgs_calls", keys)


if __name__ == "__main__":
    unittest.main()
