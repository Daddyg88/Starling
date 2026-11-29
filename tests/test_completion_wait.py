"""The 'that's all three: you carry X credits' line must wait behind the long third-sample line instead of going stale after 8 s."""
import random
import tempfile
import unittest
from pathlib import Path

from core.event_bus import Event
from core.settings import Settings
from personality import speaker as speaker_module
from personality.speaker import EventSpeaker
from tests.test_dialogue import FakeSpeech, real_dialogue
from tts.speech_manager import DEFAULT_MAX_AGE, SpeechManager


def make():
    settings = Settings(Path(tempfile.gettempdir()) / "nope.json").load()
    speech = FakeSpeech()
    rules = {"default_cooldown_seconds": 0, "cooldown_seconds": {}, "max_age_seconds": {}}
    return EventSpeaker(None, speech, real_dialogue(), settings, rules, rng=random.Random(2)), speech


def organic(**data):
    base = {"ScanType": "Analyse", "Species_Localised": "Stratum Tectonicas", "Complete": True, "ValueKnown": True,
            "worth": "95.1 million", "carried": "1.2 billion", "FirstFootfall": False}
    base.update(data)
    return Event(name="ScanOrganic", data=base, priority="normal")


class CompletionWaitTests(unittest.TestCase):
    def test_the_finished_line_may_wait_much_longer_than_an_ordinary_line(self):
        speaker, speech = make()
        speaker.on_event(organic())
        self.assertEqual(speech.said[0]["max_age"], speaker_module.COMPLETION_MAX_AGE)
        self.assertGreater(speaker_module.COMPLETION_MAX_AGE, DEFAULT_MAX_AGE["normal"] * 3)

    def test_the_first_and_second_sample_lines_stay_ordinary(self):
        speaker, speech = make()
        speaker.on_event(organic(ScanType="Log", Complete=False, SampleNumber=1, distance="150"))
        self.assertIsNone(speech.said[0]["max_age"])

    def test_a_line_that_waited_ten_seconds_is_still_spoken(self):
        now = [0.0]
        spoken = []
        manager = SpeechManager([], Settings(Path(tempfile.gettempdir()) / "nope.json").load(), clock=lambda: now[0])
        manager._speak = lambda item: spoken.append(item.event_name)
        manager._running = True
        manager.say(text="Third sample.", event_name="ScanOrganic")
        manager.say(text="Stratum finished. You carry 1.2 billion credits.", event_name="ScanOrganic", max_age=45.0)
        manager.say(text="Another ordinary one.", event_name="Other")
        now[0] = 10.0
        for _ in range(3):
            item = manager._next_item()
            age = now[0] - item.created
            if age > (item.max_age if item.max_age is not None else manager.max_age["normal"]):
                continue
            manager._speak(item)
        self.assertEqual(spoken, ["ScanOrganic"])      # only the line that asked to wait is spoken; the ordinary ones went stale


if __name__ == "__main__":
    unittest.main()
