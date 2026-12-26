"""Writes down how busy the graphics card is, so "my GPU was maxed while I was away" can be explained from a log instead of guessed at.

Every 30 seconds it asks nvidia-smi (the NVIDIA driver's own tool, already used by the voice installer) for the card's busy percent
and memory. Every 10 minutes it writes ONE line: the average and the peak, the memory, and how much listening work she did on the
card in that time. If the card stays above 90% for three readings in a row it writes one extra line (at most one per 10 minutes).
Nothing leaves the PC; the lines only go into starling.log (and so into a diagnostics ZIP if you make one).
No NVIDIA card or no nvidia-smi: it quietly stops. The cost is one tiny program run twice a minute."""
import csv
import io
import re
import subprocess
import threading
import time

from core.logger import get_logger

log = get_logger("gpu_watch")

SAMPLE_EVERY = 30.0          # seconds between readings
REPORT_FIRST = 120.0         # the first summary comes early (2 minutes) so a quick look at the log already shows something
REPORT_EVERY = 600.0         # seconds between the later summary lines
BUSY_PERCENT = 90            # "busy" means at least this much...
BUSY_READINGS = 3            # ...for this many readings in a row
MODULES_AFTER = 90.0         # seconds after start: by then listening and her voice have both used the card
BUSY_REPEAT = 600.0          # one busy line per this many seconds, no more
QUERY = ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"]
# Windows keeps its own memory count for every program on the card (the same numbers Task Manager shows on its GPU tab). nvidia-smi often
# says "N/A" for them, these counters do not. 'typeperf' and 'tasklist' are part of Windows; each is run once per summary line.
PROCESS_QUERY = ["typeperf", r"\GPU Process Memory(*)\Dedicated Usage", "-sc", "1"]
ENGINE_QUERY = ["typeperf", r"\GPU Engine(*)\Utilization Percentage", "-sc", "2"]      # two samples: the first of a "percent" counter is always 0
MAX_PLAUSIBLE_MB = 100000     # Windows sometimes reports nonsense (one program showed 2,300,000 MB): anything above this is left out
TASKS_QUERY = ["tasklist", "/fo", "csv", "/nh"]
HERS = ("python.exe", "pythonw.exe", "llama-server.exe")      # her window, voice, listening and chat programs
APPS_QUERY = ["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader,nounits"]


def parse(text):
    """(busy percent, memory used MB, memory total MB) of the first card, or None when the text is not what we expect."""
    try:
        line = (text or "").strip().splitlines()[0]
        busy, used, total = (int(float(part.strip())) for part in line.split(",")[:3])
        return busy, used, total
    except Exception:
        return None


def parse_apps(text):
    """{program name: memory MB} from nvidia-smi's per-program list (0.96.283). Programs with the same name are added together. Windows often reports
    '[N/A]' for the memory of a program, and then that program is left out, so an empty answer means 'the driver would not say', not 'nothing uses the card'."""
    totals = {}
    for line in (text or "").strip().splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 3:
            continue
        try:
            mb = int(float(parts[-1]))
        except ValueError:
            continue
        name = parts[1].replace("\\", "/").rsplit("/", 1)[-1] or "?"
        totals[name] = totals.get(name, 0) + mb
    return totals


def apps_text(totals):
    """'EliteDangerous64.exe 4100 MB, python.exe 1900 MB' (biggest first), or a plain note when the driver gave nothing."""
    if not totals:
        return "the driver does not say which programs use the card"
    return ", ".join("%s %d MB" % (name, mb) for name, mb in sorted(totals.items(), key=lambda kv: -kv[1])[:6])


def parse_process_counters(text):
    """{pid: MB} from 'typeperf' output (one line of counter names, one line of numbers in bytes). A program that uses the card through
    more than one engine is added together. Anything unexpected gives {} (so 'Windows would not say')."""
    try:
        rows = [row for row in csv.reader(io.StringIO(text or "")) if len(row) > 2]
        names, values = rows[0], rows[1]
    except Exception:
        return {}
    totals = {}
    for name, value in zip(names[1:], values[1:]):
        found = re.search(r"pid_(\d+)_", name)
        if not found:
            continue
        try:
            mb = int(float(value) / (1024 * 1024))
        except ValueError:
            continue
        pid = int(found.group(1))
        totals[pid] = totals.get(pid, 0) + mb
    return totals


def parse_engine_counters(text):
    """{pid: busy percent} from the second sample of the 'GPU Engine' counters. A program has one counter per engine (3D, compute, copy, video...);
    like Task Manager we show its busiest kind. Anything unexpected gives {}."""
    try:
        rows = [row for row in csv.reader(io.StringIO(text or "")) if len(row) > 2]
        names, values = rows[0], rows[-1]
        if len(rows) < 3:
            return {}                                    # only one sample: it would read 0
    except Exception:
        return {}
    kinds = {}
    for name, value in zip(names[1:], values[1:]):
        found = re.search(r"pid_(\d+)_.*?engtype_([A-Za-z0-9]+)", name)
        if not found:
            continue
        try:
            percent = float(value)
        except ValueError:
            continue
        key = (int(found.group(1)), found.group(2).lower())
        kinds[key] = kinds.get(key, 0.0) + percent
    busiest = {}
    for (pid, _kind), percent in kinds.items():
        busiest[pid] = max(busiest.get(pid, 0.0), percent)
    return {pid: int(round(min(percent, 100.0))) for pid, percent in busiest.items()}


def engine_text(engines, names):
    """'EliteDangerous64.exe 97%, dwm.exe 3%; her programs together 0%' (programs under 3% left out of the list), or '' when Windows gave nothing."""
    if not engines:
        return ""
    pieces = []
    hers = 0
    for pid, percent in sorted(engines.items(), key=lambda kv: -kv[1]):
        name = names.get(pid, "pid %d" % pid)
        if name.lower() in HERS:
            hers += percent
        if percent >= 3 and len(pieces) < 6:
            pieces.append("%s %d%%" % (name, percent))
    return "%s; her programs together %d%%" % (", ".join(pieces) if pieces else "nothing over 3%", min(hers, 100))


def parse_tasks(text):
    """{pid: program name} from 'tasklist /fo csv /nh'."""
    names = {}
    for row in csv.reader(io.StringIO(text or "")):
        if len(row) > 1 and row[1].strip().isdigit():
            names[int(row[1])] = row[0].strip()
    return names


def process_text(counters, names):
    """'EliteDangerous64.exe 4100 MB, pythonw.exe 800 MB, python.exe 500 MB, python.exe 400 MB; her programs together 1700 MB', biggest
    first, or '' when Windows gave nothing. Small users (under 50 MB) are left out of the list but not out of the total."""
    if not counters:
        return ""
    pieces = []
    hers = 0
    for pid, mb in sorted(counters.items(), key=lambda kv: -kv[1]):
        if mb > MAX_PLAUSIBLE_MB:
            continue
        name = names.get(pid, "pid %d" % pid)
        if name.lower() in HERS:
            hers += mb
        if mb >= 50 and len(pieces) < 8:
            pieces.append("%s %d MB" % (name, mb))
    text = ", ".join(pieces) if pieces else "nothing over 50 MB"
    return "%s; her programs (python/pythonw/llama) together %d MB" % (text, hers)


def _run(command):
    return subprocess.run(command, capture_output=True, text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


class GpuWatch:
    def __init__(self, listener_provider=lambda: None, run=None, clock=time.monotonic):
        self.listener_provider = listener_provider
        self.run = run or _run
        self.clock = clock
        self.readings = []                       # busy percents since the last summary line
        self.last = None                         # the newest (busy, used, total)
        self.apps = {}                           # memory per program at the last summary line (0.96.283)
        self.on_reading = []                     # functions called as f(memory used MB, memory total MB) for every reading (the memory guardian)
        self._streak = 0
        self._busy_said = -BUSY_REPEAT
        self._reported = False
        self._period_start = clock()
        self._mark = self._listening()           # (sounds, seconds) at the start of the period
        self._stop = threading.Event()
        self._thread = None

    # ---- what she herself did on the card ----
    def _listening(self):
        listener = self.listener_provider()
        return (int(getattr(listener, "transcribed", 0)), float(getattr(listener, "transcribe_seconds", 0.0)))

    def _work_text(self):
        sounds, seconds = self._listening()
        before_sounds, before_seconds = self._mark
        return "her listening model worked on %d sounds (%.1f s of work)" % (max(0, sounds - before_sounds), max(0.0, seconds - before_seconds))

    # ---- one reading ----
    def read(self):
        try:
            done = self.run(QUERY)
            if getattr(done, "returncode", 1) != 0:
                return None
            return parse(getattr(done, "stdout", ""))
        except Exception:
            return None

    def read_apps(self):
        """Memory per program right now ({} when the driver will not say). Asked only when a summary line is written, not every 30 seconds."""
        try:
            done = self.run(APPS_QUERY)
            if getattr(done, "returncode", 1) != 0:
                return {}
            return parse_apps(getattr(done, "stdout", ""))
        except Exception:
            return {}

    def read_processes(self):
        """Windows' own per-program memory on the card, as text ('' when it cannot say)."""
        try:
            counters = self.run(PROCESS_QUERY)
            if getattr(counters, "returncode", 1) != 0:
                return ""
            numbers = parse_process_counters(getattr(counters, "stdout", ""))
            if not numbers:
                return ""
            tasks = self.run(TASKS_QUERY)
            names = parse_tasks(getattr(tasks, "stdout", "")) if getattr(tasks, "returncode", 1) == 0 else {}
            return process_text(numbers, names)
        except Exception:
            return ""

    def read_engines(self):
        """How busy each program keeps the card right now, as text ('' when Windows cannot say). Takes about a second."""
        try:
            done = self.run(ENGINE_QUERY)
            if getattr(done, "returncode", 1) != 0:
                return ""
            engines = parse_engine_counters(getattr(done, "stdout", ""))
            if not engines:
                return ""
            tasks = self.run(TASKS_QUERY)
            names = parse_tasks(getattr(tasks, "stdout", "")) if getattr(tasks, "returncode", 1) == 0 else {}
            return engine_text(engines, names)
        except Exception:
            return ""

    def log_processes(self, why):
        text = self.read_processes()
        if text:
            log.info("Graphics card memory by program (Windows counters, %s): %s.", why, text)
        busy = self.read_engines()
        if busy:
            log.info("Graphics card BUSY by program (Windows counters, %s): %s.", why, busy)

    def step(self):
        """One reading plus any line that is due. Returns False when there is no NVIDIA card to read (the thread then stops)."""
        reading = self.read()
        if reading is None:
            return False
        self.last = reading
        for listener in list(self.on_reading):
            try:
                listener(reading[1], reading[2])
            except Exception:
                log.debug("A graphics-card listener failed", exc_info=True)
        busy = reading[0]
        self.readings.append(busy)
        now = self.clock()
        self._streak = self._streak + 1 if busy >= BUSY_PERCENT else 0
        if self._streak >= BUSY_READINGS and now - self._busy_said >= BUSY_REPEAT:
            self._busy_said = now
            log.info("The graphics card has been at %d%% or more for about %.0f s (now %d%%, memory %d of %d MB). In the last period %s.",
                     BUSY_PERCENT, SAMPLE_EVERY * BUSY_READINGS, busy, reading[1], reading[2], self._work_text())
            self.log_processes("while busy")
        if now - self._period_start >= (REPORT_EVERY if self._reported else REPORT_FIRST):
            self.report()
        return True

    def report(self):
        now = self.clock()
        self._reported = True
        if self.readings and self.last is not None:
            average = sum(self.readings) / len(self.readings)
            log.info("Graphics card, last %.0f min: busy %.0f%% on average, peak %d%%, memory %d of %d MB; %s.",
                     max(1.0, now - self._period_start) / 60.0, average, max(self.readings), self.last[1], self.last[2], self._work_text())
            self.apps = self.read_apps()
            log.info("Graphics card memory by program: %s.", apps_text(self.apps))
            self.log_processes("summary")
        self.readings = []
        self._period_start = now
        self._mark = self._listening()

    # ---- which cuDNN files are about (a mismatch between two copies is what 'cudnnGetLibConfig, error 127' means) ----
    def log_cudnn_files(self):
        try:
            from core import gpu_init
            found = gpu_init.cudnn_files()
            log.info("cuDNN files on the search path: %s", "; ".join(found) if found else "none")
        except Exception:
            log.debug("ignored error (line 116)", exc_info=True)
            pass

    def log_cudnn_loaded(self):
        try:
            from core import gpu_init
            loaded = gpu_init.loaded_cudnn()
            log.info("cuDNN files in use by her now: %s", "; ".join(loaded) if loaded else "none")
        except Exception:
            log.debug("ignored error (line 124)", exc_info=True)
            pass

    # ---- the thread ----
    def start(self):
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name="gpu-watch", daemon=True)
        self._thread.start()

    def _loop(self):
        try:
            self.log_cudnn_files()
            if not self.step():
                return                           # no NVIDIA card (or no nvidia-smi): nothing to watch
            if self._stop.wait(MODULES_AFTER):
                return
            self.log_cudnn_loaded()
            while not self._stop.wait(SAMPLE_EVERY):
                self.step()
        except Exception:
            log.exception("The graphics-card log failed; it is switched off for this session")

    def stop(self):
        self._stop.set()
