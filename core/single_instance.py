"""
One copy of Starling at a time.

If she is slow to start it can feel like she crashed, so people click Starling.exe again. Two copies would both read the
game's journal and both talk. This file stops that with a "lock file": the first copy locks a tiny file, and a second
copy sees the lock and stops politely. Windows (and the system) drops the lock by itself when the first copy closes
or crashes, so a stuck lock cannot happen.

Also here: a "ready" note. When her window is up she writes a tiny file, so the start-up window knows she really started.
"""
import os
import sys
import time
from pathlib import Path

EXIT_ALREADY_RUNNING = 3            # main.py exits with this when another copy already runs
READY_NAME = "startup_ready.txt"


class InstanceLock:
    """A lock on one tiny file. acquire() is True for the first copy and False for every other."""

    def __init__(self, path):
        self.path = Path(path)
        self._fd = None

    def acquire(self):
        if self._fd is not None:
            return True
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(self.path), os.O_RDWR | os.O_CREAT)
        except OSError:
            return True                       # cannot even make the file: never block her from starting over this
        try:
            _lock_byte(fd)
        except OSError:
            os.close(fd)
            return False
        self._fd = fd
        return True

    def release(self):
        fd, self._fd = self._fd, None
        if fd is None:
            return
        try:
            _unlock_byte(fd)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass


def _lock_byte(fd):
    if sys.platform == "win32":
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock_byte(fd):
    if sys.platform == "win32":
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_UN)


def is_running(path):
    """True when another copy holds this lock. Never creates anything, and never holds the lock afterwards."""
    if not Path(path).exists():
        return False
    probe = InstanceLock(path)
    if probe.acquire():
        probe.release()
        return False
    return True


def wait_until_free(path, seconds, progress=None, sleep=time.sleep, clock=time.time):
    """Waits up to `seconds` for the lock to be free (an old copy that is still closing). Returns True when it is free."""
    start = clock()
    while is_running(path):
        waited = clock() - start
        if waited >= seconds:
            return False
        if progress is not None:
            progress(int(waited))
        sleep(0.5)
    return True


def acquire_or_wait(path, seconds=10, sleep=time.sleep, clock=time.time):
    """For the program itself: returns (lock, True) when it got the lock (waiting a little for an old copy to close),
    or (None, False) when another copy is really running."""
    lock = InstanceLock(path)
    start = clock()
    while True:
        if lock.acquire():
            return lock, True
        if clock() - start >= seconds:
            return None, False
        sleep(0.5)


def lock_file(data_folder):
    return Path(data_folder) / "starling.lock"


def ready_file(data_folder):
    return Path(data_folder) / READY_NAME


def clear_ready(data_folder):
    try:
        ready_file(data_folder).unlink()
    except OSError:
        pass


def mark_ready(data_folder):
    """Her window is up: leave a note for the start-up window."""
    try:
        Path(data_folder).mkdir(parents=True, exist_ok=True)
        ready_file(data_folder).write_text(time.strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")
    except OSError:
        pass


def is_ready(data_folder):
    return ready_file(data_folder).exists()
