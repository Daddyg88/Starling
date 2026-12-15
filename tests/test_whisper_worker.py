import io
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy

from core import paths
from stt import whisper_worker, worker_protocol
from stt import whisper_worker_client as client


class ProtocolTests(unittest.TestCase):
    def test_round_trip_with_sound(self):
        sound = numpy.arange(5, dtype="float32")
        pipe = io.BytesIO(worker_protocol.encode({"op": "transcribe", "hint": ["a", ["b"]]}, sound.tobytes()))
        head, payload = worker_protocol.read_message(pipe)
        self.assertEqual(head, {"op": "transcribe", "hint": ["a", ["b"]]})
        self.assertEqual(list(numpy.frombuffer(payload, dtype="float32")), [0, 1, 2, 3, 4])
        self.assertIsNone(worker_protocol.read_message(pipe))

    def test_sets_in_the_hint_are_sent_as_lists(self):
        head, _ = worker_protocol.read_message(io.BytesIO(worker_protocol.encode({"hint": ["x", {"only"}]})))
        self.assertEqual(head["hint"], ["x", ["only"]])

    def test_garbage_and_cut_off_messages(self):
        with self.assertRaises(ValueError):
            worker_protocol.read_message(io.BytesIO(b"\xff\xff\xff\xff" + b"x" * 10))
        self.assertIsNone(worker_protocol.read_message(io.BytesIO(worker_protocol.encode({"a": 1})[:6])))


class ServeLoopTests(unittest.TestCase):
    def run_loop(self, *messages):
        inp = io.BytesIO(b"".join(worker_protocol.encode(h, p) for h, p in messages))
        out = io.BytesIO()
        whisper_worker.serve(inp, out, whisper_worker.FakeEngine)
        out.seek(0)
        replies = []
        while True:
            got = worker_protocol.read_message(out)
            if got is None:
                return replies
            replies.append(got[0])

    def test_load_transcribe_quit(self):
        sound = numpy.zeros(160, dtype="float32").tobytes()
        replies = self.run_loop(({"op": "load", "use_gpu": True}, b""), ({"op": "transcribe"}, sound), ({"op": "ping"}, b""), ({"op": "quit"}, b""),
                                ({"op": "ping"}, b""))
        self.assertEqual([r["ok"] for r in replies], [True, True, True, True])        # nothing is answered after quit
        self.assertTrue(replies[0]["on_gpu"])
        self.assertEqual(replies[1]["text"], "heard 160 samples")

    def test_errors_become_replies_not_crashes(self):
        replies = self.run_loop(({"op": "transcribe"}, b""), ({"op": "load", "model_size": "boom"}, b""), ({"op": "nonsense"}, b""), ({"op": "ping"}, b""))
        self.assertFalse(replies[0]["ok"])
        self.assertIn("not loaded", replies[0]["error"])
        self.assertFalse(replies[1]["ok"])
        self.assertIn("fake load failure", replies[1]["error"])
        self.assertFalse(replies[2]["ok"])
        self.assertTrue(replies[3]["ok"])

    def test_the_hint_reaches_the_engine(self):
        sound = numpy.zeros(8, dtype="float32").tobytes()
        replies = self.run_loop(({"op": "load"}, b""), ({"op": "transcribe", "hint": ["Starling", [], []]}, sound))
        self.assertEqual(replies[1]["text"], "heard 8 samples hint Starling")


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(paths, "LOGS_DIR", Path(self.tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        self.made = []

    def make(self, **kwargs):
        kwargs.setdefault("fake", True)
        stt = client.WhisperWorkerSTT("base.en", **kwargs)
        self.made.append(stt)
        self.addCleanup(stt.close)
        return stt

    def sound(self, n=320):
        return numpy.zeros(n, dtype="float32")

    def test_it_works_through_a_real_worker_program(self):
        stt = self.make(use_gpu=True)
        stt.load()
        self.assertTrue(stt.on_gpu)
        self.assertEqual(stt.transcribe(self.sound(320)), "heard 320 samples")
        stt.hint_words = lambda: ("Starling", ["phrase"], {"Ben"})
        self.assertEqual(stt.transcribe(self.sound(10)), "heard 10 samples hint Starling")
        self.assertTrue(stt._alive())

    def test_it_is_not_loaded_into_starling_herself(self):
        before = "faster_whisper" in sys.modules or "ctranslate2" in sys.modules
        stt = self.make(fake=False)
        stt.available()
        after = "faster_whisper" in sys.modules or "ctranslate2" in sys.modules
        self.assertEqual(before, after)                           # asking whether it is installed must not load Whisper's libraries here

    def test_a_crash_is_survived_by_starting_a_new_worker(self):
        stt = self.make()
        stt.load()
        first = stt._process.pid
        stt.hint_words = lambda: ("crash",)
        with self.assertRaises(RuntimeError):                    # the hint 'crash' kills EVERY worker: after 3 tries she gives up on this sound...
            stt.transcribe(self.sound())
        self.assertGreaterEqual(stt.deaths, 3)
        stt.hint_words = None
        self.assertEqual(stt.transcribe(self.sound(7)), "heard 7 samples")      # ...but the next sound works again with a fresh worker
        self.assertNotEqual(stt._process.pid, first)

    def test_a_hang_on_the_card_means_the_processor_at_once(self):
        stt = self.make(use_gpu=True, call_seconds=1.0)
        stt.load()
        self.assertTrue(stt.on_gpu)
        stt.hint_words = lambda: ("hang",)
        with self.assertRaises(RuntimeError):
            stt.transcribe(self.sound())
        self.assertFalse(stt.use_gpu)
        stt.hint_words = None
        self.assertEqual(stt.transcribe(self.sound(3)), "heard 3 samples")
        self.assertFalse(stt.on_gpu)

    def test_a_card_too_busy_to_listen_moves_her_to_the_processor(self):
        stt = self.make(use_gpu=True, slow_seconds=1.0)
        stt.load()
        self.assertTrue(stt.on_gpu)
        stt.hint_words = lambda: ("slow",)
        with self.assertLogs("starling.whisper_worker", "WARNING"):
            self.assertEqual(stt.transcribe(self.sound(6)), "heard 6 samples hint slow")      # this sentence is still answered
        self.assertTrue(stt.moved_for_speed)
        self.assertFalse(stt.use_gpu)
        first = stt._process.pid
        self.assertEqual(stt.transcribe(self.sound(7)), "heard 7 samples hint slow")          # the next one is heard by a processor worker, quickly
        self.assertFalse(stt.on_gpu)
        self.assertNotEqual(stt._process.pid, first)
        self.assertEqual(stt.deaths, 0)

    def test_a_quiet_card_is_left_alone(self):
        stt = self.make(use_gpu=True, slow_seconds=1.0)
        stt.load()
        stt.transcribe(self.sound(3))
        self.assertTrue(stt.on_gpu)
        self.assertFalse(stt.moved_for_speed)

    def test_a_hung_worker_is_replaced(self):
        stt = self.make(call_seconds=1.0)
        stt.load()
        stt.hint_words = lambda: ("hang",)
        started = time.time()
        with self.assertRaises(RuntimeError):
            stt.transcribe(self.sound())
        self.assertLess(time.time() - started, 15)
        self.assertGreaterEqual(stt.deaths, 1)

    def test_two_crashes_with_the_card_then_the_processor(self):
        with mock.patch.dict(os.environ, {"STARLING_FAKE_GPU_CRASH": "1"}):
            stt = self.make(use_gpu=True)
            stt.load()
        self.assertFalse(stt.use_gpu)
        self.assertFalse(stt.on_gpu)
        self.assertTrue(stt._alive())
        self.assertEqual(stt.transcribe(self.sound(4)), "heard 4 samples")

    def test_no_worker_at_all_falls_back_to_listening_inside_her(self):
        stt = client.WhisperWorkerSTT("boom", fake=True)         # the fake engine refuses this model every time
        self.addCleanup(stt.close)
        recorded = []

        class Inside:
            hint_words = None

            def transcribe(self, audio):
                return "inside %d" % len(audio)
        with mock.patch.object(client.WhisperWorkerSTT, "_go_inprocess", lambda self: (recorded.append(1), setattr(self, "inprocess", Inside()))):
            stt.load()
            self.assertEqual(recorded, [1])
            self.assertEqual(stt.transcribe(self.sound(5)), "inside 5")

    def test_close_ends_the_worker(self):
        stt = self.make()
        stt.load()
        process = stt._process
        stt.close()
        self.assertIsNotNone(process.poll())

    def test_the_command_uses_python_with_no_window(self):
        command = client.worker_command(fake=True)
        self.assertEqual(command[1:], ["-u", "-m", "stt.whisper_worker", "--fake"])
        with mock.patch.object(sys, "executable", "C:/x/pythonw.exe"), mock.patch("os.path.exists", return_value=True):
            self.assertTrue(client.worker_command()[0].lower().endswith("python.exe"))


class WiringTests(unittest.TestCase):
    class Settings(dict):
        def get(self, key, default=None):
            return dict.get(self, key, default)

    def test_the_setting_chooses_the_provider(self):
        from stt.faster_whisper_stt import FasterWhisperSTT
        from stt.providers import build_stt_providers
        on = build_stt_providers(self.Settings({"stt.worker": True}))["faster_whisper"]
        off = build_stt_providers(self.Settings({"stt.worker": False}))["faster_whisper"]
        self.assertIsInstance(on, client.WhisperWorkerSTT)
        self.assertIsInstance(off, FasterWhisperSTT)
        on.close()

    def test_the_setting_exists_and_defaults_on(self):
        from core import settings
        from ui import settings_model
        self.assertTrue(settings.DEFAULTS["stt"]["worker"])
        keys = [f.key for page in settings_model.build_pages() for f in page.fields]
        self.assertIn("stt.worker", keys)



class DiagnosticsTests(unittest.TestCase):
    def test_the_worker_log_is_in_the_zip(self):
        import zipfile
        from core import diagnostics
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            (tmp / "logs").mkdir()
            (tmp / "logs" / "whisper_worker.log").write_text("worker said hello\n", encoding="utf-8")
            (tmp / "settings.json").write_text("{}", encoding="utf-8")
            out = diagnostics.make_bundle(tmp / "settings.json", tmp / "logs", tmp / "data", "9.9.9", tmp / "out")
            with zipfile.ZipFile(out) as bundle:
                self.assertIn("worker said hello", bundle.read("logs/whisper_worker.log").decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
