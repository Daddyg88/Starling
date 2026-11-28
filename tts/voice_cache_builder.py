"""
Pre-makes the sound for every line she can say, so nothing ever has to be generated
while you are flying. Run it by double-clicking run_build_voice_cache.bat.
It is safe to run again: lines that are already done are skipped instantly.
"""

from core.identity import personalise
from tts.kokoro_tts import sentences_of, speed_from_rate


def collect_texts(dialogue, allow_mature=False, settings=None):
    """Every fixed line, then the fixed sentences at the start of lines that have a changing name or number in them
    (for example "Neutron star. Boost now." in "Neutron star. Boost now. Next waypoint is {next}"), because those play from the cache
    and only the changing sentence has to be made. A whole line with a {placeholder} in the same sentence is made on the spot."""
    texts = []
    seen = set()
    openers = []
    for lines in dialogue.lines.values():
        for line in lines:
            if line.mature and not allow_mature:
                continue
            for text in (part.strip() for part in personalise(line.text, settings).split("||")):
                if not text:
                    continue
                if "{" in text:
                    openers.extend(s for s in sentences_of(text) if "{" not in s)
                    continue
                if text in seen:
                    continue
                seen.add(text)
                texts.append(text)
    for sentence in openers:
        if sentence and sentence not in seen:
            seen.add(sentence)
            texts.append(sentence)
    return texts


def build_voice_cache(app, out=print):
    kokoro = app.providers.get("kokoro")
    if kokoro is None or app.dialogue is None:
        out("The cloned voice is not set up.")
        return 1
    out("Loading the voice (the first time this downloads about 350 MB and tunes your recording)...")
    if not kokoro.wait_until_loaded(1800):
        out("NOT ready: %s" % (kokoro.failed_reason or "unknown problem"))
        return 1
    speed = speed_from_rate(app.settings.get("tts.rate", 0))
    texts = collect_texts(app.dialogue, bool(app.settings.get("speech.allow_mature", False)), app.settings)
    out("Making %d lines. Please wait..." % len(texts))
    failed = 0
    for number, text in enumerate(texts, 1):
        if not kokoro.render(text, speed):
            failed += 1
        if number % 25 == 0 or number == len(texts):
            out("  %d of %d" % (number, len(texts)))
    out("Done. %d lines ready%s." % (len(texts) - failed, (", %d failed (see logs\\errors.log)" % failed) if failed else ""))
    return 1 if failed else 0
