"""The voice worker: her Kokoro voice in a program of its own.

Starling starts this (python -m tts.kokoro_worker) and talks to it through its stdin and stdout (stt/worker_protocol.py).
Why a separate program: the voice's NVIDIA files (torch's cuDNN) can never again collide with the listening ones, a crash
inside the voice only ends this program (Starling starts it again), and ending it gives its card memory back at once.

Messages in:   load {pack, reference, use_gpu, gpu_limit}   synth {text, voice, speed, kind}   ping   quit
Messages out:  load/ping/quit -> {"ok": true, ...} or {"ok": false, "error": "...", "fatal": true/false}
               synth -> any number of {"piece": true, "phonemes": "...", "pred_dur": [...]} + sound bytes (float32), then {"done": true, "ok": true}
Nothing but protocol may go to stdout; anything a library prints goes to stderr (Starling keeps it in logs/kokoro_worker.log).
--fake runs a stand-in engine (used only by the tests)."""
import logging
import os
import sys

from stt import worker_protocol


class SetupFailed(RuntimeError):
    """Not worth trying again (for example the voice recording is missing): the message is for the person."""


class FakeEngine:
    """Stands in for Kokoro in the tests: every sentence of the text ('.' splits them) comes back as a short sound.
    Text containing 'crash' ends the program, 'hang' never answers."""
    device = "cpu"

    def __init__(self, head):
        pack = str(head.get("pack", ""))
        if pack.endswith("boom"):
            raise RuntimeError("fake load failure")
        if pack.endswith("nosetup"):
            raise SetupFailed("fake: no recording to learn the voice from")
        self.use_gpu = bool(head.get("use_gpu"))
        if self.use_gpu and os.environ.get("STARLING_FAKE_GPU_CRASH"):
            os._exit(3)
        self.device = "cuda" if self.use_gpu else "cpu"

    def synth(self, text, voice, speed, kind):
        import numpy
        if "crash" in text:
            os._exit(3)
        if "hang" in text:
            import time
            time.sleep(3600)
        for part in [p.strip() for p in text.split(".") if p.strip()]:
            audio = numpy.full(len(part) * 10, 0.25 if voice else 0.1, dtype="float32")
            yield audio, "%s|%s|%s" % (part, voice or "cloned", kind), [0.1] * (len("%s|%s|%s" % (part, voice or "cloned", kind)) + 2)


class RealEngine:
    """The real thing: the same loading code Starling used inside herself (KokoroTTS._load), just running here."""

    def __init__(self, head):
        if not head.get("use_gpu", True):
            os.environ["CUDA_VISIBLE_DEVICES"] = "-1"           # torch has not been imported yet: it sees no card, so it uses the processor
        from tts import gpu_torch
        gpu_torch.join()                                         # the graphics-card torch (if she has one) and its cuDNN folder come first
        from core import gpu_limit
        gpu_limit.set_percent(head.get("gpu_limit", 100))
        from pathlib import Path
        from tts.kokoro_tts import KokoroTTS
        self.tts = KokoroTTS(Path(head["pack"]), Path(head["reference"]))
        self.tts._load()
        reason = self.tts.failed_reason
        if reason:
            if reason.startswith("Kokoro failed to load"):
                raise RuntimeError(reason)                       # may work next time
            raise SetupFailed(reason)
        device = getattr(getattr(self.tts.pipeline, "model", None), "device", None)
        self.device = str(device or "cpu")

    def synth(self, text, voice, speed, kind):
        from tts.kokoro_tts import BUILT_IN_VOICES, to_float32_array
        tts = self.tts
        tts._voice_name = voice if (voice in BUILT_IN_VOICES and voice != "melo_en_au") else ""
        for piece in tts._engine()(text, voice=tts._voice_arg(), speed=speed):
            audio = to_float32_array(piece)
            phonemes = getattr(piece, "phonemes", None)
            durations = getattr(getattr(piece, "output", None), "pred_dur", None)
            try:
                durations = [float(x) for x in durations] if durations is not None else None
            except Exception:
                durations = None
            yield audio, phonemes if isinstance(phonemes, str) else None, durations


def serve(inp, out, make_engine):
    """The message loop. Returns when told to quit or when Starling closes the pipe."""
    engine = None

    def reply(head, payload=b""):
        worker_protocol.write_message(out, head, payload)

    while True:
        message = worker_protocol.read_message(inp)
        if message is None:
            return
        head, _payload = message
        op = head.get("op")
        try:
            if op == "load":
                try:
                    engine = make_engine(head)
                except SetupFailed as error:
                    reply({"ok": False, "fatal": True, "error": str(error)})
                    continue
                reply({"ok": True, "device": str(getattr(engine, "device", "cpu")), "pid": os.getpid()})
            elif op == "synth":
                if engine is None:
                    raise RuntimeError("not loaded yet")
                try:
                    for audio, phonemes, durations in engine.synth(head.get("text", ""), head.get("voice", ""), float(head.get("speed", 1.0)), head.get("kind", "a")):
                        reply({"piece": True, "phonemes": phonemes, "pred_dur": durations}, audio.astype("float32").tobytes())
                except Exception as error:
                    logging.getLogger("starling.kokoro_worker").exception("synth failed")
                    reply({"done": True, "ok": False, "error": "%s: %s" % (type(error).__name__, error)})
                    continue
                reply({"done": True, "ok": True})
            elif op == "ping":
                reply({"ok": True})
            elif op == "quit":
                reply({"ok": True})
                return
            else:
                reply({"ok": False, "error": "unknown message %r" % op})
        except (BrokenPipeError, OSError):
            return                                               # Starling has gone: nothing left to do
        except Exception as error:
            logging.getLogger("starling.kokoro_worker").exception("%s failed", op)
            reply({"ok": False, "error": "%s: %s" % (type(error).__name__, error)})


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    inp = os.fdopen(os.dup(0), "rb")
    out = os.fdopen(os.dup(1), "wb")
    try:
        os.dup2(2, 1)                           # from now on a stray print goes to stderr, never into the protocol
    except OSError:
        pass
    sys.stdout = sys.stderr
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
    logging.getLogger("starling").setLevel(logging.INFO)
    serve(inp, out, FakeEngine if "--fake" in argv else RealEngine)
    return 0


if __name__ == "__main__":
    sys.exit(main())
