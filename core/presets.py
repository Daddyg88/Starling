"""One-press settings sets (0.96.285): Streaming, Quiet and Low graphics card.

Each preset is just a list of ordinary settings, so nothing here is new behaviour: it saves you flipping a dozen switches. Only settings that
exist and are safe to change are listed. Keybinds, accounts, tokens and her voice are never touched. Before a preset is applied the old
values are saved (settings 'presets.last'), so 'Undo last preset' puts everything back exactly."""
PRESETS = {
    "stream": {
        "label": "Streaming (clean language, steady chatter)",
        "values": {"speech.allow_mature": False, "personality.innuendo": False, "chitchat.frequency": "normal", "facts.frequency": "sometimes",
                   "personality.remarks": "sometimes", "mining.chatter": "normal", "streaming.talk_in_combat": True, "hologram.obs_capture": True},
    },
    "quiet": {
        "label": "Quiet (she only speaks when it matters)",
        "values": {"chitchat.frequency": "rarely", "facts.frequency": "off", "personality.remarks": "off", "mining.chatter": "quiet",
                   "personality.pet_names": False, "ask.scan_prompts": False, "ask.bio_prompts": False, "plans.ask": False},
    },
    "lowgpu": {
        "label": "Low graphics card use (for a busy 8 GB card)",
        "values": {"gpu.gentle": True, "llm.use_gpu": False, "stt.use_gpu": False, "gpu.limit_percent": 50, "gpu.guard": True,
                   "hologram.sparks": False, "hologram.flicker": False, "hologram.idle_loop": False},
    },
}
RESTART_KEYS = {"gpu.gentle", "stt.use_gpu", "gpu.limit_percent"}      # these only take effect after she restarts


def apply(settings, name):
    """Apply one preset. Returns the list of keys that changed (empty when the name is unknown or nothing changed)."""
    preset = PRESETS.get(name)
    if preset is None:
        return []
    before = {}
    changed = []
    for key, value in preset["values"].items():
        current = settings.get(key)
        if current != value:
            before[key] = current
            settings.set(key, value)
            changed.append(key)
    if changed:
        settings.set("presets.last", {"name": name, "before": before})
    return changed


def undo(settings):
    """Put back what the last preset changed. Returns the list of keys restored."""
    last = settings.get("presets.last")
    if not isinstance(last, dict) or not isinstance(last.get("before"), dict):
        return []
    restored = []
    for key, value in last["before"].items():
        settings.set(key, value)
        restored.append(key)
    settings.set("presets.last", {})
    return restored
