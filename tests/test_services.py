import json
import unittest
from pathlib import Path
from mining import services
from tests.test_brain import Base
from tests.test_mining import SyncThread
from personality.meaning import Meaning, tokens


class ParseTests(unittest.TestCase):
    def test_skips_carriers_and_wrong_services(self):
        raw = {"results": [{"name": "X", "system_name": "A", "type": "Drake-Class Carrier", "distance": 1},
                           {"name": "Y", "system_name": "B", "type": "Coriolis", "distance": 5.5, "distance_to_arrival": 812.4,
                            "services": [{"name": "Black Market"}]},
                           {"name": "Z", "system_name": "C", "type": "Outpost", "services": [{"name": "Market"}]},
                           {"name": "W", "system_name": "D", "type": "Outpost", "distance": 9, "services": [{"name": "Black Market"}]},
                           "junk"]}
        found = services.parse_stations(raw, "Black Market")
        self.assertEqual([f["station"] for f in found], ["Y", "W"])
        self.assertEqual(found[0]["arrival"], 812)

    def test_bad_reply(self):
        self.assertEqual(services.parse_stations(None, "Black Market"), [])
        self.assertEqual(services.parse_stations({"results": None}, "Black Market"), [])


class FinderTests(unittest.TestCase):
    def finder(self, post):
        class Now:
            t = 0
        return services.ServiceFinder(None, post=post, clock=lambda: Now.t)

    def test_lookup_and_cache(self):
        calls = []

        def post(path, body):
            calls.append(body)
            return {"results": [{"name": "Y", "system_name": "B", "type": "Coriolis"}]}
        finder = self.finder(post)
        self.assertEqual(finder.lookup("Sol")[1], True)
        finder.lookup("Sol")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["reference_system"], "Sol")

    def test_offline(self):
        def post(path, body):
            raise OSError("down")
        self.assertEqual(self.finder(post).lookup("Sol"), ([], False))


class WozLogTests(unittest.TestCase):
    def test_long_repeat_is_ignored(self):
        meaning = Meaning({"Brain_Sleep": ["do you ever sleep", "are you tired"]})
        self.assertIsNone(meaning.best("Go! " * 30))

    def test_ill_is_not_a_health_word(self):
        import json
        from core import paths
        topics = json.loads((paths.CONFIG_DIR / "chat_topics.json").read_text(encoding="utf-8"))["topics"]
        self.assertNotIn("ill", topics["health"])


class BrainFlow(Base):
    def setUp(self):
        super().setUp()
        self.calls = []

        def post(path, body):
            self.calls.append(body)
            return {"results": [{"name": "Hutton Orbital", "system_name": "Alpha Centauri", "type": "Orbis", "distance": 4.4,
                                 "distance_to_arrival": 1500, "services": [{"name": "Black Market"}]}]}
        self.brain.services = services.ServiceFinder(self.settings, post=post, thread_factory=SyncThread)

    def said(self):
        return " ".join(i.get("text", "") if isinstance(i, dict) else str(i) for i in self.speech.said)

    def test_sentences(self):
        for text in ("where is the nearest black market", "starling find me a black market", "any black markets nearby",
                     "closest blackmarket"):
            self.calls.clear()
            self.brain.services = services.ServiceFinder(self.settings, post=lambda p, b: self.calls.append(b) or {"results": []},
                                                         thread_factory=SyncThread)
            self.ask(text)
            self.assertTrue(self.calls, text)

    def test_answer(self):
        self.ask("where is the nearest black market")
        self.assertIn("Hutton Orbital", self.said())
        self.assertIn("Alpha Centauri", self.said())
        self.assertEqual(self.calls[0]["reference_system"], "Sol")

    def test_other_services_ask_for_the_right_thing(self):
        for text, wanted in (("where is the nearest material trader", "Material Trader"), ("find me a tech broker", "Technology Broker"),
                             ("where can i find vista genomics", "Vista Genomics"), ("closest shipyard", "Shipyard"),
                             ("nearest outfitting", "Outfitting"), ("find the nearest universal cartographics", "Universal Cartographics")):
            self.calls.clear()
            self.brain.services = services.ServiceFinder(self.settings, post=lambda p, b: self.calls.append(b) or {"results": []},
                                                         thread_factory=SyncThread)
            self.ask(text)
            self.assertTrue(self.calls, text)
            self.assertEqual(self.calls[0]["filters"]["services"][0]["name"], wanted, text)

    def test_interstellar_factors_was_removed_from_the_game(self):
        self.ask("nearest interstellar factors")
        self.assertEqual(self.calls, [])                      # no search: it no longer exists (Law and Disorder)
        self.assertIn("Administrative Contact", self.said())

    def test_not_a_search(self):
        self.ask("what is a black market")
        self.assertEqual(self.calls, [])

    def test_lines_exist(self):
        data = json.loads(Path("voicepacks/default/services.json").read_text(encoding="utf-8"))
        for key in ("Service_Looking", "Service_Found", "Service_None", "Service_Offline", "Service_NoSystem"):
            self.assertIn(key, data)


class OfferRouteTests(unittest.TestCase):
    """After a search she offers 'the first one or the second one', then 'shall I plot a route?'."""

    STATIONS = [{"station": "Hutton Orbital", "system": "Alpha Centauri", "distance": 4.4, "arrival": 1500, "type": "Orbis"},
                {"station": "Dock", "system": "Visto", "distance": 20.0, "arrival": None, "type": "Coriolis"}]

    def make(self):
        from tests.test_ask_and_paint import Rig
        from tests.test_sell_route import FakeRoute
        r = Rig()
        r.route = FakeRoute()
        r.ask.plot_provider = r.route
        return r

    def test_two_options_then_route(self):
        r = self.make()
        r.ask.offer_sale("black market", self.STATIONS, "best", "service")
        said = r.speech.said[-1]["text"]
        for part in ("The first one", "The second one", "Hutton Orbital", "Alpha Centauri", "1,500 light seconds", "Dock", "Visto"):
            self.assertIn(part, said)
        r.finish_question()
        self.assertTrue(r.say("the second one"))
        r.finish_question()
        self.assertTrue(r.say("yes please"))
        self.assertEqual(r.route.plotted, ["Visto"])

    def test_one_option_goes_straight_to_the_route_question(self):
        r = self.make()
        r.ask.offer_sale("material trader", self.STATIONS[:1], "best", "service")
        self.assertIn("material trader", r.speech.said[-1]["text"])
        r.finish_question()
        r.say("yes")
        self.assertEqual(r.route.plotted, ["Alpha Centauri"])

    def test_brain_uses_the_offer(self):
        class Ask:
            calls = []
            def offer_sale(self, material, options, order, mode):
                self.calls.append((material, len(options), mode))
                return "said"
        brain = BrainFlow("test_answer")
        brain.setUp()
        brain.brain.ask = Ask()
        brain.ask("where is the nearest black market")
        self.assertEqual(Ask.calls, [("black market", 1, "service")])


if __name__ == "__main__":
    unittest.main()


class RecordCleanerTests(BrainFlow):
    SENTENCES = ("where is the nearest record cleaner", "find me a record cleaner", "i need a record cleaner",
                 "i need to clean my record", "where can i wipe my criminal record", "how do i clear my ship s notoriety",
                 "i want to erase my criminal record", "any record cleaners nearby", "where can i get my record cleaned")

    def test_natural_sentences_search_for_one(self):
        for text in self.SENTENCES:
            self.calls.clear()
            self.brain.services = services.ServiceFinder(self.settings, post=lambda p, b: self.calls.append(b) or {"results": []},
                                                         thread_factory=SyncThread)
            self.ask(text)
            self.assertTrue(self.calls, text)
            self.assertEqual(self.calls[0]["filters"]["services"][0]["name"], "Record Cleaner", text)

    def test_other_sentences_do_not_start_a_search(self):
        for text in ("what is a record cleaner", "i broke the track record", "clean the ship"):
            self.calls.clear()
            self.ask(text)
            self.assertEqual(self.calls, [], text)

    def test_the_next_name_is_tried_when_spansh_refuses_one(self):
        import urllib.error
        names = []

        def post(path, body):
            name = body["filters"]["services"][0]["name"]
            names.append(name)
            if name == "Record Cleaner":
                raise urllib.error.HTTPError("u", 400, "bad", {}, None)
            return {"results": [{"name": "McArthur City", "system_name": "Kurughnaye", "type": "Orbis", "distance": 9.0,
                                 "services": [{"name": name}]}]}
        self.brain.services = services.ServiceFinder(self.settings, post=post, thread_factory=SyncThread)
        self.ask("where is the nearest record cleaner")
        self.assertEqual(names[:2], ["Record Cleaner", "Underworld Contact"])
        self.assertIn("McArthur City", self.said())

    def test_when_spansh_has_none_she_uses_her_own_list(self):
        self.brain.services = services.ServiceFinder(self.settings, post=lambda p, b: {"results": []}, thread_factory=SyncThread)
        self.ask("where is the nearest record cleaner")
        said = self.said()
        self.assertIn("Spansh", said)
        self.assertIn("Kurughnaye", said)
        self.assertIn("Thompson City", said)


class RecordCleanerMemoryTests(unittest.TestCase):
    DOCKED = {"event": "Docked", "StationName": "McArthur City", "StarSystem": "Kurughnaye", "StationType": "Orbis",
              "StationServices": ["dock", "blackmarket", "contacts", "UnderworldContact"]}

    def test_it_learns_a_station_from_the_real_journal_word(self):
        import tempfile
        from navigation.record_cleaners import RecordCleanerMemory
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rc.json"
            memory = RecordCleanerMemory(path)
            self.assertTrue(memory.learn(self.DOCKED))
            self.assertEqual(memory.latest()["station"], "McArthur City")
            self.assertEqual(RecordCleanerMemory(path).token, "UnderworldContact")        # kept for next time
            self.assertFalse(memory.learn(dict(self.DOCKED, StationServices=["dock", "blackmarket"])))
            memory.learn(dict(self.DOCKED, StationName="Other", StarSystem="Elsewhere"))
            memory.learn(self.DOCKED)
            self.assertEqual([s["station"] for s in memory.stations], ["McArthur City", "Other"])     # no copies, newest first

    def test_docking_teaches_it(self):
        from events.docked import Docked
        from navigation.record_cleaners import RecordCleanerMemory
        from journal.game_state import GameState
        state = GameState()
        state.record_cleaners = RecordCleanerMemory(None)
        Docked().update_state(dict(self.DOCKED, MarketID=1), state)
        self.assertEqual(state.record_cleaners.stations[0]["system"], "Kurughnaye")


class CleanedShipTests(BrainFlow):
    def test_telling_her_you_cleaned_the_ship_ends_the_mark(self):
        from journal.notoriety import NotoriousShips
        state = self.brain._state()
        state.notoriety = NotoriousShips(None)
        state.ship_id = 75
        state.notoriety.mark(75)
        for text in ("i cleaned my ship", "i just cleaned my record", "my ship is clean now", "my notoriety is gone"):
            state.notoriety.mark(75)
            self.ask(text)
            self.assertFalse(state.notoriety.has(75), text)
        self.assertEqual(self.calls, [])                       # not a search


class DiscoverNameTests(unittest.TestCase):
    def finder(self, names, searches):
        def post(path, body):
            name = body["filters"]["services"][0]["name"]
            searches.append(name)
            hit = name == "Underworld Cleaning Crew"
            return {"results": [{"name": "McArthur City", "system_name": "Kurughnaye", "type": "Orbis", "services": [{"name": name}]}] if hit else []}
        return services.ServiceFinder(None, post=post, get=lambda path: names, thread_factory=SyncThread)

    def test_it_asks_spansh_what_the_service_is_called(self):
        searches = []
        found, ok = self.finder({"values": ["Black Market", "Shipyard", "Underworld Cleaning Crew"]}, searches).lookup("Sol", services.RECORD_CLEANER)
        self.assertTrue(ok)
        self.assertEqual([s["station"] for s in found], ["McArthur City"])
        self.assertEqual(searches[-1], "Underworld Cleaning Crew")

    def test_nothing_that_looks_like_it_means_none(self):
        searches = []
        found, ok = self.finder(["Black Market", "Shipyard"], searches).lookup("Sol", services.RECORD_CLEANER)
        self.assertEqual((found, ok), ([], True))
        self.assertEqual(len(searches), len(services.RECORD_CLEANER))

    def test_a_failing_list_request_is_harmless(self):
        def broken(path):
            raise OSError("down")
        finder = services.ServiceFinder(None, post=lambda p, b: {"results": []}, get=broken, thread_factory=SyncThread)
        self.assertEqual(finder.lookup("Sol", services.RECORD_CLEANER), ([], True))

    def test_the_list_is_asked_for_only_once(self):
        calls = []
        finder = services.ServiceFinder(None, post=lambda p, b: {"results": []}, get=lambda path: calls.append(path) or [], thread_factory=SyncThread)
        finder.lookup("Sol", services.RECORD_CLEANER)
        finder.lookup("Achenar", services.RECORD_CLEANER)
        self.assertEqual(len(calls), 1)


class KnownCleanerListTests(unittest.TestCase):
    def test_the_list_is_sane(self):
        from navigation.record_cleaners import load_known
        known = load_known()
        self.assertEqual(known["reference"]["system"], "Kurughnaye")
        stations = known["stations"]
        self.assertGreaterEqual(len(stations), 50)
        self.assertEqual(len({(s["station"], s["system"]) for s in stations}), len(stations))
        self.assertEqual(stations[0]["ly"], 0)
        for s in stations:
            self.assertTrue(s["station"] and s["system"] and s["ly"] >= 0)

    def test_nearest_from_kurughnaye_and_from_far_away(self):
        from navigation.record_cleaners import nearest_known
        here = nearest_known((44.71875, -56.46875, -58.4375), "Kurughnaye")
        self.assertEqual([o["station"] for o in here], ["Thompson City", "McArthur City"])
        self.assertEqual(here[0]["distance"], 0.0)
        far = nearest_known((0.0, 0.0, 0.0), "Sol")               # about 93 ly from Kurughnaye
        self.assertAlmostEqual(far[0]["distance"], 92.8, delta=0.5)
        self.assertEqual(len(far), 2)

    def test_standing_in_the_system_of_a_known_one_counts_as_zero(self):
        from navigation.record_cleaners import nearest_known
        options = nearest_known((0.0, 0.0, 0.0), "Eurybia")
        self.assertEqual(options[0]["system"], "Eurybia")
        self.assertEqual(options[0]["distance"], 0.0)

    def test_no_position_still_gives_an_answer(self):
        from navigation.record_cleaners import nearest_known
        options = nearest_known(None, "")
        self.assertEqual(len(options), 2)
        self.assertGreaterEqual(options[0]["distance"], 1.0)
