"""Starling's side of the voice worker (tts/kokoro_worker.py): looks like the normal Kokoro voice to the rest of her.

Everything about HOW she speaks (sentences, the sound cache, beats, lip-sync, playing on your speakers) stays in KokoroTTS. Only the
step "turn this sentence into sound" is sent to the worker program, which owns torch and the voice model.
What it does for you:
  * starts the worker and waits for the voice to be ready (about the same time as before);
  * if the worker DIES or HANGS, the line being said is lost, a new worker is started by itself and she can speak again when it is ready;
  * after 2 deaths the next worker uses the processor instead of the graphics card;
  * if no worker can be started at all (3 tries), her voice runs inside herself, the old way, so she never goes silent for good.
Windows ends the worker by itself if Starling ends or crashes (core/proc_job.py)."""
import atexit
import os
import queue
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

from core import gpu_limit, paths, proc_job
from core.logger import get_logger
from stt import worker_protocol
from stt.whisper_worker_client import WorkerGone, _clean_env
from tts.kokoro_tts import KokoroTTS

log = get_logger("kokoro_worker")

LOAD_SECONDS = 1200.0           # the first start may download the voice model
FRAME_SECONDS = 45.0            # one piece of one sentence should never take this long: the worker is then treated as hung
DRAIN_SECONDS = 15.0            # after she is cut off mid-sentence, how long the worker gets to finish that sentence
DEATHS_BEFORE_PROCESSOR = 2
TRIES = 3
CLONED = "@cloned"              # stands for "her tuned voice file": the worker holds the real thing


class FatalSetup(RuntimeError):
    """The worker said trying again will not help (for example the voice recording is missing)."""


def worker_command(fake=False):
    exe = sys.executable
    if os.path.basename(exe).lower() == "pythonw.exe":
        sibling = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.exists(sibling):
            exe = sibling
    return [exe, "-u", "-m", "tts.kokoro_worker"] + (["--fake"] if fake else [])


class RemoteEngine:
    """Stands in for Kokoro's KPipeline: engine(text, voice=..., speed=...) gives back pieces of sound one at a time."""

    def __init__(self, client, kind):
        self.client, self.kind = client, kind

    def __call__(self, text, voice=None, speed=1.0):
        return self.client._synth(self.kind, text, voice, speed)


class KokoroWorkerTTS(KokoroTTS):
    def __init__(self, pack_path, reference_mp3, cache_dir=None, use_gpu=True, fake=False, load_seconds=LOAD_SECONDS, frame_seconds=FRAME_SECONDS, **kwargs):
        super().__init__(pack_path, reference_mp3, cache_dir=cache_dir, **kwargs)
        self.use_gpu = bool(use_gpu)
        self.fake = fake
        self.load_seconds, self.frame_seconds = load_seconds, frame_seconds
        self.on_gpu = False
        self.deaths = 0
        self.inprocess = False                  # the old way, used only when no worker can be started
        self.engines = {"a": RemoteEngine(self, "a"), "b": RemoteEngine(self, "b")}
        self._process = None
        self._frames = None
        self._proc_lock = threading.RLock()     # starting / stopping the program
        self._call_lock = threading.Lock()      # one sentence at a time through the pipe
        self._reloading = False
        self._closed = False
        atexit.register(self.close)

    # ---- how KokoroTTS finds its engine ----
    def _engine(self):
        if self.inprocess or self._voice_name == "melo_en_au":
            return super()._engine()
        return self.engines["b" if self._voice_name[:2] in ("bf", "bm") else "a"]

    def _ensure_voice_file(self):
        if self.fake:
            return
        super()._ensure_voice_file()

    # ---- loading ----
    def _load(self):
        self._load_started = time.monotonic()
        last = ""
        for attempt in range(TRIES):
            if self._closed:
                return
            want_gpu = self.use_gpu
            try:
                self._start(want_gpu)
                self.voice_pack = CLONED
                self.status_message = "ready"
                self.ready.set()
                log.info("Her voice is ready in its own program (%.0f s).", time.monotonic() - self._load_started)
                return
            except FatalSetup as error:
                self._stop_process()
                self._fail(str(error))
                return
            except WorkerGone as error:
                last = str(error)
                log.warning("The voice worker did not start (try %d of %d, %s): %s", attempt + 1, TRIES, "graphics card" if want_gpu else "processor", error)
                self._tail_of_worker_log()
                self._stop_process()
                if want_gpu and attempt >= 1:
                    self.use_gpu = False
        log.warning("No voice worker could be started (%s): her voice runs inside herself, the old way.", last)
        self.inprocess = True
        self.pipeline = None
        KokoroTTS._load(self)

    def _reload(self):
        with self._proc_lock:
            if self._reloading or self._closed or self.inprocess:
                return
            self._reloading = True

        def run():
            try:
                self._load()
            finally:
                self._reloading = False

        self._loader = threading.Thread(target=run, name="kokoro-reload", daemon=True)
        self._loader.start()

    # ---- the program ----
    def _alive(self):
        return self._process is not None and self._process.poll() is None

    def _log_path(self):
        return paths.LOGS_DIR / "kokoro_worker.log"

    def _start(self, use_gpu):
        with self._proc_lock:
            self._stop_process()
            paths.LOGS_DIR.mkdir(parents=True, exist_ok=True)
            errors = open(self._log_path(), "w", encoding="utf-8", errors="replace")
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
            env = _clean_env()
            try:
                self._process = subprocess.Popen(worker_command(self.fake), cwd=str(paths.ROOT), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                 stderr=errors, creationflags=flags, env=env)
            except OSError as error:
                errors.close()
                raise WorkerGone("could not start it: %s" % error)
            errors.close()
            proc_job.tie_to_us(self._process.pid)
            self._frames = queue.Queue()
            threading.Thread(target=self._reader, args=(self._process.stdout, self._frames), name="kokoro-worker-reader", daemon=True).start()
        log.info("Starting the voice worker (%s)...", "graphics card" if use_gpu else "processor")
        self.status_message = "loading"
        head = {"op": "load", "pack": str(self.pack_path), "reference": str(self.reference_mp3), "use_gpu": bool(use_gpu), "gpu_limit": gpu_limit.percent()}
        message = self._ask(head, self.load_seconds)
        reply = message[0]
        if not reply.get("ok"):
            if reply.get("fatal"):
                raise FatalSetup(reply.get("error", "the voice could not be set up"))
            raise WorkerGone("it could not load the voice: %s" % reply.get("error", "?"))
        device = str(reply.get("device", ""))
        self.on_gpu = "cuda" in device
        log.info("Voice worker started (pid %s, %s).", reply.get("pid", "?"), "on the graphics card" if self.on_gpu else "on the processor")

    @staticmethod
    def _reader(stream, frames):
        try:
            while True:
                message = worker_protocol.read_message(stream)
                frames.put(message)
                if message is None:
                    return
        except Exception:
            frames.put(None)

    def _send(self, head):
        if not self._alive():
            raise WorkerGone("it is not running")
        try:
            worker_protocol.write_message(self._process.stdin, head)
        except (OSError, ValueError) as error:
            raise WorkerGone("could not talk to it: %s" % error)

    def _next(self, timeout):
        try:
            message = self._frames.get(timeout=timeout)
        except queue.Empty:
            gone = WorkerGone("no answer for %.0f s (hung)" % timeout)
            gone.hung = True
            raise gone
        if message is None:
            raise WorkerGone("it ended (exit code %s)" % (self._process.poll() if self._process else "?"))
        return message

    def _ask(self, head, timeout):
        self._send(head)
        return self._next(timeout)

    # ---- making sound ----
    def _synth(self, kind, text, voice, speed):
        name = "" if voice in (None, "", CLONED) else str(voice)
        with self._call_lock:
            if not self._alive() or not self.ready.is_set():
                raise RuntimeError("her voice program is not ready (it is being started again)")
            finished = False
            try:
                self._send({"op": "synth", "text": text, "voice": name, "speed": float(speed), "kind": kind})
                while True:
                    head, payload = self._next(self.frame_seconds)
                    if head.get("done"):
                        finished = True
                        if not head.get("ok", True):
                            raise RuntimeError("the voice program could not make that sentence: %s" % head.get("error", "?"))
                        return
                    import numpy
                    audio = numpy.frombuffer(payload, dtype="float32").copy()
                    yield SimpleNamespace(audio=audio, phonemes=head.get("phonemes"), output=SimpleNamespace(pred_dur=head.get("pred_dur")), tokens=None)
            except WorkerGone as error:
                finished = True
                self._died(error)
                raise RuntimeError("her voice program stopped (%s)" % error)
            finally:
                if not finished:
                    self._drain()

    def _drain(self):
        """She was cut off in the middle of a sentence: let the worker finish that sentence and throw it away, so the next one starts clean."""
        try:
            while True:
                head, _payload = self._next(DRAIN_SECONDS)
                if head.get("done"):
                    return
        except WorkerGone as error:
            self._died(error)

    def _died(self, error):
        self.deaths += 1
        log.warning("The voice worker stopped (%s). Starting a new one (death number %d).", error, self.deaths)
        self._tail_of_worker_log()
        if self.deaths >= DEATHS_BEFORE_PROCESSOR or (getattr(error, "hung", False) and self.on_gpu):
            self.use_gpu = False
        self._stop_process()
        self.ready.clear()
        self.status_message = "restarting her voice"
        self._reload()

    def close(self):
        with self._proc_lock:
            self._closed = True
            if self._alive():
                try:
                    worker_protocol.write_message(self._process.stdin, {"op": "quit"})
                    self._process.wait(timeout=2)
                except Exception:
                    log.debug("ignored error (line 260)", exc_info=True)
                    pass
            self._stop_process()

    def _stop_process(self):
        with self._proc_lock:
            process, self._process = self._process, None
        if process is None:
            return
        if process.poll() is None:                 # end it FIRST: closing a pipe the reader thread is waiting on would block
            try:
                process.kill()
                process.wait(timeout=5)
            except Exception:
                log.debug("ignored error (line 273)", exc_info=True)
                pass
        for stream in (process.stdin, process.stdout):
            try:
                stream.close()
            except Exception:
                log.debug("ignored error (line 278)", exc_info=True)
                pass

    def _tail_of_worker_log(self):
        try:
            lines = [line for line in self._log_path().read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()][-12:]
            if lines:
                log.warning("The worker's last words: %s", " | ".join(line[:200] for line in lines))
        except OSError:
            pass
