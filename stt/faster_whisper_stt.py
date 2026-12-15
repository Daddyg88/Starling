"""
Faster-Whisper: offline speech recognition that runs on your CPU.

Why this one: it is accurate, free, needs no internet after the first download, and the
small English model ("tiny.en", about 75 MB) is light enough to run beside the game.
The model is downloaded the first time and then cached by Windows.
"""

import threading

from core import gpu_init
from core.logger import get_logger
from stt.base_stt import BaseSTT
from stt.hints import build_hint

log = get_logger("faster_whisper")

# Gentle hints that help Whisper spell the words she will hear most (stt/hints.py builds them).
HINT = build_hint()


def blocked_by_offline_flag(error):
    """True when Hugging Face refused because its 'offline' flag is on (the voice sets it once her own voice is here, so it never waits on the internet)."""
    text = ("%s %s" % (type(error).__name__, error)).lower()
    return "outgoing traffic has been disabled" in text or "hf_hub_offline" in text


def allowing_download(make):
    """Runs make(). If it fails only because the offline flag stops the listening model's first download (a fresh install: the voice
    is ready first and switches the flag on, so base.en could never be fetched: new tester's ZIP, 17 Nov 2026), lifts the flag for that one
    download and puts it back."""
    try:
        return make()
    except Exception as error:
        if not blocked_by_offline_flag(error):
            raise
        import os
        from huggingface_hub import constants
        log.info("The listening model is not on this computer yet: downloading it once (about 140 MB).")
        saved_env = os.environ.pop("HF_HUB_OFFLINE", None)
        saved_flag = getattr(constants, "HF_HUB_OFFLINE", None)
        try:
            if saved_flag is not None:
                constants.HF_HUB_OFFLINE = False
            return make()
        finally:
            if saved_env is not None:
                os.environ["HF_HUB_OFFLINE"] = saved_env
            if saved_flag is not None:
                constants.HF_HUB_OFFLINE = saved_flag


def cuda_ready():
    """True when listening can run on an NVIDIA card. The CUDA libraries come with torch (the graphics-card voice in data/torch_gpu, or the
    torch in her own Python), so those folders' DLLs are made visible first, WITHOUT importing torch: in the listening worker nothing else
    has made Windows look there, and the first sentence then failed with 'cublas64_12.dll is not found' (14 Dec). Never raises."""
    try:
        from core import gpu_init
        from tts import gpu_torch
        base = gpu_torch.folder() if gpu_torch.installed() else None
        for lib in reversed(gpu_init.torch_lib_folders(base)):       # reversed: the first folder ends up FIRST on the path
            gpu_init.use_folder(lib)
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception as error:
        log.info("Listening on the graphics card is not available (%s: %s): using the processor.", type(error).__name__, error)
        return False


class FasterWhisperSTT(BaseSTT):
    name = "faster_whisper"
    label = "Faster-Whisper (offline)"

    def __init__(self, model_size="tiny.en", cpu_threads=2, model_factory=None, use_gpu=False, gpu_check=None):
        self.model_size = model_size or "tiny.en"
        self.cpu_threads = cpu_threads        # kept small so the game keeps its speed
        self._model_factory = model_factory   # tests pass a fake here
        self.use_gpu = bool(use_gpu)          # setting stt.use_gpu: try the NVIDIA card, fall back to the processor by herself
        self._gpu_check = gpu_check or cuda_ready
        self.on_gpu = False
        self._model = None
        self._lock = threading.Lock()
        self.hint_words = None                # set by the app: returns (her name, [phrases this player says most])
        self.beam_size = 1 if self.model_size.startswith("tiny") else 3      # bigger models can afford to think a little more

    def available(self):
        if self._model_factory is not None:
            return True, ""
        try:
            import faster_whisper  # noqa: F401
        except ImportError:
            return False, "faster-whisper is not installed (run setup.bat again)"
        return True, ""

    def load(self):
        with self._lock:
            if self._model is not None:
                return
            if self._model_factory is not None:
                self._model = self._model_factory()
                return
            from faster_whisper import WhisperModel
            log.info("Loading the %s listening model (first time downloads it)...", self.model_size)
            if self.use_gpu and self._gpu_check():
                try:
                    with gpu_init.hold():        # the voice must not wake the card's cuDNN code at the same moment (core/gpu_init.py)
                        self._model = allowing_download(lambda: WhisperModel(self.model_size, device="cuda", compute_type="float16"))
                        self._warm_up()
                    self.on_gpu = True
                    log.info("Listening model ready (on the graphics card).")
                    return
                except Exception as error:
                    log.warning("Listening could not start on the graphics card (%s: %s): using the processor.", type(error).__name__, error)
            self._model = allowing_download(lambda: WhisperModel(self.model_size, device="cpu", compute_type="int8",
                                                                 cpu_threads=self.cpu_threads))
            self.on_gpu = False
            log.info("Listening model ready.")

    def _warm_up(self):
        """One second of silence through the model, so the card's cuDNN code is set up NOW (inside the lock) and not by the first sound
        you make while her voice is loading. The result is thrown away. A failure is NOT swallowed: if the card cannot do this one second
        of silence it cannot do your sentences either, and load() then uses the processor straight away (before, a missing library only
        showed on the first real sentence, and in the worker that sentence hung)."""
        import numpy
        segments, _info = self._model.transcribe(numpy.zeros(16000, dtype="float32"), beam_size=1, language="en")
        list(segments)

    def _fall_back_to_cpu(self, error):
        """The card failed while listening (a missing library only shows on the first sentence): switch to the processor for good."""
        log.warning("Listening on the graphics card failed (%s: %s): switching to the processor.", type(error).__name__, error)
        self.use_gpu = False
        self.on_gpu = False
        self._model = None
        self.load()

    def current_hint(self):
        if self.hint_words is None:
            return HINT
        try:
            got = self.hint_words()
            return build_hint(*got)
        except Exception:
            return HINT                       # the hint is a bonus: never let it stop her listening

    def transcribe(self, audio):
        if self._model is None:
            self.load()
        try:
            return self._run(audio)
        except Exception as error:
            if not self.on_gpu:
                raise
            self._fall_back_to_cpu(error)
            return self._run(audio)

    def _run(self, audio):
        segments, _info = self._model.transcribe(
            audio, language="en", beam_size=self.beam_size, vad_filter=False,
            condition_on_previous_text=False, initial_prompt=self.current_hint(),
            temperature=0.0, no_speech_threshold=0.6,
        )
        return " ".join(segment.text.strip() for segment in segments).strip()
