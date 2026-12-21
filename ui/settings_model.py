"""
What the dashboard lets you change - written as a plain LIST so it is easy to update.

TO ADD A NEW SETTING TO THE DASHBOARD: add one line to the right page in PAGES below.
    Field("tts.volume", "Volume", "choice", choices=VOLUME, help="How loud she is")
The window is built from this list automatically; you do not touch the window code.

Kinds of field:
    "choice"  a drop-down menu
    "toggle"  an on/off switch
    "text"    a box you type in
A choice is a list of (label, value) pairs: the label is what you see, the value is what is saved.

This file contains no window code, so it is easy to test and cannot crash the window.
"""

import json
from pathlib import Path
import re
from dataclasses import dataclass, field as dc_field
from typing import Callable, List, Optional, Union

from core import paths
from core.logger import get_logger
from mining import minerals
from tts.kokoro_tts import BUILT_IN_VOICES

log = get_logger("dashboard")


@dataclass
class Field:
    key: str                                   # where it lives in settings.json, e.g. "tts.volume"
    label: str
    kind: str                                  # "choice", "toggle" or "text"
    choices: Union[List, Callable, None] = None
    help: str = ""
    restart: bool = False                      # True = only takes effect after restarting the app
    placeholder: str = ""
    advanced: bool = False                     # shown under the page's collapsed "Advanced" button (see ADVANCED_KEYS)
    new: bool = False                          # carries a small NEW tag for a while (see NEW_KEYS)


@dataclass
class Page:
    id: str
    title: str
    blurb: str
    fields: List[Field] = dc_field(default_factory=list)
    parent: str = ""          # a page with a parent is shown as a section inside that page, not in the sidebar


# ---------------------------------------------------------------------------
# Lists of choices
# ---------------------------------------------------------------------------
VOLUME = [("Mute", 0)] + [("%d%%" % v, v) for v in range(10, 101, 10)]
SPEED = [("Very slow", -6), ("Slow", -3), ("Normal", 0), ("Fast", 3), ("Very fast", 6)]
GOT_AWAY = [("30 seconds", 30), ("1 minute", 60), ("2 minutes", 120), ("3 minutes", 180), ("5 minutes", 300)]
MOOD_LEVELS = [("1 - just arrived", 1), ("2", 2), ("3 - middle", 3), ("4", 4), ("5 - nearly the next mood", 5)]
MOODS = [("Infatuated (head over heels)", "Infatuated"), ("Close (very happy, loving)", "Close"), ("Friendly", "Friendly"),
         ("Neutral (calm, professional)", "Neutral"), ("Sarcastic (sassy)", "Sarcastic"), ("Frustrated", "Frustrated"),
         ("Upset (really angry)", "Upset")]
LISTEN_QUALITY = [("Fast (smallest)", "tiny.en"), ("Balanced", "base.en"), ("Accurate (slower)", "small.en"),
                  ("Best for accents (strong PC)", "medium.en")]
LLM_SIZES = [("Small (about 400 MB, fast, simple replies)", "small"), ("Better (about 2 GB, clearer replies)", "better"),
             ("High (about 4.7 GB, smartest, strong PC)", "high")]
SENSITIVITY = [("Automatic (recommended)", 0), ("Very sensitive (quiet room)", 0.008), ("Sensitive", 0.015),
               ("Normal", 0.025), ("Noisy room", 0.05)]
LOG_DETAIL = [("Normal", "INFO"), ("Detailed (for fixing problems)", "DEBUG"), ("Errors only", "WARNING")]
STYLES = [("Personality (banter, pet names, moods)", "personality"), ("Info only (plain and to the point)", "info")]
WARM = [("When the CPU is free (recommended)", "idle"), ("Off", "off")]
CHITCHAT = [("Rarely", "rarely"), ("Normal", "normal"), ("Often", "often"), ("Chatty", "chatty")]
REMARKS = [("Never", "off"), ("Rarely", "rare"), ("Sometimes", "sometimes"), ("Often", "often")]
AFFECTION = [("Never", 0), ("After 100 million", 100000000), ("After 500 million", 500000000),
             ("After 1 billion", 1000000000)]
from ui.screens import CHOICES as OVERLAY_SCREENS
PERCENTS = [("%d%%" % v, v) for v in range(0, 96, 5)]
OVERLAY_SIZES = [("Small", "Small"), ("Medium", "Medium"), ("Large", "Large")]
CHAT_WHO = [("Everyone", "everyone"), ("Subscribers and moderators", "subscribers"), ("Moderators only", "mods")]
CHAT_COOLDOWNS = [("15 seconds", 15), ("30 seconds", 30), ("45 seconds", 45), ("1 minute", 60), ("2 minutes", 120), ("5 minutes", 300)]
CHAT_CHIME_GAPS = [("5 minutes", 300), ("10 minutes", 600), ("20 minutes", 1200), ("30 minutes", 1800)]
CHAT_GAPS = [("5 seconds", 5), ("10 seconds", 10), ("20 seconds", 20), ("30 seconds", 30), ("1 minute", 60)]
ROUTE_MAP_MODES = [("While I have a route (recommended)", "route"), ("Always", "always"), ("Never", "off")]
EDGE_PERCENTS = [("%d%%" % v, v) for v in range(0, 41)]
MINERAL_CHOICES = minerals.choices()      # every mineral, metal and ice you can mine (mining/minerals.py)
MINING_CHATTER = [("Quiet (first of each, every 10 tonnes)", "quiet"), ("Normal (every 5 tonnes, a few cheers)", "normal"),
                  ("Chatty (every 3 tonnes, lots of cheers)", "chatty")]
MOOD_MODES = [("Automatic (follows what I do in the game)", "auto"), ("Fixed (always the mood below)", "fixed"),
              ("Random (a new mood every 20 minutes)", "random")]
RANDOM_EVERY = [("10 minutes", 10), ("20 minutes", 20), ("30 minutes", 30), ("60 minutes", 60)]
PTT_MODES = [("Off (say her name instead)", "off"), ("Hold the button while I talk", "hold"),
             ("Press once to start, again to stop", "toggle")]
HONK_MODES = [("Off", "off"), ("Primary fire button", "primary"), ("Secondary fire button", "secondary")]
FACT_FREQUENCY = [("Never", "off"), ("Rarely (about every 30 minutes)", "rarely"), ("Sometimes (about every 15 minutes)", "sometimes"),
                  ("Often (about every 8 minutes)", "often"), ("Very often (about every 4 minutes)", "very_often")]
FACT_TOPICS = [("Everything", "all"), ("Elite Dangerous lore and history", "elite"), ("Real space and the galaxy", "real"),
               ("Planet and star types", "planets")]
RECORD_SECONDS = [("10 seconds", 10), ("20 seconds", 20), ("30 seconds", 30), ("45 seconds", 45), ("60 seconds", 60)]
RECORD_COUNTDOWN = [("3 seconds", 3), ("5 seconds", 5), ("10 seconds", 10)]
RANGE_MARGIN = [("Full range (100%)", 1.0), ("Safe (95%)", 0.95), ("Safer, with cargo (90%)", 0.9), ("Heavy cargo (85%)", 0.85), ("Very heavy (80%)", 0.8)]
ROUTE_EFFICIENCY = [("Fewest jumps (40)", 40), ("Balanced (60)", 60), ("Most neutron stops (80)", 80), ("Strict neutron route (100)", 100)]
SUPERCHARGE = [("Normal (x4)", 4), ("Special (x6)", 6)]
NORMAL_UNDER = [("500 light years", 500), ("1000 light years", 1000), ("1500 light years", 1500), ("2500 light years", 2500), ("Never (always neutron)", 0)]
MERIT_POWERS = [("From the game (what the journal says)", "")] + [(p, p) for p in (
    "Aisling Duval", "Archon Delaine", "Arissa Lavigny-Duval", "Denton Patreus", "Edmund Mahon", "Felicia Winters",
    "Jerome Archer", "Li Yong-Rui", "Nakato Kaine", "Pranav Antal", "Yuri Grom", "Zemina Torval")]
WATCHER_ATTITUDE = [("Friends: always kind and funny", "friends"), ("Follow her own mood", "mood")]
WATCHER_REPLY = [("Every time", "always"), ("Often", "often"), ("Sometimes", "sometimes"), ("Never", "never")]
ANSWER_TIMES = [("5 seconds", 5), ("8 seconds", 8), ("10 seconds", 10), ("15 seconds", 15), ("20 seconds", 20)]
MESSAGE_CHANNELS = [("Direct messages only", "direct"), ("Direct, friends, wing and squadron", "direct_plus"),
                    ("Everything, including local and system chat", "all")]
HOLOGRAM_SIZES = [("Small (75%)", 75), ("A bit smaller (90%)", 90), ("Normal (100%)", 100), ("A bit bigger (120%)", 120), ("Big (150%)", 150)]
HOLOGRAM_BOUNCE = [("None", 0), ("Small", 25), ("Medium (default)", 50), ("Big", 75), ("Full (the old size)", 100)]
HOLOGRAM_IDLE = [("Calm (every 1.5 to 3 minutes)", 100), ("Normal (default)", 40), ("Lively", 20)]
HOLOGRAM_MOUTH = [("Small", 35), ("Medium (default)", 55), ("Wide", 80), ("Full", 100)]
SEXES = [("Not specified", "neutral"), ("Male", "male"), ("Female", "female")]
VOICES = ([("Her own cloned voice", "")]
          + [("%s - female" % n, k) for k, n in BUILT_IN_VOICES.items() if k.startswith("af_")]
          + [("%s - male" % n, k) for k, n in BUILT_IN_VOICES.items() if k.startswith("am_")]
          + [("%s - British female" % n, k) for k, n in BUILT_IN_VOICES.items() if k.startswith("bf_")]
          + [("%s - British male" % n, k) for k, n in BUILT_IN_VOICES.items() if k.startswith("bm_")])


def _chat_actions():
    from streaming.chat import ACTIONS
    return ACTIONS


def microphone_choices(lister=None):
    """[("Windows default", ""), ("Headset Microphone (USB)", "Headset Microphone (USB)"), ...]"""
    if lister is None:
        from stt.microphone import list_microphones as lister
    found = [("Windows default", "")]
    seen = set()
    try:
        for _number, name in lister():
            if name not in seen:           # Windows lists the same microphone several times
                seen.add(name)
                found.append((name, name))
    except Exception:
        log.exception("Could not list microphones for the dashboard")
    return found


_VERSION_TAIL = re.compile(r"\.\d+\.\d+$")


def preset_choices(folder=None):
    """The control presets Elite has saved, for the Keybinds page drop-downs:
    [("Automatic (she works it out)", ""), ("HCS Custom", "HCS Custom"), ("MCUSTOM", "MCUSTOM"), ...]"""
    found = [("Automatic (she works it out)", "")]
    try:
        from control import binds
        folder = folder if folder is not None else binds.bindings_folder()
        names = {}
        if folder is not None and Path(folder).is_dir():
            for path in sorted(Path(folder).glob("*.binds")):
                name = _VERSION_TAIL.sub("", path.name[:-len(".binds")])
                names.setdefault(name.lower(), name)
        for name in sorted(names.values(), key=str.lower):
            found.append((name, name))
    except Exception:
        log.exception("Could not list the Elite control presets for the dashboard")
    return found


def voicepack_choices(folder=None):
    folder = folder or paths.VOICEPACKS_DIR
    found = []
    try:
        for child in sorted(folder.iterdir()):
            info = child / "pack.json"
            if child.is_dir() and (info.exists() or (child / "dialogue.json").exists()):
                name = child.name
                try:
                    name = json.loads(info.read_text(encoding="utf-8")).get("name") or child.name
                except (OSError, ValueError):
                    pass
                found.append(("%s" % name, child.name))
    except OSError:
        pass
    return found or [("Default", "default")]


# These pages are not in the sidebar: they appear as a section inside the page named on the right.
SECTION_OF = {"listening": "voice", "controls": "game", "chat": "personality", "memory": "personality",
              "bookmarks": "navigation", "redalert": "combat", "hack": "onfoot"}


# ---------------------------------------------------------------------------
# THE DASHBOARD CONTENT - edit here
# ---------------------------------------------------------------------------
PRESET_CHOICES = [("Choose one...", ""), ("Streaming (clean language, steady chatter)", "stream"), ("Quiet (she only speaks when it matters)", "quiet"),
                  ("Low graphics card use (for a busy 8 GB card)", "lowgpu"), ("Undo the last preset", "undo")]
_reaction_rows = None


def reactions_page():
    """'What she reacts to' (0.96.285): one speak / quiet / ignore choice for every event she can talk about, plus the presets. Built from the event
    files and config/events.json, so a new event shows up here by itself."""
    global _reaction_rows
    if _reaction_rows is None:
        try:
            from core.event_modes import reaction_list
            from core.settings import load_event_config
            from events.registry import load_registry
            _reaction_rows = reaction_list(load_event_config(), load_registry())
        except Exception:
            log.exception("Could not build the 'What she reacts to' list")
            _reaction_rows = []
    from core.event_modes import CHOICES
    fields = [Field("presets.apply", "Settings set (preset)", "choice", PRESET_CHOICES,
                    help="Changes a group of ordinary settings in one go: Streaming, Quiet, or Low graphics card use. Press Save afterwards. 'Undo the last preset' puts the old values back. Keybinds, accounts and her voice are never touched.")]
    for name, label, note in _reaction_rows:
        fields.append(Field("events.modes." + name, label, "choice", CHOICES,
                            help=(note + ". " if note else "") + "Quiet = she remembers it but says nothing. Ignore = she does not pass it on at all. Safety warnings always speak."))
    return Page("reactions", "What she reacts to", "A choice for every event she can talk about. Each one can be spoken (normal), quiet (remembered, not spoken) or ignored. "
                "The presets at the top set a whole group of switches in one go.", fields)


def build_pages(mic_lister=None, pack_folder=None):
    pages = [
        Page("setup", "Get started", "A short checklist for the first time. Work down the list: a tick means that part is ready, and anything else has a button that fixes it or tells you what to do.", []),
        Page("keybinds", "Keybinds", "Elite lets each group of controls use its own PRESET (look at the top of each controls page in Elite: Options > Controls, where it says PRESETS). "
             "Choose the preset for each group from the list (she lists every preset saved in Elite's controls folder, and the name must match the one the game shows at the top of that controls page). Leave a box on Automatic and she works it out. Restart Starling after changing one. "
             "Press Check my Elite keys below to see which files she found and which commands still have no key. She only gives you the list of missing keys; you set them yourself in Elite and she never changes any of your keys.", [
            Field("keybinds.ship", "Ship controls preset", "choice", preset_choices, restart=True,
                  help="Flying, panels, galaxy map, scanners. Empty = the one Elite starts with"),
            Field("onfoot.preset", "On foot controls preset", "choice", preset_choices, restart=True,
                  help="Walking, weapons, emotes, suit tools. Empty = she looks for it"),
            Field("keybinds.srv", "SRV controls preset", "choice", preset_choices, restart=True,
                  help="The surface vehicle. Empty = same file as the ship"),
            Field("keybinds.fighter", "Ship-launched fighter preset", "choice", preset_choices, restart=True,
                  help="Fighter orders and flying a fighter. Empty = same file as the ship"),
            Field("keybinds.multicrew", "Multicrew preset", "choice", preset_choices, restart=True,
                  help="Flying with another commander. Empty = same file as the ship"),
        ]),
        Page("voice", "Voice", "How she sounds when she speaks.", [
            Field("speech.enabled", "She speaks aloud", "toggle", help="Turn her voice on or off"),
            Field("tts.volume", "Volume", "choice", VOLUME),
            Field("tts.rate", "Speaking speed", "choice", SPEED),
            Field("tts.warm_cache", "Get new lines ready in the background", "choice", WARM,
                  help="Makes her new sentences ahead of time, only when you are docked or the game is off, so she answers faster"),
            Field("tts.worker", "Run her voice in a program of its own (safer)", "toggle", restart=True,
                  help="A crash in her voice part then cannot close Starling: she starts it again by herself, and the voice's graphics-card files can never clash with the listening ones. Switch off to run her voice inside Starling like before"),
            Field("tts.voice", "Voice", "choice", VOICES,
                  help="All free and offline. A new voice downloads once (small) the first time you use it"),
        ]),
        Page("listening", "Listening", "How she hears you, including push-to-talk (use the Learn button at the bottom to pick your button).", [
            Field("stt.enabled", "Listen when the app starts", "toggle", restart=True),
            Field("stt.microphone", "Microphone", "choice", lambda: microphone_choices(mic_lister), restart=True,
                  help="Pick the microphone you talk into"),
            Field("stt.model", "Listening quality", "choice", LISTEN_QUALITY, restart=True,
                  help="Bigger understands accents better but uses more memory and CPU (the Best one downloads about 1.5 GB once)"),
            Field("stt.use_gpu", "Listen on the graphics card (NVIDIA)", "toggle", restart=True,
                  help="Needs 'Run her voice on the graphics card' done once (Voice page). If the card cannot do it she uses the processor by herself"),
            Field("stt.worker", "Listen in a program of its own (safer)", "toggle", restart=True,
                  help="A crash in the listening part then cannot close Starling: she starts it again by herself. Switch off to listen inside Starling like before"),
            Field("stt.energy_threshold", "Microphone sensitivity", "choice", SENSITIVITY, restart=True),
            Field("stt.wake_phrase", "Wake word", "text", restart=True,
                  placeholder="Leave empty to use her name",
                  help="What you say to get her attention. Empty = her name"),
            Field("stt.require_wake", "Only react when I say her name", "toggle"),
            Field("stt.wake_interrupts", "Saying her name makes her stop talking", "toggle",
                  help="While she is speaking she keeps one ear open: if you say her name (a short phrase, like 'Starling, stop' or 'Starling, what is my fuel') she stops and listens. She stops about a second after you finish the phrase. Her safety warnings are never cut off. If you use speakers and she sometimes stops by herself, or the PC is weak, turn this off or use headphones"),
            Field("stt.name_wait_seconds", "Wait after her name on its own", "choice", [("Off", 0), ("3 seconds", 3), ("6 seconds (recommended)", 6), ("10 seconds", 10)],
                  help="If you say her name, pause, and then say the rest ('Starling... I need this'), she takes the next thing you say as the command. She says 'Yes?' first"),
            Field("stt.end_silence_ms", "Pause that ends a sentence", "choice", [("Short (quick replies)", 400), ("Normal", 550), ("Longer (slow talkers)", 800), ("Longest", 1100)], restart=True,
                  help="How long you can be quiet in the middle of a sentence before she thinks you have finished. Longer is kinder to slow talkers but she answers a little later"),
            Field("stt.reply", "She answers when she hears me", "toggle"),
            Field("ptt.mode", "Push-to-talk", "choice", PTT_MODES,
                  help="With push-to-talk you do not need to say her name"),
            Field("ptt.button", "Push-to-talk button", "text", placeholder="Use the Learn button below",
                  help="A keyboard key, mouse side button or joystick button (your X52)"),
            Field("ptt.beep", "Beep when the microphone opens", "toggle"),
            Field("speech.ptt_interrupts", "She stops talking when I press the button", "toggle",
                  help="Pressing push-to-talk cuts her off so she can hear you. A safety warning is never cut off"),
            Field("ptt.skip_wake", "No need to say her name with push-to-talk", "toggle"),
        ]),
        Page("controls", "Controls", "Voice commands and your joystick. (Push-to-talk is on the Listening page, under Voice.)", [
            Field("commands.enabled", "Voice commands", "toggle",
                  help="Say things like 'lower the landing gear' and she presses your key"),
            Field("commands.ask_guess", "Ask 'did you mean...?' when unsure", "toggle",
                  help="When what she heard is close to a command but not sure enough to act, she asks. Say yes (no need for her name) and she does it and remembers"),
            Field("commands.freeform_shadow", "Learn to understand your own words (guesses only)", "toggle",
                  help="When she does not know what you said, she asks her AI chat which command you probably meant and WRITES THE GUESS DOWN. She does not press anything or say anything. It needs the AI chat switched on. The guesses go into the diagnostics zip so we can see how well it works"),
            Field("quiz.enabled", "The quiz (\"ask me a quiz question\")", "toggle",
                  help="Say 'ask me a quiz question' for one question about Elite or space, or 'quiz me' for a round of five. She reads three answers; say one (or 'the first one'), or say hint, skip or stop the quiz. No wake word is needed for the answer while a question is open. Off = she does not start quizzes"),
            Field("commands.confirm", "She says what she did", "toggle",
                  help="Off = she only speaks up when something goes wrong"),
            Field("commands.require_game_focus", "Only press keys while Elite is in front", "toggle",
                  help="Safety: stops her typing into your browser or Discord. Leave this on"),
            Field("voidcompass.enabled", "Control Void Compass overlays by voice", "toggle",
                  help="'Show the cargo overlay', 'hide all overlays'. In Void Compass switch on Settings > Integrations > Local API and Allow control"),
            Field("voidcompass.port", "Void Compass Local API port", "text", placeholder="7380",
                  help="Only change this if you changed it in Void Compass (it is 7380 out of the box)"),
            Field("watcher.enabled", "Answer the Watcher from Void Compass", "toggle",
                  help="When his voice is on in Void Compass she answers him in her mood. Needs the Local API on, as above"),
            Field("watcher.attitude", "Her attitude to the Watcher", "choice", WATCHER_ATTITUDE,
                  help="Friends: she is always kind and funny to him, whatever mood she is in with you. Or let her answer in her current mood"),
            Field("watcher.reply", "How often she answers him", "choice", WATCHER_REPLY),
            Field("watcher.hush", "Ask Void Compass to keep the Watcher quiet while she talks", "toggle",
                  help="Needs a recent Void Compass (it has a 'hush' call). If your version has none she notices and stops asking"),
            Field("watcher.wait_for_calm", "Make the Watcher wait for a calm moment", "toggle",
                  help="If he speaks while she is talking, during a warning, in a fight or while jumping, she cuts him off and he repeats it later"),
            Field("recorder.seconds", "Button recorder: how long it records", "choice", RECORD_SECONDS,
                  help="Use the Record my buttons button below. It watches your HOTAS and writes down what you press and when"),
            Field("recorder.countdown", "Button recorder: countdown before it starts", "choice", RECORD_COUNTDOWN),
        ]),
        Page("chat", "Chat and facts", "She asks you questions and shares things she has read. She needs listening switched on to hear your answers.", [
            Field("facts.frequency", "How often she offers a fact", "choice", FACT_FREQUENCY,
                  help="She offers when you arrive in a system. She asks first; say yes or no. Say 'Starling, tell me a fact' any time"),
            Field("facts.topics", "What the facts are about", "choice", FACT_TOPICS),
            Field("ask.answer_seconds", "How long she waits for your answer", "choice", ANSWER_TIMES,
                  help="No answer in time counts as ignoring her (and for facts, as a no)"),
        ]),
        Page("combat", "Combat", "Fighting: what she says, and the helpers that press keys for you.", [
            Field("talk.combat", "She comments on combat", "toggle",
                  help="Ship names, bounties, wanted targets, interdictions, wings and kills. Off = quiet, but safety warnings (under attack, shields, heat, hull) are never silenced"),
            Field("subtarget.press_ahead", "Sub targeting: press ahead on big ships", "toggle",
                  help="OFF by default since 0.92.8: in Benny's real game the game ignored most quick presses, so she overshot the part. On = on a ship with many weapons she presses Next Subsystem quickly without waiting for each answer, then steps back. Off = one careful press at a time, which stops exactly on the part. Press-ahead also uses your Previous Subsystem key if you have one set"),
            Field("controls.status_waits", "Controls: wait for the game's screen change, not a fixed time", "toggle",
                  help="After backing out of a screen or reopening a panel she now watches Status.json and carries on the moment the screen has changed (with a short minimum wait). Saves up to a second per step. Off = the old fixed waits. If Status.json cannot be read she always uses the old waits."),
            Field("subtarget.try_previous", "Sub targeting: try Previous Subsystem first (experiment)", "toggle",
                  help="Off by default: in the first real run Previous Subsystem always landed on the FSD Interdictor, which did not help and cost about 0.6 s. When on, and no part is selected yet, she presses Previous Subsystem ONCE first, because the game's list wraps round and the part you want may be near the end. Every try is written down (data/subtarget_experiment.jsonl, sent only in a diagnostics zip you send) so we can see whether it is worth keeping."),
            Field("combat_assist.pips", "Combat: pips to weapons while I fire", "toggle",
                  help="While your hardpoints are out she puts the pips in weapons when you hold a fire button, and back to systems and engines when you let go. Uses your Primary/Secondary fire buttons from Elite"),
            Field("combat_assist.pips_analysis", "Combat: also in analysis mode while mining (mining lasers)", "toggle",
                  help="The same pips to weapons while you hold a fire button, but when the cockpit is in analysis mode while you are mining. The Discovery and Composition scanners never get auto pips"),
            Field("combat_assist.pips_skip_groups", "Combat: fire groups with NO auto pips (for example C)", "text",
                  help="The manifest scan neutraliser, scanner scrambler and other utility items are held with the same fire button as a weapon, so she would put the pips in weapons for them. Put them in their own fire group in Elite, then type that group's letter here (A to H, several allowed: C, D). In those groups she never moves the pips. Empty = every group gets auto pips"),
            Field("combat_assist.x52_trigger", "Joystick trigger counts as fire 1 and 2 (any HOTAS)", "toggle",
                  help="Buttons 1 and 2 of your flight stick (any make: X52, X56, Warthog, T16000M, VKB, Virpil...) (both trigger stages) always send pips to weapons, even if Elite's controls do not list them"),
            Field("combat_assist.heat_sink", "Combat: deploy a heat sink when overheating", "toggle",
                  help="Elite does not share the heat percentage, so she uses the game's own overheat warning (about 100%). Never while docked, landed or scooping"),
        ]),
        Page("redalert", "Red alert", "Say 'red alert' (or press the button below) and she stops chatting (no idle talk, pet names or remarks; warnings and answers stay) the cockpit goes to combat mode and a small RED ALERT shows at the bottom of the screen. Say 'stand down' or 'all clear' to end it. It is never saved: restarting her ends it. The banner needs Elite in Borderless or Windowed mode.", [
            Field("red_alert.minutes", "Stand down by itself after", "choice", [("Never", 0), ("10 minutes", 10), ("20 minutes", 20), ("30 minutes", 30), ("60 minutes", 60)],
                  help="So red alert cannot be left on by mistake"),
            Field("red_alert.combat_mode", "Switch the cockpit to combat mode", "toggle", help="Presses your HUD mode key, only if the cockpit is in analysis mode. Needs a keyboard key on Cockpit Mode / HUD mode"),
            Field("red_alert.auto_power_plant", "Pick the power plant once the target is scanned", "toggle", help="While red alert is on, when your scan of a locked ship finishes she presses your Next Subsystem key until its power plant is selected (the same as saying 'target power plant'). Once per ship. Needs a keyboard key on Next Subsystem"),
            Field("red_alert.banner", "Show RED ALERT on screen", "toggle", help="A small see-through RED ALERT at the bottom centre, just under the Disembark button. It does not take clicks or the keyboard. Elite must be in Borderless or Windowed mode"),
            Field("red_alert.size", "Size of the RED ALERT text", "choice", [("Small", "Small"), ("Medium", "Medium"), ("Large", "Large")]),
        ]),
        Page("hack", "Base hack (EOC mapping game)", "A game for settlements. Walk up to a base on foot and say 'start hack': Starling 'hacks' it for the East Orion Company, which really means she watches the radar in the corner of the screen and writes down where the terminals, gun posts, ammo and recharge points are. A small green progress panel shows on screen with an old modem sound. You get a chapter of her story each time, her mood goes up a little, and she suggests the next base to do. Nothing is sent anywhere: it all goes into the diagnostics zip (data/radar_points.json). Needs Elite in Windowed or Borderless mode.", [
            Field("hack.enabled", "Base hack game", "toggle", help="Turns the whole thing on or off (say 'start hack', 'stop hack', 'how is the hack going')"),
            Field("hack.announce", "Tell me when a base has not been mapped", "toggle", help="When you step out near a base nobody has mapped, she says so once and explains what to do"),
            Field("hack.overlay", "Show the progress panel on screen", "toggle", help="A small green box that never takes clicks or the keyboard. It never shows coordinates"),
            Field("hack.position", "Where the panel goes", "choice", [("Left (under the radar)", "Left"), ("Right", "Right"), ("Top middle", "Top")]),
            Field("hack.size", "Size of the panel", "choice", [("Small", "Small"), ("Medium", "Medium"), ("Large", "Large")]),
            Field("hack.sound", "Old modem sound", "choice", [("Off", "Off"), ("Quiet", "Quiet"), ("Normal", "Normal"), ("Loud", "Loud")], help="Plays when the hack starts, and a small chirp each time she finds something new"),
            Field("hack.minutes", "Longest a hack can run", "choice", [("5 minutes", 5), ("10 minutes", 10), ("15 minutes", 15), ("20 minutes", 20)]),
            Field("hack.mood", "A finished hack lifts her mood", "toggle", help="Only while she is on Automatic mood"),
            Field("hack.next_target", "Suggest the next base to hack", "toggle", help="Asks Spansh (spansh.co.uk) for the nearest base of a type that has not been mapped. Sends only your system name"),
        ]),
        Page("onfoot", "On foot", "Voice control for everything on foot. Say 'suit shields', 'torch', 'next grenade type', 'select EMP grenades', 'use a health pack', 'use a battery', 'helmet night vision', 'energy link', 'crouch', 'wave'... Each needs a keyboard key in Elite's on-foot controls. Emote words are in config/emotes.json (docs/PHASE6_GUIDE.md).", [
            Field("onfoot.auto_shields", "On foot: raise my suit shields when I draw a weapon or take damage", "toggle",
                  help="Presses your Toggle Shields key once. Elite has only a toggle and does not say if the shields are up, so if they were already up they go down (say 'suit shields' to flip them back). Needs a keyboard key for Toggle Shields. In a fight (a combat bond, a bounty or damage) she keeps them up for 2 minutes and does not lower them when you holster; otherwise they go down when you holster. The game has no combat-zone flag, so she cannot raise them before the first sign of a fight"),
            Field("onfoot.auto_health", "On foot: use a medical pack when my health is 20% or lower", "toggle",
                  help="Presses your Health Pack key. Only if your backpack still has one (read from Backpack.json). Waits 6 seconds between uses"),
            Field("onfoot.auto_battery", "On foot: use an energy cell when my suit energy is 20% or lower", "toggle",
                  help="Uses the suit energy if the game puts it in Status.json (the log says if she found it). If it does not, she falls back to the first loss of health as the sign your shields are gone. Only if your backpack still has an energy cell. Waits 25 seconds between uses"),
            Field("onfoot.last_grenade_callout", "On foot: tell me when I throw my last grenade of a type", "toggle",
                  help="Reads your backpack counts (Backpack.json). Low ammo for guns cannot be called out because the game does not share ammo"),
        ]),
        Page("exploration", "Exploration", "Scanning, discoveries, fuel scooping and the honk.", [
            Field("talk.exploration", "She comments on exploration", "toggle",
                  help="Scans of interesting bodies, signals, codex finds, exploration data sales and fuel scooping. Off = quiet, safety warnings are never silenced"),
            Field("exploration.hge_hint", "Tell me which High Grade Emissions materials a system is likely to give", "toggle",
                  help="When you arrive in a system she checks the controlling faction's allegiance and state (Boom, Expansion, War, Outbreak...) and says which materials are likely"),
            Field("materials.fill_callout", "Tell me how full a material store is (\"82 percent full on iron\")", "toggle",
                  help="After you pick up materials she says how full the fullest ones are. Never more than one line every 25 seconds, and only when a store has grown by 10 points since she last said it"),
            Field("synthesis.callout", "Say something when I synthesise (ammo, repairs, FSD boost, limpets...)", "toggle",
                  help="One short line after you synthesise, never more than one every 15 seconds. She also nods on the hologram"),
            Field("materials.fill_min_percent", "Only mention a material that is at least this many percent full", "text", placeholder="25",
                  help="0 = mention them all. 100 = only when a store is completely full"),
            Field("regions.announce", "Announce the galaxy region I enter", "toggle",
                  help="Says the region's name when you jump into a new one, and when it is your first time there"),
            Field("ask.scan_prompts", "Ask if we should scan valuable planets", "toggle",
                  help="Earth-like worlds, water worlds and other good finds. Saying nothing costs a little mood; saying no does not"),
            Field("nomad.stow_hardpoints", "Put the hardpoints away when the Nomad docks", "toggle",
                  help="When you recover the Nomad she retracts your hardpoints a moment later, if they are out"),
            Field("autohonk.mode", "Auto honk when I arrive in a system", "choice", HONK_MODES,
                  help="She holds your fire button for a few seconds. Pick the fire button your Discovery Scanner is on "
                       "(it needs a keyboard key as well as any joystick button)"),
        ]),
        Page("exobiology", "Exobiology", "Biological samples on planets.", [
            Field("talk.exobiology", "She comments on exobiology", "toggle",
                  help="The value on the first sample, what it is on the second, and selling biological data. Off = quiet"),
            Field("exobiology.distance_alert", "Tell me when I'm far enough from the last sample", "toggle",
                  help="After a sample she watches how far you walk and says when you can take the next one (the distance depends on the species)"),
            Field("exobiology.distance_beep", "Beep as well", "toggle", help="Two short beeps (Windows) just before she speaks"),
            Field("exobiology.guess", "Guess what lives on a planet", "toggle",
                  help="After the system scanner she guesses which species could be there (from temperature, gravity, atmosphere and so on) and what it might be worth. After the surface scan she corrects the guess"),
            Field("exobiology.top_hint", "Say when a top ten species might be there", "toggle",
                  help="'You might find Stratum Tectonicas on that planet, it might be worth a scan'. At most three times in a system"),
            Field("exobiology.looks", "Joke about how each kind of life looks (first sample)", "toggle",
                  help="After the first sample of a species she may make a short joke about its shape. With 'Flirty and naughty' on, most of them are cheeky innuendo"),
            Field("exobiology.progress", "Say how far my codex has got", "toggle",
                  help="After a species you had never logged is finished: how many species are in your codex and which kinds you have never sampled (named once only three or fewer are left)"),
            Field("ask.bio_prompts", "Wonder aloud about planets with life", "toggle",
                  help="She says 'shall we go and see what's down there?'. No answer is needed and it never changes her mood"),
            Field("personality.affection_credits", "Gets affectionate when rich", "choice", AFFECTION,
                  help="When the exobiology data you carry is worth more than this"),
        ]),
        Page("mining", "Mining", "Pick the ten minerals she gets EXCITED about (she calls them out with a cheer). Osmium, palladium, bromellite "
             "and benitoite get a calmer mention. Everything else, gold and silver included, she keeps quiet about.", [
            Field("talk.mining", "She comments on mining", "toggle",
                  help="Prospector results, refining, cracked cores and depleted rocks. Off = quiet"),
            Field("mining.merit", "Find merit mining spots (\"I want to go merit mining\")", "toggle",
                  help="Looks on Spansh for a system your Power controls with a pristine metallic ring and a station wanting 2000+ tonnes, then asks 'the first one or the second one?' and plots the route"),
            Field("merit.power", "Your Power for merit mining", "choice", MERIT_POWERS,
                  help="Leave on 'From the game' and she reads it from the journal when you load the game while pledged"),
            Field("mining.destination_reminder", "Tell me the station when I reach the system she plotted", "toggle",
                  help="After she plots a route for selling, buying or merit mining, she names the station when you jump into that system"),
            Field("mining.limpet_reminder", "Remind me to buy limpets when I dock", "toggle",
                  help="Only if the ship you are flying has a refinery, a collector limpet controller and cargo racks, and you carry fewer than 100 limpets"),
            Field("mining.chatter", "How chatty she is while you refine", "choice", MINING_CHATTER,
                  help="She does not call out every tonne: the first of each good mineral, then every few tonnes"),
        ] + [Field("mining.fav%d" % n, "Excited about #%d" % n, "choice", MINERAL_CHOICES) for n in range(1, 11)]),
        Page("trading", "Trading", "Buying and selling, shopping and prices.", [
            Field("talk.trading", "She comments on trading and shopping", "toggle",
                  help="Market sales and purchases, buying a new ship or module. Off = quiet"),
            Field("mining.prices", "Online lookups: best prices and nearest services", "toggle",
                  help="Ask her 'where should I sell the platinum', 'where can I buy tritium' or 'where is the nearest black market / repair / record cleaner'. Uses the free Ardent and Spansh sites (needs internet, no sign-up). Off = she never goes online for these; everything else works without internet"),
        ]),
        Page("antixeno", "Anti-Xeno", "Fighting the Thargoids.", [
            Field("talk.antixeno", "She calls out Thargoid ships", "toggle",
                  help="When you target a Thargoid (scout, cyclops, basilisk, medusa, hydra, orthrus...) she names it. Off = quiet, safety warnings are never silenced"),
        ]),
        Page("navigation", "Navigation", "Routes. Pick a star in the galaxy map and say 'take me there' (or 'take me here', 'go there', 'plot it', 'how far is it'): under 1500 light years she plots a normal route, over it a neutron route. Or say 'Starling, plot a neutron route to Colonia'. For neutron routes she asks Spansh (spansh.co.uk) and copies each waypoint to your clipboard for the galaxy map search.", [
            Field("neutron.enabled", "Neutron route plotter", "toggle"),
            Field("engineers.neutron_over_ly", "Engineer farther than this many light years: neutron route", "text", placeholder="1000",
                  help="\"Take me to Felicity Farseer\": closer than this she uses the galaxy map plotter, farther she asks Spansh for a neutron route"),
            Field("dssa.neutron_over_ly", "DSSA carrier farther than this many light years: neutron route", "text", placeholder="1500",
                  help="\"Plot me a route to the nearest DSSA in the Norma Expanse\": closer than this she uses the galaxy map plotter, farther she asks Spansh for a neutron route"),
            Field("titans.talk", "Titan routes: tell the Thargoid war story on the way", "toggle",
                  help="Say 'plot me a route to the nearest titan' or 'take me to Thor'. On each jump she tells a piece of the war, and on the last jump she says when that Titan was destroyed"),
            Field("guardian.auto_plot_key", "Guardian vessel blueprints: plot the structure when the ancient key is aboard", "toggle",
                  help="Say 'plot me a route to the guardian vessel blueprint'. She sends you to the beacon, and a few seconds after the ancient key comes aboard she tells you and plots the second stop"),
            Field("neutron.destination", "My destination", "text", placeholder="e.g. Colonia",
                  help="Say 'plot a neutron route to my destination' and she uses this"),
            Field("neutron.jump_range", "Jump range in light years (0 = work it out)", "text", placeholder="0",
                  help="0 uses your ship's range from Elite, reduced by the setting below. Type your own laden range if she gets it wrong"),
            Field("neutron.range_margin", "Safety margin on the range", "choice", RANGE_MARGIN,
                  help="Elite's own figure is for an empty ship. Lower it if you carry cargo"),
            Field("neutron.efficiency", "Route style", "choice", ROUTE_EFFICIENCY),
            Field("neutron.supercharge", "Neutron boost", "choice", SUPERCHARGE,
                  help="Leave on Normal unless you know your ship gets x6. The Caspian Explorer is switched to x6 for you (next setting)"),
            Field("neutron.auto_x6", "Use x6 automatically in the Caspian Explorer", "toggle",
                  help="The Caspian is the only ship that gets the x6 boost, so when you fly it she plots with x6 and ignores the setting above"),
            Field("neutron.emergency", "Emergency protocol when Spansh can't find me", "toggle",
                  help="If Spansh does not know the system you are in, she finds the nearest landmark that it does know (using EDAstro), "
                       "plots a course there in the game, and plots the neutron route from there. You can also say 'emergency protocol'"),
            Field("neutron.clipboard", "Copy the next waypoint to my clipboard", "toggle",
                  help="Then in the galaxy map: click search, Ctrl+V, Enter, and plot"),
            Field("neutron.auto_plot", "Plot each waypoint in the galaxy map for me", "toggle",
                  help="She runs the galaxy map macro by herself after a route is made and after each supercharge. "
                       "You can always say 'plot the next waypoint'. Needs the keys in Elite's controls (see the guide)"),
            Field("neutron.local_first", "Use her own neutron plotter first (Spansh is the backup)", "toggle",
                  help="Needs the neutron list (data/neutron_stars.csv.gz, see the guide). She plots from her own list in about a second, "
                       "and still asks Spansh if her own list can't do it. On by default. Off = Spansh first, her own list only as the backup"),
            Field("neutron.fuel_watch", "Fuel watch on a route (tells you when to scoop)", "toggle",
                  help="On a plotted route she works out what a jump costs from your own jumps, says at plot time if the tank will not cover the route, says 'scoop here' at a scoopable star when the tank is low, and warns at a star you cannot scoop when only a few jumps of fuel are left"),
            Field("neutron.fuel_stops", "Plan fuel stops into long neutron routes", "toggle",
                  help="When the tank would run low before the next neutron star, she asks EDSM (a public map) for a star you can scoop near it and puts it in the route as an extra stop. Only star positions are sent, nothing about you. If EDSM can't be reached the route is left alone"),
            Field("neutron.compare_log", "Check her own plotter against Spansh in the log", "toggle",
                  help="After Spansh answers she quietly plots the same trip with her own list and writes both jump counts to the log, "
                       "so you can see how close she is. Nothing is sent anywhere. Needs the neutron list"),
            Field("neutron.normal_under_ly", "Normal route instead of neutron under (light years)", "choice", NORMAL_UNDER,
                  help="When you say 'take me there' (or 'plot a route to my target'), a destination closer than this gets an ordinary route in the galaxy map "
                       "and she says 'Route plotted'. Further away she plots a neutron route and says 'Neutron route plotted'. "
                       "Saying the word neutron ('plot a neutron route to ...') always plots a neutron route"),
            Field("neutron.announce", "She tells me the next waypoint", "toggle"),
        ]),
        Page("overlays", "Overlays", "Everything that draws on top of the game, in one place. Drag the coloured boxes on the picture to where you want them on your screen: they are saved the moment you let go and the real overlay moves to match. The picture is a drawing of a cockpit; press 'Use my own screenshot' to line them up on a real one. Overlays need Elite in Borderless or Windowed mode.", [
            Field("overlay.bio_enabled", "Show the biology list on screen", "toggle",
                  help="A small see-through box with an orange border: every planet in the system with life, how many signals, the estimated value (~ is a guess) and a flag for each signal that could be new to your codex: yellow = never found anywhere, blue = found in another galaxy region but not this one. Text is yellow, blue or orange (already found in this region) to match. It goes away when you leave the system, or say 'hide the bio overlay'. Elite must be in Borderless or Windowed mode"),
            Field("overlay.follow_game", "Hide the overlays when Elite is not in front", "toggle",
                  help="On = the biology list, route map, red alert banner, settlement map and hack panel go away when you switch to another window (the browser, OBS, Starling) and come back when Elite is in front again, the same as the hologram. The test buttons still show them. Off = they stay on screen whatever window you are in"),
            Field("overlay.hide_on_screens", "Hide the overlays while a game screen is open", "toggle",
                  help="On = the biology list, red alert banner, settlement map and hack panel go away while you have the left or right panel, comms, the galaxy map, system map or a station menu open, and come back when you are back in the cockpit or on foot, the same as the hologram. The route map has its own switch above. The test buttons still show them. Off = they stay up over those screens"),
            Field("overlay.screen", "Which screen the overlays go on", "choice", OVERLAY_SCREENS,
                  help="Automatic puts it on the screen Elite is running on. If it lands on the wrong one, pick a screen here (numbered left to right) and press the test button. Elite must be in Borderless or Windowed mode"),
            Field("overlay.bio_size", "Biology list: size", "choice", OVERLAY_SIZES),
            Field("overlay.bio_dark", "Biology list: dark background", "toggle",
                  help="Off = fully see-through (only the orange shows). On = a dark box behind the writing, easier to read on a bright planet"),
            Field("overlay.route_map", "Route map on screen", "choice", ROUTE_MAP_MODES,
                  help="A see-through map on the right of the screen: the galaxy regions, your neutron route (cyan = still to fly, yellow dots = neutron stars, red ring = the destination), "
                       "where you are, and how straight the route is. Say 'hide the route map' or 'show the route map'. Elite must be in Borderless or Windowed mode"),
            Field("overlay.route_size", "Route map: size", "choice", OVERLAY_SIZES),
            Field("overlay.route_hide_with_voidcompass", "Route map: hide while Void Compass is running", "toggle"),
            Field("overlay.route_cockpit_only", "Route map: hide while a game screen is open", "toggle",
                  help="On = it steps out of the way when the galaxy map, a station menu or any other screen is open"),
            Field("hologram.enabled", "Show her as a hologram on the dash", "toggle",
                  help="A see-through picture of her above your bottom-left panel that moves her mouth when she talks. Needs the game in Borderless or Windowed mode. It powers down when you open any other game screen"),
            Field("hologram.above_void_compass", "Keep her above Void Compass's overlay", "toggle",
                  help="While Void Compass is connected she moves herself back on top if its overlay covers her. Neither overlay is closed. Off = leave the stacking alone"),
            Field("hologram.size", "Hologram size", "choice", HOLOGRAM_SIZES, help="Pick what looks right in your cockpit, then drag her box on the picture above to place her. She remembers where you put her"),
        ]),
        Page("memory", "Memory", "What she remembers about you and your trips. It is kept only on this computer, in data/tetko.db.", [
            Field("memory.enabled", "She remembers milestones", "toggle",
                  help="Longest jump, biggest sales, times destroyed, big missions, hours together. Off = nothing new is saved"),
            Field("memory.recall_at_login", "She mentions one memory when I log in", "toggle"),
            Field("memory.habits", "She notices what you keep doing", "toggle",
                  help="'Third time at this station this week', 'that's the 4th time we've been destroyed in this system', days in a row you have played, jump and hours-together milestones. Counted from the day she learned this, kept in data/habits.json"),
        ]),
        Page("streaming", "Streaming", "Let your viewers talk to Starling. They ask questions in your Twitch or YouTube chat and she answers out loud on stream, "
             "and they can flip a few harmless things on your ship (lights, night vision...). It only READS chat: Twitch needs no password or login; YouTube needs a free API key. "
             "and she only ever presses your own keys. Off until you switch it on. Say 'pause the chat' to stop it by voice.", [
            Field("streaming.enabled", "Let chat talk to Starling", "toggle",
                  help="Master switch. Off = she ignores chat completely"),
            Field("streaming.twitch_channel", "Your Twitch channel", "text", placeholder="e.g. daddyg88",
                  help="Just the name (or paste your twitch.tv link). Press Save settings, then watch the status below"),
            Field("streaming.youtube_video", "Your YouTube live stream link", "text", placeholder="https://www.youtube.com/watch?v=...",
                  help="Paste the link of the live stream you are on now (or just the 11 letter video id). It changes every stream, so paste the new one each time"),
            Field("streaming.youtube_key", "Your YouTube API key", "text", placeholder="AIza...",
                  help="A free key from Google Cloud (YouTube Data API v3). The website guide shows how. Keep it private. Each key allows about 5 hours of chat a day"),
            Field("streaming.prefix", "Chat word that starts a question", "text", placeholder="!starling",
                  help="A viewer types: !starling what is a neutron star?  (Actions also work as !lights, !nightvision...)"),
            Field("streaming.who", "Who can use it", "choice", CHAT_WHO, help="You, the streamer, can always use it"),
            Field("streaming.ask_enabled", "Viewers can ask her questions", "toggle"),
            Field("streaming.hold", "Hold questions until it is quiet", "toggle",
                  help="When she is talking or you are in a fight, danger or a jump, chat questions wait (oldest first) and she answers each one in a quiet moment"),
            Field("streaming.intro_minutes", "Ten minute intro: total length", "choice", [("5 minutes", 5), ("8 minutes", 8), ("10 minutes", 10), ("15 minutes", 15), ("20 minutes", 20)],
                  help="Say 'start ten minute intro' (or 'start a five minute intro') before you go live. She waits a quiet minute, then pretends to get ready while answering every chat message, then says she is ready. Say 'stop the intro' or 'I'm ready' to end it early. Needs 'Let chat talk to Starling' on"),
            Field("streaming.intro_wait", "Intro: quiet time first", "choice", [("30 seconds", 30), ("1 minute", 60), ("2 minutes", 120)],
                  help="How long she stays quiet after you start the intro before she begins chatting"),
            Field("streaming.intro_facts", "Intro: tell Elite facts and lore while getting ready", "toggle",
                  help="When chat is quiet during the stream intro she sometimes says an Elite Dangerous fact, a bit of lore or a fact about space (from the ones she already knows) while she pretends to get ready, instead of only grumbling about her hair. Off = only getting-ready lines"),
            Field("streaming.intro_ai", "Intro: write replies with the AI chat model", "toggle",
                  help="On = the local AI chat model writes each reply (needs it installed under Personality). Off, or too slow = she uses her ready-made lines instead"),
            Field("streaming.hold_max", "Most questions held at once", "choice", [("2", 2), ("3", 3), ("4", 4), ("5", 5), ("6", 6)],
                  help="Extra questions while the list is full are dropped"),
            Field("streaming.announce", "She reads the question out first", "toggle",
                  help="'Gav asks: what is a neutron star?' and then the answer, so viewers know whose question it was"),
            Field("streaming.recognise_viewers", "She notices returning viewers", "toggle",
                  help="A viewer who asks a second time tonight gets a 'welcome back', a regular (three or more) gets a friendlier one. Counted for this session only"),
            Field("streaming.window", "Show the chat window", "toggle",
                  help="A separate Starling-style window with your Twitch and YouTube chat together, plus subs and raids. Drag it by the top bar, resize it by the corner triangle. Shown while chat is switched on above. The X on the window switches this off"),
            Field("streaming.window_pin", "Keep the chat window on top (off normally)", "toggle",
                  help="Off normally, so it behaves like any other window and goes behind the game when you click the game. Switch on to keep it above other windows (the Top button on the window does the same). It never takes the keyboard from the game when you click it"),
            Field("streaming.window_font", "Chat window text size", "choice", [("Small", 10), ("Normal", 12), ("Large", 14), ("Bigger", 16), ("Biggest", 18)],
                  help="Also the A+ and A- buttons on the window"),
            Field("streaming.pin_overlay", "Comments on the screen (click a chat line)", "toggle",
                  help="Click a line in the chat window and that comment appears on the screen like a YouTube highlighted comment; click it again to take it away. Move it on the Overlays page (drag the Chat comment box). Needs Elite in Borderless or Windowed mode"),
            Field("streaming.pin_replies", "Show the comment she is answering", "toggle",
                  help="When she picks a comment to answer (chiming in on a question, a chat question, a stream-intro reply) it appears just before she answers and goes a moment after she has finished"),
            Field("streaming.pin_size", "Comment size", "choice", [("Small", "Small"), ("Medium", "Medium"), ("Large", "Large")]),
            Field("streaming.pin_obs", "Let OBS capture the comment as its own window", "toggle",
                  help="Window name: Starling Comment. In OBS add a Window Capture of it (Capture Method: Windows 10), like the hologram. Off = it is only on your screen"),
            Field("streaming.react", "She reacts to subs, gifts and raids", "toggle",
                  help="A new sub, a resub, gifted subs, a raid or a watch streak on Twitch (and Super Chats and memberships on YouTube) get a thank-you line, said when it is quiet. Said when she is not already talking, even in a fight (see 'She talks to chat during fights')"),
            Field("streaming.twitch_client_id", "Twitch app Client ID (for the Twitch login)", "text", placeholder="from dev.twitch.tv/console",
                  help="The Client ID of the free app you registered at dev.twitch.tv (Public client). It is not a password. Needed only for the Twitch login below"),
            Field("streaming.twitch_login", "Twitch login: follows, hype trains and viewer count (opt-in)", "toggle",
                  help="Switch on and she shows a short code: open twitch.tv/activate and type it (you never type a password into Starling). It lets her READ only: new followers, hype trains and how many are watching. Saved on this PC only; switching it off deletes it and tells Twitch to cancel it. Log in as the channel's owner"),
            Field("streaming.welcome_first", "She welcomes first-time chatters (Twitch)", "toggle",
                  help="Twitch marks someone's very first message in your channel. She says hello to them (once in a while, never in a flood) and the chat window tags the message [first]"),
            Field("streaming.yt_stats", "YouTube: watch viewers, likes and the subscriber count", "toggle",
                  help="Uses the same YouTube key as the chat (2 of Google's free daily units a minute). Shows how many are watching in the chat window, and when the channel's public subscriber count goes UP she says someone subscribed (no name: YouTube only gives a count, and above about 1,000 it is rounded)"),
            Field("streaming.react_milestones", "She notices chat milestones", "toggle",
                  help="When chat passes 50, 100, 250, 500... messages or 5, 10, 25, 50... different people tonight she says so. Counted for this session only"),
            Field("streaming.talk_in_combat", "She talks to chat during fights", "toggle",
                  help="Raids, subs, o7 and a viewer's own !starling question are answered even in combat or danger (she still never talks over herself). Off = she waits for a calm moment, which may be never in a long fight. Her own chime-ins always wait for calm"),
            Field("streaming.share_carrier", "Chat can ask where my carrier is", "toggle",
                  help="On by default. A viewer's question is answered with the same information you get: where a Titan, an engineer or a Guardian site is, where your fleet or squadron carrier is and how far, how far the target is. Switch this off to keep your carrier's location to yourself. Chat can never make her DO anything (plot a course, press a key): she says so"),
            Field("streaming.salute", "She salutes back when chat types o7", "toggle",
                  help="A viewer types o7 and she says 'o7' and their name. Only when she is free, and a flood of o7s gets a few replies, not hundreds"),
            Field("streaming.chime_in", "She sometimes answers a chat question by herself", "toggle",
                  help="Now and then, in a quiet moment, she picks one ordinary question from chat (one that ends in a question mark, with no !starling) and answers it. Same safety rules as a real question: blocked words, links and the who-can-use-it setting all apply, and she never does it in a fight, danger or a jump"),
            Field("streaming.chime_gap", "About how often she does that", "choice", CHAT_CHIME_GAPS,
                  help="A little random, so it never feels like a timer. Needs chat to be switched on above"),
            Field("streaming.user_cooldown", "One thing per viewer every", "choice", CHAT_COOLDOWNS),
            Field("streaming.action_cooldown", "Gap between ship actions (everyone)", "choice", CHAT_GAPS),
            Field("streaming.ask_cooldown", "Gap between questions (everyone)", "choice", CHAT_GAPS),
            Field("streaming.blocked_words", "Block messages with these words", "text", placeholder="word, another word",
                  help="Separated by commas. Messages containing any of them are dropped. Links are always dropped"),
            *[Field("streaming.act_" + a.key, "Viewers can use !%s (%s)" % (a.aliases[0], a.label), "toggle", help=a.help) for a in _chat_actions()],
        ]),
        Page("updates", "Updates", "Starling.exe installs new versions from your GitHub releases by itself. This page lets you check by hand.", [
            Field("updates.repo", "GitHub repository", "text", placeholder="owner/name",
                  help="Filled in automatically when you start from Starling.exe"),
            Field("updates.auto_check", "Look for updates when Starling starts and every 30 minutes", "toggle",
                  help="A new version is downloaded in the background and installed the next time you open Starling.exe (or press Restart now on this page)"),
            Field("updates.ask", "Ask me before updating when I open Starling.exe", "toggle",
                  help="On: a separate 'Update available' screen appears before she loads (Update now / Not now). Off (the default): updates install by themselves when you open Starling.exe"),
            Field("updates.token", "GitHub token (only for a private repository)", "text",
                  help="Leave empty for a public repository. A token lets Starling read a private one. Keep it secret"),
        ]),
        Page("bookmarks", "Bookmarks", "Places to keep system names. Say 'Starling, plot a neutron route to Home', 'to bookmark 3', 'to my fleet carrier' or 'to the squad carrier'.",
             [Field("bookmarks.home", "Home", "text", placeholder="System name"),
              Field("bookmarks.fleet", "Fleet carrier", "text", placeholder="Filled in from the journal"),
              Field("bookmarks.squad", "Squad carrier", "text", placeholder="System name")]
             + [Field("bookmarks.b%d" % n, "Bookmark %d" % n, "text", placeholder="System name") for n in range(1, 11)]),
        Page("personality", "Personality", "Who she is today.", [
            Field("app.name", "Her name", "text", restart=True, placeholder="Starling",
                  help="Also the word that wakes her up (unless you set a wake word)"),
            Field("player.sex", "You are", "choice", SEXES,
                  help="Changes the pet names and compliments she uses (handsome, beautiful...)"),
            Field("brain.thinking_lines", "Say 'Hmm...' while the AI is thinking", "toggle",
                  help="OFF by default (0.96.143): the sound delayed her real answer by about a second when the AI was nearly done. On = when the AI chat takes longer than 1.5 seconds she says a short 'Hmm...' so there is no silence"),
            Field("hologram.mouth_open", "Hologram mouth opening", "choice", HOLOGRAM_MOUTH, help="How wide her mouth opens when she talks"),
            Field("hologram.power_down", "Hologram powers down on other screens", "toggle",
                  help="She fades out when the galaxy map, a station menu or any other screen is open, and powers up when you are back in the cockpit"),
            Field("hologram.cockpit_only", "Hologram only appears once you are in the game", "toggle",
                  help="She waits through the main menu and the loading screens, powers up when you are in your cockpit (or on foot, or in an SRV, fighter, Nomad or Rhino), and powers down again if you go back to the main menu. Start Starling before or after the game, it does not matter"),
            Field("hologram.listening_colour", "Hologram turns green when she is listening", "toggle",
                  help="Green while you hold push-to-talk, or after she asks you a question. Never just because the microphone is open"),
            Field("hologram.thinking_colour", "Hologram turns amber when she is thinking", "toggle",
                  help="While the optional AI chat is working on an answer, and while she plots a neutron route (the first one can take a little while)"),
            Field("hologram.ai_colour", "Hologram turns purple in AI chat mode", "toggle",
                  help='Purple while she is talking with the AI model and listening for your reply without her name. Say "Starling, normal mode" to end it (it also ends by itself after a few exchanges or a quiet moment)'),
            Field("hologram.flicker", "Hologram flicker", "toggle", help="She flickers and glitches a little (the rings and the lights stay steady). Switch off for a steady picture"),
            Field("hologram.sparks", "Hologram tiny lights", "toggle", help="A slow tornado of tiny lights rises from the middle of her bottom ring and swirls round her chest"),
            Field("hologram.idle_loop", "Hologram breathes and sways while quiet", "toggle", help="Plays a short recorded loop of her breathing, swaying and her hair moving while she is not talking; she eases back to the still picture when she speaks"),
            Field("hologram.poses", "Hologram acts out thinking, listening, pleased, bored and saluting", "toggle", help="Short recorded moments: she scratches her head while she thinks, listens with her head tilted, looks pleased after a long answer, salutes when you say o7 (and once after the game loads), and gets bored if you leave her quiet for a couple of minutes. Uses a little more memory while they play"),
            Field("hologram.talk_bounce", "How much she bounces up and down when she talks", "choice", HOLOGRAM_BOUNCE, help="How far her head dips on each open syllable. Only matters while 'nods and sways' is on"),
            Field("hologram.idle_wait", "How often she does something when it is quiet", "choice", HOLOGRAM_IDLE, help="How long she waits before a small movement, a yawn or a bored clip. Lively = every 20 to 40 seconds"),
            Field("hologram.talk_motion", "Hologram nods and sways while she talks", "toggle", help="Her head dips a little on each open syllable and drifts slowly from side to side while she is speaking; off = her head stays still when she talks"),
            Field("hologram.reactions", "Hologram reacts to what happens in the game", "toggle", help="A nod when docking is granted, a shake of the head when it is refused, a startle when you are attacked or interdicted, a pleased look after a mission, a sideways glance at a message, a salute when the game closes. Needs the poses switched on"),
            Field("hologram.obs_capture", "Let OBS capture the hologram window", "toggle", help="Turn this on, save, then restart Starling. Her window is then listed in OBS (Window Capture, named 'Starling Hologram') so you can put just her on your stream. In OBS add a Color Key filter with the custom colour #010203 to remove the black around her. Off by default (she stays out of Alt-Tab)"),
            Field("hologram.turn", "Hologram turns a little", "toggle", help="She turns a few degrees left and right, very slowly, so she looks less flat"),
            Field("personality.login_greeting", "Greet me when I load the game", "toggle",
                  help="Says your ship, where you are, and how she feels"),
            Field("messages.read", "Read my incoming messages out loud", "toggle",
                  help="She waits until nothing else is happening"),
            Field("messages.channels", "Which messages she reads", "choice", MESSAGE_CHANNELS,
                  help="Direct messages only (the default) keeps her quiet in busy systems. Local and system chat are only read with Everything"),
            Field("messages.npc", "Also read computer-controlled ships and stations", "toggle",
                  help="Off by default: pirates, stations and police talk a lot"),
            Field("plans.ask", "Ask me 'What are we doing today?'", "toggle",
                  help="After the hello she asks. Say exploring, mining, combat, trading, exobiology or Thargoids. One of them she is not in the mood for"),
            Field("personality.style", "Style", "choice", STYLES,
                  help="Info only = no jokes, pet names or moods"),
            Field("personality.mood_mode", "Mood control", "choice", MOOD_MODES,
                  help="Automatic: her mood changes with your actions (see Home). Random: a new mood every few minutes, for fun. Your points are kept safe either way (see below)"),
            Field("personality.mood_random_minutes", "Random mood changes every", "choice", RANDOM_EVERY,
                  help="Only used when Mood control is Random. She picks a new mood and level at random (any of the seven) this often"),
            Field("personality.keep_points", "Keep my points safe when she is not in Automatic", "toggle",
                  help="ON (recommended): while she is Fixed or Random the hidden score does not move at all (no gains, no losses, no calming down), so when you go back to Automatic she is exactly as warm as you left her. OFF: the score keeps following the game in the background"),
            Field("personality.aussie_slang", "Australian slang with the Australian voice", "toggle",
                  help="Only does anything while the Voice page is set to the Australian voice. She then uses Australian and Melbourne slang now and then (G'day, no worries, mate, parma, hook turn). With any other voice she never does. Never used in warnings or fights"),
            Field("personality.mood", "Fixed mood", "choice", MOODS,
                  help="Only used when Mood control is Fixed"),
            Field("personality.mood_level", "Fixed mood level (1-5)", "choice", MOOD_LEVELS,
                  help="Only used when Mood control is Fixed. Each mood has 5 steps: 1 = just arrived, 5 = nearly the next mood up (the friendliest)"),
            Field("personality.dark_side", "Dark side: she glitches and enjoys a notorious ship", "toggle",
                  help="Law and Disorder puts notoriety on the SHIP. While you fly a notorious ship she glitches, turns redder and enjoys it more the higher it is (her own estimate: the journal never writes the real figure). When you change to a clean ship she glitches back. She checks when you log in, undock or change ship. Off = no glitching and the old 'being wanted' mood cost"),
            Field("personality.got_away_seconds", "Crime: how long until she says we got away", "choice", GOT_AWAY,
                  help="Law and Disorder: a new crime is unconfirmed until an authority scans you. The game writes nothing when it clears, so if nothing confirms it for this long she decides you got away with it (she is relieved and enjoys it a little). Shorter = quicker, but she may cheer too early"),
            Field("personality.remarks", "Extra comments", "choice", REMARKS,
                  help="How often she adds a comment after a line"),
            Field("brain.enabled", "Her brain: answers to almost anything", "toggle",
                  help="Ask her about herself, the game, jokes, riddles, advice, or say hello to chat. Needs her name or push-to-talk"),
            Field("brain.knowledge", "She answers facts and sums", "toggle",
                  help="Capitals, space and science facts, Elite facts, hello in other languages, sums and unit conversions. She only answers what she is sure of"),
            Field("brain.lookup", "She can look things up online (Wikipedia)", "toggle",
                  help="Off by default. When she is asked a what/who/where question she does not know, she asks the English Wikipedia (only the topic words are sent, e.g. 'quasar'), tells you what it says, and remembers it. Say 'forget what you looked up' to wipe it"),
            Field("brain.freechat", "She chats back about anything", "toggle",
                  help="When you just talk to her (not a command, not a question she knows) she reacts, adds a remark and asks you something. She never makes up facts"),
            Field("brain.chat_followups", "Answer her questions without her name", "toggle",
                  help="For 25 seconds after she asks you something you can answer without saying her name. Never runs commands"),
            Field("brain.profile", "She learns what you like (kept on this PC)", "toggle",
                  help="Say 'I love pizza' or 'my dog is called Rex' and she remembers. Say 'forget what you know about me' to wipe it. Never sent anywhere"),
            Field("llm.enabled", "Small AI model for open chat (advanced, off)", "toggle",
                  help="Optional. Runs a small model on this PC (no internet, nothing sent) for open conversation. Press 'Install AI chat' (below) first. Uses about 1 GB RAM while chatting and gives it back after 10 quiet minutes. She falls back to her normal lines if it is slow"),
            Field("llm.model_size", "AI chat model size", "choice", LLM_SIZES, restart=True,
                  help="Small is the default. Better (about 2 GB) and High (about 4.7 GB) write clearer, funnier replies but use more memory and CPU (High: 8+ cores and 16 GB RAM or more), and she waits longer for them. Pick one, save, press 'Install AI chat' to download it, then restart Starling. If she feels slow, go back to Small"),
            Field("llm.max_sentences", "AI chat: how much she says", "choice", [("One short sentence", 1), ("Up to two sentences", 2), ("Up to three sentences", 3), ("Up to four sentences", 4)],
                  help="With two or more she starts talking after the FIRST sentence is written, and the next one is being written (and her voice prepared) while she says it, so longer answers do not make you wait longer. One = the old behaviour (the whole answer first, one sentence)"),
            Field("llm.banter", "AI chat: banter level", "choice", [("Gentle (as before)", "gentle"), ("Cheeky: she takes the mickey", "cheeky"), ("Savage: she roasts you", "savage")],
                  help="How much she winds you up in AI chat. Gentle is as before. Cheeky: she teases your flying, gives blunt opinions and sulks properly. Savage: a rude best mate who roasts your flying and your excuses. It is always about what you do in the game, never about you as a person, and she stays fond of you. Drop it to Gentle before a stream if you want her tamer. Works with 'Flirty and naughty' and 'Allow strong language' below"),
            Field("llm.use_gpu", "AI chat on the graphics card", "toggle",
                  help="Press 'Install AI chat for the graphics card' (below) first. Her AI answers are written much faster, but the model uses about 2 GB of the card's memory while it is loaded (a game plus OBS on an 8 GB card is usually fine; if the game stutters, switch this off). If the card cannot run it she falls back to the processor by herself. Restart Starling after changing it"),
            Field("gpu.gentle", "Gentle on my graphics card", "toggle", restart=True,
                  help="For streaming with a game and OBS. Her AI chat and her listening run on the processor instead of the graphics card, so only her small voice stays on the card. This leaves more of the card for the game and OBS (fewer dropped frames). The AI chat answers a little slower. It does not change the two 'graphics card' switches, so you can turn this off again later. Restart Starling after changing it"),
            Field("gpu.limit_percent", "Graphics card limit for Starling", "choice",
                  [("50%", 50), ("60%", 60), ("70% (recommended with a game)", 70), ("80%", 80), ("90%", 90), ("No limit", 100)], restart=True,
                  help="Keeps her from crowding the game. A program cannot hold the card at an exact percentage of 'busy', so this is done two ways: her AI chat puts only that share of its model on the card (the rest runs on the processor, which is a little slower), and her voice may take at most that share of the card's memory. Lower it if the game stutters while she talks. Restart Starling after changing it"),
            Field("gpu.guard", "Leave the game room when the card's memory runs low", "toggle",
                  help="On by default. If the graphics card's memory is nearly full for about a minute and a half (a busy game scene with OBS), her AI chat gives some of it back: first half of its share, then none (it runs on the processor, a little slower). When there has been room again for about five minutes she puts it back. Only does anything when 'AI chat on the graphics card' is on"),
            Field("llm.keep_loaded", "Keep the AI model loaded", "toggle",
                  help="On by default. Loads the AI model when Starling starts and never unloads it, so the first answer after a quiet spell is not 10 seconds slow. Uses the memory all the time (about 0.5 GB for Small, about 2 GB for Better). Only does anything when the AI chat is switched on. Turn it off on a PC with little memory"),
            Field("llm.situation", "AI chat: tell it what is happening in the game", "toggle",
                  help="On by default. Gives the AI chat a short true line about the moment (docked or flying, low fuel or hull, cargo, being attacked, jumps left) so 'how are we doing?' gets a real answer instead of a generic one. Only notable things are included. Nothing leaves your PC"),
            Field("llm.fast_start", "AI chat: start on the first few words", "toggle",
                  help="She says the first part of a long sentence (up to its first comma) as soon as it is written, while the rest is still being written, so she starts talking about a second sooner. Off = she waits for the whole first sentence"),
            Field("chitchat.enabled", "Small talk when it is quiet", "toggle",
                  help="Little jokes and comments after a quiet spell. About the fight in combat mode, about exploring in analysis mode"),
            Field("chitchat.notice", "She notices how the night is going", "toggle",
                  help="At a quiet moment she remarks on counts such as kills, interdictions, scans, systems visited or jumps since a fuel scoop. Only when the count passes a step, and never in red alert"),
            Field("chitchat.world", "She notices the world around you", "toggle",
                  help="At a quiet moment she may mention the time on your clock ('it's gone midnight'), the system you are in (security, allegiance, population), the station you keep coming back to, how many days in a row you have played, and how long you have flown together"),
            Field("chitchat.frequency", "How often she chats", "choice", CHITCHAT,
                  help="Normal is about every 5 to 8 quiet minutes, Chatty about every 2 to 3"),
            Field("personality.reactions", "Small reactions", "toggle",
                  help="Now and then a short 'Hm.' or 'Oh.' before an ordinary line, and 'Again.' when the same thing keeps happening. Never before warnings, in a fight or in red alert"),
            Field("personality.pet_names", "Pet names", "toggle", help="Sweetheart, darling... or worse"),
            Field("personality.custom_pet_names", "My own pet names", "text", placeholder="e.g. Captain Fluffy, Sparky, Boss",
                  help="Type your own names for you, separated by commas. She mixes them in with her own whenever she uses a pet name"),
            Field("personality.innuendo", "Flirty and naughty", "toggle",
                  help="Cheeky innuendo: flirty when she is Friendly or Close, grumpy-and-rude when she is Sarcastic or Frustrated"),
            Field("personality.law_calls", "She warns me about the law", "toggle",
                  help="On by default. She tells you when you arrive in a system where you are wanted, when a bounty is put on you, and when you arrive carrying stolen goods or contraband. The game never says what is illegal where, so the cargo warning is a heads-up: stolen goods always, and the goods listed in config/illegal_cargo.json (slaves and so on)"),
            Field("personality.bgs_calls", "She tells me about the factions", "toggle",
                  help="On by default. When you arrive in a system she says so if it matters: a war or election between factions, your own faction's standing, or a close race for the lead. Ask her 'who controls this system?', 'what are the factions here?' or 'how do I help this faction?' whenever you like"),
            Field("personality.clean_guess", "She notices a Record Cleaner herself", "toggle",
                  help="On by default. The game writes nothing when you use a Record Cleaner, so she watches for the sign: you are docked in a ship she thinks is notorious, your credits drop and no purchase explains it. She then marks the ship clean (her red side goes away) and says so. If she gets it wrong, tell her 'my ship is not clean'"),
            Field("personality.powerplay_calls", "She reacts to Powerplay", "toggle",
                  help="On by default. She tells you about merits you earn (a running total, not every one), a new rank, goods you collect and deliver for your Power, pledging, defecting or leaving, and when you arrive in your own Power's space or a rival's. Ask her 'how many merits do I have?', 'which Power am I with?' or 'how do I earn merits?'"),
            Field("bgs.my_faction", "My own minor faction", "text", placeholder="e.g. East Orion Company",
                  help="Optional. The name of your own minor faction, exactly as the game spells it. When she arrives in a system with it she tells you how it is doing, and 'how do I help my faction?' uses it. The journal does not say which faction is yours"),
            Field("personality.activity_guess", "She guesses what I am doing", "toggle",
                  help="On by default. When you take a ship out she guesses the job from the ship, what is fitted and what you have done in it (a Type-11 is mining, a ship with lots of kills is hunting bounties) and says so. A job she loves lifts her mood a little, a job she dislikes lowers it. Ask her 'what do you think we're doing?'"),
            Field("personality.tastes", "She has tastes of her own", "toggle",
                  help="On by default. She enjoys some things more than others (exploring, a bit of mischief, helping people, your company) and is less keen on others (fighting). What she enjoys counts for more towards her mood, and her tastes drift a little with what you do together. Ask her 'what do you like?' or 'why are you in a mood?'. Switch off for the plain mood rules"),
            Field("personality.judgement", "She decides what is worth saying", "toggle",
                  help="On by default. When the same bit of commentary keeps repeating (fuel scooping, buying and selling, mining, bounties...) she chooses how often to say it, from how interesting she has found it. A thank you or a compliment after a line makes her say more like it; 'be quiet' after one makes her say less. She never goes silent about something for good, and safety warnings, navigation, exobiology progress and answers to you are never affected"),
            Field("personality.dark_humour", "Dark humour", "toggle",
                  help="A little gallows humour now and then, in every mood (never during safety warnings)"),
            Field("personality.active_voicepack", "Voice pack", "choice", lambda: voicepack_choices(pack_folder),
                  restart=True),
            Field("speech.allow_mature", "Allow strong language", "toggle"),
            Field("speech.quiet_minutes", "How long she stays quiet", "choice", [("5 minutes", 5), ("10 minutes", 10), ("20 minutes", 20), ("30 minutes", 30), ("1 hour", 60)],
                  help='Say "Starling, be quiet" (or "shut up") and she stops talking at once and keeps the chatter down this long. Safety warnings and answers to you still come through. "You can talk again" ends it early'),
        ]),
        Page("game", "Game", "How she watches Elite Dangerous.", [
            Field("journal.folder", "Journal folder", "text", restart=True,
                  placeholder="Leave empty to find it automatically"),
            Field("missions.reminders", "Mission reminders (running out of time, due at this station)", "toggle",
                  help="She remembers the missions you accept while she is running. Missions taken before she started are not in her list"),
            Field("binds.backup", "Back up my Elite key bindings (copies only, newest 20 kept)", "toggle",
                  help="Safe copies go to the data/bind_backups folder whenever your bindings change. Starling never changes your bindings"),
            Field("stats.enabled", "Keep count of my visits, kills, jumps and terraformable worlds", "toggle",
                  help="Ask 'how many kills have I got?' or 'how many times have I been here?'. The counts live in data/stats.json on your PC; she counts from the day she learned this"),
            Field("app.desktop_shortcut", "Put a Starling shortcut on the desktop (once, the first time Starling.exe starts her)", "toggle",
                  help="She makes it once and never again, so deleting it is fine. This only decides whether she makes it"),
            Field("app.smooth_window", "Smooth dashboard (no lag when dragging between screens)", "toggle", restart=True,
                  help="On = the window ignores Windows display scaling, so dragging is smooth. Text can look slightly soft on a high-resolution screen. Turn it off if the dashboard looks blurry"),
            Field("app.log_level", "Log detail", "choice", LOG_DETAIL, restart=True,
                  help="Only change this if you are fixing a problem"),
        ]),
        Page("developer", "Developer", "Tests and tools for finding out why something does not work. Nothing here changes how she behaves.", []),
    ]
    pages.append(reactions_page())
    for page in pages:
        page.parent = SECTION_OF.get(page.id, "")
    pages = reorganise(pages)
    for page in pages:
        for field in page.fields:
            field.advanced = field.key in ADVANCED_KEYS
            field.new = field.key in NEW_KEYS
    return pages


# ---------------------------------------------------------------------------
# Tidying the dashboard (0.96.147). Nothing here changes a setting's name or value: it only decides which page a switch is SHOWN on, so
# everyone's saved settings.json keeps working. New pages are cut out of the two big ones, overlay switches move to the Overlays page.
# ---------------------------------------------------------------------------
NEW_PAGES = [
    # (new page id, comes from, title, blurb, keys that move there (a trailing dot means "everything that starts with this"))
    ("aichat", "personality", "Her brain and AI chat",
     "How she answers anything you say, and the optional AI model that chats freely. Press the buttons at the bottom to install it, run it on your graphics card and test it.",
     ("brain.", "llm.", "gpu.", "personality.tastes", "personality.judgement", "personality.law_calls", "personality.activity_guess", "personality.bgs_calls", "personality.powerplay_calls", "personality.clean_guess", "bgs.")),
    ("hologram", "personality", "Hologram",
     "Her see-through picture above the cockpit. Where it sits is set by dragging it on the Overlays page.",
     ("hologram.",)),
    ("streamwindow", "streaming", "Chat window and comments",
     "The window that shows your Twitch and YouTube chat together, and the comments you click to put on the screen. Move the comment on the Overlays page.",
     ("streaming.window", "streaming.pin_")),
    ("streamintro", "streaming", "Stream intro and reactions",
     "The ten minute intro, what she says about subs, raids and o7, and how she answers chat questions by herself.",
     ("streaming.intro_", "streaming.react", "streaming.talk_in_combat", "streaming.share_", "streaming.salute", "streaming.chime_")),
]
MOVED_TO_OVERLAYS = ("streaming.pin_overlay", "streaming.pin_size", "streaming.pin_obs", "red_alert.banner", "red_alert.size", "hack.overlay", "hack.size")
SIDEBAR_GROUPS = [
    ("Setup", ("setup", "updates", "keybinds")),
    ("Her", ("voice", "personality", "aichat", "hologram", "reactions")),
    ("Flying", ("navigation", "exploration", "exobiology", "mining", "trading", "combat", "onfoot", "antixeno")),
    ("Stream", ("streaming", "streamwindow", "streamintro")),
    ("Screen", ("overlays",)),
    ("Tools", ("game", "developer")),
]
# Everyday switches stay in view; these are under each page's collapsed "Advanced" button (timings, thresholds, rarely changed things).
ADVANCED_KEYS = frozenset("""stt.energy_threshold stt.model ptt.beep ptt.skip_wake voidcompass.port watcher.hush watcher.wait_for_calm
recorder.seconds recorder.countdown commands.require_game_focus engineers.neutron_over_ly dssa.neutron_over_ly neutron.range_margin
neutron.supercharge neutron.auto_x6 neutron.emergency neutron.compare_log neutron.normal_under_ly mining.fav6 mining.fav7 mining.fav8 mining.fav9 mining.fav10
streaming.hold_max streaming.user_cooldown streaming.action_cooldown streaming.ask_cooldown streaming.blocked_words streaming.window_pin
streaming.pin_obs streaming.intro_wait streaming.chime_gap hologram.flicker hologram.sparks hologram.idle_loop hologram.poses
hologram.talk_bounce hologram.idle_wait hologram.talk_motion hologram.turn hologram.mouth_open hologram.obs_capture hologram.power_down
llm.fast_start llm.keep_loaded personality.keep_points personality.mood_random_minutes personality.custom_pet_names messages.npc
messages.channels chitchat.notice chitchat.world personality.aussie_slang brain.thinking_lines app.log_level""".split())
NEW_KEYS = frozenset("""controls.status_waits subtarget.try_previous quiz.enabled commands.freeform_shadow stt.worker tts.worker personality.tastes personality.judgement personality.law_calls personality.activity_guess personality.bgs_calls personality.powerplay_calls personality.clean_guess bgs.my_faction streaming.share_carrier llm.situation gpu.guard gpu.gentle gpu.limit_percent llm.use_gpu llm.keep_loaded streaming.pin_overlay streaming.pin_replies streaming.pin_size streaming.pin_obs
hologram.ai_colour speech.quiet_minutes stt.wake_interrupts llm.max_sentences llm.banter overlay.hide_on_screens""".split())


def _matches(key, patterns):
    return any(key.startswith(p) for p in patterns)


def reorganise(pages):
    """Cuts the new pages out of the big ones, moves the overlay switches, and returns the pages in sidebar order."""
    by_id = {p.id: p for p in pages}
    result = list(pages)
    for new_id, source_id, title, blurb, patterns in NEW_PAGES:
        source = by_id.get(source_id)
        if source is None:
            continue
        keep, move = [], []
        for field in source.fields:
            (move if _matches(field.key, patterns) else keep).append(field)
        source.fields = keep
        page = Page(new_id, title, blurb, move)
        by_id[new_id] = page
        result.insert(result.index(source) + 1, page)
    overlays = by_id.get("overlays")
    if overlays is not None:
        for page in result:
            if page.id == "overlays":
                continue
            for field in [f for f in page.fields if f.key in MOVED_TO_OVERLAYS]:
                page.fields.remove(field)
                overlays.fields.append(field)
    return result


def search(model_pages, text, limit=30):
    """Fields whose name, help, key or page match every word typed. Returns [(page, field)], best first (a name match beats a help match)."""
    words = [w for w in re.split(r"\s+", str(text or "").lower().strip()) if w]
    if not words or len(" ".join(words)) < 2:
        return []
    found = []
    for page in model_pages:
        for field in page.fields:
            label, rest = field.label.lower(), " ".join((field.help, field.key, page.title)).lower()
            if all(w in label or w in rest for w in words):
                found.append((0 if all(w in label for w in words) else 1, len(found), page, field))
    found.sort(key=lambda item: (item[0], item[1]))
    return [(page, field) for _score, _n, page, field in found[:limit]]


class SettingsModel:
    """Holds the pages and keeps track of what you changed."""

    def __init__(self, settings, mic_lister=None, pack_folder=None):
        self.settings = settings
        self.pages = build_pages(mic_lister, pack_folder)
        self.sidebar_pages = self._ordered([p for p in self.pages if not p.parent])
        self._saved = {f.key: settings.get(f.key) for p in self.pages for f in p.fields}
        self.pending_restart = set()
        self.last_preset_changed = []
        self._cache = {}

    @staticmethod
    def _ordered(pages):
        """Sidebar pages in group order (SIDEBAR_GROUPS); anything not listed goes last, in its old order."""
        listed = [pid for _title, ids in SIDEBAR_GROUPS for pid in ids]
        known = {p.id: p for p in pages}
        ordered = [known[pid] for pid in listed if pid in known]
        return ordered + [p for p in pages if p.id not in listed]

    def groups(self):
        """[(group title, [sidebar pages])] for the sidebar. Pages that are not in any group are put under 'More'."""
        known = {p.id: p for p in self.sidebar_pages}
        out, used = [], set()
        for title, ids in SIDEBAR_GROUPS:
            members = [known[pid] for pid in ids if pid in known]
            used.update(p.id for p in members)
            if members:
                out.append((title, members))
        rest = [p for p in self.sidebar_pages if p.id not in used]
        if rest:
            out.append(("More", rest))
        return out

    def owner(self, page):
        """The sidebar page that shows this model page (a page with a parent is a section inside its parent)."""
        return page.parent or page.id

    def search(self, text, limit=30):
        return search(self.pages, text, limit)

    # ---- looking things up ----
    def all_fields(self):
        return [f for p in self.pages for f in p.fields]

    def field(self, key):
        for f in self.all_fields():
            if f.key == key:
                return f
        raise KeyError(key)

    def choices(self, field, refresh=False):
        """The list of (label, value) for a drop-down, plus the current value if it is not in the list."""
        if field.key not in self._cache or refresh:
            raw = field.choices() if callable(field.choices) else (field.choices or [])
            self._cache[field.key] = list(raw)
        options = list(self._cache[field.key])
        current = self.settings.get(field.key)
        if current not in [value for _label, value in options]:
            options.append(("Custom (%s)" % (current if current != "" else "none"), current))
        return options

    def labels(self, field):
        return [label for label, _value in self.choices(field)]

    def current_label(self, field):
        current = self.settings.get(field.key)
        if current is None and field.key.startswith("events.modes."):
            current = "speak"                                  # an event with no choice speaks
        if field.key == "presets.apply":
            current = ""
        for label, value in self.choices(field):
            if value == current:
                return label
        return str(current)

    def current_value(self, field):
        return self.settings.get(field.key)

    # ---- changing things ----
    def set_choice(self, field, label):
        for lab, value in self.choices(field):
            if lab == label:
                return self.set_value(field, value)
        return False

    def apply_preset(self, name):
        """The 'Settings set' choice: apply (or undo) a preset right now. Returns True when something changed."""
        from core import presets
        for preset in presets.PRESETS.values():                # remember the starting values so 'unsaved changes' and Revert work
            for key in preset["values"]:
                self._saved.setdefault(key, self.settings.get(key))
        changed = presets.undo(self.settings) if name == "undo" else presets.apply(self.settings, name)
        for key in changed:
            if key in presets.RESTART_KEYS:
                self.pending_restart.add(key)
        self.last_preset_changed = changed
        return bool(changed)

    def set_value(self, field, value):
        if field.key == "presets.apply":
            return self.apply_preset(value) if value else False
        if field.kind == "toggle":
            value = bool(value)
        elif field.kind == "text":
            value = str(value or "").strip()
            if field.key == "app.name" and not value:
                value = "Starling"
        if self.settings.get(field.key) == value:
            return False
        self.settings.set(field.key, value)
        if field.restart and value != self._saved.get(field.key):
            self.pending_restart.add(field.key)
        elif field.key in self.pending_restart:
            self.pending_restart.discard(field.key)
        return True

    def dirty(self):
        return any(self.settings.get(k) != v for k, v in self._saved.items())

    def restart_needed(self):
        return bool(self.pending_restart)

    # ---- saving ----
    def save(self):
        """Write settings.json. Returns (True, "") or (False, "reason")."""
        try:
            self.settings.save()
        except OSError as error:
            log.exception("Could not save settings")
            return False, "Could not save: %s" % error
        self._saved = {k: self.settings.get(k) for k in self._saved}
        return True, ""

    def revert(self):
        """Throw away unsaved changes."""
        for key, value in self._saved.items():
            self.settings.set(key, value)
        self.pending_restart.clear()
