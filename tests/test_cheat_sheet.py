"""The test cheat sheet (tools/build_cheat_sheet.py) must stay true: every phrase on it works, every command is on it,
and config/cheat_sheet.json (what shadow mode reads) is up to date.

If this fails after you added a command: run  python3 tools/build_guide.py  (it rebuilds the cheat sheet), and add a row to
tools/cheat_sheet_rows.py for anything that is not a key press."""
import importlib.util
import json
import random
import re
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from control import catalog
from control.matcher import Matcher
from core import paths
from core.settings import Settings
from personality.brain import Brain, load_intents, strip_address, clean
from personality.dialogue import DialogueManager
from tests.test_dialogue import FakeSpeech

SPEC = importlib.util.spec_from_file_location("build_cheat_sheet", Path(__file__).resolve().parent.parent / "tools" / "build_cheat_sheet.py")
CHEAT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHEAT)


class CheatSheet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.settings = Settings(Path(cls.tmp.name) / "s.json").load()
        cls.dialogue = DialogueManager(paths.VOICEPACKS_DIR / "default", [paths.DIALOGUE_DIR / "core_lines.json"], rng=random.Random(3)).load()
        facts = SimpleNamespace(mission_count=lambda: 3, planets=[1], to_map=lambda: 2, mapped=[1], scanned=[1], all_found=False, body_total=8,
                                to_scan=lambda: 7, rebuy=500000, bounties=1000, bonds=0, pad=12, system="Sol")
        tracker = SimpleNamespace(_prices=lambda: {"bacterium aurasus": 100000, "fonticulua campestris": 500000, "tussock pennata": 300000}, distances={})
        cls.state = SimpleNamespace(facts=facts, exobiology=tracker, balance=10 ** 7, fuel_main=10, fuel_capacity=32, cargo_capacity=64, cargo_count=10,
                                    jump_range=30.0, max_jump_range=35.0, route_jumps_left=4, ship="python", ship_name="Betsy", system="Sol", station=None,
                                    docked=False, in_supercruise=False, hull_health=1.0, shields_up=True, wanted=False, commander="Dave", status_flags=0,
                                    ranks={"Combat": 6, "Trade": 5, "Explore": 7})
        cls.sections = CHEAT.sections()
        cls.matcher = Matcher()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def brain(self):
        from memory.profile import PlayerProfile
        from personality.people import People
        from personality.ships_info import ShipInfo

        class Facts:
            def next(self, topic="all"):
                return "A neutron star can spin hundreds of times a second."
        return Brain(FakeSpeech(), self.dialogue, self.settings, state_provider=lambda: self.state, facts=Facts(), rng=random.Random(4),
                     now=lambda: datetime(2026, 10, 19, 21, 50), profile=PlayerProfile(Path(self.tmp.name) / "prof.json"),
                     people=People(Path(self.tmp.name) / "people.json"), prices=MagicMock(), services=MagicMock(), merit=MagicMock(), ask=MagicMock(),
                     stats=MagicMock(), mining=MagicMock(), ships=ShipInfo())

    @staticmethod
    def intent_key(text):
        tidy = strip_address(clean(text))
        for item, patterns in load_intents():
            if any(p.search(tidy) for p in patterns):
                return item["key"]

    def helpers(self):
        import control.quiet_voice as quiet
        import control.bio_voice as bio
        import control.route_map_voice as route_map
        import control.settlement_voice as settle
        import control.teach as teach
        import core.red_alert as red
        import navigation.hack as hack
        import navigation.radar_test as radar
        import streaming.intro as intro
        import streaming.voice as stream_voice
        import stt.training as training
        import ui.window_voice as window
        narrator, settings, state = MagicMock(), self.settings, self.state
        plain = lambda text: re.sub(r"\s+", " ", re.sub(r"[^a-z0-9' ]", " ", text.lower())).strip()
        return {
            "quiet": lambda t: quiet.QuietVoice(settings, lambda: MagicMock(), narrator).try_handle(t),
            "chatmode": lambda t: quiet.ChatModeVoice(lambda: SimpleNamespace(in_conversation=lambda: True, ai_mode=lambda: True, end_ai_mode=lambda: None), narrator).try_handle(t),
            "window": lambda t: window.WindowVoice(settings, MagicMock(), narrator).try_handle(t),
            "streamchat": lambda t: stream_voice.StreamChatVoice(settings, narrator).try_handle(t),
            "routemap": lambda t: route_map.RouteMapVoice(lambda: state, narrator).try_handle(t),
            "bio": lambda t: bio.BioOverlayVoice(lambda: SimpleNamespace(bio=SimpleNamespace(hidden=False)), narrator).try_handle(t),
            "red": lambda t: red.RedAlert.try_handle(SimpleNamespace(turn_on=lambda: True, turn_off=lambda: True), t),
            "settle": lambda t: settle.SettlementMapVoice(MagicMock(), MagicMock())._answer(t),
            "hack": lambda t: any(r.match(re.sub(r"\s+", " ", re.sub(r"[^a-z ]", " ", t.lower())).strip()) for r in (hack._START, hack._STOP, hack._STATUS)),
            "radar": lambda t: radar._ASK.match(re.sub(r"\s+", " ", re.sub(r"[^a-z ]", " ", t.lower())).strip()),
            "train": lambda t: training.START.search(t.lower()),
            "teach": lambda t: teach.ASK.search(t.lower().replace("'", "")) or teach.MEANT.match(t.lower()),
            "intro": lambda t: intro._START.search(plain(t)) or intro._STOP.match(plain(t)),
        }

    def test_every_catalog_row_works(self):
        for _title, _intro, rows in self.sections:
            for row in rows:
                if row["check"][0] != "catalog":
                    continue
                for phrase in row["check"][2]:
                    match = self.matcher.match(phrase)
                    self.assertIsNotNone(match, phrase)
                    self.assertEqual(match.command.id, row["check"][1], phrase)

    def test_every_command_is_on_the_sheet(self):
        on_sheet = {r["id"] for _t, _i, rows in self.sections for r in rows if r["id"]}
        self.assertEqual({c.id for c in catalog.CATALOG}, on_sheet)

    def test_every_other_row_works(self):
        from navigation.voice import RouteVoice
        from personality.live_answers import LiveAnswers
        from personality.quiz import Quiz
        from personality import smalltalk
        from control.standby import StandBy
        helpers = self.helpers()
        route = RouteVoice(MagicMock(), None, MagicMock(), self.settings, lambda: self.state, spawn=lambda f: None)
        failures = []
        for _title, _intro, rows in self.sections:
            for row in rows:
                check, phrase = row["check"], row["say"]
                if check[0] == "catalog":
                    continue
                kind, ok = check[0], True
                if kind == "brain":
                    if len(check) > 1 and check[1]:
                        ok = self.intent_key(phrase) == check[1]
                    if ok and not (len(check) > 1 and check[1] in ("Brain_Service", "Brain_Merit", "Brain_SellPrice", "Brain_BuyPrice", "Brain_Mined", "Brain_Stats", "Brain_Why", "Brain_RiddleReveal")):
                        ok = self.brain().try_handle(phrase) is not None
                elif kind == "route":
                    ok = route.try_handle(phrase) is not None
                elif kind == "helper":
                    ok = bool(helpers[check[1]](phrase))
                elif kind == "small":
                    tidy = re.sub(r"[^a-z0-9 ]", "", phrase.lower().replace("'", ""))
                    ok = any(rx.match(tidy) for _k, rx in smalltalk._COMPILED)
                elif kind in ("quiz", "quiz_active"):
                    quiz = Quiz(self.dialogue, self.settings, paths.CONFIG_DIR / "quiz.json")
                    if kind == "quiz_active":
                        quiz.try_handle("ask me a quiz question")
                    ok = quiz.try_handle(phrase) is not None
                elif kind == "standby":
                    ok = StandBy(lambda: 100.0).parse_arm(phrase) is not None
                elif kind == "standby_mark":
                    sb = StandBy(lambda: 100.0)
                    sb.arm(self.matcher.match("deploy the landing gear"), "x")
                    ok = sb.listen(phrase) is not None
                elif kind == "live":
                    found = LiveAnswers().answer(phrase, self.state)
                    ok = bool(found) and found[0].startswith(check[1])
                elif kind == "eoc":
                    from personality.eoc import EOCTeller
                    ok = EOCTeller(FakeSpeech(), self.dialogue, self.settings, state_provider=lambda: self.state).try_handle(phrase) is not None
                elif kind == "memory":
                    from memory import recall
                    ok = recall.MemoryRecall(MagicMock(), self.dialogue, self.settings).try_handle(phrase) is not None
                elif kind == "memory_rx":
                    from memory import recall
                    ok = bool(recall._ASK_HOURS.match("how long have we known each other"))
                elif kind == "settle_rx":
                    import navigation.settlement_track as track
                    said = re.sub(r"\s+", " ", re.sub(r"[^a-z ]", " ", phrase.lower())).strip()
                    ok = bool(track._RESET.search(said) or track._STOP.search(said) or (track._FIND.search(said) and any(p.search(said) for p, _k, _n in track._TARGETS)))
                elif kind == "settle_mark":
                    import navigation.settlement_recorder as recorder
                    ok = bool(recorder._MARK.match(phrase.lower()))
                if not ok:
                    failures.append(phrase)
        self.assertEqual(failures, [], "These cheat sheet phrases no longer work: fix the phrase in tools/cheat_sheet_rows.py")

    def test_json_is_up_to_date(self):
        flat = [{"section": t.split(" (")[0].title(), "what": r["what"], "say": r["say"], "id": r["id"]} for t, _i, rows in self.sections for r in rows]
        saved = json.loads((paths.CONFIG_DIR / "cheat_sheet.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["rows"], flat, "config/cheat_sheet.json is out of date: run  python3 tools/build_guide.py")

    def test_shadow_mode_reads_the_sheet(self):
        from control.freeform import load_cheat_words
        words = load_cheat_words()
        self.assertIn("landing", words["gear"])
        self.assertEqual(load_cheat_words(Path(self.tmp.name) / "missing.json"), {})


if __name__ == "__main__":
    unittest.main()
