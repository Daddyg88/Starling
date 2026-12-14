"""One lock for the moments when a library first wakes up the NVIDIA card's cuDNN code.

Her listening model (ctranslate2) and her voice (torch) both use the same cudnn64_9.dll. Both set it up the first time they need it,
and if the two do that at the same moment the program can die inside that file (Windows event log: pythonw.exe, faulting module
cudnn64_9.dll, exception 0xc0000409; seen on 13 and 14 Dec, about 3 seconds after the voice began to load, on 2 starts out of 6).
So whichever of them starts first now finishes its set-up completely before the other begins. Listening holds it while it loads and
does one silent test sentence; the voice holds it while it builds the engine and says its silent first sentence.
If the other one is still busy after WAIT_SECONDS (an antivirus holding a file, say) the waiter carries on anyway: a slow start is
better than no listening at all."""
import threading
from contextlib import contextmanager

LOCK = threading.Lock()
WAIT_SECONDS = 120.0


@contextmanager
def hold(wait=None):
    """with gpu_init.hold(): ... the card set-up, one library at a time. Never raises because of the lock itself."""
    got = LOCK.acquire(timeout=WAIT_SECONDS if wait is None else wait)
    try:
        yield got
    finally:
        if got:
            LOCK.release()
