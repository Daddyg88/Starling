"""
THE ENGINE FOR THE SMALL AI MODEL - so Starling.exe can run it without any Python add-on.

Before 0.77.5 the AI chat needed llama-cpp-python, which only exists in a source install (setup.bat and a .venv folder), so
run_install_chat_model.bat could not work for people who use Starling.exe. Now:

  1. The "Install AI chat" button (Personality page) downloads llama.cpp's own ready-made Windows program, llama-server.exe,
     from its official GitHub releases (a CPU build, so the game keeps the graphics card), and the small model file.
  2. When she needs the model she starts llama-server.exe in the background, ONLY on this PC (127.0.0.1, a free port, no
     internet) and talks to it. After 10 idle minutes (or when Starling closes) the program is stopped and the memory is free.

Safety: HTTPS only, only the official ggml-org/llama.cpp release address, the zip must contain llama-server.exe and (when
GitHub gives a checksum) must match it, files are unpacked into a temporary folder with path checks, and nothing is kept
if anything looks wrong.
"""
import atexit
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

from core import gpu_limit, paths
from core.logger import get_logger
from core.secure_open import is_certificate_problem, open_url

log = get_logger("llm")

RELEASE_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases/latest"
RELEASE_LIST_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=8"
RELEASE_PAGE = "https://github.com/ggml-org/llama.cpp/releases/latest"          # no API limit: it just redirects to .../releases/tag/<tag>
DOWNLOAD_PREFIX = "https://github.com/ggml-org/llama.cpp/releases/download/"
ASSET_RE = re.compile(r"^llama-[A-Za-z0-9._-]+-bin-win-cpu-x64\.zip$")       # the plain CPU build for 64-bit Windows
GPU_ASSET_RE = re.compile(r"^llama-[A-Za-z0-9._-]+-bin-win-vulkan-x64\.zip$")   # the Vulkan build: runs on NVIDIA, AMD and Intel graphics cards
EXE_NAME = "llama-server.exe"
MIN_ZIP_BYTES = 2 * 1024 * 1024
MAX_ZIP_BYTES = 400 * 1024 * 1024
MAX_UNPACKED_BYTES = 1200 * 1024 * 1024
START_SECONDS = 90                 # a slow PC may need a while to load the model the first time
CREATE_NO_WINDOW = 0x08000000


def engine_dir(gpu=False):
    return paths.DATA_DIR / "llm" / ("engine_gpu" if gpu else "engine")


def engine_exe(folder=None):
    """The llama-server.exe that was installed, or None."""
    folder = Path(folder) if folder else engine_dir()
    try:
        if not folder.is_dir():
            return None
        found = sorted(folder.rglob(EXE_NAME))
        return found[0] if found else None
    except OSError:
        return None


def pick_asset(release, gpu=False):
    """(name, url, size, sha256 or '') of the Windows CPU (or Vulkan graphics-card) zip in a GitHub release record, or None."""
    pattern = GPU_ASSET_RE if gpu else ASSET_RE
    for asset in (release or {}).get("assets") or []:
        name = str(asset.get("name") or "")
        url = str(asset.get("browser_download_url") or "")
        if pattern.match(name) and url.startswith(DOWNLOAD_PREFIX) and url.endswith("/" + name):
            digest = str(asset.get("digest") or "")
            return name, url, int(asset.get("size") or 0), digest[7:] if digest.lower().startswith("sha256:") else ""
    return None


def _read_json(opener, url):
    request = urllib.request.Request(url, headers={"User-Agent": "Starling", "Accept": "application/vnd.github+json"})
    with opener(request, timeout=30) as response:
        raw = response.read(5 * 1024 * 1024 + 1)
    if len(raw) > 5 * 1024 * 1024:
        raise ValueError("The release answer was too big.")
    return json.loads(raw.decode("utf-8"))


def _describe(release):
    """A short sentence about a release answer, for the log and for error messages."""
    if isinstance(release, dict) and release.get("message"):
        return "GitHub said: %s" % str(release.get("message"))[:120]
    if isinstance(release, dict):
        names = [str(a.get("name")) for a in (release.get("assets") or [])]
        return "release %s has %d files%s" % (release.get("tag_name"), len(names), (": " + ", ".join(names[:6])) if names else "")
    return "unexpected answer"


def find_asset(opener, gpu=False):
    """(asset, reason). Three ways, in order: the 'latest' release record, the last few release records, and the plain release page
    (which has no API limit). The asset is (name, url, size, sha256) or None."""
    reasons = []
    errors = []
    try:
        release = _read_json(opener, RELEASE_API)
        found = pick_asset(release, gpu)
        if found:
            return found, ""
        reasons.append(_describe(release))
        log.warning("AI chat engine: no Windows CPU zip in the latest release (%s)", reasons[-1])
    except Exception as exc:
        errors.append(exc)
        reasons.append("the release record could not be read (%s)" % exc)
        log.warning("AI chat engine: %s", reasons[-1])
    try:
        for release in _read_json(opener, RELEASE_LIST_API) or []:
            found = pick_asset(release, gpu)
            if found:
                return found, ""
        reasons.append("none of the last releases had it")
    except Exception as exc:
        errors.append(exc)
        reasons.append("the release list could not be read (%s)" % exc)
    try:
        request = urllib.request.Request(RELEASE_PAGE, headers={"User-Agent": "Starling"})
        with opener(request, timeout=30) as response:
            address = str(getattr(response, "geturl", lambda: "")() or "")
        tag = address.rstrip("/").rsplit("/", 1)[-1]
        if re.fullmatch(r"b\d{3,6}", tag):
            name = "llama-%s-bin-win-%s-x64.zip" % (tag, "vulkan" if gpu else "cpu")
            return (name, "%s%s/%s" % (DOWNLOAD_PREFIX, tag, name), 0, ""), ""
        reasons.append("the release page did not name a version")
    except Exception as exc:
        errors.append(exc)
        reasons.append("the release page could not be read (%s)" % exc)
    log.warning("AI chat engine: could not find the download (%s)", "; ".join(reasons))
    if len(errors) == len(reasons) and errors and any(is_certificate_problem(e) or is_certificate_problem(getattr(e, "reason", None)) for e in errors):
        raise next(e for e in errors if is_certificate_problem(e) or is_certificate_problem(getattr(e, "reason", None)))   # install_engine explains this one in plain words
    return None, "; ".join(reasons)


def _safe_members(archive):
    """The zip entries that are safe to unpack (no absolute paths, no '..'), or None if any entry is not."""
    total = 0
    for info in archive.infolist():
        name = info.filename.replace("\\", "/")
        parts = PurePosixPath(name).parts
        if name.startswith("/") or ".." in parts or (parts and re.match(r"^[A-Za-z]:", parts[0])):
            return None
        total += info.file_size
    return archive.infolist() if total <= MAX_UNPACKED_BYTES else None


def install_engine(folder=None, opener=None, progress=print, platform_name=None, gpu=False):
    """Downloads and unpacks llama-server.exe. Returns (ok, message)."""
    if (platform_name or sys.platform) != "win32":
        return False, "The AI chat engine can only be installed on Windows."
    opener = opener or open_url                      # open_url retries once with the certifi certificate list (a common Windows problem)
    folder = Path(folder) if folder else engine_dir(gpu)
    if engine_exe(folder) is not None:
        return True, "The AI chat engine is already installed."
    temp = None
    part = None
    try:
        progress("Looking for the newest llama.cpp release on GitHub...")
        asset, why = find_asset(opener, gpu)
        if asset is None:
            return False, "I could not find the Windows CPU download for the AI chat engine on GitHub (%s)." % why
        name, url, size, sha256 = asset
        folder.parent.mkdir(parents=True, exist_ok=True)
        part = folder.parent / (name + ".part")
        digest = hashlib.sha256()
        progress("Downloading the engine (%s)..." % name)
        with opener(urllib.request.Request(url, headers={"User-Agent": "Starling"}), timeout=60) as response, open(part, "wb") as out:
            total = int(response.headers.get("Content-Length") or size or 0)
            done, shown = 0, -1
            while True:
                chunk = response.read(1024 * 256)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if done > MAX_ZIP_BYTES:
                    raise ValueError("The download is bigger than expected.")
                percent = int(done * 100 / total) // 10 * 10 if total else done // (20 * 1024 * 1024)
                if percent != shown:
                    shown = percent
                    progress("  engine downloaded %d%s" % (percent, "%" if total else " x 20 MB"))
        if part.stat().st_size < MIN_ZIP_BYTES:
            return False, "The engine download was too small, so it was thrown away."
        if sha256 and digest.hexdigest().lower() != sha256.lower():
            return False, "The engine download did not match GitHub's checksum, so it was thrown away."
        if not zipfile.is_zipfile(part):
            return False, "The engine download was not a zip file, so it was thrown away."
        with zipfile.ZipFile(part) as archive:
            members = _safe_members(archive)
            if members is None:
                return False, "The engine zip had unsafe file names, so it was thrown away."
            if not any(m.filename.replace("\\", "/").split("/")[-1].lower() == EXE_NAME for m in members):
                return False, "The engine zip did not contain %s, so it was thrown away." % EXE_NAME
            temp = Path(tempfile.mkdtemp(prefix="engine_", dir=str(folder.parent)))
            archive.extractall(temp, members)
        if engine_exe(temp) is None:
            return False, "The engine could not be unpacked properly."
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=True)
        os.replace(temp, folder)
        temp = None
        (folder / "VERSION.txt").write_text(name + "\n", encoding="utf-8")
        return True, "The AI chat engine is installed."
    except Exception as exc:
        log.exception("Installing the AI chat engine failed")
        if is_certificate_problem(exc) or is_certificate_problem(getattr(exc, "reason", None)):
            return False, ("Your PC does not trust GitHub's security certificate, so the download was refused. Antivirus 'web shield' or "
                           "'HTTPS scanning' is the usual cause: pause it for a few minutes, or allow Starling, and try again.")
        return False, "The engine download failed: %s" % exc
    finally:
        for leftover in (part,):
            try:
                if leftover is not None:
                    Path(leftover).unlink(missing_ok=True)
            except OSError:
                pass
        if temp is not None:
            shutil.rmtree(temp, ignore_errors=True)


def install_all(progress=print, size="small"):
    """Engine first, then the model file of that size ('small', 'better' or 'high'). Returns (ok, message)."""
    ok, message = install_engine(progress=progress)
    if not ok:
        return False, message
    from core import model_download
    progress("Downloading the chat model: %s ..." % model_download.spec(size)[4])
    ok, message = model_download.download_size(size, progress=progress)
    if not ok:
        return False, message
    return True, "The AI chat is installed. It is switched on now."


_TEMP_APP_FOLDER = re.compile(r"[\\/]_MEI[0-9a-f]{6,}([\\/]|$)", re.IGNORECASE)
_LAUNCHER_VARIABLES = ("TCL_LIBRARY", "TK_LIBRARY", "TCLLIBPATH", "TIX_LIBRARY", "_MEIPASS2",
                       "_PYI_APPLICATION_HOME_DIR", "_PYI_ARCHIVE_FILE", "_PYI_PARENT_PROCESS_LEVEL")


def engine_env(environ=None):
    """The environment the AI chat engine is started with: ours, minus anything that points into Starling.exe's temporary folder
    (the _MEI... folder it unpacks itself into). Starling.exe puts that folder on the program search path, so an engine started
    while the launcher was still open loaded VCRUNTIME140.dll FROM it and kept that folder locked: Windows then warned
    'Failed to remove temporary directory' every time Starling started (0.96.158 started the engine at start-up)."""
    env = dict(os.environ if environ is None else environ)
    for name in list(env):
        if name.upper() == "PATH":
            kept = [p for p in str(env[name]).split(os.pathsep) if p and not _TEMP_APP_FOLDER.search(p + os.sep)]
            env[name] = os.pathsep.join(kept)
        elif name in _LAUNCHER_VARIABLES:
            del env[name]
    return env


def ensure_runtime_copy(engine_dir, system_dir=None):
    """Puts a copy of Windows' own VCRUNTIME140.dll next to llama-server.exe (from this PC's Windows folder). Windows looks in the
    program's own folder FIRST, so the engine then never takes that file from anywhere else. Without it, the engine was seen loading
    it from Starling.exe's temporary _MEI folder, which locked that folder and made Windows warn 'Failed to remove temporary
    directory' every time Starling.exe closed its launcher. Returns True when the copy is there. Never raises."""
    try:
        if system_dir is None:
            if sys.platform != "win32" or sys.maxsize <= 2 ** 32:      # a 32-bit Python would be shown the 32-bit file
                return False
            system_dir = Path(os.environ.get("SystemRoot") or "C:\\Windows") / "System32"
        source = Path(system_dir) / "vcruntime140.dll"
        target = Path(engine_dir) / "vcruntime140.dll"
        if not source.is_file():
            return False
        if target.is_file() and target.stat().st_size == source.stat().st_size:
            return True
        shutil.copy2(source, target)
        return True
    except OSError as error:
        log.info("Could not put the runtime file next to the AI chat engine: %s", error)
        return False


class ServerModel:
    """llama-server.exe running quietly on this PC, with the same create_chat_completion() as llama-cpp-python's Llama."""

    def __init__(self, exe, model, threads=2, ctx=2048, popen=subprocess.Popen, opener=None, sleep=time.sleep,
                 clock=time.monotonic, start_seconds=START_SECONDS, gpu=False):
        self.gpu = bool(gpu)
        self.exe, self.model, self.threads, self.ctx = Path(exe), Path(model), max(1, int(threads)), int(ctx)
        self._popen, self._sleep, self._clock, self.start_seconds = popen, sleep, clock, start_seconds
        self._opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({})).open       # never through a proxy: it is local
        self._process = None
        self.port = 0

    @staticmethod
    def free_port():
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            return probe.getsockname()[1]

    def command(self):
        return [str(self.exe), "-m", str(self.model), "--host", "127.0.0.1", "--port", str(self.port), "-c", str(self.ctx),
                "-t", str(self.threads), "-np", "1", "--no-webui"] + (["-ngl", str(gpu_limit.gpu_layers(self.model))] if self.gpu else [])     # -ngl 99 = every layer on the card; the limit setting (default 70%) puts only that share of the layers there

    @staticmethod
    def _pid_file():
        return paths.DATA_DIR / "llm" / "server.pid"

    def _stop_leftover(self):
        """If Starling crashed last time, its engine may still be running. Stop it (only if the process really is llama-server.exe)."""
        if sys.platform != "win32":
            return
        try:
            pid = int(self._pid_file().read_text(encoding="utf-8").strip())
            subprocess.run(["taskkill", "/PID", str(pid), "/F", "/FI", "IMAGENAME eq " + EXE_NAME], capture_output=True, timeout=10,
                           creationflags=CREATE_NO_WINDOW)
            self._pid_file().unlink(missing_ok=True)
        except Exception:
            log.debug("ignored error (line 319)", exc_info=True)
            pass

    def start(self):
        """Starts the program and waits until it says it is ready. Raises RuntimeError if it cannot."""
        self._stop_leftover()
        self.port = self.free_port()
        flags = CREATE_NO_WINDOW if sys.platform == "win32" else 0
        log.info("Starting the AI chat engine on 127.0.0.1:%d (%d threads%s)", self.port, self.threads,
                 (", ON THE GRAPHICS CARD, %s layers (limit %d%%)" % (self.command()[-1], gpu_limit.percent())) if self.gpu else "")
        ensure_runtime_copy(self.exe.parent)
        self._process = self._popen(self.command(), cwd=str(self.exe.parent), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, creationflags=flags, env=engine_env())
        atexit.register(self.close)
        try:
            from core import proc_job
            proc_job.tie_to_us(getattr(self._process, "pid", 0))        # Windows stops the engine if Starling crashes (it used to keep the card's memory)
        except Exception:
            log.debug("ignored error (line 336)", exc_info=True)
            pass
        try:
            self._pid_file().parent.mkdir(parents=True, exist_ok=True)
            self._pid_file().write_text(str(getattr(self._process, "pid", "")), encoding="utf-8")
        except OSError:
            pass
        deadline = self._clock() + self.start_seconds
        while self._clock() < deadline:
            if self._process.poll() is not None:
                code = self._process.poll()
                self._process = None
                raise RuntimeError("The AI chat engine stopped by itself (exit code %s). The model file may be damaged: install it again." % code)
            try:
                with self._opener("http://127.0.0.1:%d/health" % self.port, timeout=2) as response:
                    if getattr(response, "status", 200) == 200:
                        log.info("AI chat engine ready.")
                        return self
            except Exception:
                log.debug("ignored error (line 354)", exc_info=True)
                pass                                                         # 503 while the model loads: keep waiting
            self._sleep(0.5)
        self.close()
        raise RuntimeError("The AI chat engine did not become ready in %d seconds." % self.start_seconds)

    def create_chat_completion(self, messages, max_tokens=70, temperature=0.8, top_p=0.9, repeat_penalty=1.15, stop=None, **_ignored):
        body = json.dumps({"messages": messages, "max_tokens": max_tokens, "temperature": temperature, "top_p": top_p,
                           "repeat_penalty": repeat_penalty, "stop": stop or [], "stream": False}).encode("utf-8")
        request = urllib.request.Request("http://127.0.0.1:%d/v1/chat/completions" % self.port, data=body,
                                         headers={"Content-Type": "application/json"})
        with self._opener(request, timeout=40) as response:
            return json.loads(response.read().decode("utf-8"))

    def stream_chat_completion(self, messages, max_tokens=70, temperature=0.8, top_p=0.9, repeat_penalty=1.15, stop=None, **_ignored):
        """Like create_chat_completion, but yields the text in small pieces AS THE MODEL WRITES IT (so she can start on the first sentence
        while the model is still working on the second). Stops the engine's work if the caller stops reading."""
        body = json.dumps({"messages": messages, "max_tokens": max_tokens, "temperature": temperature, "top_p": top_p,
                           "repeat_penalty": repeat_penalty, "stop": stop or [], "stream": True}).encode("utf-8")
        request = urllib.request.Request("http://127.0.0.1:%d/v1/chat/completions" % self.port, data=body,
                                         headers={"Content-Type": "application/json"})
        response = self._opener(request, timeout=40)
        try:
            for raw in response:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    delta = json.loads(data)["choices"][0].get("delta", {}).get("content")
                except (ValueError, KeyError, IndexError):
                    continue
                if delta:
                    yield delta
        finally:
            try:
                response.close()
            except Exception:
                log.debug("ignored error (line 393)", exc_info=True)
                pass

    def close(self):
        process, self._process = self._process, None
        if process is None:
            return
        try:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except Exception:
                    process.kill()
        except Exception:
            log.debug("Could not stop the AI chat engine cleanly", exc_info=True)
        try:
            self._pid_file().unlink(missing_ok=True)
        except OSError:
            pass
        log.info("AI chat engine stopped.")
