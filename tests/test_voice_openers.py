import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from core.settings import Settings
from personality.dialogue import Line
from tests.test_kokoro import FakePipeline, FakeSound, ok_setup
from tts import kokoro_tts
from tts.base_tts import VoiceSettings
from tts.kokoro_tts import KokoroTTS
from tts.voice_cache_builder import collect_texts
from tts.voice_warmer import FIRST, priority_order

ROUTE = "Neutron star. Boost now. Next waypoint is {next}, {jumps} jumps away. It's on your clipboard."


def fake_dialogue():
    lines = {
        "Plain": [Line("Plain", "A plain line with nothing changing.")],
        "Route": [Line("Route", ROUTE)],
        "Rare": [Line("Rare", "Rare thing happened.")],
        "FsdCharging": [Line("FsdCharging", "Drive spinning up.")],
        "Mature": [Line("Mature", "Rude. Next is {x}.", mature=True)],
    }
    return SimpleNamespace(lines=lines)


def slow_line(logs):
    found = [line for line in logs.output if "Slow start" in line]
    assert found, logs.output
    return found[0]


class Openers(unittest.TestCase):
    def test_fixed_sentences_of_changing_lines_are_collected(self):
        texts = collect_texts(fake_dialogue(), False, None)
        self.assertIn("A plain line with nothing changing.", texts)
        self.assertIn("Neutron star. Boost now.", texts)
        self.assertIn("It's on your clipboard.", texts)
        self.assertFalse([t for t in texts if "{" in t])
        self.assertNotIn("Rude.", texts)                         # mature lines stay out unless allowed
        self.assertEqual(len(texts), len(set(texts)))

    def test_the_common_events_are_made_first(self):
        texts = priority_order(fake_dialogue(), False, Settings(Path(tempfile.mkdtemp()) / "s.json").load())
        self.assertLess(texts.index("Drive spinning up."), texts.index("Rare thing happened."))
        self.assertIn("FsdCharging", FIRST)
        self.assertIn("Neutron star. Boost now.", texts)

    def test_a_prepared_opener_plays_from_the_cache(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        pipe = FakePipeline()
        tts = KokoroTTS(base / "p.pt", base / "r.mp3", pipeline_factory=lambda: pipe, torch_load=lambda p: "PACK",
                        sound_module=FakeSound(), setup_function=ok_setup, cache_dir=base / "cache")
        tts.start_loading()
        tts.wait_until_loaded(5)
        for text in collect_texts(fake_dialogue(), False, None):
            tts.render(text)
        made_before = len(pipe.calls)
        line = ROUTE.format(next="Alpha Foo", jumps=3)
        with self.assertLogs("starling.kokoro", level="INFO") as logs:
            kokoro_tts.SLOW_START_SECONDS, saved = 0.0, kokoro_tts.SLOW_START_SECONDS
            try:
                tts.speak(line, VoiceSettings())
            finally:
                kokoro_tts.SLOW_START_SECONDS = saved
        asked = [call[0] for call in pipe.calls[made_before:]]
        self.assertNotIn("Neutron star. Boost now.", asked)      # only the changing sentence was made
        self.assertTrue(any("Alpha Foo" in a for a in asked))
        self.assertIn("from the voice cache", slow_line(logs))

    def test_the_slow_start_log_says_why(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        tts = KokoroTTS(base / "p.pt", base / "r.mp3", pipeline_factory=lambda: FakePipeline(), torch_load=lambda p: "PACK",
                        sound_module=FakeSound(), setup_function=ok_setup, cache_dir=base / "cache")
        tts.start_loading()
        tts.wait_until_loaded(5)
        with self.assertLogs("starling.kokoro", level="INFO") as logs:
            kokoro_tts.SLOW_START_SECONDS, saved = 0.0, kokoro_tts.SLOW_START_SECONDS
            try:
                tts.speak("Brand new sentence here.", VoiceSettings())
            finally:
                kokoro_tts.SLOW_START_SECONDS = saved
        self.assertIn("made on the spot", slow_line(logs))
        self.assertIn("waited", slow_line(logs))


if __name__ == "__main__":
    unittest.main()


class OpenerSplitTests(unittest.TestCase):
    """A random opener ('Well.', 'Again.') in front of a prepared line must be two cache hits, not a new sentence made on the spot."""

    def test_an_opener_is_not_joined_to_the_line_after_it(self):
        self.assertEqual(kokoro_tts.sentences_of("Well. Can't jump, mass locked."), ["Well.", "Can't jump, mass locked."])
        self.assertEqual(kokoro_tts.sentences_of("Another one. On foot."), ["Another one.", "On foot."])

    def test_other_very_short_sentences_are_still_joined(self):
        self.assertEqual(kokoro_tts.sentences_of("Yes. Fuel is low."), ["Yes. Fuel is low."])

    def test_every_opener_plus_a_prepared_line_is_fully_prepared(self):
        from tests.test_dialogue import real_dialogue
        settings = Settings(Path(tempfile.gettempdir()) / "nope.json").load()
        prepared = set(collect_texts(real_dialogue(), True, settings))
        self.assertGreaterEqual(len(kokoro_tts.known_openers()), 10)
        for opener in kokoro_tts.known_openers():
            for line in ("Can't jump, mass locked.", "Off the deck.", "On foot."):
                for unit in kokoro_tts.sentences_of("%s %s" % (opener, line)):
                    self.assertIn(unit, prepared, "%s + %s" % (opener, line))


class ScoopableSaidInOneWord(unittest.TestCase):
    """'skoo-puh-bul' was said in three chopped bits (30 Nov-2 Dec: 'it sounds choppy'): it is now one word with no hyphens."""

    def test_scoopable_is_respelt_as_one_word(self):
        from tts import pronounce
        pronounce.reload()
        self.assertEqual(pronounce.prepare("The star is scoopable.", "kokoro_af_heart"), "The star is skoopable.")
        self.assertEqual(pronounce.prepare("Scoopable star waiting for us.", "kokoro_af_heart"), "Skoopable star waiting for us.")
        self.assertEqual(pronounce.prepare("An unscoopable star.", "kokoro_af_heart"), "An unskoopable star.")
