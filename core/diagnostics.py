"""One zip with everything needed to work out why something is not working, with secrets taken out.

Contents: about.json (it starts with the commander's in-game name, so whoever reads the zip knows whose it is), the newest log files, settings (keys, tokens and passwords replaced by '***'), version and computer info, and the
sizes of her data files. Nothing from the game journals or her memories is included."""
import json
import platform
import re
import sys
import zipfile
from datetime import datetime
from pathlib import Path

SECRET_WORDS = ("key", "token", "secret", "password", "passwd", "auth")
MAX_LOGS = 4
MAX_LOG_BYTES = 6 * 1024 * 1024          # per log file: the newest part is kept if it is bigger


def redact(value, name=""):
    """A copy of settings with anything that looks like a secret replaced by '***' (empty ones are left empty)."""
    if isinstance(value, dict):
        return {key: redact(item, str(key)) for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item, name) for item in value]
    if isinstance(value, str) and value and any(word in name.lower() for word in SECRET_WORDS):
        return "***"
    return value


def system_info(version):
    return {"version": version, "python": platform.python_version(), "windows": platform.platform(), "frozen": bool(getattr(sys, "frozen", False)),
            "made": datetime.now().isoformat(timespec="seconds")}


def data_sizes(data_dir):
    sizes = {}
    try:
        for item in sorted(Path(data_dir).iterdir()):
            if item.is_file():
                sizes[item.name] = item.stat().st_size
            elif item.is_dir():
                sizes[item.name + "/"] = sum(f.stat().st_size for f in item.rglob("*") if f.is_file())
    except OSError:
        pass
    return sizes


def _tail(path, limit):
    size = path.stat().st_size
    with open(path, "rb") as handle:
        if size > limit:
            handle.seek(size - limit)
            handle.readline()                      # start on a whole line
        return handle.read()


def update_state_text(app_dir):
    """Why an update may not be installing (0.96.295): which version is waiting, and whether 'Restart now' knows where Starling.exe is.
    Only paths and version numbers; nothing personal."""
    import os
    lines = []
    launcher = os.environ.get("STARLING_LAUNCHER_EXE", "")
    lines.append("Starling.exe known to the running Starling: %s" % (launcher or "NO (so 'Restart now' cannot restart by itself)"))
    if launcher:
        lines.append("  that file exists: %s" % Path(launcher).is_file())
    updates = Path(app_dir).parent / "updates"
    lines.append("updates folder: %s (exists: %s)" % (updates, updates.is_dir()))
    try:
        ready = updates / "READY.json"
        lines.append("READY.json: %s" % (ready.read_text(encoding="utf-8")[:300].replace("\n", " ") if ready.exists() else "none"))
        lines.append("pending folder present: %s" % (updates / "pending").is_dir())
        for sibling in ("app.previous", "app.failed"):
            lines.append("%s present: %s" % (sibling, (Path(app_dir).parent / sibling).exists()))
    except OSError as error:
        lines.append("could not read the updates folder: %s" % error)
    return "\n".join(lines) + "\n"


def make_bundle(settings_path, logs_dir, data_dir, version, target_dir, commander=None):
    """Writes starling-diagnostics-<date>.zip into target_dir and returns its path."""
    target = Path(target_dir)
    target.mkdir(parents=True, exist_ok=True)
    out = target / ("starling-diagnostics-%s.zip" % datetime.now().strftime("%Y%m%d-%H%M%S"))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as bundle:
        try:
            settings = json.loads(Path(settings_path).read_text(encoding="utf-8"))
            bundle.writestr("settings-without-secrets.json", json.dumps(redact(settings), indent=2))
        except (OSError, ValueError):
            bundle.writestr("settings-without-secrets.json", "{}")
        name = str(commander).strip() if commander else ""
        bundle.writestr("about.json", json.dumps({"commander": name or "unknown (the game had not told her yet: start Elite first)",
                                                  **system_info(version), "data_files": data_sizes(data_dir)}, indent=2))
        try:
            logs = sorted(Path(logs_dir).glob("starling.log*"), key=lambda p: p.stat().st_mtime, reverse=True)[:MAX_LOGS]
        except OSError:
            logs = []
        for log in logs:
            try:
                bundle.writestr("logs/" + log.name, _tail(log, MAX_LOG_BYTES))
            except OSError:
                continue
        try:                                                  # the launcher's diary (0.96.295): it says what happened when Starling.exe tried to install an update
            launcher_log = Path(logs_dir).parent.parent / "launcher.log"
            if launcher_log.is_file():
                bundle.writestr("logs/launcher.log", _tail(launcher_log, 200 * 1024))
        except OSError:
            pass
        try:
            bundle.writestr("update_state.txt", update_state_text(Path(logs_dir).parent))
        except Exception as error:
            bundle.writestr("update_state.txt", "could not work this out: %s\n" % error)
        try:                                                  # the listening worker's own diary (what a crash in it said)
            for worker_name in ("whisper_worker.log", "kokoro_worker.log"):
                worker_log = Path(logs_dir) / worker_name
                if worker_log.exists():
                    bundle.writestr("logs/" + worker_name, _tail(worker_log, MAX_LOG_BYTES))
        except OSError:
            pass
        try:                                                  # settlement visits (positions and journal lines only), for working out the maps
            sample = Path(data_dir) / "settlement_samples.json"
            if sample.exists() and sample.stat().st_size < 2_000_000:
                bundle.write(sample, "settlement_samples.json")
        except OSError:
            pass
        try:                                                  # the settlement line-ups she worked out (shared via tools/merge_calibrations.py)
            lined = Path(data_dir) / "settlement_calibration.json"
            if lined.exists() and lined.stat().st_size < 200_000:
                bundle.write(lined, "settlement_calibration.json")
        except OSError:
            pass
        try:                                                  # shadow mode (0.96.268): what she guessed you meant by sentences she missed (what you said, on this PC only)
            shadow = Path(data_dir) / "freeform_shadow.jsonl"
            if shadow.exists() and shadow.stat().st_size < 400_000:
                bundle.write(shadow, "freeform_shadow.jsonl")
        except OSError:
            pass
        try:                                                  # the sub-target experiment (0.96.287): where one Previous Subsystem press lands from nothing
            tries = Path(data_dir) / "subtarget_experiment.jsonl"
            if tries.exists() and tries.stat().st_size < 400_000:
                bundle.write(tries, "subtarget_experiment.jsonl")
        except OSError:
            pass
        try:                                                  # what Law and Disorder writes in the journal (0.96.274): so the missing law features can be built on facts
            notes = Path(data_dir) / "law_notes.jsonl"
            if notes.exists() and notes.stat().st_size < 1_500_000:
                bundle.write(notes, "law_notes.jsonl")
            ignored = Path(logs_dir) / "ignored_events.txt"
            if ignored.exists() and ignored.stat().st_size < 200_000:
                bundle.write(ignored, "logs/ignored_events.txt")
        except OSError:
            pass
        try:                                                  # the base hack (0.96.3): positions only, never pictures
            points = Path(data_dir) / "radar_points.json"
            if points.exists() and points.stat().st_size < 2_000_000:
                bundle.write(points, "radar_points.json")
            story = Path(data_dir) / "hack_lore.json"
            if story.exists() and story.stat().st_size < 20_000:
                bundle.write(story, "hack_lore.json")
        except OSError:
            pass
        try:                                                  # the radar test (0.96.2): small radar crops only, plus where each was taken
            samples = Path(data_dir) / "radar_samples.json"
            if samples.exists() and samples.stat().st_size < 500_000:
                bundle.write(samples, "radar_samples.json")
            for png in sorted((Path(data_dir) / "radar_tests").glob("*.png"), key=lambda f: f.stat().st_mtime)[-60:]:
                if png.stat().st_size < 400_000:
                    bundle.write(png, "radar_tests/" + png.name)
        except OSError:
            pass
        try:                                                  # the little black-and-white maps of failed panel looks (no game pictures)
            for png in sorted((Path(data_dir) / "panel_debug").glob("*.png"), key=lambda f: f.stat().st_mtime)[-24:]:
                bundle.write(png, "panel_debug/" + png.name)
        except OSError:
            pass
    return out


def looks_like_secret(text):
    """Used by tests: a quick check that a bundle's text still holds no key-like value."""
    return bool(re.search(r"AIza[0-9A-Za-z_-]{20,}|ghp_[0-9A-Za-z]{20,}|oauth:[0-9a-z]{20,}", text))
