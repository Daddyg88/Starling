"""Starling's side of the listening worker (stt/whisper_worker.py): looks like the normal Faster-Whisper provider to the rest of her.

What it does for you:
  * starts the worker, sends it sound, gets the words back;
  * if the worker DIES (a crash) or HANGS, it quietly starts a new one and tries the sound again;
  * after 2 deaths the next worker runs on the processor instead of the graphics card;
  * if no worker can be started at all (3 tries), she listens inside herself the old way, so listening never just stops.
Windows ends the worker by itself if Starling ends or crashes (core/proc_job.py)."""
import atexit
import importlib.util
import os
import queue
import subprocess
import sys
import threading
import time

from core import paths, proc_job
from core.logger import get_logger
from stt import worker_protocol
from stt.base_stt import BaseSTT

log = get_logger("whisper_worker")

LOAD_SECONDS = 1200.0           # the first start may download a big model
CALL_SECONDS = 30.0             # one sentence should never take this long: the worker is then treated as hung
DEATHS_BEFORE_PROCESSOR = 2
SLOW_ON_CARD_SECONDS = 5.0      # on the card one sentence takes about 0.2 s; taking this long means the game is using the whole card: she moves to the processor
TRIES = 3                       # worker start-ups per load / per sentence before giving up on the worker


class WorkerGone(RuntimeError):
    """The worker ended, hung or could not answer. hung=True: it was alive but never answered."""
    hung = False


def worker_command(fake=False):
    exe = sys.executable
    if os.path.basename(exe).lower() == "pythonw.exe":
        sibling = os.path.join(os.path.dirname(exe), "python.exe")      # a console program with no window: stdin and stdout behave
        if os.path.exists(sibling):
            exe = sibling
    return [exe, "-u", "-m", "stt.whisper_worker"] + (["--fake"] if fake else [])


def _clean_env():
    env = dict(os.environ)
    try:
        from personality import llm_server
        env = llm_server.engine_env()          # same clean-up the chat engine gets (nothing pointing into Starling.exe's temporary folder)
    except Exception:
        log.debug("ignored error (line 51)", exc_info=True)
        pass
    env["PYTHONUTF8"] = "1"
    return env


class WhisperWorkerSTT(BaseSTT):
    name = "faster_whisper"
    label = "Faster-Whisper (offline)"

    def __init__(self, model_size="tiny.en", cpu_threads=2, use_gpu=False, fake=False, load_seconds=LOAD_SECONDS, call_seconds=CALL_SECONDS, slow_seconds=SLOW_ON_CARD_SECONDS):
        self.model_size = model_size or "tiny.en"
        self.cpu_threads = cpu_threads
        self.use_gpu = bool(use_gpu)
        self.fake = fake
        self.load_seconds, self.call_seconds = load_seconds, call_seconds
        self.slow_seconds = slow_seconds
        self.moved_for_speed = False          # True once the card was too busy to listen on and she moved to the processor
        self._restart_pending = False
        self.hint_words = None                # set by the app, like the in-process provider
        self.on_gpu = False
        self.deaths = 0
        self.inprocess = None                 # the old way, used only when no worker can be started
        self._process = None
        self._frames = None
        self._lock = threading.RLock()
        self._closed = False
        atexit.register(self.close)

    # ---- the provider interface ----
    def available(self):
        if self.fake or importlib.util.find_spec("faster_whisper") is not None:     # find_spec does not import it: Starling herself never loads Whisper's libraries
            return True, ""
        return False, "faster-whisper is not installed (run setup.bat again)"

    def load(self):
        with self._lock:
            if self.inprocess is not None or self._alive():
                return
            last = ""
            for attempt in range(TRIES):
                want_gpu = self.use_gpu
                try:
                    self._start(want_gpu)
                    return
                except WorkerGone as error:
                    last = str(error)
                    log.warning("The listening worker did not start (try %d of %d, %s): %s", attempt + 1, TRIES,
                                "graphics card" if want_gpu else "processor", error)
                    self._tail_of_worker_log()
                    self._stop_process()
                    if want_gpu and attempt >= 1:
                        self.use_gpu = False            # two failures with the card: the last try is on the processor
            log.warning("No listening worker could be started (%s): she listens inside herself, the old way.", last)
            self._go_inprocess()

    def transcribe(self, audio):
        import numpy
        data = numpy.asarray(audio, dtype="float32").tobytes()
        hint = None
        if self.hint_words is not None:
            try:
                hint = list(self.hint_words())
            except Exception:
                hint = None                           # the hint is a bonus: never let it stop her listening
        last = ""
        for _attempt in range(TRIES):
            with self._lock:
                if self._restart_pending:
                    self._restart_pending = False
                    self._stop_process()                 # the card was too busy last time: the next worker is a processor one
                if self.inprocess is None and not self._alive():
                    self.load()
                if self.inprocess is not None:
                    self.inprocess.hint_words = self.hint_words
                    return self.inprocess.transcribe(audio)
                try:
                    began = time.monotonic()
                    reply = self._call({"op": "transcribe", "hint": hint}, data, self.call_seconds)
                    if not reply.get("ok"):
                        raise RuntimeError(reply.get("error", "the listening worker said no"))
                    self.on_gpu = bool(reply.get("on_gpu"))
                    took = time.monotonic() - began
                    if self.on_gpu and took >= self.slow_seconds:
                        self._card_too_busy(took)
                    return reply.get("text", "")
                except WorkerGone as error:
                    last = str(error)
                    self.deaths += 1
                    log.warning("The listening worker stopped while listening (%s). Starting a new one (death number %d).", error, self.deaths)
                    self._tail_of_worker_log()
                    self._stop_process()
                    if self.deaths >= DEATHS_BEFORE_PROCESSOR or (getattr(error, "hung", False) and self.on_gpu):
                        self.use_gpu = False                # a hang on the card is a clear sign: the next worker uses the processor at once
        raise RuntimeError("The listening worker keeps stopping (%s)" % last)

    def _card_too_busy(self, took):
        """A game that uses the whole card (the galaxy map can) makes her listening wait in its queue: 7 to 10 seconds for a sentence that takes
        0.2 s normally (tester ZIP 15 Dec). The processor is slower on a quiet card but never stalls, so she moves there for the rest of this run."""
        self.use_gpu = False
        self.moved_for_speed = True
        self._restart_pending = True
        log.warning("Listening on the graphics card took %.1f s for one sentence (the game is probably using the whole card). "
                    "She listens on the processor from now on this run (the 'Gentle' switch does this for good).", took)

    def close(self):
        with self._lock:
            self._closed = True
            if self._alive():
                try:
                    worker_protocol.write_message(self._process.stdin, {"op": "quit"})
                    self._process.wait(timeout=2)
                except Exception:
                    log.debug("ignored error (line 163)", exc_info=True)
                    pass
            self._stop_process()

    # ---- the worker program ----
    def _alive(self):
        return self._process is not None and self._process.poll() is None

    def _log_path(self):
        return paths.LOGS_DIR / "whisper_worker.log"

    def _start(self, use_gpu):
        self._stop_process()
        paths.LOGS_DIR.mkdir(parents=True, exist_ok=True)
        errors = open(self._log_path(), "w", encoding="utf-8", errors="replace")       # the worker's own diary; started afresh each time
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        try:
            self._process = subprocess.Popen(worker_command(self.fake), cwd=str(paths.ROOT), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=errors, creationflags=flags, env=_clean_env())
        except OSError as error:
            errors.close()
            raise WorkerGone("could not start it: %s" % error)
        errors.close()                                                                   # the child has its own copy of the handle
        proc_job.tie_to_us(self._process.pid)
        self._frames = queue.Queue()
        threading.Thread(target=self._reader, args=(self._process.stdout, self._frames), name="whisper-worker-reader", daemon=True).start()
        log.info("Starting the listening worker (%s, %s)...", self.model_size, "graphics card" if use_gpu else "processor")
        reply = self._call({"op": "load", "model_size": self.model_size, "cpu_threads": self.cpu_threads, "use_gpu": bool(use_gpu)}, b"", self.load_seconds)
        if not reply.get("ok"):
            raise WorkerGone("it could not load the model: %s" % reply.get("error", "?"))
        self.on_gpu = bool(reply.get("on_gpu"))
        log.info("Listening worker ready (pid %s, %s).", reply.get("pid", "?"), "on the graphics card" if self.on_gpu else "on the processor")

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

    def _call(self, head, payload, timeout):
        if not self._alive():
            raise WorkerGone("it is not running")
        try:
            worker_protocol.write_message(self._process.stdin, head, payload)
        except (OSError, ValueError) as error:
            raise WorkerGone("could not talk to it: %s" % error)
        try:
            message = self._frames.get(timeout=timeout)
        except queue.Empty:
            gone = WorkerGone("no answer for %.0f s (hung)" % timeout)
            gone.hung = True
            raise gone
        if message is None:
            raise WorkerGone("it ended (exit code %s)" % self._process.poll())
        return message[0]

    def _stop_process(self):
        process, self._process = self._process, None
        if process is None:
            return
        if process.poll() is None:                 # end it FIRST: closing a pipe that the reader thread is still waiting on would block
            try:
                process.kill()
                process.wait(timeout=5)
            except Exception:
                log.debug("ignored error (line 232)", exc_info=True)
                pass
        for stream in (process.stdin, process.stdout):
            try:
                stream.close()
            except Exception:
                log.debug("ignored error (line 237)", exc_info=True)
                pass

    def _tail_of_worker_log(self):
        """The last lines the worker wrote before it stopped, into Starling's own log: that is where the reason is."""
        try:
            lines = [line for line in self._log_path().read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()][-12:]
            if lines:
                log.warning("The worker's last words: %s", " | ".join(line[:200] for line in lines))
        except OSError:
            pass

    def _go_inprocess(self):
        from stt.faster_whisper_stt import FasterWhisperSTT
        self.inprocess = FasterWhisperSTT(self.model_size, cpu_threads=self.cpu_threads, use_gpu=False)
        self.inprocess.hint_words = self.hint_words
        self.inprocess.load()
        self.on_gpu = False
