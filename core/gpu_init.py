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


# ---- making every part of the program find the SAME cuDNN files ----
_handles = []


def use_folder(lib, environ=None, add=None):
    """Puts the graphics-card torch's DLL folder first, for every library, from the very start of the program.
    cuDNN 9 is a main file (cudnn64_9.dll) that loads its parts (cudnn_graph64_9.dll and others) by name at the moment they are first
    needed. If a part is found in a different folder than the main file (another cuDNN on this PC) the versions do not match and
    Windows says 'Could not load symbol cudnnGetLibConfig. Error code 127' and the program dies (Starling's startup box, 14 Dec).
    Before 0.96.245 listening added this folder only when it loaded, so who got there first depended on timing.
    Returns True when the folder exists. Never raises."""
    import os
    try:
        lib = str(lib)
        if not os.path.isdir(lib):
            return False
        environ = os.environ if environ is None else environ
        add = add if add is not None else getattr(os, "add_dll_directory", None)
        if add is not None:
            _handles.append(add(lib))                 # the handle is kept: closing it would remove the folder again
        parts = [part for part in environ.get("PATH", "").split(os.pathsep) if part and part != lib]
        environ["PATH"] = os.pathsep.join([lib] + parts)
        return True
    except Exception:
        return False


def cudnn_files(path_text=None, extra=()):
    """Every cudnn*.dll on the search path (and in 'extra' folders): ['C:/folder/cudnn64_9.dll (1,234 KB)', ...]. For the log only."""
    import os
    found, seen = [], set()
    folders = list(extra) + (path_text if path_text is not None else os.environ.get("PATH", "")).split(os.pathsep)
    for folder in folders:
        try:
            if not folder or folder.lower() in seen or not os.path.isdir(folder):
                continue
            seen.add(folder.lower())
            for name in sorted(os.listdir(folder)):
                if name.lower().startswith("cudnn") and name.lower().endswith(".dll"):
                    found.append("%s (%s KB)" % (os.path.join(folder, name).replace("\\", "/"),
                                                 format(os.path.getsize(os.path.join(folder, name)) // 1024, ",")))
        except OSError:
            continue
    return found


def loaded_cudnn():
    """The cuDNN files this program has loaded right now, with the folder each came from (Windows only; [] elsewhere). For the log only."""
    import sys
    if sys.platform != "win32":
        return []
    try:
        import ctypes
        from ctypes import wintypes
        psapi, k32 = ctypes.windll.psapi, ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.EnumProcessModules.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.HMODULE), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
        modules = (wintypes.HMODULE * 1024)()
        needed = wintypes.DWORD()
        if not psapi.EnumProcessModules(k32.GetCurrentProcess(), modules, ctypes.sizeof(modules), ctypes.byref(needed)):
            return []
        out = []
        buffer = ctypes.create_unicode_buffer(520)
        for index in range(min(1024, needed.value // ctypes.sizeof(wintypes.HMODULE))):
            psapi.GetModuleFileNameExW.argtypes = [wintypes.HANDLE, wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
            if psapi.GetModuleFileNameExW(k32.GetCurrentProcess(), modules[index], buffer, 520) and "cudnn" in buffer.value.lower():
                out.append(buffer.value.replace("\\", "/"))
        return out
    except Exception:
        return []


def torch_lib_folders(base=None):
    """The folders that hold the NVIDIA libraries (cublas64_12.dll, cudnn64_9.dll...) that come with torch, found WITHOUT importing torch:
    the graphics-card torch Starling installs itself (data/torch_gpu/torch/lib) first, then the torch in her own Python (site-packages/torch/lib).
    Importing torch is what normally makes Windows find them, and that is exactly what the listening worker must not do."""
    import importlib.util
    import os
    found = []
    try:
        if base is not None:
            found.append(os.path.join(str(base), "torch", "lib"))
        spec = importlib.util.find_spec("torch")
        for place in (list(spec.submodule_search_locations or []) if spec else []):
            found.append(os.path.join(place, "lib"))
    except Exception:
        pass
    seen, out = set(), []
    for folder in found:
        if folder.lower() not in seen and os.path.isdir(folder):
            seen.add(folder.lower())
            out.append(folder)
    return out
