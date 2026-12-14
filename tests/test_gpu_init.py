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
