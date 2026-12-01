"""An answer to a chat question must not be dropped as stale while she is still reading the question out (1 Dec stream: 4 answers lost)."""
import tempfile
import unittest
from pathlib import Path

from core.settings import Settings
from personality import brain as brain_module
from tts.speech_manager import DEFAULT_MAX_AGE, SpeechManager


def settings():
    return Settings(Path(tempfile.gettempdir()) / "nope.json").load()


class AnswerWaitTests(unittest.TestCase):
    def test_the_brain_asks_its_lines_to_wait_longer_than_ordinary_lines(self):
        said = []

        class Speech:
            def say(self, **kwargs):
                said.append(kwargs)

        brain = brain_module.Brain.__new__(brain_module.Brain)
        brain.settings, brain.speech = settings(), Speech()
        brain._say("Depends on how far, Commander.")
        self.assertEqual(said[0]["event_name"], "brain")
        self.assertEqual(said[0]["max_age"], brain_module.ANSWER_MAX_AGE)
        self.assertGreater(brain_module.ANSWER_MAX_AGE, DEFAULT_MAX_AGE["normal"] * 3)

    def test_an_answer_that_waited_ten_seconds_behind_the_question_is_still_spoken(self):
        now = [0.0]
        spoken = []
        manager = SpeechManager([], settings(), clock=lambda: now[0])
        manager._speak = lambda item: spoken.append(item.text)
        manager._running = True
        manager.say(text="Mr Curd Nerd wants to know: how long will it take?", event_name="personality.route")
        manager.say(text="Depends on how far, Commander.", event_name="brain", max_age=brain_module.ANSWER_MAX_AGE)
        manager.say(text="Give me that jump point and we can check real quick.", event_name="brain", max_age=brain_module.ANSWER_MAX_AGE)
        now[0] = 10.5          # reading the question aloud took this long
        for _ in range(3):
            item = manager._next_item()
            age = now[0] - item.created
            if age > (item.max_age if item.max_age is not None else manager.max_age["normal"]):
                continue
            manager._speak(item)
        self.assertEqual(spoken, ["Depends on how far, Commander.", "Give me that jump point and we can check real quick."])


if __name__ == "__main__":
    unittest.main()
