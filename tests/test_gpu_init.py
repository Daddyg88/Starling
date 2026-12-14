import threading
import types
import unittest

from core import gpu_init


class LockTests(unittest.TestCase):
    def test_hold_gives_and_returns_the_lock(self):
        with gpu_init.hold() as got:
            self.assertTrue(got)
            self.assertFalse(gpu_init.LOCK.acquire(blocking=False))
        self.assertTrue(gpu_init.LOCK.acquire(blocking=False))
        gpu_init.LOCK.release()

    def test_a_waiter_gives_up_after_the_wait_and_carries_on(self):
        with gpu_init.hold():
            result = []
            thread = threading.Thread(target=lambda: result.append(gpu_init.hold(wait=0.05).__enter__()))
            thread.start()
            thread.join(2)
            self.assertEqual(result, [False])

    def test_the_voice_loads_inside_the_lock(self):
        from tts.kokoro_tts import KokoroTTS
        import inspect
        self.assertIn("gpu_init.hold()", inspect.getsource(KokoroTTS._load))

    def test_listening_warms_up_inside_the_lock(self):
        from stt import faster_whisper_stt as module
        seen = []

        class Model:
            def __init__(self, *args, **kwargs):
                seen.append(("made", gpu_init.LOCK.locked()))

            def transcribe(self, audio, **kwargs):
                seen.append(("warm", gpu_init.LOCK.locked()))
                return iter([]), None

        fake = types.ModuleType("faster_whisper")
        fake.WhisperModel = Model
        import sys
        saved = sys.modules.get("faster_whisper")
        sys.modules["faster_whisper"] = fake
        try:
            stt = module.FasterWhisperSTT("base.en", use_gpu=True, gpu_check=lambda: True)
            stt.load()
        finally:
            if saved is None:
                sys.modules.pop("faster_whisper", None)
            else:
                sys.modules["faster_whisper"] = saved
        self.assertEqual(seen, [("made", True), ("warm", True)])
        self.assertTrue(stt.on_gpu)

    def test_a_failing_warm_up_is_not_fatal(self):
        from stt import faster_whisper_stt as module
        stt = module.FasterWhisperSTT("base.en")
        stt._model = types.SimpleNamespace(transcribe=lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
        stt._warm_up()


if __name__ == "__main__":
    unittest.main()


class FolderTests(unittest.TestCase):
    def test_use_folder_puts_it_first_once(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as lib:
            env = {"PATH": os.pathsep.join(["/opt/a", lib, "/opt/b"])}
            added = []
            self.assertTrue(gpu_init.use_folder(lib, environ=env, add=lambda p: added.append(p) or object()))
            self.assertEqual(env["PATH"].split(os.pathsep), [lib, "/opt/a", "/opt/b"])
            self.assertEqual(added, [lib])

    def test_missing_folder_is_false_and_harmless(self):
        env = {"PATH": "x"}
        self.assertFalse(gpu_init.use_folder("/no/such/folder", environ=env))
        self.assertEqual(env["PATH"], "x")

    def test_cudnn_files_lists_dlls(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two:
            open(os.path.join(one, "cudnn64_9.dll"), "wb").write(b"x" * 2048)
            open(os.path.join(one, "other.dll"), "wb").write(b"x")
            open(os.path.join(two, "cudnn_graph64_9.dll"), "wb").write(b"x")
            found = gpu_init.cudnn_files(os.pathsep.join([one, two, one]))
            self.assertEqual(len(found), 2)
            self.assertIn("cudnn64_9.dll (2 KB)", found[0])

    def test_loaded_cudnn_never_raises(self):
        self.assertIsInstance(gpu_init.loaded_cudnn(), list)

    def test_activate_puts_the_folder_first(self):
        import inspect
        from tts import gpu_torch
        self.assertIn("gpu_init.use_folder", inspect.getsource(gpu_torch.activate))


class RetiredSettingTests(unittest.TestCase):
    def test_window_top_is_dropped_quietly(self):
        from core import settings
        result, problems = settings.check_settings({"streaming": {"window_top": True, "window_pin": False}}, settings.DEFAULTS)
        self.assertNotIn("window_top", result["streaming"])
        self.assertEqual(problems, [])
