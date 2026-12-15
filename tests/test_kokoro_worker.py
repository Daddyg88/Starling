import io
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy

from core import paths
from stt import worker_protocol
from tts import kokoro_worker
from tts import kokoro_worker_client as client
from tts.kokoro_tts import KokoroTTS, piece_phonemes, to_float32_array


class ServeLoopTests(unittest.TestCase):
    def run_loop(self, *messages):
        inp = io.BytesIO(b"".join(worker_protocol.encode(h) for h in messages))
        out = io.BytesIO()
        kokoro_worker.serve(inp, out, kokoro_worker.FakeEngine)
        out.seek(0)
        replies = []
        while True:
            got = worker_protocol.read_message(out)
            if got is None:
                return replies
            replies.append(got)

    def test_load_synth_quit(self):
        replies = self.run_loop({"op": "load", "pack": "p.pt", "use_gpu": True}, {"op": "synth", "text": "Hello there. Second one.", "voice": "", "speed": 1.0, "kind": "a"},
                                {"op": "ping"}, {"op": "quit"}, {"op": "ping"})
        heads = [r[0] for r in replies]
        self.assertTrue(heads[0]["ok"])
        self.assertEqual(heads[0]["device"], "cuda")
        self.assertTrue(heads[1]["piece"] and heads[2]["piece"])           # one piece per sentence...
        self.assertEqual(len(replies[1][1]), len("Hello there") * 10 * 4)    # ...with its sound as raw float32
        self.assertEqual(heads[3], {"done": True, "ok": True})
        self.assertEqual(len(heads), 6)                                    # load, 2 pieces, done, ping, quit: nothing after quit

    def test_errors_become_replies_not_crashes(self):
        replies = [r[0] for r in self.run_loop({"op": "synth", "text": "x"}, {"op": "load", "pack": "boom"}, {"op": "load", "pack": "nosetup"}, {"op": "nonsense"}, {"op": "ping"})]
        self.assertFalse(replies[0]["ok"])
        self.assertIn("not loaded", replies[0]["error"])
        self.assertFalse(replies[1]["ok"])
        self.assertFalse(replies[1].get("fatal"))
        self.assertTrue(replies[2]["fatal"])                               # a missing recording is not worth retrying
        self.assertFalse(replies[3]["ok"])
        self.assertTrue(replies[4]["ok"])

    def test_the_voice_name_reaches_the_engine(self):
        replies = self.run_loop({"op": "load", "pack": "p.pt"}, {"op": "synth", "text": "Hi.", "voice": "bf_emma", "speed": 1.0, "kind": "b"})
        self.assertEqual(replies[1][0]["phonemes"], "Hi|bf_emma|b")


class PieceShapeTests(unittest.TestCase):
    def test_a_remote_piece_works_with_the_existing_helpers(self):
        from types import SimpleNamespace
        piece = SimpleNamespace(audio=numpy.ones(24000, dtype="float32"), phonemes="ab", output=SimpleNamespace(pred_dur=[1.0, 2.0, 3.0, 4.0]), tokens=None)
        self.assertEqual(to_float32_array(piece).size, 24000)
        items = piece_phonemes(piece, 1.0)
        self.assertEqual([c for c, _ in items], ["", "a", "b", ""])
        self.assertAlmostEqual(sum(s for _, s in items), 1.0)


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(paths, "LOGS_DIR", Path(self.tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def make(self, pack="p.pt", **kwargs):
        kwargs.setdefault("fake", True)
        tts = client.KokoroWorkerTTS(Path(self.tmp.name) / pack, Path("r.mp3"), cache_dir=Path(self.tmp.name) / "cache", **kwargs)
        self.addCleanup(tts.close)
        return tts

    def load(self, tts):
        tts._load()
        return tts

    def say(self, tts, text, voice=client.CLONED, kind="a"):
        return list(tts._synth(kind, text, voice, 1.0))

    def test_it_works_through_a_real_worker_program(self):
        tts = self.load(self.make(use_gpu=True))
        self.assertTrue(tts.ready.is_set())
        self.assertTrue(tts.on_gpu)
        self.assertEqual(tts.voice_pack, client.CLONED)
        pieces = self.say(tts, "One. Two.")
        self.assertEqual([p.audio.size for p in pieces], [30, 30])
        self.assertTrue(pieces[0].phonemes.startswith("One|cloned"))
        self.assertEqual(len(pieces[0].output.pred_dur), len(pieces[0].phonemes) + 2)

    def test_the_engine_is_chosen_by_voice(self):
        tts = self.load(self.make())
        tts._voice_name = ""
        self.assertIs(tts._engine(), tts.engines["a"])
        tts._voice_name = "bf_emma"
        self.assertIs(tts._engine(), tts.engines["b"])
        tts._voice_name = "af_heart"
        pieces = list(tts._engine()("Hi.", voice=tts._voice_arg(), speed=1.0))
        self.assertEqual(pieces[0].phonemes, "Hi|af_heart|a")

    def test_the_whole_speaking_path_makes_and_caches_sound(self):
        tts = self.load(self.make())
        self.assertTrue(tts.render("Hello commander.", 1.0))
        self.assertTrue(tts.is_cached("Hello commander.", 1.0))

    def test_starling_herself_does_not_load_torch_for_the_voice(self):
        before = "torch" in sys.modules
        tts = self.load(self.make())
        self.say(tts, "Hi.")
        self.assertEqual("torch" in sys.modules, before)

    def test_a_crash_loses_the_line_and_a_new_worker_takes_over(self):
        tts = self.load(self.make())
        first = tts._process.pid
        with self.assertRaises(RuntimeError):
            self.say(tts, "please crash")
        self.assertEqual(tts.deaths, 1)
        tts._loader.join(30)
        self.assertTrue(tts.ready.is_set())
        self.assertNotEqual(tts._process.pid, first)
        self.assertEqual(len(self.say(tts, "Back again.")), 1)

    def test_a_line_waits_for_the_new_worker_instead_of_failing_forever(self):
        tts = self.load(self.make())
        with self.assertRaises(RuntimeError):
            self.say(tts, "crash now")
        self.assertTrue(tts._wait_until_ready())                  # speak() waits for the new worker like it waits at start-up
        self.assertEqual(len(self.say(tts, "Fine.")), 1)

    def test_a_hang_on_the_card_means_the_processor_at_once(self):
        tts = self.load(self.make(use_gpu=True, frame_seconds=1.0))
        self.assertTrue(tts.on_gpu)
        started = time.time()
        with self.assertRaises(RuntimeError):
            self.say(tts, "hang")
        self.assertLess(time.time() - started, 15)
        self.assertFalse(tts.use_gpu)
        tts._loader.join(30)
        self.assertFalse(tts.on_gpu)
        self.assertEqual(len(self.say(tts, "Ok.")), 1)

    def test_two_crashes_with_the_card_then_the_processor(self):
        with mock.patch.dict(os.environ, {"STARLING_FAKE_GPU_CRASH": "1"}):
            tts = self.load(self.make(use_gpu=True))
        self.assertFalse(tts.use_gpu)
        self.assertFalse(tts.on_gpu)
        self.assertTrue(tts.ready.is_set())

    def test_a_missing_recording_is_reported_not_retried(self):
        tts = self.load(self.make(pack="nosetup"))
        self.assertFalse(tts.ready.is_set())
        self.assertIn("no recording", tts.failed_reason)
        self.assertEqual(tts.deaths, 0)
        self.assertFalse(tts.available()[0])

    def test_no_worker_at_all_falls_back_to_the_voice_inside_her(self):
        tts = self.make(pack="boom")
        with mock.patch.object(KokoroTTS, "_load", lambda self: (setattr(self, "ready_inside", True), setattr(self, "status_message", "ready"))):
            tts._load()
        self.assertTrue(tts.inprocess)
        self.assertTrue(tts.ready_inside)
        tts._voice_name = ""
        self.assertIsNone(tts._engine())                           # the old in-process engine slot (the real load would fill it)

    def test_cut_off_mid_sentence_leaves_the_worker_clean(self):
        tts = self.load(self.make())
        stream = tts._synth("a", "One. Two. Three.", client.CLONED, 1.0)
        next(stream)
        stream.close()                                             # she was interrupted: the rest of the sentence is thrown away
        self.assertEqual(tts.deaths, 0)
        self.assertEqual(len(self.say(tts, "Next.")), 1)

    def test_close_ends_the_worker(self):
        tts = self.load(self.make())
        process = tts._process
        tts.close()
        self.assertIsNotNone(process.poll())

    def test_the_command_uses_python_with_no_window(self):
        self.assertEqual(client.worker_command(fake=True)[1:], ["-u", "-m", "tts.kokoro_worker", "--fake"])
        with mock.patch.object(sys, "executable", "C:/x/pythonw.exe"), mock.patch("os.path.exists", return_value=True):
            self.assertTrue(client.worker_command()[0].lower().endswith("python.exe"))


class WiringTests(unittest.TestCase):
    class Settings(dict):
        def get(self, key, default=None):
            return dict.get(self, key, default)

    def test_the_setting_chooses_the_provider(self):
        from tts.providers import build_providers
        on = build_providers(self.Settings({"tts.worker": True}))["kokoro"]
        off = build_providers(self.Settings({"tts.worker": False}))["kokoro"]
        self.assertIsInstance(on, client.KokoroWorkerTTS)
        self.assertNotIsInstance(off, client.KokoroWorkerTTS)
        self.assertIsInstance(off, KokoroTTS)
        on.close()

    def test_the_setting_exists_and_defaults_on(self):
        from core import settings
        from ui import settings_model
        self.assertTrue(settings.DEFAULTS["tts"]["worker"])
        keys = [f.key for page in settings_model.build_pages() for f in page.fields]
        self.assertIn("tts.worker", keys)

    def test_join_does_not_count_a_start(self):
        from tts import gpu_torch
        with tempfile.TemporaryDirectory() as folder:
            self.assertFalse(gpu_torch.join(folder, []))

    def test_the_worker_log_is_in_the_zip(self):
        import zipfile
        from core import diagnostics
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            (tmp / "logs").mkdir()
            (tmp / "logs" / "kokoro_worker.log").write_text("voice worker said hello\n", encoding="utf-8")
            (tmp / "settings.json").write_text("{}", encoding="utf-8")
            out = diagnostics.make_bundle(tmp / "settings.json", tmp / "logs", tmp / "data", "9.9.9", tmp / "out")
            with zipfile.ZipFile(out) as bundle:
                self.assertIn("voice worker said hello", bundle.read("logs/kokoro_worker.log").decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
