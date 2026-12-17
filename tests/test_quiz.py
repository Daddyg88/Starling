"""0.96.273: the quiz. She asks, you answer by voice; only a real answer counts."""
import json
import random
import unittest

from core import paths
from personality import quiz as Q
from personality.dialogue import DialogueManager
from tests import test_commands as base_tests


def make(rng_seed=1, clock=None):
    now = [100.0]
    dialogue = DialogueManager(paths.VOICEPACKS_DIR / "default").load()
    quiz = Q.Quiz(dialogue, None, paths.CONFIG_DIR / "quiz.json", clock=clock or (lambda: now[0]), rng=random.Random(rng_seed))
    quiz._now = now
    return quiz


def right_words(quiz):
    return Q.spoken(quiz.current["options"][quiz.current["answer"]])


def wrong_words(quiz):
    return Q.spoken(quiz.current["options"][(quiz.current["answer"] + 1) % 3])


class BankTests(unittest.TestCase):
    def test_every_question_is_well_formed(self):
        data = json.loads((paths.CONFIG_DIR / "quiz.json").read_text(encoding="utf-8"))["questions"]
        self.assertGreaterEqual(len(data), 40)
        ids, texts = set(), set()
        for item in data:
            self.assertEqual(len(item["options"]), 3, item["q"])
            self.assertIn(item["answer"], (0, 1, 2))
            self.assertTrue(item["q"].endswith("?"), item["q"])
            self.assertTrue(item["fact"], item["q"])
            self.assertNotIn(item["id"], ids)
            ids.add(item["id"])
            self.assertNotIn(item["q"], texts)
            texts.add(item["q"])
            spokens = [Q.spoken(o) for o in item["options"]]
            self.assertEqual(len(set(spokens)), 3, item["q"])
            self.assertIn(item["cat"], ("game", "space"))

    def test_no_pets(self):
        raw = (paths.CONFIG_DIR / "quiz.json").read_text(encoding="utf-8").lower()
        for word in ("ship's cat", "ships cat", "parrot", "pet dog", "ship's dog"):
            self.assertNotIn(word, raw)

    def test_the_right_answer_is_never_always_the_same_place(self):
        quiz = make()
        spots = set()
        for _ in range(30):
            question = quiz._next_question()
            spots.add(question["answer"])
        self.assertEqual(spots, {0, 1, 2})

    def test_no_option_can_be_mistaken_for_another_when_said_in_full(self):
        for item in json.loads((paths.CONFIG_DIR / "quiz.json").read_text(encoding="utf-8"))["questions"]:
            for index, option in enumerate(item["options"]):
                self.assertEqual(Q.best_option(Q.spoken(option), item["options"]), index, item["q"])


class MatchTests(unittest.TestCase):
    options = ["Frame Shift Drive", "Fast Space Dash", "Fuel Saving Device"]

    def test_whole_part_and_ordinal_answers(self):
        for said, index in (("Frame Shift Drive", 0), ("I think it's fast space dash", 1), ("frame shift", 0), ("the first one", 0), ("number two", 1),
                            ("option c", 2), ("see", 2), ("the third one", 2)):
            self.assertEqual(Q.best_option(said, self.options), index, said)

    def test_weak_or_unrelated_sentences_match_nothing(self):
        for said in ("fuel", "what is the weather", "lower the landing gear", "", "drive"):
            self.assertIsNone(Q.best_option(said, self.options), said)

    def test_alternate_spellings(self):
        options = [{"text": "500 light years", "alts": ["five hundred"]}, {"text": "100 light years", "alts": ["one hundred"]}, "1000 light years"]
        self.assertEqual(Q.best_option("five hundred light years", options), 0)
        self.assertEqual(Q.best_option("one hundred", options), 1)


class FlowTests(unittest.TestCase):
    def test_one_question(self):
        quiz = make()
        said = quiz.try_handle("ask me a quiz question")
        self.assertTrue(said and "?" in said)
        self.assertTrue(quiz.active())
        out = quiz.listen(right_words(quiz))
        self.assertTrue(out)
        self.assertFalse(quiz.active())
        self.assertEqual((quiz.right, quiz.asked), (1, 1))

    def test_a_wrong_answer_tells_you_the_right_one(self):
        quiz = make()
        quiz.try_handle("ask me a quiz question")
        answer = right_words(quiz)
        out = quiz.listen(wrong_words(quiz))
        self.assertIn(answer, out)
        self.assertEqual((quiz.right, quiz.asked), (0, 1))

    def test_a_round_of_five_with_a_score(self):
        quiz = make()
        first = quiz.try_handle("quiz me")
        self.assertIn("five", first.lower())
        score = 0
        for number in range(5):
            self.assertTrue(quiz.active(), number)
            if number % 2 == 0:
                out = quiz.listen(right_words(quiz))
                score += 1
            else:
                out = quiz.listen(wrong_words(quiz))
        self.assertFalse(quiz.active())
        self.assertIn("%d out of 5" % score, out)
        self.assertEqual(quiz.asked, 5)

    def test_questions_do_not_repeat_until_all_are_used(self):
        quiz = make()
        seen = set()
        for _ in range(len(quiz.bank())):
            seen.add(quiz._next_question()["q"])
        self.assertEqual(len(seen), len(quiz.bank()))

    def test_hint_rules_out_one_wrong_answer_once(self):
        quiz = make()
        quiz.try_handle("ask me a quiz question")
        answer = right_words(quiz)
        hint = quiz.listen("give me a hint")
        self.assertNotIn(answer, hint)
        self.assertTrue(any(Q.spoken(o) in hint for o in quiz.current["options"]))
        self.assertTrue(quiz.listen("hint"))                 # the second time: only the one hint
        self.assertTrue(quiz.active())

    def test_skip_gives_the_answer_and_moves_on(self):
        quiz = make()
        quiz.try_handle("quiz me")
        answer = right_words(quiz)
        out = quiz.listen("skip")
        self.assertIn(answer, out)
        self.assertTrue(quiz.active())                      # the next question of the round is open
        self.assertEqual(quiz.remaining, 3)

    def test_repeat_reads_the_question_again(self):
        quiz = make()
        quiz.try_handle("ask me a quiz question")
        again = quiz.listen("repeat the question")
        self.assertIn(quiz.current["q"], again)

    def test_stop_ends_it_and_reports_the_score(self):
        quiz = make()
        quiz.try_handle("quiz me")
        quiz.listen(right_words(quiz))
        out = quiz.listen("stop the quiz")
        self.assertFalse(quiz.active())
        self.assertIn("1 out of 1", out)

    def test_score_question(self):
        quiz = make()
        self.assertIn("haven't asked", quiz.try_handle("what's my quiz score"))
        quiz.try_handle("ask me a quiz question")
        quiz.listen(right_words(quiz))
        said = quiz.try_handle("what's my quiz score")                 # her line has more than one wording: "1 out of 1" or "1 right out of 1"
        self.assertRegex(said, r"1 (?:right )?out of 1")

    def test_ordinary_talk_is_ignored_while_a_question_is_open(self):
        quiz = make()
        quiz.try_handle("ask me a quiz question")
        for said in ("what a lovely day", "lower the landing gear", "I need to go and make a cup of tea before the next jump", "yes"):
            self.assertIsNone(quiz.listen(said), said)
        self.assertTrue(quiz.active())
        self.assertEqual(quiz.asked, 0)

    def test_a_forgotten_question_goes_away(self):
        quiz = make()
        quiz.try_handle("ask me a quiz question")
        quiz._now[0] += Q.IDLE_SECONDS + 5
        self.assertFalse(quiz.active())
        self.assertIsNone(quiz.listen(right_words(quiz)) if quiz.current else None)

    def test_asking_again_while_open_says_one_at_a_time(self):
        quiz = make()
        quiz.try_handle("ask me a quiz question")
        before = quiz.current
        out = quiz.try_handle("ask me another question")
        self.assertTrue(out)
        self.assertIs(quiz.current, before)

    def test_it_can_be_switched_off(self):
        class Settings:
            def get(self, key, default=None):
                return False if key == "quiz.enabled" else default
        quiz = make()
        quiz.settings = Settings()
        self.assertIn("switched off", quiz.try_handle("quiz me"))
        self.assertFalse(quiz.active())

    def test_other_sentences_are_not_for_the_quiz(self):
        quiz = make()
        for said in ("how do I quiz", "quiz me about gravity", "deploy the landing gear", "what is the nearest black market", "tell me a joke"):
            self.assertIsNone(quiz.try_handle(said), said)

    def test_every_start_phrase(self):
        for said in ("ask me a quiz question", "ask me a question", "give me a quiz question", "quiz me", "quiz time", "test my knowledge", "start a quiz",
                     "lets play a quiz", "ask me another", "one more question", "trivia time"):
            quiz = make()
            self.assertTrue(quiz.try_handle(said), said)
            self.assertTrue(quiz.active(), said)

    def test_the_lines_all_exist_and_format(self):
        data = json.loads((paths.VOICEPACKS_DIR / "default" / "quiz.json").read_text(encoding="utf-8"))
        fields = dict(question="q", a="a", b="b", c="c", answer="x", fact="f", score=1, total=5, right=1, asked=2, wrong=1, option="o")
        for key, lines in data.items():
            if key.startswith("_"):
                continue
            self.assertTrue(lines, key)
            for line in lines:
                line.format(**fields)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        base = base_tests.RunnerTests("setUp")
        base.setUp()
        self.base = base
        self.speech, self.sender, self.now = base.speech, base.sender, base.now
        self.runner = base.runner
        self.hear = base.hear

    def start(self):
        runner = self.runner()
        quiz = Q.Quiz(runner.dialogue, runner.settings, paths.CONFIG_DIR / "quiz.json", clock=lambda: self.now[0], rng=random.Random(3))
        runner.quiz = quiz
        runner.add_helper(quiz, first=True)
        return runner, quiz

    def test_start_by_voice_then_answer_without_her_name(self):
        runner, quiz = self.start()
        self.hear("Starling ask me a quiz question", wake=True, command="ask me a quiz question")
        self.assertTrue(quiz.active())
        self.assertTrue(self.speech.said and "?" in self.speech.said[-1]["text"])
        spoken_before = len(self.speech.said)
        self.now[0] += 5
        self.hear(right_words(quiz), wake=False)                 # no wake word
        self.assertEqual(quiz.right, 1)
        self.assertGreater(len(self.speech.said), spoken_before)
        self.assertEqual(self.sender.pressed, [])

    def test_nothing_is_pressed_and_a_command_still_works_during_a_question(self):
        runner, quiz = self.start()
        self.hear("Starling quiz me", wake=True, command="quiz me")
        self.now[0] += 5
        self.hear("Starling open the galaxy map", wake=True, command="open the galaxy map")
        self.assertEqual(len(self.sender.pressed), 1)
        self.assertTrue(quiz.active())
        self.assertEqual(quiz.asked, 0)

    def test_chatter_without_her_name_is_not_an_answer(self):
        runner, quiz = self.start()
        self.hear("Starling ask me a quiz question", wake=True, command="ask me a quiz question")
        said = len(self.speech.said)
        self.now[0] += 5
        self.hear("what are we having for dinner", wake=False)
        self.assertEqual(len(self.speech.said), said)
        self.assertEqual(quiz.asked, 0)

    def test_the_setting_exists(self):
        from core.settings import DEFAULTS
        self.assertTrue(DEFAULTS["quiz"]["enabled"])


if __name__ == "__main__":
    unittest.main()
