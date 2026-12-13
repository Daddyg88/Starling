import json
import tempfile
import unittest
from pathlib import Path

from core import paths
from core.event_bus import EventBus
from journal.game_state import GameState
from journal.notoriety import NotoriousShips, NotorietyWatch, level_for, ship_level, mark_current_ship, clear_current_ship
from tests.test_mood import MoodBase


class LevelTests(unittest.TestCase):
    def test_levels_grow_with_credits(self):
        self.assertEqual([level_for(x) for x in (0, 1, 9_999, 10_000, 100_000, 500_000, 2_000_000, 9e9)], [0, 1, 1, 2, 3, 4, 5, 5])

    def test_book_adds_up_clears_and_saves(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "n.json"
            book = NotoriousShips(path)
            book.mark(5, 8000)
            book.mark(5, 8000)
            self.assertEqual(book.level(5), 2)
            self.assertEqual(NotoriousShips(path).level(5), 2)
            book.clear(5)
            self.assertEqual(book.level(5), 0)
            self.assertFalse(book.has(5))

    def test_old_list_file_still_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "n.json"
            path.write_text("[3, 4]")
            book = NotoriousShips(path)
            self.assertEqual(book.level(3), 1)
            self.assertEqual(book.ships, {3, 4})


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.state = GameState()
        self.state.notoriety = NotoriousShips(None)
        self.state.ship_id = 1
        self.bus = EventBus()
        self.seen = []
        for n in ("NotorietyUp", "NotorietyDark", "NotorietyClean", "NotorietyDown"):
            self.bus.subscribe(n, lambda e, n=n: self.seen.append(n))
        self.on = [True]
        self.watch = NotorietyWatch(self.bus, lambda: self.state, enabled=lambda: self.on[0])
        self.watch.attach()

    def names(self):
        out, self.seen = self.seen, []
        return out

    def test_clean_start_is_silent(self):
        self.bus.publish("LoadGame", {})
        self.assertEqual(self.names(), [])

    def test_login_in_a_notorious_ship_glitches(self):
        mark_current_ship(self.state, 50_000)
        self.bus.publish("LoadGame", {})
        self.assertEqual(self.names(), ["NotorietyDark"])

    def test_crime_then_worse_then_cleaned(self):
        self.bus.publish("LoadGame", {})
        mark_current_ship(self.state, 500)
        self.bus.publish("CommitCrime", {})
        self.assertEqual(self.names(), ["NotorietyDark"])           # clean -> notorious
        mark_current_ship(self.state, 20_000)
        self.bus.publish("CrimeConfirm", {})
        self.assertEqual(self.names(), ["NotorietyUp"])
        clear_current_ship(self.state)
        self.bus.publish("ShipCleaned", {})
        self.assertEqual(self.names(), ["NotorietyDown"])

    def test_changing_to_a_clean_ship_glitches_back(self):
        mark_current_ship(self.state, 50_000)
        self.bus.publish("LoadGame", {})
        self.names()
        self.state.ship_id = 2
        self.bus.publish("Loadout", {})
        self.assertEqual(self.names(), ["NotorietyClean"])
        self.state.ship_id = 1
        self.bus.publish("Loadout", {})
        self.assertEqual(self.names(), ["NotorietyDark"])

    def test_switched_off_is_silent(self):
        self.on[0] = False
        mark_current_ship(self.state, 50_000)
        self.bus.publish("LoadGame", {})
        self.assertEqual(self.names(), [])

    def test_ship_level_without_a_book(self):
        class S:
            wanted = True
        self.assertEqual(ship_level(S()), 1)


class MoodAndLooksTests(MoodBase):
    def test_dark_lines_and_points(self):
        before = self.engine.score
        self.send("NotorietyDark", {"level": 3}, "low")
        self.assertGreater(self.engine.score, before)
        self.assertEqual(len(self.said), 1)

    def test_no_wanted_drain_with_dark_side(self):
        self.engine.wanted_provider = lambda: True
        self.engine.dark_provider = lambda: 2
        self.send("FSDJump", {})
        for _ in range(15):
            self.clock.wait(4)
            self.send("FSDJump", {})
        self.assertGreaterEqual(self.engine.score, -0.01)

    def test_pools_and_reactions_exist(self):
        raw = json.loads((paths.VOICEPACKS_DIR / "default" / "personality.json").read_text(encoding="utf-8"))
        for base in ("React_DarkUp", "React_DarkWake", "React_DarkClean"):
            for suf in ("", "_Neutral", "_Close", "_Sarcastic", "_Frustrated"):
                self.assertTrue(raw.get(base + suf), base + suf)
        from ui.hologram import REACTIONS
        for n in ("NotorietyUp", "NotorietyDark", "NotorietyClean"):
            self.assertIn(n, REACTIONS)

    def test_llm_prompt_mentions_the_glitch(self):
        from personality.llm import build_messages
        plain = build_messages("hi", "Friendly")[0]["content"]
        dark = build_messages("hi", "Friendly", glitch=4)[0]["content"]
        self.assertNotIn("glitch", plain.lower())
        self.assertIn("glitch", dark.lower())


class HologramLookTests(unittest.TestCase):
    def test_tint_and_glitch_scale_with_dark(self):
        import random
        from ui import hologram as h
        holo = h.Hologram(h.Assets(225), random.Random(1), lambda: 100.0)
        t = 100.0
        for _ in range(12):
            t += 0.1
            holo.tick(powered=True, now=t)
        base = holo.render(t).astype(int).sum(axis=(0, 1))
        holo.dark = 5
        for _ in range(40):
            t += 0.1
            holo.tick(powered=True, now=t)
        self.assertGreater(holo.dark_mix, 0.9)
        dark = holo.render(t).astype(int).sum(axis=(0, 1))
        self.assertGreater(dark[0] / max(1, dark.sum()), base[0] / max(1, base.sum()))
        self.assertGreater(len(holo.strips), 5)

    def test_clean_ship_stays_normal(self):
        import random
        from ui import hologram as h
        holo = h.Hologram(h.Assets(225), random.Random(1), lambda: 100.0)
        for i in range(40):
            holo.tick(powered=True, now=100.0 + i * 0.1)
        self.assertEqual(holo.dark_mix, 0.0)


class HologramWindowWiringTests(unittest.TestCase):
    def test_the_window_never_reaches_for_an_app_it_does_not_have(self):
        """0.96.240 shipped holo.dark = self.app...; HologramWindow has no app (only HologramFeed does) and the hologram switched itself off."""
        import ast
        source = (Path(__file__).resolve().parent.parent / "ui" / "hologram_window.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        window = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "HologramWindow")
        bad = [n.lineno for n in ast.walk(window) if isinstance(n, ast.Attribute) and n.attr == "app"
               and isinstance(n.value, ast.Name) and n.value.id == "self"]
        self.assertEqual(bad, [])

    def test_feed_dark_level_works_and_never_raises(self):
        from ui.hologram_window import HologramFeed

        class App:
            def dark_level(self):
                return 3

        class Broken:
            def dark_level(self):
                raise RuntimeError("x")

        self.assertEqual(HologramFeed(App(), lambda: None).dark_level(), 3.0)
        self.assertEqual(HologramFeed(Broken(), lambda: None).dark_level(), 0.0)
        self.assertEqual(HologramFeed(object(), lambda: None).dark_level(), 0.0)
