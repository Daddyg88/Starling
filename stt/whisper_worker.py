"""The listening worker: Whisper in a program of its own.

Starling starts this (python -m stt.whisper_worker) and talks to it through its stdin and stdout (stt/worker_protocol.py).
Why a separate program: a crash inside it (the cuDNN crash of 13 and 14 Dec) only ends the worker, Starling stays up and starts it
again; its own copy of the NVIDIA files can no longer collide with her voice's; and ending it gives all its card memory back at once.

Messages in:   load {model_size, cpu_threads, use_gpu}   transcribe {hint} + sound   ping   quit
Messages out:  {"ok": true, ...}  or  {"ok": false, "error": "..."}
Nothing but protocol may go to stdout, so anything a library prints is sent to stderr instead (Starling keeps that in logs/whisper_worker.log).
--fake runs a stand-in engine (used only by the tests)."""
import logging
import os
import sys

from stt import worker_protocol


class FakeEngine:
    """Stands in for Whisper in the tests: 'hears' the number of samples; the hint word 'crash' ends the program, 'hang' never answers."""
    on_gpu = False
    hint_words = None

    def __init__(self, head):
        self.use_gpu = bool(head.get("use_gpu"))
        if head.get("model_size") == "boom":
            raise RuntimeError("fake load failure")
        if self.use_gpu and os.environ.get("STARLING_FAKE_GPU_CRASH"):
            os._exit(3)
        self.on_gpu = self.use_gpu

    def transcribe(self, audio):
        hint = self.hint_words() if self.hint_words else ()
        if hint and hint[0] == "crash":
            os._exit(3)
        if hint and hint[0] == "slow" and self.on_gpu:
            import time
            time.sleep(1.5)                     # a busy card
        if hint and hint[0] == "hang":
            import time
            time.sleep(3600)
        return "heard %d samples%s" % (len(audio), (" hint " + str(hint[0])) if hint else "")


def real_engine(head):
    from stt.faster_whisper_stt import FasterWhisperSTT
    engine = FasterWhisperSTT(head.get("model_size") or "base.en", cpu_threads=int(head.get("cpu_threads") or 2), use_gpu=bool(head.get("use_gpu")))
    engine.load()
    return engine


def serve(inp, out, make_engine):
    """The message loop. Returns when told to quit or when Starling closes the pipe."""
    import numpy
    engine = None

    def reply(head):
        worker_protocol.write_message(out, head)

    while True:
        message = worker_protocol.read_message(inp)
        if message is None:
            return
        head, payload = message
        op = head.get("op")
        try:
            if op == "load":
                engine = make_engine(head)
                reply({"ok": True, "on_gpu": bool(getattr(engine, "on_gpu", False)), "pid": os.getpid()})
            elif op == "transcribe":
                if engine is None:
                    raise RuntimeError("not loaded yet")
                hint = head.get("hint")
                engine.hint_words = (lambda: tuple(hint)) if hint else None
                text = engine.transcribe(numpy.frombuffer(payload, dtype="float32"))
                reply({"ok": True, "text": text, "on_gpu": bool(getattr(engine, "on_gpu", False))})
            elif op == "ping":
                reply({"ok": True})
            elif op == "quit":
                reply({"ok": True})
                return
            else:
                reply({"ok": False, "error": "unknown message %r" % op})
        except Exception as error:
            logging.getLogger("starling.whisper_worker").exception("%s failed", op)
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
    serve(inp, out, FakeEngine if "--fake" in argv else real_engine)
    return 0


if __name__ == "__main__":
    sys.exit(main())
