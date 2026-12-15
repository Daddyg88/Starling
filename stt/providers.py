"""The list of every listening provider STARLING knows about."""

from stt.faster_whisper_stt import FasterWhisperSTT
from stt.whisper_worker_client import WhisperWorkerSTT
from stt.whisper_stt import WhisperSTT
from stt.windows_stt import WindowsSTT


def build_stt_providers(settings=None):
    size = settings.get("stt.model", "tiny.en") if settings else "tiny.en"
    providers = {}
    gpu = bool(settings.get("stt.use_gpu", True)) and not settings.get("gpu.gentle", False) if settings else False
    # stt.worker (default on): Whisper runs as a program of its own, so a crash in it cannot close Starling (stt/whisper_worker.py)
    first = WhisperWorkerSTT(size, use_gpu=gpu) if (settings.get("stt.worker", True) if settings else False) else FasterWhisperSTT(size, use_gpu=gpu)
    for provider in (first, WhisperSTT(), WindowsSTT()):
        providers[provider.name] = provider
    return providers


def choose_stt(providers, settings):
    """The provider named in settings.json, or Faster-Whisper if that one is not built yet."""
    wanted = settings.get("stt.provider", "faster_whisper")
    for name in (wanted, "faster_whisper"):
        provider = providers.get(name)
        if provider is not None and provider.available()[0]:
            return provider
    return None
