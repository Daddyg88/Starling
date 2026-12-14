"""Makes Windows stop a helper program when Starling itself stops, even if Starling CRASHES.

The AI chat engine (llama-server.exe, with the chat model on the graphics card: about 2 GB of the card's memory) is started by Starling.
When Starling closed normally it stopped the engine, but when Starling crashed (the cuDNN crash of 13 and 14 Dec) the engine kept
running, holding that memory, until the next start found its pid file and stopped it (Task Manager, 14 Dec 23:18: llama-server.exe
still there after the crash box). A Windows 'job' with the flag KILL_ON_JOB_CLOSE fixes that: Windows closes the job when Starling's
process ends, however it ends, and stops everything in it.
Windows only. Every failure is swallowed: the helper then simply behaves as before."""
import sys

_jobs = []                      # the job handle must stay open as long as Starling runs: closing it is what stops the helper

KILL_ON_JOB_CLOSE = 0x2000
PROCESS_SET_QUOTA = 0x0100
PROCESS_TERMINATE = 0x0001
EXTENDED_LIMIT_INFORMATION = 9


def tie_to_us(pid):
    """Returns True when the process with this pid will now be stopped by Windows when Starling's process ends. Never raises."""
    if sys.platform != "win32" or not pid:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        class BasicLimits(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

        class IoCounters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in ("ReadOps", "WriteOps", "OtherOps", "ReadBytes", "WriteBytes", "OtherBytes")]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [("Basic", BasicLimits), ("Io", IoCounters), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32 = ctypes.windll.kernel32
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return False
        limits = ExtendedLimits()
        limits.Basic.LimitFlags = KILL_ON_JOB_CLOSE
        if not k32.SetInformationJobObject(job, EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)):
            k32.CloseHandle(job)
            return False
        process = k32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, int(pid))
        if not process:
            k32.CloseHandle(job)
            return False
        try:
            ok = bool(k32.AssignProcessToJobObject(job, process))
        finally:
            k32.CloseHandle(process)
        if not ok:
            k32.CloseHandle(job)
            return False
        _jobs.append(job)
        return True
    except Exception:
        return False
