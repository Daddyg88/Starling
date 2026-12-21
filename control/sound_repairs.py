"""Fixes for words her listening model gets wrong again and again (0.96.286).

The list is config/sound_repairs.json: pairs of {what she heard: what you meant}, taken from real logs ("turn off right alert" was 'red alert',
"request stocking" was 'request docking'). They are applied before anything else looks at the sentence, but only to a SHORT sentence (a command, not
a chat) and only to whole words, so 'the right alert light' in a long sentence is never touched."""
import json
import re

from core import paths
from core.logger import get_logger

log = get_logger("sound_repairs")

MAX_WORDS = 8
_cache = None


def load(path=None):
    """[(compiled pattern, replacement)] longest phrase first."""
    path = path or (paths.CONFIG_DIR / "sound_repairs.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = (json.load(handle) or {}).get("repairs") or {}
    except FileNotFoundError:
        return []
    except (OSError, ValueError, AttributeError):
        log.exception("Could not read %s", path)
        return []
    pairs = []
    for heard, meant in raw.items():
        heard, meant = str(heard).strip().lower(), str(meant).strip().lower()
        if heard and meant and heard != meant:
            pairs.append((re.compile(r"(?<![a-z0-9])" + re.escape(heard) + r"(?![a-z0-9])"), meant, len(heard)))
    pairs.sort(key=lambda row: -row[2])
    return [(pattern, meant) for pattern, meant, _ in pairs]


def apply(text, pairs=None):
    """The sentence with the known mishearings put right (unchanged when nothing fits or it is too long to be a command)."""
    global _cache
    if pairs is None:
        if _cache is None:
            _cache = load()
        pairs = _cache
    if not isinstance(text, str) or not pairs:
        return text
    lowered = text.lower()
    if len(re.findall(r"[a-z0-9']+", lowered)) > MAX_WORDS:
        return text
    fixed = lowered
    for pattern, meant in pairs:
        fixed = pattern.sub(meant, fixed)
    if fixed != lowered:
        log.debug("Heard %r, took it as %r", text, fixed)
        return fixed
    return text
