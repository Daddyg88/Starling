"""Shadow mode (0.96.268): she guesses what you meant by a sentence she could not match, writes it down, and does nothing else."""

import json
import tempfile
import unittest
from pathlib import Path

from control import freeform
from control.freeform import Freeform, Options, build_messages, load_hints, parse_answer
from control.matcher import Matcher
from core.settings import Settings
from personality.llm import LocalLLM


class FakeLLM:
    def __init__(self, answer="1 on", ready=True, fail=False):
        self.answer, self._ready, self.fail, self._busy, self.asked = answer, ready, fail, False, []

    def ready(self):
        return self._ready

    def pick(self, messages, max_tokens=6, timeout=25.0):
        self.asked.append(messages)
        if self.fail:
            raise RuntimeError("boom")
        return self.answer


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shared_matcher = Matcher()                           # building it takes a moment, and nothing here changes it
        cls.shared_hints = load_hints()
        cls.shared_options = Options(cls.shared_matcher, cls.shared_hints)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings = Settings(Path(self.tmp.name) / "s.json").load()
        self.matcher, self.hints, self.options = self.shared_matcher, self.shared_hints, self.shared_options
        self.now = [100.0]
        self.path = Path(self.tmp.name) / "shadow.jsonl"

    def make(self, llm=None):
        self.llm = llm or FakeLLM()
        return Freeform(self.settings, self.llm, self.matcher, self.path, clock=lambda: self.now[0], wall=lambda: 1_800_000_000,
                        hints=self.hints, spawn=lambda work: work())

    def lines(self):
        return [json.loads(x) for x in self.path.read_text(encoding="utf-8").splitlines()] if self.path.exists() else []


class CandidateTests(Base):
    def ids(self, text):
        return [c.id for c in self.options.candidates(text)]

    def test_everyday_words_find_the_command(self):
        self.assertIn("gear", self.ids("get the wheels down I am coming in"))
        self.assertIn("supercruise", self.ids("I want to leave this place"))      # "leave" comes from config/freeform_hints.json
        self.assertIn("chaff", self.ids("missiles are coming at us"))

    def test_the_list_is_never_too_short_or_too_long(self):
        for text in ("banana banana", "get the wheels down", "target the next weapon power plant engines", "zzz"):
            size = len(self.options.candidates(text))
            self.assertGreaterEqual(size, freeform.MIN_OPTIONS, text)
            self.assertLessEqual(size, freeform.MAX_OPTIONS, text)

    def test_a_sentence_with_no_matching_word_gets_her_first_commands(self):
        self.assertEqual(self.ids("banana banana")[:3], [c.id for c in self.matcher.commands[:3]])

    def test_every_hint_points_at_a_real_command(self):
        known = {c.id for c in self.matcher.commands}
        self.assertTrue(self.hints)
        for command_id in self.hints:
            self.assertIn(command_id, known)

    def test_a_missing_hints_file_is_harmless(self):
        self.assertEqual(load_hints(Path(self.tmp.name) / "nope.json"), {})
        bad = Path(self.tmp.name) / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        self.assertEqual(load_hints(bad), {})

    def test_the_prompt_lists_numbered_options_and_the_sentence(self):
        candidates = self.options.candidates("get the wheels down")
        messages = build_messages(self.options, candidates, "get the wheels down")
        self.assertEqual([m["role"] for m in messages], ["system", "user"])
        self.assertIn("1. ", messages[1]["content"])
        self.assertIn('"get the wheels down"', messages[1]["content"])
        self.assertIn("[on/off/toggle]", messages[1]["content"])


class ParseTests(Base):
    def setUp(self):
        super().setUp()
        self.candidates = [self.matcher.commands[i] for i in range(12)]      # galaxy_map, system_map, codex, fss_enter, gear, ...

    def test_a_number_and_a_word(self):
        command, intent = parse_answer("5 on", self.candidates)
        self.assertEqual((command.id, intent), ("gear", "on"))
        command, intent = parse_answer("5. off", self.candidates)
        self.assertEqual(intent, "off")

    def test_no_word_uses_the_only_or_the_toggle_intent(self):
        self.assertEqual(parse_answer("3", self.candidates)[1], "on")               # the codex only has "on"
        self.assertEqual(parse_answer("5", self.candidates)[1], "toggle")           # the gear has on, off, toggle

    def test_zero_nonsense_and_numbers_off_the_list_are_nothing(self):
        for answer in ("0", "none", "", None, "banana", "13", "99", "-1", "I think gear"):
            self.assertIsNone(parse_answer(answer, self.candidates), answer)

    def test_a_word_that_is_not_an_intent_of_that_command_is_ignored(self):
        self.assertEqual(parse_answer("3 off", self.candidates)[1], "on")           # the codex has no off: its only intent is used


class FreeformTests(Base):
    def test_a_miss_is_guessed_and_written_down(self):
        shadow = self.make(FakeLLM("1 on"))
        self.assertTrue(shadow.consider("get the wheels down I am coming in"))
        record = self.lines()[0]
        self.assertEqual(record["heard"], "get the wheels down I am coming in")
        self.assertEqual(record["pick"]["intent"], "on")
        self.assertEqual(record["pick"]["id"], record["shown"][0])
        self.assertEqual(record["answer"], "1 on")
        self.assertIn("time", record)
        self.assertEqual(len(shadow.guesses), 1)

    def test_none_of_these_is_written_too(self):
        shadow = self.make(FakeLLM("0"))
        shadow.consider("what a lovely day for it")
        self.assertIsNone(self.lines()[0]["pick"])

    def test_the_pick_says_when_it_is_a_big_action(self):
        shadow = self.make(FakeLLM("1 press"))
        shadow.consider("get us out of here now please")
        strict = {c.id: c.strict for c in self.matcher.commands}
        record = self.lines()[0]
        self.assertEqual(record["pick"]["big_action"], strict[record["pick"]["id"]])

    def test_switched_off_does_nothing(self):
        self.settings.set("commands.freeform_shadow", False)
        shadow = self.make()
        self.assertFalse(shadow.consider("get the wheels down"))
        self.assertEqual(self.llm.asked, [])
        self.assertFalse(self.path.exists())

    def test_it_waits_for_a_chat_model_that_is_ready_and_never_starts_one(self):
        shadow = self.make(FakeLLM(ready=False))
        self.assertFalse(shadow.consider("get the wheels down"))
        shadow = self.make(FakeLLM())
        self.llm._busy = True                                   # the model is answering a chat question: shadow mode waits
        self.assertFalse(shadow.consider("get the wheels down"))
        self.assertEqual(self.llm.asked, [])

    def test_sentences_of_the_wrong_length_are_skipped(self):
        shadow = self.make()
        self.assertFalse(shadow.consider("gear"))
        self.assertFalse(shadow.consider("one two three four five six seven eight nine ten eleven twelve thirteen"))
        self.assertFalse(shadow.consider(""))
        self.assertFalse(shadow.consider(None))

    def test_a_pause_between_guesses_and_no_repeats(self):
        shadow = self.make()
        self.assertTrue(shadow.consider("get the wheels down"))
        self.now[0] += 1
        self.assertFalse(shadow.consider("open the big map for me"))                # too soon
        self.now[0] += freeform.GAP_SECONDS
        self.assertFalse(shadow.consider("Get the wheels down"))                    # the same sentence again
        self.assertTrue(shadow.consider("open the big map for me"))
        self.assertEqual(len(self.lines()), 2)

    def test_one_at_a_time(self):
        started = []
        shadow = Freeform(self.settings, FakeLLM(), self.matcher, self.path, clock=lambda: self.now[0], hints=self.hints,
                          spawn=lambda work: started.append(work))
        self.assertTrue(shadow.consider("get the wheels down"))
        self.now[0] += 60
        self.assertFalse(shadow.consider("open the big map for me"))                # the first one has not finished
        started[0]()
        self.now[0] += 60
        self.assertTrue(shadow.consider("open the big map for me"))

    def test_a_session_cap(self):
        shadow = self.make()
        shadow._count = freeform.MAX_PER_SESSION
        self.assertFalse(shadow.consider("get the wheels down"))

    def test_a_failing_model_is_recorded_and_does_not_break_anything(self):
        shadow = self.make(FakeLLM(fail=True))
        self.assertTrue(shadow.consider("get the wheels down"))
        self.assertTrue(self.lines()[0]["error"])
        self.now[0] += 60
        self.llm.fail = False
        self.assertTrue(shadow.consider("open the big map for me"))                  # and it works again afterwards

    def test_the_log_is_kept_small(self):
        shadow = self.make()
        self.path.write_text("\n".join(json.dumps({"heard": "x" * 100}) for _ in range(5000)) + "\n", encoding="utf-8")
        shadow._writes = 24
        shadow._write({"heard": "last"})
        lines = self.path.read_text(encoding="utf-8").splitlines()
        self.assertLessEqual(len(lines), freeform.LOG_KEEP_LINES)
        self.assertIn("last", lines[-1])

    def test_it_never_holds_a_way_to_press_keys(self):
        shadow = self.make()
        for name in ("sender", "runner", "speech", "execute"):
            self.assertFalse(hasattr(shadow, name), name)


class LocalLLMPickTests(Base):
    class Model:
        def __init__(self, text="3 on"):
            self.text, self.calls = text, []

        def create_chat_completion(self, **kwargs):
            self.calls.append(kwargs)
            return {"choices": [{"message": {"content": self.text}}]}

    def test_pick_returns_the_raw_short_answer_with_no_creativity(self):
        self.settings.set("llm.enabled", True)
        model = self.Model("3 on")
        llm = LocalLLM(self.settings, loader=lambda path, threads: model)
        self.assertEqual(llm.pick([{"role": "user", "content": "x"}]), "3 on")        # a chat reply would throw "3 on" away as too short
        self.assertEqual(model.calls[0]["temperature"], 0.0)
        self.assertFalse(llm._busy)

    def test_pick_does_nothing_when_the_chat_is_off_or_busy(self):
        llm = LocalLLM(self.settings, loader=lambda path, threads: self.Model())
        self.assertIsNone(llm.pick([]))                                                # off by default
        self.settings.set("llm.enabled", True)
        llm._busy = True
        self.assertIsNone(llm.pick([]))

    def test_pick_survives_a_broken_model(self):
        self.settings.set("llm.enabled", True)

        class Broken:
            def create_chat_completion(self, **kwargs):
                raise RuntimeError("boom")
        llm = LocalLLM(self.settings, loader=lambda path, threads: Broken())
        self.assertIsNone(llm.pick([]))
        self.assertFalse(llm._busy)


class RunnerHookTests(unittest.TestCase):
    def setUp(self):
        from tests.test_commands import RunnerTests
        self.base = RunnerTests("setUp")
        self.base.setUp()
        self.runner = self.base.runner()

    def test_a_missed_sentence_reaches_shadow_mode_and_presses_nothing(self):
        asked = []

        class Spy:
            def consider(self, text):
                asked.append(text)
        self.runner.freeform = Spy()
        text = "get the wheels down I am coming in"
        self.assertIsNone(self.runner.matcher.match(text))
        self.base.hear("x", command=text)
        self.assertEqual(asked, [text])
        self.assertEqual(self.base.sender.pressed, [])

    def test_a_command_she_understands_never_reaches_it(self):
        asked = []

        class Spy:
            def consider(self, text):
                asked.append(text)
        self.runner.freeform = Spy()
        self.base.hear("x", command="lower the landing gear")
        self.assertEqual(asked, [])
        self.assertEqual(len(self.base.sender.pressed), 1)

    def test_a_broken_shadow_mode_cannot_break_her(self):
        class Broken:
            def consider(self, text):
                raise RuntimeError("boom")
        self.runner.freeform = Broken()
        self.base.hear("x", command="get the wheels down I am coming in")             # no exception
        self.assertEqual(self.base.sender.pressed, [])

    def test_wiring_and_settings(self):
        from core.settings import DEFAULTS
        self.assertTrue(DEFAULTS["commands"]["freeform_shadow"])
        source = Path("core/app.py").read_text(encoding="utf-8")
        self.assertIn("self.commands.freeform = self.freeform", source)
        self.assertIn("freeform_shadow.jsonl", Path("core/diagnostics.py").read_text(encoding="utf-8"))
        self.assertIn('Field("commands.freeform_shadow"', Path("ui/settings_model.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
