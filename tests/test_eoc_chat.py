import unittest

from personality.brain import Brain
from personality.llm import build_messages
from tests.test_eoc import Base as EocBase
from tests.test_brain import Base as BrainBase


class SquadWordsTests(EocBase):
    """A viewer asked 'tell me about the squad' and 'tell me about the EOC' and she answered from the encyclopedia (stream, 15 Dec)."""

    def test_the_squad_and_the_eoc_are_the_same_thing(self):
        for text in ("Tell me about the squad!", "Tell me about the EOC!", "tell me about the squadron", "what is our squad",
                     "who is the East Orion Company", "tell me about the company", "Starling, tell me about the squad please"):
            self.speech.said.clear()
            self.assertIsNotNone(self.eoc.try_handle(text), text)
            self.assertTrue(self.speech.said, text)

    def test_who_is_in_the_squad_names_the_leaders(self):
        for text in ("who are the squad", "who is in the squad", "who is in the EOC", "who are the members", "who are the EOC", "who are our squad", "list the members"):
            self.speech.said.clear()
            reply = self.eoc.try_handle(text)
            self.assertIsNotNone(reply, text)
            self.assertIn("Ben Can-Obi", reply, text)                      # the top rank
            self.assertIn("Admiral", reply, text)

    def test_other_squadron_questions_are_left_alone(self):
        for text in ("tell me about the squadron carrier", "what is a squad", "where is my squadron carrier", "tell me about the squad leader on the moon"):
            self.assertIsNone(self.eoc.try_handle(text), text)

    def test_the_ceo_questions_still_work(self):
        self.assertIsNotNone(self.eoc.try_handle("who is the CEO of the squad"))
        self.assertIsNotNone(self.eoc.try_handle("who is the boss"))

    def test_the_summary_for_the_chat_model_is_short_and_true(self):
        text = self.eoc.summary()
        self.assertIn("East Orion Company", text)
        self.assertIn("Ben Can-Obi", text)
        self.assertIn("9 systems", text)
        self.assertLess(len(text), 300)


class BrainHookTests(BrainBase):
    def setUp(self):
        super().setUp()
        from personality.eoc import EOCTeller
        self.eoc = EOCTeller(self.speech, self.dialogue, self.settings, state_provider=lambda: self.state)
        self.brain.eoc = self.eoc

    def test_a_question_about_the_squad_is_answered_by_the_company_not_looked_up(self):
        reply = self.ask("Tell me about the squad!")
        self.assertIsNotNone(reply)
        self.assertIn("Orion", reply)

    def test_who_are_the_squad_through_the_brain(self):
        self.assertIn("Ben Can-Obi", self.ask("who are the squad"))

    def test_without_the_company_the_brain_works_as_before(self):
        self.brain.eoc = None
        self.assertIsNotNone(self.ask("what time is it"))

    def test_a_failing_company_teller_never_breaks_the_brain(self):
        class Broken:
            def try_handle(self, text):
                raise RuntimeError("boom")

            def summary(self):
                raise RuntimeError("boom")
        self.brain.eoc = Broken()
        self.assertIsNotNone(self.ask("what time is it"))

    def test_the_chat_brain_gets_the_company_too(self):
        from streaming.wiring import make_chat_brain

        class App:
            pass
        app = App()
        app.brain = self.brain
        app.speech, app.dialogue, app.settings = self.speech, self.dialogue, self.settings
        app.state = self.state
        for name in ("chitchat", "ask", "miner", "prices", "merit", "services", "stats", "llm", "lookup"):
            setattr(app, name, None)
        chat = make_chat_brain(app)
        self.assertIs(chat.eoc, self.eoc)


class ModelKnowsTests(unittest.TestCase):
    def test_the_company_sentence_reaches_the_chat_prompt(self):
        messages = build_messages("what is the squad?", company="The Commander's Elite Dangerous squadron is the East Orion Company (EOC).")
        self.assertIn("East Orion Company", messages[0]["content"])

    def test_no_company_no_extra_words(self):
        self.assertNotIn("East Orion", build_messages("hello")[0]["content"])


if __name__ == "__main__":
    unittest.main()
