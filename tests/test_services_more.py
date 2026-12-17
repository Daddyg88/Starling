"""0.96.272: more places she can find, the administrative contact (Interstellar Factors is gone), a clearer online switch."""
import json
import re
import unittest

from core import paths
from mining import services


def intents():
    return json.loads((paths.CONFIG_DIR / "brain_intents.json").read_text(encoding="utf-8"))["intents"]


def which(sentence):
    for item in intents():
        if any(re.search(p, sentence) for p in item["patterns"]):
            return item.get("service") if item.get("kind") == "service" else item["key"]
    return None


class ListTests(unittest.TestCase):
    def test_every_service_has_a_sentence_pattern_and_no_name_is_twice(self):
        names = [s[0] for s in services.SERVICES]
        self.assertEqual(len(names), len(set(names)))
        wired = {i.get("service") for i in intents() if i.get("kind") == "service"}
        for name in names:
            self.assertIn(name, wired, name)

    def test_the_new_places_are_understood(self):
        for sentence, service in (("where is the nearest administrative contact", "Administrative Contact"),
                                  ("where can i pay my fines", "Administrative Contact"), ("where do i pay my bounty", "Administrative Contact"),
                                  ("where can i repair", "Repair"), ("nearest refuel point", "Refuel"), ("where can i rearm", "Restock"),
                                  ("find me a rescue megaship", "Search and Rescue"), ("where is the nearest crew lounge", "Crew Lounge"),
                                  ("nearest apex", "Apex Interstellar"), ("where is the nearest black market", "Black Market")):
            self.assertEqual(which(sentence), service, sentence)

    def test_ordinary_sentences_do_not_become_service_searches(self):
        for sentence in ("i need to repair my ship later", "how are you", "the repair was cheap"):
            self.assertNotEqual((which(sentence) or "") in {s[0] for s in services.SERVICES}, True, sentence)

    def test_uncertain_names_are_tried_in_turn(self):
        self.assertEqual(services.names_for("Black Market"), "Black Market")
        self.assertIn("Administrative Contact", services.names_for("Administrative Contact"))
        self.assertIn("Underworld Contact", services.names_for("Record Cleaner"))


class FinderTests(unittest.TestCase):
    def test_the_second_guess_is_used_when_the_first_is_unknown(self):
        asked = []

        def post(path, body):
            name = body["filters"]["services"][0]["name"]
            asked.append(name)
            if name != "Admin Contact":
                return {"results": []}
            return {"results": [{"name": "Y", "system_name": "B", "type": "Coriolis", "services": [{"name": "Admin Contact"}]}]}
        finder = services.ServiceFinder(None, post=post, clock=lambda: 0)
        stations, ok = finder.lookup("Sol", services.names_for("Administrative Contact"))
        self.assertTrue(ok)
        self.assertEqual(stations[0]["station"], "Y")
        self.assertEqual(asked[:3], ["Administrative Contact", "Administration Contact", "Admin Contact"])

    def test_it_asks_spansh_for_the_real_name_when_all_guesses_fail(self):
        seen = []

        def post(path, body):
            name = body["filters"]["services"][0]["name"]
            seen.append(name)
            if name == "Admin Office":
                return {"results": [{"name": "Z", "system_name": "C", "type": "Outpost", "services": [{"name": "Admin Office"}]}]}
            return {"results": []}
        finder = services.ServiceFinder(None, post=post, clock=lambda: 0, get=lambda path: {"values": ["Black Market", "Admin Office", "Record Cleaner"]})
        stations, ok = finder.lookup("Sol", services.names_for("Administrative Contact"))
        self.assertEqual([s["station"] for s in stations], ["Z"])
        self.assertIn("Admin Office", seen)

    def test_the_cleaner_still_finds_its_name_and_learns_separately(self):
        def post(path, body):
            name = body["filters"]["services"][0]["name"]
            return {"results": [{"name": "C", "system_name": "D", "type": "Outpost", "services": [{"name": name}]}]} if name == "Record Cleaners" else {"results": []}
        finder = services.ServiceFinder(None, post=post, clock=lambda: 0, get=lambda path: ["Record Cleaners"])
        self.assertEqual(finder.lookup("Sol", services.names_for("Record Cleaner"))[0][0]["station"], "C")


class SwitchTests(unittest.TestCase):
    def test_the_switch_is_named_where_she_says_it_is(self):
        from ui.settings_model import build_pages
        found = None
        for page in build_pages():
            for field in page.fields:
                if field.key == "mining.prices":
                    found = (page.title, field.label)
        self.assertIsNotNone(found)
        self.assertEqual(found[0], "Trading")
        self.assertIn("Online lookups", found[1])
        for name, key in (("services.json", "Service_Disabled"), ("mining.json", "Price_Disabled")):
            lines = json.loads((paths.VOICEPACKS_DIR / "default" / name).read_text(encoding="utf-8"))[key]
            for line in lines:
                self.assertIn("Trading page", line)
                self.assertNotIn("Mining page", line)


if __name__ == "__main__":
    unittest.main()
