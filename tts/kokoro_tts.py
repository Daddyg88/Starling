"""
KokoroTTS: STARLING's local, offline, cloned voice. This REPLACES the Windows "Hazel" voice.

How it works, in plain words:
  * At boot a background thread loads the Kokoro voice engine and your cloned voice
    (custom_covas.pt). The game and the journal reader are not held up.
  * When she needs to say some text, Kokoro turns it into sound (float32 numbers at
    24000 Hz) one sentence at a time. A helper thread makes the sound while the speech
    thread plays the finished pieces, so she starts talking after the FIRST sentence.
  * The sound goes to your default Windows speakers using the 'sounddevice' library.
  * Priorities, cooldowns and "cut her off for a critical warning" are handled by
    the SpeechManager exactly as before - this class only has to speak and stop().
"""

import hashlib
import importlib
import os
import re
import queue
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

from core import gpu_init
from core.logger import get_logger
from tts.base_tts import BaseTTS
from tts import kokoro_voice_setup, pronounce

log = get_logger("kokoro")

SPACY_MODEL = "en_core_web_sm"      # the small English word-and-grammar helper the voice engine needs (about 13 MB)
SPACY_REPAIR_SECONDS = 600


def looks_like_spacy_damage(error):
    """True when the voice engine failed inside spaCy's model files (a tester's copy was damaged: 'int' object has no attribute 'items')."""
    if isinstance(error, ImportError):
        return False
    try:
        text = "".join(traceback.format_exception(type(error), error, error.__traceback__)).lower()
    except Exception:
        return False
    return "spacy" in text and ("from_disk" in text or SPACY_MODEL in text)


BLOCKED_RETRIES = 12              # antivirus often scans a new library file the first time it is used and holds it (ESET LiveGuard: a few minutes)
BLOCKED_WAIT_SECONDS = 20.0
BLOCKED_HINT = (" | Windows is refusing to load one of the voice engine's files. Usually your antivirus (ESET LiveGuard, Windows Security, Controlled folder access...) is holding it while it checks "
                "a new file, which can take a few minutes. Add the whole Starling folder as an exclusion, restart Starling, or run setup.bat again. "
                "If it still fails, send the diagnostics zip.")


def looks_like_blocked_file(error):
    """True for 'DLL load failed ... Access is denied': Windows or an antivirus refused a library file (a tester's fresh install)."""
    text = str(error).lower()
    return "access is denied" in text and ("dll" in text or "load failed" in text)


def repair_spacy_model(run=subprocess.run, python=None):
    """Throw the damaged spaCy model away and download it again (needs the internet, about 13 MB). Returns True when it worked."""
    python = python or sys.executable
    try:
        run([python, "-m", "pip", "uninstall", "-y", SPACY_MODEL], timeout=SPACY_REPAIR_SECONDS, capture_output=True, check=False)
        done = run([python, "-m", "spacy", "download", SPACY_MODEL], timeout=SPACY_REPAIR_SECONDS, capture_output=True, check=False)
        importlib.invalidate_caches()           # the new model was installed while we run: Python and spaCy must be told to look again (a tester's retry failed without this)
        return getattr(done, "returncode", 1) == 0
    except Exception:
        log.exception("Could not repair the voice engine's language helper")
        return False

SAMPLE_RATE = 24000
BLOCK_SECONDS = 0.1          # play in 100 ms pieces so stop() reacts quickly
QUEUE_PIECES = 8             # how much finished sound may wait (keeps memory tiny)
LONG_PART = 90                  # a part longer than this many letters is made one sentence at a time
PAUSE_MARK = "||"            # in a line: "Four.||Three." means 'one beat between these'
BEAT_SECONDS = 0.95          # each part STARTS about this long after the previous one (just under 1 s)
MIN_GAP_SECONDS = 0.15
MAX_CACHED_CHARS = 200       # longer texts are not cached
CACHE_FORMAT = ""              # a non-empty text here makes every saved sound be made again. Leave it empty: the cache is worth hours of CPU time
SLOW_START_SECONDS = 1.0       # a line that takes longer than this to start is logged as slow
DEFAULT_WAIT_FOR_READY = 45  # seconds a line will wait for the engine to finish loading


def split_sentences(part):
    """['One. Two. Three.'] -> ['One.', 'Two. Three.'] for long text, so the voice can start after the first sentence.
    Short parts are left whole, and a very short sentence is joined to the next one."""
    if len(part) <= LONG_PART:
        return [part]
    pieces = [p.strip() for p in re.split(r"(?<=[.!?])\s+", part) if p.strip()]
    merged = []
    for piece in pieces:
        if merged and len(merged[-1]) < 25:
            merged[-1] += " " + piece
        else:
            merged.append(piece)
    return merged or [part]


_openers_seen = None


def known_openers():
    """The little first words she sometimes puts in front of a line ('Well.', 'Again.', 'Another one.'): voicepacks/default/openers.json.
    They are cached on their own and never joined to the line after them, so 'Well.' + a prepared line is two cache hits, not a new sentence."""
    global _openers_seen
    if _openers_seen is None:
        found = set()
        try:
            import json
            from core import paths
            with open(paths.VOICEPACKS_DIR / "default" / "openers.json", encoding="utf-8") as handle:
                for pool in json.load(handle).values():
                    if isinstance(pool, list):
                        found.update(str(item).strip() for item in pool)
        except Exception:
            log.debug("ignored error (line 118)", exc_info=True)
            pass
        _openers_seen = frozenset(item for item in found if item)
    return _openers_seen


def sentences_of(part, shortest=14):
    """'Neutron star reached. Supercharge, then head for Foo, 4 jumps.' -> ['Neutron star reached.', 'Supercharge, then head for Foo, 4 jumps.']
    Each sentence is cached on its own, so the fixed sentence of a line with a changing name or number plays at once.
    A very short sentence is joined to the next one so the voice does not sound chopped up, except a known opener ('Well.', 'Again.')."""
    pieces = [p.strip() for p in re.split(r"(?<=[.!?])\s+", part) if p.strip()]
    merged = []
    for piece in pieces:
        if merged and len(merged[-1]) < shortest and merged[-1] not in known_openers():
            merged[-1] += " " + piece
        else:
            merged.append(piece)
    return merged or [part]


def speed_from_rate(rate):
    """settings 'tts.rate' runs -10..10; Kokoro speed is a multiplier (1.0 = normal)."""
    try:
        rate = int(rate)
    except (TypeError, ValueError):
        rate = 0
    return max(0.6, min(1.6, 1.0 + rate * 0.05))


def trim_silence(audio, threshold=0.02, keep_seconds=0.03):
    """The same sound without the quiet bit at the start and at the end (a spoken word like "Four." comes with up to a second of silence around it,
    which made a countdown run slow and start late). Keeps a few milliseconds so nothing is cut off. Never returns an empty sound."""
    import numpy as np
    loud = np.flatnonzero(np.abs(audio) > threshold)
    if loud.size == 0:
        return audio
    keep = int(keep_seconds * SAMPLE_RATE)
    return audio[max(0, int(loud[0]) - keep):min(audio.size, int(loud[-1]) + 1 + keep)]


def piece_phonemes(piece, seconds):
    """What Kokoro says about the sounds of one piece it made: [(phoneme letter, seconds), ...] adding up to `seconds`, or None when it
    did not hand the timing over (or the numbers do not fit the letters)."""
    try:
        letters = getattr(piece, "phonemes", None)
        durations = getattr(getattr(piece, "output", None), "pred_dur", None)
        if not letters or durations is None or seconds <= 0:
            return None
        values = [float(x) for x in durations]
        if len(values) != len(letters) + 2:
            return None
        total = sum(values)
        if total <= 0:
            return None
        scale = seconds / total
        items = [("", values[0] * scale)]
        items.extend((char, value * scale) for char, value in zip(letters, values[1:-1]))
        items.append(("", values[-1] * scale))
        return items
    except Exception:
        return None


def loudness_slices(chunk, slices=4):
    """How loud each quarter of this 100 ms piece is (0 to 1), so the hologram's mouth can open and close with the real sound."""
    import numpy as np
    if chunk.size < slices:
        return [0.0] * slices
    out = []
    for part in np.array_split(chunk.astype(np.float32), slices):
        out.append(float(np.sqrt(np.mean(part * part))) if part.size else 0.0)
    return out


def to_float32_array(piece):
    """Kokoro gives us a Result object, a tuple, a torch tensor or a numpy array. Make it numpy float32."""
    import numpy as np
    audio = getattr(piece, "audio", piece)
    if isinstance(audio, (tuple, list)) and len(audio) == 3:
        audio = audio[2]
    if audio is None:
        return np.zeros(0, dtype=np.float32)
    if hasattr(audio, "detach"):
        audio = audio.detach().cpu().numpy()
    return np.asarray(audio, dtype=np.float32).reshape(-1)


# Free built-in Kokoro voices (American "a" and British "b" English). "" means Starling's own cloned voice.
# Kokoro has no Australian voice; these are all it offers in English.
BUILT_IN_VOICES = {
    "af_heart": "Heart", "af_bella": "Bella", "af_nicole": "Nicole", "af_sarah": "Sarah",
    "af_sky": "Sky", "af_nova": "Nova", "af_river": "River", "af_jessica": "Jessica",
    "af_kore": "Kore", "af_aoede": "Aoede", "af_alloy": "Alloy",
    "am_adam": "Adam", "am_michael": "Michael", "am_echo": "Echo", "am_eric": "Eric",
    "am_liam": "Liam", "am_onyx": "Onyx", "am_puck": "Puck", "am_fenrir": "Fenrir", "am_santa": "Santa",
    "bf_alice": "Alice", "bf_emma": "Emma", "bf_isabella": "Isabella", "bf_lily": "Lily",
    "bm_daniel": "Daniel", "bm_fable": "Fable", "bm_george": "George", "bm_lewis": "Lewis",
    "melo_en_au": "Australian (MeloTTS, optional extra)",       # tts/melo_voice.py: needs MeloTTS installed, else she uses her normal voice
}


class KokoroTTS(BaseTTS):
    name = "kokoro"
    label = "Starling cloned voice (Kokoro, offline)"

    def __init__(self, pack_path, reference_mp3, pipeline_factory=None, torch_load=None,
                 sound_module=None, setup_function=None, wait_for_ready=DEFAULT_WAIT_FOR_READY,
                 cache_dir=None, spacy_repair=None, sleep=None):
        self.pack_path = Path(pack_path)
        self._synth_lock = threading.Lock()                 # one sentence is made at a time, even when one is being prepared ahead while another plays
        self._sleep = sleep or time.sleep
        self._spacy_repair = spacy_repair or repair_spacy_model
        self.reference_mp3 = Path(reference_mp3)
        # The four "plug-in points" below exist so tests can use fakes instead of the real libraries.
        self._pipeline_factory = pipeline_factory
        self._torch_load = torch_load
        self._sound_module = sound_module
        self._setup_function = setup_function or kokoro_voice_setup.ensure_custom_voice
        self.wait_for_ready = wait_for_ready
        # Finished sentences are remembered on disk so a repeated line plays INSTANTLY.
        self.cache_dir = Path(cache_dir) if cache_dir else None

        self.pipeline = None
        self._british = None              # the engine for the British voices (made the first time one is used)
        self.voice_pack = None
        self.last_start_delay = 0.0
        self.ready = threading.Event()
        self.failed_reason = ""
        self.status_message = "not started"
        self._loader = None
        self._load_started = None
        self._stop_flag = threading.Event()
        self._voice_name = ""     # "" = cloned voice; otherwise a built-in voice such as "af_heart"

    def _voice_arg(self):
        """What to hand the engine as `voice=`: the cloned tensor or a built-in voice name."""
        return self.voice_pack if not self._voice_name else self._voice_name

    def _engine(self):
        """The American engine, or (for bf_/bm_ voices) the British one, so British words are pronounced the British way.
        The Australian voice (melo_en_au) is MeloTTS, which needs to be installed (tts/melo_voice.py)."""
        if self._voice_name == "melo_en_au":
            if getattr(self, "_melo", None) is None:
                from tts import melo_voice
                if self._pipeline_factory is None and not melo_voice.is_installed():
                    raise RuntimeError("MeloTTS is not installed (see tts/melo_voice.py), so the Australian voice cannot be used")
                self._melo = melo_voice.MeloEngine(getattr(self, "_melo_factory", None))
            return self._melo
        if self._voice_name[:2] in ("bf", "bm") and self._pipeline_factory is None:
            if self._british is None:
                import warnings
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    from kokoro import KPipeline
                    self._british = KPipeline(lang_code="b", repo_id="hexgrad/Kokoro-82M")
            return self._british
        return self.pipeline

    def _melo_usable(self):
        from tts import melo_voice
        if self._pipeline_factory is not None and getattr(self, "_melo_factory", None) is None:
            return False if not melo_voice.is_installed() else True
        if getattr(self, "_melo_factory", None) is not None or melo_voice.is_installed():
            return True
        if not getattr(self, "_melo_warned", False):
            self._melo_warned = True
            log.warning("The Australian voice needs MeloTTS, which is not installed (see tts/melo_voice.py). Using her normal voice.")
        return False

    def _choose_voice(self, name):
        name = (name or "").strip()
        self._voice_name = name if name in BUILT_IN_VOICES else ""

    # ------------------------------------------------------------------
    # Loading (background thread, started at boot)
    # ------------------------------------------------------------------
    def start_loading(self):
        """Begin tuning (if needed) and loading in the background. Safe to call twice."""
        if self._loader is not None:
            return
        self.status_message = "loading"
        self._loader = threading.Thread(target=self._load, name="kokoro-load", daemon=True)
        self._loader.start()

    def wait_until_loaded(self, timeout=None):
        """Block until loading has finished (success or failure). Returns True if she can speak."""
        if self._loader is None:
            self.start_loading()
        self._loader.join(timeout)
        return self.ready.is_set()

    def loading_seconds(self):
        """How long the voice has been loading (0 once it is ready or if it never started)."""
        if self._load_started is None or self.ready.is_set() or self.failed_reason:
            return 0.0
        return max(0.0, time.monotonic() - self._load_started)

    @staticmethod
    def model_is_downloaded():
        """True when the voice model files are already on this computer (Hugging Face cache)."""
        try:
            home = os.environ.get("HF_HOME") or str(Path.home() / ".cache" / "huggingface")
            hub = os.environ.get("HF_HUB_CACHE") or str(Path(home) / "hub")
            snapshots = Path(hub) / "models--hexgrad--Kokoro-82M" / "snapshots"
            return any((folder / "config.json").is_file() for folder in snapshots.iterdir())
        except (OSError, ValueError):
            return False

    @staticmethod
    def voice_is_downloaded(name):
        """True when the built-in voice's own small file (voices/<name>.pt, about half a megabyte) is already on this computer."""
        try:
            home = os.environ.get("HF_HOME") or str(Path.home() / ".cache" / "huggingface")
            hub = os.environ.get("HF_HUB_CACHE") or str(Path(home) / "hub")
            snapshots = Path(hub) / "models--hexgrad--Kokoro-82M" / "snapshots"
            return any((folder / "voices" / ("%s.pt" % name)).is_file() for folder in snapshots.iterdir())
        except (OSError, ValueError):
            return False

    @staticmethod
    def download_voice_file(name):
        """Fetches one built-in voice's file from Hugging Face, once. Starling switches the Hugging Face 'offline' flag on in itself when the
        cloned voice is ready (so it never waits on the internet), and that flag also stops this first download: that is why a voice picked in
        the settings stayed her cloned voice (Bella, tester ZIP 15 Nov 2026). The flag is lifted for this one download and put back."""
        import huggingface_hub
        from huggingface_hub import constants
        saved_env = os.environ.pop("HF_HUB_OFFLINE", None)
        saved_flag = getattr(constants, "HF_HUB_OFFLINE", None)
        try:
            if saved_flag is not None:
                constants.HF_HUB_OFFLINE = False
            huggingface_hub.hf_hub_download(repo_id="hexgrad/Kokoro-82M", filename="voices/%s.pt" % name)
        finally:
            if saved_env is not None:
                os.environ["HF_HUB_OFFLINE"] = saved_env
            if saved_flag is not None:
                constants.HF_HUB_OFFLINE = saved_flag

    def _ensure_voice_file(self):
        """Before a built-in voice is used for the first time, make sure its file is here, fetching it when it is not. Said once per voice."""
        name = self._voice_name
        if not name or name == "melo_en_au":
            return
        if self._pipeline_factory is not None and getattr(self, "_voice_downloader", None) is None:
            return                                                  # (tests with a fake engine have no real voice files)
        checked = self.__dict__.setdefault("_voice_checked", set())
        if name in checked:
            return
        is_here = getattr(self, "_voice_here", None) or self.voice_is_downloaded
        if is_here(name):
            checked.add(name)
            return
        fetch = getattr(self, "_voice_downloader", None) or self.download_voice_file
        log.info("The voice %s is not on this computer yet: downloading it once (it is small).", name)
        try:
            fetch(name)
            checked.add(name)
            log.info("The voice %s is downloaded.", name)
        except Exception as error:
            checked.add(name)                                       # do not try again on every sentence; she uses the cloned voice meanwhile
            log.warning("The voice %s could not be downloaded (%s: the internet is needed once). Using the cloned voice.", name, type(error).__name__)

    def _load(self):
        self._load_started = time.monotonic()
        try:
            # 1. One-time voice tuning. Skipped instantly if custom_covas.pt exists.
            ok, message = self._setup_function(self.pack_path, self.reference_mp3)
            log.info(message)
            if not ok:
                self._fail(message)
                return

            # 2. Load the voice engine. With the cloned voice and the model already downloaded, do not ask the internet
            # whether it has changed (that check is slow on a bad connection and is pointless once everything is here).
            if (self._pipeline_factory is None and not self._voice_name and self.model_is_downloaded()
                    and not os.environ.get("HF_HUB_OFFLINE")):
                os.environ["HF_HUB_OFFLINE"] = "1"
                log.info("Voice model is already on this computer: not checking the internet for it.")
            factory = self._pipeline_factory or self._default_pipeline_factory
            with gpu_init.hold():      # steps 2 to 4 wake the card's cuDNN code; listening must not do that at the same moment (core/gpu_init.py)
                step = time.monotonic()
                self.pipeline = self._build_pipeline(factory)
                engine_seconds = time.monotonic() - step

                # 3. Load the cloned voice tensor.
                loader = self._torch_load or self._default_torch_load
                step = time.monotonic()
                self.voice_pack = loader(str(self.pack_path))
                tensor_seconds = time.monotonic() - step

                # 4. Warm up: the very first sentence is slow, so do a silent one now.
                step_warm = time.monotonic()
                try:
                    for _ in self.pipeline("Ready.", voice=self.voice_pack, speed=1.0):
                        pass
                except Exception:
                    log.warning("Warm-up sentence failed (not fatal)", exc_info=True)

            self.status_message = "ready"
            self.ready.set()
            log.info("Kokoro voice ready (%.0f s: engine %.0f s, voice file %.1f s, first sentence %.0f s).",
                     time.monotonic() - self._load_started, engine_seconds, tensor_seconds, time.monotonic() - step_warm)
        except Exception as error:
            log.exception("Kokoro failed to load")
            self._fail("Kokoro failed to load: %s%s" % (error, BLOCKED_HINT if looks_like_blocked_file(error) else ""))

    def _build_pipeline(self, factory):
        """Make the voice engine. If it fails because its language helper (spaCy model) is damaged, repair that once and try again."""
        for attempt in range(BLOCKED_RETRIES + 1):
            try:
                return self._build_pipeline_once(factory)
            except Exception as error:
                if not looks_like_blocked_file(error) or attempt >= BLOCKED_RETRIES:
                    raise
                log.warning("Windows refused a voice engine file (%s). Antivirus is probably scanning it. Waiting %.0f s and trying again (%d of %d).%s",
                            error, BLOCKED_WAIT_SECONDS, attempt + 1, BLOCKED_RETRIES, BLOCKED_HINT if attempt == 0 else "")
                self.status_message = "waiting for Windows to release a file"
                self._sleep(BLOCKED_WAIT_SECONDS)

    def _build_pipeline_once(self, factory):
        try:
            return factory()
        except Exception as error:
            if not looks_like_spacy_damage(error):
                raise
            log.warning("The voice engine's language helper (%s) is damaged (%s). Downloading it again; this needs the internet.", SPACY_MODEL, error)
            self.status_message = "repairing the language helper"
            if not self._spacy_repair():
                raise
            log.info("The language helper was reinstalled. Starting the voice engine again.")
            return factory()

    def _fail(self, reason):
        self.failed_reason = reason
        self.status_message = "failed"

    @staticmethod
    def _default_pipeline_factory():
        import warnings
        with warnings.catch_warnings():
            # torch and huggingface print harmless "deprecated" warnings; hide them.
            warnings.simplefilter("ignore")
            from kokoro import KPipeline
            try:
                import torch as _torch
                from core import gpu_limit
                note = gpu_limit.cap_torch_memory(_torch)         # keeps her voice from taking more than the limit's share of the card's memory
                if note:
                    log.info("%s", note)
            except Exception:
                log.debug("ignored error (line 467)", exc_info=True)
                pass
            pipeline = KPipeline(lang_code="a", repo_id="hexgrad/Kokoro-82M")
            try:
                import torch
                device = getattr(getattr(pipeline, "model", None), "device", None)
                log.info("Voice engine is running on: %s (torch %s, graphics card usable: %s). On a graphics card her sentences are made about "
                         "ten times faster than on the processor. With an NVIDIA card: Voice page > 'Run her voice on the graphics card'",
                         device or "unknown", torch.__version__, "yes" if torch.cuda.is_available() else "no")
                from tts import gpu_torch
                gpu_torch.voice_ok()            # the graphics-card library (if any) got her voice running: forget the failed-start count
            except Exception:
                log.debug("ignored error (line 478)", exc_info=True)
                pass
            return pipeline

    @staticmethod
    def _default_torch_load(path):
        import torch
        return torch.load(path, weights_only=True)

    # ------------------------------------------------------------------
    # BaseTTS interface
    # ------------------------------------------------------------------
    def available(self):
        if self.ready.is_set():
            return True, ""
        if self.failed_reason:
            return False, self.failed_reason
        if self._loader is not None:
            return True, ""        # still loading: lines will wait a short while for it
        return False, "voice not started"

    def list_voices(self):
        return ["custom_covas (cloned)"] + sorted(BUILT_IN_VOICES)

    def speak(self, text, voice, audio_path=None):
        """Say `text`. Returns True if it was spoken (or deliberately cut off)."""
        if not text or not text.replace(PAUSE_MARK, "").strip():
            return False
        try:
            if not self._wait_until_ready():
                return False
            sound = self._get_sound_module()
            if sound is None:
                return False
            self._choose_voice(getattr(voice, "voice", ""))
            if self._voice_name == "melo_en_au" and not self._melo_usable():
                self._voice_name = ""                       # MeloTTS is not installed: her normal voice (said once in the log)
            self._ensure_voice_file()
            done = self._synthesise_and_play(text, voice, sound)
            if not done and self._voice_name and not self._stop_flag.is_set():
                # A built-in voice could not be made (for example no internet for its first download).
                log.warning("Voice %s failed; using the cloned voice instead", self._voice_name)
                self._voice_name = ""
                done = self._synthesise_and_play(text, voice, sound)
            return done
        except Exception:
            log.exception("Kokoro speech problem")
            return False
        finally:
            self._stop_flag.clear()

    def stop(self):
        self._stop_flag.set()

    # ------------------------------------------------------------------
    # The sound cache (so a line only has to be made once)
    # ------------------------------------------------------------------
    def _pack_stamp(self):
        """Identifies the voice file by its CONTENT, so an update that merely copies the file (new date) does not
        throw away every saved line. A really re-tuned voice has different content, so it still makes a new cache.
        The file is only re-read when its size or date changes."""
        try:
            stat = self.pack_path.stat()
        except OSError:
            return "nopack"                     # not made yet: do not remember this
        seen = (stat.st_mtime_ns, stat.st_size)
        cached = getattr(self, "_stamp", None)
        if cached and cached[0] == seen:
            return cached[1]
        try:
            digest = hashlib.sha1()
            with open(self.pack_path, "rb") as handle:
                for block in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(block)
        except OSError:
            return "nopack"
        self._stamp = (seen, digest.hexdigest()[:16])
        return self._stamp[1]

    def cache_signature(self):
        """Changes whenever a saved line would no longer fit this voice (re-tuned voice file or a different built-in voice)."""
        return "%s|%s" % (self._pack_stamp(), self._voice_name)

    def _cache_file(self, text, speed):
        if self.cache_dir is None or len(text) > MAX_CACHED_CHARS:
            return None
        stamp = self._pack_stamp()
        key = hashlib.sha1(("%s|%.2f|%s|%s" % (text, speed, stamp, self._voice_name) + ("|" + CACHE_FORMAT if CACHE_FORMAT else "")).encode("utf-8")).hexdigest()[:24]
        return self.cache_dir / (key + ".npy")

    def _cache_load(self, text, speed):
        import numpy as np
        path = self._cache_file(text, speed)
        if path is None or not path.is_file():
            return None
        try:
            return np.load(path).astype(np.float32) / 32767.0
        except (OSError, ValueError):
            return None

    def _cache_load_phonemes(self, text, speed):
        path = self._cache_file(text, speed)
        if path is None:
            return None
        try:
            import json
            data = json.loads(path.with_suffix(".ph.json").read_text(encoding="utf-8"))
            return [(str(c), float(s)) for c, s in data]
        except (OSError, ValueError, TypeError):
            return None

    def _cache_save(self, text, speed, audio, phonemes=None):
        import numpy as np
        path = self._cache_file(text, speed)
        if path is None or audio.size == 0:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_name(path.name + ".tmp")
            with open(temp, "wb") as handle:
                np.save(handle, (np.clip(audio, -1.0, 1.0) * 32767.0).astype(np.int16))
            temp.replace(path)
            if phonemes:
                import json
                path.with_suffix(".ph.json").write_text(json.dumps([[c, round(s, 4)] for c, s in phonemes]), encoding="utf-8")
        except OSError:
            log.warning("Could not save to the voice cache", exc_info=True)

    def _units(self, text):
        """What is kept in the cache for this text: the text itself, or (when it is too long to keep whole) its sentences."""
        if len(text) <= MAX_CACHED_CHARS:
            return [text]
        units = []
        for sentence in sentences_of(text):
            units.extend(split_sentences(sentence) if len(sentence) > LONG_PART else [sentence])
        return units

    def is_cached(self, text, speed=1.0):
        """True if this exact sentence is already made (so it will play instantly). A very long text counts as made when
        every one of its sentences is."""
        if self.cache_dir is None:
            return False
        text = pronounce.prepare(text, self._voice_name)
        for unit in self._units(text):
            path = self._cache_file(unit, speed)
            if path is not None and not path.is_file():              # (a piece that can never be kept is not worth making again and again)
                return False
        return True

    def prefetch(self, text, voice):
        """Make the sound for a line that is waiting its turn, so it can start the moment the one before it ends (it is only cached, not played).
        Uses the same speed the line will be said at."""
        speed = min(2.0, speed_from_rate(voice.rate) * float(getattr(self, "speed_boost", 1.0) or 1.0))
        return self.render(text, speed)

    def render(self, text, speed=1.0):
        """Make the sound for `text` WITHOUT playing it (and cache it). Returns True on success."""
        text = pronounce.prepare(text, self._voice_name)
        parts = [part.strip() for part in text.split(PAUSE_MARK) if part.strip()]
        if len(parts) != 1:
            return bool(parts) and all([self.render(part, speed) for part in parts])
        text = parts[0]
        units = self._units(text)
        if len(units) != 1 or units[0] != text:
            return all([self.render(unit, speed) for unit in units])          # too long to keep whole: keep it sentence by sentence
        if not self._wait_until_ready():
            return False
        if self._cache_load(text, speed) is not None:
            return True
        import numpy as np
        with self._synth_lock:
            if self._cache_load(text, speed) is not None:
                return True
            pieces = [to_float32_array(p) for p in self._engine()(text, voice=self._voice_arg(), speed=speed)]
        pieces = [p for p in pieces if p.size]
        if not pieces:
            return False
        self._cache_save(text, speed, np.concatenate(pieces))
        return True

    def _note_start_delay(self, seconds, first_part, info=None):
        """How long she took to START talking. When it is slow, the log says WHY: the first sentence was not in the voice cache (so it had to
        be made, after waiting for the voice engine if it was busy), or it was in the cache and something else (a busy computer) was slow."""
        self.last_start_delay = seconds
        if seconds >= SLOW_START_SECONDS:
            info = info or {}
            first = info.get("first")
            if first == "made":
                why = "made on the spot: waited %.1f s for the voice engine, then %.1f s to make the first sentence" % (
                    info.get("lock_wait", 0.0), info.get("first_made") or 0.0)
                hint = " Say 'prepare her voice' or run run_build_voice_cache.bat."
            elif first == "cache":
                why = "the first sentence came from the voice cache, so the delay was something else: %.1f s to open the sound device, the rest a busy computer" % info.get("stream_open", 0.0)
                hint = ""
            else:
                why = "not known"
                hint = ""
            log.info("Slow start: %.1f s before she began %r (%s).%s", seconds, first_part[:60], why, hint)
        else:
            log.debug("She started after %.2f s", seconds)

    # ------------------------------------------------------------------
    # Inside speak()
    # ------------------------------------------------------------------
    def _wait_until_ready(self):
        deadline = time.monotonic() + self.wait_for_ready
        while not self.ready.is_set():
            if self.failed_reason or self._stop_flag.is_set() or self._loader is None:
                return False
            if time.monotonic() > deadline:
                log.warning("The voice engine was not ready in time; dropping a line.")
                return False
            self.ready.wait(0.1)
        return True

    def _get_sound_module(self):
        if self._sound_module is not None:
            return self._sound_module
        try:
            import sounddevice
        except Exception as error:      # missing package or no audio system
            log.error("sounddevice is not usable (%s)", error)
            return None
        self._sound_module = sounddevice
        return sounddevice

    def _synthesise_and_play(self, text, voice, sound):
        import numpy as np
        text = pronounce.prepare(text, self._voice_name)           # "7.9" -> "7 point 9", Latin names respelled (tts/pronounce.py)
        gain = max(0.0, min(1.0, voice.volume / 100.0))
        speed = min(2.0, speed_from_rate(voice.rate) * float(getattr(self, "speed_boost", 1.0) or 1.0))      # red alert makes this 1.5
        pieces = queue.Queue(maxsize=QUEUE_PIECES)
        end = object()
        problem = []

        parts = [part.strip() for part in text.split(PAUSE_MARK) if part.strip()]
        started_at = time.monotonic()
        total = [0]                                                # samples made so far, beats included (for the hologram's lips)

        timeline = []                                              # one entry per piece of sound queued: (seconds, text, phonemes or None)
        info = {"first": None, "lock_wait": 0.0, "first_made": None, "stream_open": 0.0}      # for the log when a start is slow: where the first sound came from

        def mark(kind):
            if info["first"] is None:
                info["first"] = kind

        def joined(items):
            """The phoneme lists of several pieces as one list, or None if any piece did not have one."""
            if not items or any(i is None for i in items):
                return None
            out = []
            for item in items:
                out.extend(item)
            return out

        beats = len(parts) > 1                                     # a line with beats ("Four.||Three.") is timed: its parts are trimmed of silence

        def make_part(part):
            """Make (or load from the cache) one part. Returns how many samples were queued."""
            cached = self._cache_load(part, speed)
            if cached is not None:
                if beats:
                    cached = trim_silence(cached)
                mark("cache")
                self._put(pieces, cached * gain)
                timeline.append((cached.size / float(SAMPLE_RATE), part, None if beats else self._cache_load_phonemes(part, speed)))
                return cached.size
            made, made_ph = [], []
            for sentence in sentences_of(part):                    # one sentence at a time: fixed ones come from the cache, the rest start sooner
                if len(sentence) > LONG_PART:
                    chunks = split_sentences(sentence)
                else:
                    chunks = [sentence]
                for chunk in chunks:
                    saved = self._cache_load(chunk, speed) if chunk != part else None
                    if saved is not None:
                        mark("cache")
                        made.append(saved)
                        saved_ph = self._cache_load_phonemes(chunk, speed)
                        made_ph.append(saved_ph)
                        timeline.append((saved.size / float(SAMPLE_RATE), chunk, saved_ph))
                        self._put(pieces, saved * gain)
                        continue
                    fresh, fresh_ph = [], []
                    with self._synth_lock:
                        saved = self._cache_load(chunk, speed) if chunk != part else None          # it may have been prepared ahead while we waited
                    if saved is not None:
                        mark("cache")
                        made.append(saved)
                        saved_ph = self._cache_load_phonemes(chunk, speed)
                        made_ph.append(saved_ph)
                        timeline.append((saved.size / float(SAMPLE_RATE), chunk, saved_ph))
                        self._put(pieces, saved * gain)
                        continue
                    asked_at = time.monotonic()
                    with self._synth_lock:
                        got_at = time.monotonic()
                        info["lock_wait"] += got_at - asked_at
                        for piece in self._engine()(chunk, voice=self._voice_arg(), speed=speed):
                            if self._stop_flag.is_set():
                                return 0
                            self._probe_timing(piece)
                            audio = to_float32_array(piece)
                            if audio.size:
                                if info["first"] is None:
                                    info["first"] = "made"
                                    info["first_made"] = time.monotonic() - got_at
                                fresh.append(audio)
                                phonemes = piece_phonemes(piece, audio.size / float(SAMPLE_RATE))
                                fresh_ph.append(phonemes)
                                if not beats:
                                    timeline.append((audio.size / float(SAMPLE_RATE), chunk if len(fresh) == 1 else "", phonemes))
                                    self._put(pieces, audio * gain)
                    if beats and fresh and not self._stop_flag.is_set():
                        trimmed = trim_silence(np.concatenate(fresh))          # a timed line: play it without the silence round the word
                        timeline.append((trimmed.size / float(SAMPLE_RATE), chunk, None))
                        self._put(pieces, trimmed * gain)
                    if fresh and chunk != part and not self._stop_flag.is_set():
                        self._cache_save(chunk, speed, np.concatenate(fresh), joined(fresh_ph))
                    made.extend(fresh)
                    made_ph.append(joined(fresh_ph))
            if made and not self._stop_flag.is_set():
                self._cache_save(part, speed, np.concatenate(made), joined(made_ph))
            if beats and made:
                return trim_silence(np.concatenate(made)).size        # what was really played, so the beat after it is the right length
            return sum(a.size for a in made)

        def make_sound():
            """Helper thread: makes one sentence at a time and queues it (with beats between parts)."""
            try:
                for number, part in enumerate(parts):
                    if self._stop_flag.is_set():
                        return
                    length = make_part(part)
                    total[0] += length
                    if number < len(parts) - 1:
                        gap = max(MIN_GAP_SECONDS, BEAT_SECONDS - length / float(SAMPLE_RATE))
                        self._put(pieces, np.zeros(int(gap * SAMPLE_RATE), dtype=np.float32))
                        total[0] += int(gap * SAMPLE_RATE)
                        timeline.append((int(gap * SAMPLE_RATE) / float(SAMPLE_RATE), "", None))
                if not self._stop_flag.is_set():
                    self._audio_note("timeline", list(timeline))
                    self._audio_note("length", total[0] / float(SAMPLE_RATE))
            except Exception as error:
                problem.append(error)
                log.exception("Kokoro could not make the sound")
            finally:
                self._put(pieces, end, force=True)

        maker = threading.Thread(target=make_sound, name="kokoro-synth", daemon=True)
        maker.start()

        block = int(SAMPLE_RATE * BLOCK_SECONDS)
        played_any = False
        played_samples = 0                                         # how much sound has been handed to the speakers so far
        opening = time.monotonic()
        stream = sound.OutputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32")
        stream.start()
        info["stream_open"] = time.monotonic() - opening
        try:
            while not self._stop_flag.is_set():
                try:
                    piece = pieces.get(timeout=0.1)
                except queue.Empty:
                    continue
                if piece is end:
                    break
                for start in range(0, piece.size, block):
                    if self._stop_flag.is_set():
                        break
                    chunk = np.ascontiguousarray(piece[start:start + block], dtype=np.float32)
                    if not played_any:
                        self._note_start_delay(time.monotonic() - started_at, parts[0], info)
                        self._audio_note("start")
                    stream.write(chunk.reshape(-1, 1))
                    self._audio_note("levels", (loudness_slices(chunk), played_samples / float(SAMPLE_RATE), chunk.size / float(SAMPLE_RATE)))
                    played_samples += chunk.size
                    played_any = True
        finally:
            try:
                stream.stop()
            except Exception:
                log.debug("ignored error (line 859)", exc_info=True)
                pass
            try:
                stream.close()
            except Exception:
                log.debug("ignored error (line 863)", exc_info=True)
                pass
            # Let the helper thread finish (it checks the stop flag between sentences).
            maker.join(timeout=2)
            if played_any:
                self._audio_note("end")
        if self._stop_flag.is_set():
            return True          # we were cut off on purpose (e.g. by a critical warning)
        return played_any and not problem

    on_audio = None             # set by the speech manager: called as on_audio("start" | "length" | "end", seconds) so the hologram's lips follow the REAL sound

    _timing_probed = False

    def _probe_timing(self, piece):
        """Once per run: write down whether Kokoro hands over per-phoneme timing (a later lip-sync upgrade could use it). A log line only."""
        if self._timing_probed:
            return
        self._timing_probed = True
        try:
            output = getattr(piece, "output", None)
            durations = getattr(output, "pred_dur", None)
            tokens = getattr(piece, "tokens", None)
            stamped = bool(tokens) and getattr(tokens[0], "start_ts", None) is not None
            log.info("Kokoro lip-sync probe: pred_dur=%s, word timestamps=%s, phonemes=%s",
                     "yes" if durations is not None else "no", "yes" if stamped else "no", "yes" if getattr(piece, "phonemes", None) else "no")
        except Exception:
            log.info("Kokoro lip-sync probe: could not check")

    def _audio_note(self, what, value=None):
        hook = self.on_audio
        if hook is None:
            return
        try:
            hook(what, value)
        except Exception:
            log.debug("The audio hook failed", exc_info=True)

    def _put(self, q, item, force=False):
        """Put into the bounded queue, but give up quickly if we were told to stop."""
        while True:
            try:
                q.put(item, timeout=0.1)
                return
            except queue.Full:
                if self._stop_flag.is_set():
                    if force:
                        try:
                            q.get_nowait()
                        except queue.Empty:
                            pass
                        continue
                    return
