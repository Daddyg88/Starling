"""
The App class: starts STARLING's parts in the right order and stops them safely.

Later phases will plug the voice, dashboard and so on in here.
"""

import random
import platform
import sys
from datetime import datetime

from core import paths
from core.event_bus import ALL_EVENTS, EventBus
from core.logger import get_logger, setup_logging, shutdown_logging
from core.settings import Settings, load_event_config
from database.db import Database
from events.registry import load_registry
from journal.console_printer import print_event
from journal.event_logger import EventLogger
from journal.game_state import GameState
from journal.locator import find_journal_folder
from journal.monitor import JournalMonitor
from journal.processor import EventProcessor
from personality.dialogue import DialogueManager
from personality.speaker import EventSpeaker, load_rules
from personality.voice_replies import VoiceReplies
from journal.exobiology import ExobiologyTracker
from journal.bio_predict import BioPredictor, BioCodex, BioLearned
from journal.owned_systems import OwnedSystems
from journal.milestones import GameMilestones
from tts.providers import build_providers
from tts.speech_manager import SpeechManager

APP_NAME = "STARLING"
from core.version import __version__
_dbg = get_logger("app")
APP_VERSION = __version__ + " (Phase 7: memory, combat, brain, mining)"


class App:
    def __init__(self, settings_path=None, database_path=None, logs_dir=None):
        self._settings_path = settings_path
        self._database_path = database_path
        self._logs_dir = logs_dir
        self.settings = None
        self.event_config = {}
        self.database = None
        self.bus = None
        self.session_id = None
        self.started_at = None
        self.log = None
        self.state = None
        self.registry = {}
        self.processor = None
        self.monitor = None
        self.journal_folder = None
        self.providers = {}
        self.speech = None
        self.dialogue = None
        self.speaker = None
        self.listener = None
        self.mood = None
        self.hack = None
        self.hack_lore = None
        self.greeter = None
        self.memory_store = None
        self.event_logger = None
        self.memory_keeper = None
        self.memory_recall = None
        self.chitchat = None
        self.activity = None             # personality/activity.py: her guess at what you are doing
        self.clean_watch = None          # journal/clean_watch.py: she notices a Record Cleaner herself
        self.tastes = None               # personality/tastes.py: what she enjoys (colours her mood)
        self.interest = None             # personality/interest.py: her judgement about what is worth saying
        self.vram_guard = None           # core/vram_guard.py: steps her AI chat back when the card is nearly full
        self.gpu_watch = None            # core/gpu_watch.py: writes down how busy the graphics card is
        self.red_alert = None            # core/red_alert.py: 'red alert' / 'stand down' (never saved)
        self.warmer = None
        self.smalltalk = None
        self.brain = None
        self.profile = None
        self.miner = None
        self.prices = None
        self.services = None
        self.stats = None
        self.habits = None
        self.lore = None
        self.eoc = None
        self._record_events = True
        self.voice_replies = None
        self.manners = None
        self.learning = None
        self.freeform = None
        self.quiz = None
        self.law_notes = None
        self.trainer = None
        self.unanswered = None
        self.people = None
        self.flavour = None
        from control.echo import Echo
        self.echo = Echo()
        self.commands = None
        try:
            from navigation.settlement_maps import MapView, SettlementMaps
            self.settlement_maps, self.settlement_view = SettlementMaps(), MapView()       # shown by ui/settlement_overlay.py, set by voice
        except Exception:
            self.settlement_maps = self.settlement_view = None
        self.autohonk = None
        self.combat_assist = None
        self.watcher = None
        self.region_tracker = None
        self.bio_distance = None
        self.auto_shields = None
        self.onfoot_care = None
        self.route_voice = None
        self.route_follower = None
        self.stream_chat = None
        self.stream_intro = None
        from streaming.pin import ChatPin
        self.chat_pin = ChatPin()        # the chat comment shown on the screen (you click a chat line, or she is answering one)
        self.ui_requests = []            # windows her voice asked the dashboard to open or close ('memory_window', 'memory_window_close')
        self.ask = None
        self.ptt = None
        self.buttons = None
        self.stt_providers = {}

    # ---- starting up ----
    def dark_level(self):
        """0 to 5: how far her dark side shows (the notoriety of the ship you fly), 0 when the setting is off."""
        try:
            if not self.settings.get("personality.dark_side", True):
                return 0
            from journal.notoriety import ship_level
            return ship_level(self.state)
        except Exception:
            return 0

    def start(self, record_events=True, show_events=False):
        self._record_events = record_events
        paths.ensure_folders()
        try:
            from core import backup
            backup.backup_if_new_version(paths.DATA_DIR, paths.ROOT / "data_backups", APP_VERSION)    # a copy of her data when a new version first starts
            backup.run_migrations(paths.DATA_DIR)
        except Exception:
            _dbg.debug("ignored error (line 144)", exc_info=True)
            pass                                                 # never stop her starting because of a backup problem

        # Load settings first, because they say how chatty the log should be.
        self.settings = Settings(self._settings_path).load()
        try:
            from core import gpu_limit
            gpu_limit.set_percent(self.settings.get("gpu.limit_percent", 70))        # how much of the graphics card she may use (AI chat layers, voice memory)
        except Exception:
            _dbg.debug("ignored error (line 152)", exc_info=True)
            pass
        try:
            from control import binds as _binds
            _binds.set_preset_names(self.settings)
        except Exception:
            _dbg.debug("ignored error (line 157)", exc_info=True)
            pass
        if not self.settings.get("updates.ask_reset", False):
            # 0.41.1: updates install by themselves again. An older saved "ask me first" is switched off ONCE; switch it on again if you want it.
            self.settings.set("updates.ask", False)
            self.settings.set("updates.ask_reset", True)
            try:
                self.settings.save()
            except OSError:
                pass
        setup_logging(self.settings.get("app.log_level", "INFO"), self._logs_dir)
        self.log = get_logger("app")
        self.log.info("%s %s starting (Python %s)", APP_NAME, APP_VERSION, platform.python_version())

        self.event_config = load_event_config()
        self.database = Database(self._database_path).initialise()

        self.bus = EventBus()
        self.bus.subscribe(ALL_EVENTS, self._log_event)

        self.session_id = self.database.execute("INSERT INTO sessions DEFAULT VALUES")
        self.started_at = datetime.now()

        # Game knowledge and event handling
        self.state = GameState()
        self.state.red_alert_provider = lambda: bool(getattr(self.red_alert, "active", False))
        self.state.my_faction_provider = lambda: self.settings.get("bgs.my_faction", "")        # journal/bgs.py: which minor faction is yours
        self.state.exobiology = ExobiologyTracker(paths.CONFIG_DIR / "exobiology_values.json", paths.DATA_DIR)
        self.state.owned = OwnedSystems(paths.DATA_DIR / "owned_systems.json")
        self.state.milestones = GameMilestones(paths.DATA_DIR / "game_milestones.json")
        self.state.bio = BioPredictor(self.state.exobiology, BioCodex(paths.DATA_DIR / "bio_codex.json"), self.settings,
                                     learned=BioLearned(paths.DATA_DIR / "bio_learned.json"))
        self.registry = load_registry()
        self.processor = EventProcessor(self.bus, self.event_config, self.state, self.registry)
        self.processor.modes = lambda: self.settings.get("events.modes", {})          # 'What she reacts to' page: speak / quiet / ignore for each event
        try:
            from navigation.settlement_recorder import SettlementRecorder
            self.settlement_recorder = SettlementRecorder(lambda: self.state)
            self.processor.raw_listeners.append(self.settlement_recorder.on_entry)
            from navigation.settlement_track import SettlementTracker
            self.settlement_tracker = SettlementTracker(lambda: self.state, self.settlement_maps, self.settlement_view)
            self.processor.raw_listeners.append(self.settlement_tracker.on_entry)
            self.settlement_recorder.mark_hook = self.settlement_tracker.on_mark
            self.settlement_recorder.layout_provider = lambda: (self.settlement_tracker.settlement or {}).get("map") or self.settlement_view.current
        except Exception:
            self.log.exception("The settlement recorder could not start")
            self.settlement_recorder = self.settlement_tracker = None
        try:
            from control.auto_subtarget import AutoSubTarget
            self.auto_subtarget = AutoSubTarget(self.settings, lambda: self.commands, lambda: self.red_alert, lambda: self.state)
            self.processor.raw_listeners.append(self.auto_subtarget.on_entry)
        except Exception:
            self.log.exception("The red alert power plant picker could not start")
        if record_events:
            saver = EventLogger(self.database, self.session_id)
            saver.trim_old()
            saver.attach(self.bus)
            self.event_logger = saver
        if show_events:
            self.bus.subscribe(ALL_EVENTS, print_event)

        from memory.store import MemoryStore
        self.memory_store = MemoryStore(self.database)
        if record_events:                          # --demo never writes memories
            from memory.keeper import MemoryKeeper
            self.memory_keeper = MemoryKeeper(self.bus, self.memory_store, self.settings, state_provider=lambda: self.state)
            self.memory_keeper.attach()
            self.state.owned.on_claim = lambda name: self.memory_store.add(
                "owned_system", "you claimed %s as your own system" % name, name, importance=3)

        self.bus.publish("app.started", {"session_id": self.session_id})
        self.log.info("%s online.", APP_NAME)

    def start_speech(self):
        """Give STARLING her voice. Returns True if she is ready to speak."""
        if not self.settings.get("speech.enabled", True):
            self.log.info("Speech is switched off in settings.json")
            return False
        self.providers = build_providers(self.settings)
        kokoro = self.providers.get("kokoro")
        if kokoro is not None:
            kokoro.start_loading()   # background thread: the game is never held up
        rules = load_rules()
        self.speech = SpeechManager(self.providers, self.settings, self.bus, rules["max_age_seconds"])
        self.speech.start()

        pack_name = self.settings.get("personality.active_voicepack", "default")
        self.dialogue = DialogueManager(
            paths.VOICEPACKS_DIR / pack_name,
            [paths.DIALOGUE_DIR / "core_lines.json"],
        ).load()
        self.dialogue.attach_memory(paths.DATA_DIR / "recent_lines.json")
        missing = self.dialogue.missing_audio()
        if missing:
            self.log.warning("%d dialogue lines name an mp3 that is missing", len(missing))

        from personality.flavour import Flavour
        flavour = Flavour(self.dialogue, self.settings,
                          lambda: self.state.exobiology.carried_total() if self.state and self.state.exobiology else 0,
                          combat_provider=self._in_combat)
        self.flavour = flavour
        self.speaker = EventSpeaker(self.bus, self.speech, self.dialogue, self.settings, rules, flavour=flavour, echo=self.echo, rng=random.Random())
        self.speaker.attach()

        # Her mood follows what you do in the game (not saved during --demo).
        from personality.mood_engine import MoodEngine
        from journal.notoriety import NotoriousShips, ship_is_wanted
        if self.state is not None:
            self.state.notoriety = NotoriousShips(paths.DATA_DIR / "notorious_ships.json")
            from journal.storage import StorageBook
            self.state.storage = StorageBook(paths.DATA_DIR / "storage.json")           # where your stored ships and modules are (0.96.284)
            from navigation.record_cleaners import RecordCleanerMemory
            self.state.record_cleaners = RecordCleanerMemory(paths.DATA_DIR / "record_cleaners.json")
        self.mood = MoodEngine(self.bus, self.settings, dialogue=self.dialogue, persist=self._record_events,
                               wanted_provider=lambda: ship_is_wanted(self.state),
                               speak=lambda text: self.speech.say(text=text, priority="normal", event_name="mood.react")
                               if self.speech is not None else None)
        self.mood.exo_provider = lambda: self.state.exobiology.carried_total() if self.state and self.state.exobiology else 0
        self.mood.attach()
        try:                                    # her tastes colour her mood; her judgement decides which repeating commentary is worth saying
            from personality import categories
            from personality.interest import Interest
            from personality.tastes import Tastes
            self.tastes = Tastes(persist=self._record_events)
            self.interest = Interest(self.tastes, persist=self._record_events, rng=random.Random(), category_of=categories.category_of)
            self.mood.tastes = self.tastes
            self.mood.praise_listener = self.interest.praised
            self.speaker.interest = self.interest
            self.log.info("Her tastes: %s", self.tastes.describe())
        except Exception:
            self.log.exception("Her tastes and judgement could not be set up")
        from journal.crime_watch import CrimeWatch
        self.crime_watch = CrimeWatch(self.bus, self.settings)       # "did you get away with it?" (Law and Disorder)
        self.crime_watch.attach()
        from journal.notoriety import NotorietyWatch, ship_level
        self.notoriety_watch = NotorietyWatch(self.bus, lambda: self.state, enabled=lambda: bool(self.settings.get("personality.dark_side", True)))           # her dark side follows the ship you fly
        self.notoriety_watch.attach()
        self.mood.dark_provider = self.dark_level
        from journal.crime_watch import ScanWatch
        self.scan_watch = ScanWatch(self.bus, self.settings, modules_provider=lambda: getattr(self.state, "modules", None))
        self.scan_watch.attach()
        from journal.cargo_law import CargoLaw
        self.cargo_law = CargoLaw(self.bus, self.settings,
                                  lambda: getattr(self, "journal_folder", None) or find_journal_folder(self.settings.get("journal.folder", "")),
                                  contraband_provider=lambda: self.scan_watch.illegal_aboard)          # "you are carrying stolen goods into this system"
        self.cargo_law.attach()
        self.mood.start_timer()                 # ends her temporary moods on time
        from personality.favourite_ship import FavouriteShip
        self.favourite_ship = FavouriteShip(
            lambda: self.state, self.settings, persist=self._record_events,
            say=lambda key, fields: self._say_line(key, fields))
        self.mood.good_listener = self.favourite_ship.add
        from personality.activity import ActivityGuess, ShipHistory
        self.activity = ActivityGuess(self.bus, self.settings, lambda: self.state, history=ShipHistory(persist=self._record_events),
                                      notoriety_provider=lambda: getattr(self.state, "notoriety", None), favourite=self.favourite_ship, tastes=self.tastes)
        self.activity.attach()                                        # counts kills, rocks, scans and sales per ship
        from journal.ship_travel import ShipTravel
        from navigation.voice import Narrator as _TravelNarrator
        _travel_narrator = _TravelNarrator(lambda: self.speech, lambda: self.dialogue, self.settings)
        self.ship_travel = ShipTravel(persist=self._record_events, state_provider=lambda: self.state,
                                      announce=lambda key, values: _travel_narrator.say(key, values))
        self.ship_travel.attach(self.bus)                             # adds each jump's light years to the ship you fly
        import atexit as _atexit
        _atexit.register(self.ship_travel.save)
        from journal.clean_watch import CleanWatch
        self.clean_watch = CleanWatch(lambda: self.state, lambda name, data: self.bus.publish(name, data, "normal" if name == "CleanGuess" else "low"),
                                      enabled=lambda: self.settings.get("personality.clean_guess", True))
        if getattr(self, "processor", None) is not None:
            self.processor.raw_listeners.append(self.activity.on_entry)       # a new ship = her guess
            self.processor.line_listeners.append(self.clean_watch.on_line)    # every journal line (known or not), so a silent spend can be told from a purchase
        if getattr(self, "processor", None) is not None:
            try:                                          # what Law and Disorder writes in the journal, for the next diagnostics zip (0.96.274)
                from journal.law_notes import LawNotes
                self.law_notes = LawNotes(paths.DATA_DIR / "law_notes.jsonl", folder=lambda: getattr(self, "journal_folder", None))
                self.processor.line_listeners.append(self.law_notes.on_line)
                self.clean_watch.note = self.law_notes.note
            except Exception:
                self.log.exception("The law notes could not start")
        if getattr(self, "processor", None) is not None:
            try:                                          # the small numbers she can be asked for: missions, bodies mapped, rebuy, bounty total, pad (0.96.269)
                from journal.session_facts import SessionFacts
                self.state.facts = SessionFacts()
                self.processor.raw_listeners.append(self.state.facts.on_entry)
            except Exception:
                self.log.exception("Session facts could not start")

        # Questions she asks out loud (facts, valuable planets, life) and the yes/no answers.
        from personality.ask import AskManager
        from personality.facts import FactBook
        self.ask = AskManager(self.bus, self.speech, self.dialogue, self.settings,
                              FactBook(self.dialogue, persist=self._record_events),
                              state_provider=lambda: self.state,
                              listening_provider=lambda: self.listener is not None and self.listener.ready.is_set(),
                              plot_provider=lambda system: self.plot_system_by_macro(system))
        self.ask.attach()
        self.ask.schedule_midgame(self.game_is_active)       # started while already playing: ask after a moment

        # The Watcher (Void Compass's orb): she answers him, and makes him wait for a calm moment.
        self.start_watcher_bridge()
        self.start_stream_chat()

        # Incoming chat messages, read out when nothing else is happening.
        from personality.messages import MessageReader
        self.message_reader = MessageReader(self.bus, self.speech, self.dialogue, self.settings,
                                            state_provider=lambda: self.state, ask_provider=lambda: self.ask)
        self.message_reader.attach()

        # The hello when you load into the game: ship, where you are, and how she feels.
        from personality.greeter import LoginGreeter
        from memory.recall import MemoryRecall
        self.memory_recall = MemoryRecall(self.memory_store, self.dialogue, self.settings, speech=self.speech)
        self.greeter = LoginGreeter(self.bus, self.speech, self.dialogue, self.settings,
                                    state_provider=lambda: self.state, flavour=flavour, memory=self.memory_recall, mood=self.mood,
                                    recap_provider=lambda: self.stats.recap() if getattr(self, "stats", None) is not None else None)
        self.greeter.attach()

        # Gets new lines ready in the background when the CPU is free (see tts/voice_warmer.py).
        if kokoro is not None:
            from tts.voice_warmer import VoiceWarmer
            self.warmer = VoiceWarmer(kokoro, self.dialogue, self.settings, speech=self.speech,
                                      free_provider=self.cpu_is_free,
                                      state_file=paths.DATA_DIR / "voice_prepared.json")
            if str(self.settings.get("tts.warm_cache", "idle")).lower() != "off":
                self.warmer.start()

        from core.gpu_watch import GpuWatch
        self.gpu_watch = GpuWatch(lambda: self.listener)
        self.gpu_watch.start()

        # Small talk when it has been quiet (only while Status.json shows the game is running).
        from personality.chitchat import ChitChat
        self.chitchat = ChitChat(self.bus, self.speech, self.dialogue, self.settings, state_provider=lambda: self.state,
                                 active_provider=self.game_is_active, memory=self.memory_recall)
        self.chitchat.attach()
        self.chitchat.start()
        from personality.smalltalk import SmallTalk
        from personality.lore import LoreTeller
        self.lore = LoreTeller(self.speech, self.dialogue, self.settings, path=paths.DATA_DIR / "lore.json")
        from personality.eoc import EOCTeller
        self.eoc = EOCTeller(self.speech, self.dialogue, self.settings, state_provider=lambda: self.state)
        self.smalltalk = SmallTalk(self.speech, self.dialogue, self.settings, chitchat=self.chitchat, mood=self.mood, lore=self.lore,
                                   eoc=self.eoc, favourite=getattr(self, "favourite_ship", None))
        from personality.brain import Brain
        from mining import minerals
        minerals.bind(self.settings)          # the Mining page's ten favourite minerals
        from mining.tracker import MiningTracker
        from mining.prices import PriceFinder
        self.miner = MiningTracker(self.bus)
        self.miner.attach()
        self.prices = PriceFinder(self.settings)
        from mining.merit import MeritFinder
        self.merit = MeritFinder(self.settings)
        from memory.stats import StatsKeeper
        from navigation.voice import Narrator as _StatsNarrator
        _stats_narrator = _StatsNarrator(lambda: self.speech, lambda: self.dialogue, self.settings)
        self.stats = StatsKeeper(self.bus, paths.DATA_DIR / "stats.json",
                                 announce=lambda key, values: _stats_narrator.say(key, values) if self.settings.get("stats.enabled", True) else None)
        self.stats.chat_people = lambda: len(getattr(getattr(getattr(self, "stream_chat", None), "director", None), "chatters", ()) or ())
        self.stats.attach()
        import atexit
        atexit.register(self.stats.flush)
        from memory.habits import HabitKeeper
        from events.carriers import is_own_carrier, spoken_station
        import events.carriers as _carriers
        _carriers.MEMORY_FILE = paths.DATA_DIR / "carrier.json"
        _carriers.load_memory(self.state)
        self.habits = HabitKeeper(
            self.bus, paths.DATA_DIR / "habits.json",
            announce=lambda key, values: _stats_narrator.say(key, values),
            hours=self.hours_together, jumps=lambda: self.stats.jumps_total if self.stats is not None else 0,
            enabled=lambda: bool(self.settings.get("memory.habits", True)) and bool(self.settings.get("memory.enabled", True)),
            system=lambda: getattr(self.state, "system", None),
            own_carrier=lambda data: is_own_carrier(data, self.state),
            station_name=lambda data: spoken_station(data, self.state),
            home_names=lambda: (getattr(self.state, "fleet_carrier_callsign", None), getattr(self.state, "fleet_carrier_name", None)))
        self.habits.attach()
        atexit.register(self.habits.flush)
        if self.chitchat is not None:
            self.chitchat.habits = self.habits
        from mining.services import ServiceFinder
        self.services = ServiceFinder(self.settings)
        from memory.profile import PlayerProfile
        self.profile = PlayerProfile(paths.DATA_DIR / "player_profile.json", enabled=lambda: bool(self.settings.get("brain.profile", True)))
        if self.memory_recall is not None:
            self.memory_recall.profile = self.profile            # so "what do you remember", "how is my dog" and "do I like pizza" can use it
            self.memory_recall.habits = getattr(self, "habits", None)
        from personality.llm import LocalLLM
        from core import ships as ship_table
        from personality.lookup import LearnedFacts, OnlineLookup
        self.lookup = OnlineLookup(self.settings, LearnedFacts(paths.DATA_DIR / "learned_facts.json"),
                                    ships=lambda: sorted(set(ship_table.known().values())))
        from personality.unanswered import Unanswered
        self.unanswered = Unanswered(paths.DATA_DIR / "unanswered_questions.json")
        from personality.people import People
        from personality.ships_info import ShipInfo
        self.people = People(paths.DATA_DIR / "people.json")
        self.llm = LocalLLM(self.settings)
        try:
            self._start_vram_guard()
        except Exception:
            self.log.exception("The memory guardian could not be set up")
        try:
            self.llm.warm_up()                  # only does anything when "Keep the AI model loaded" is on
        except Exception:
            self.log.exception("The AI chat warm-up failed")
        self.brain = Brain(self.speech, self.dialogue, self.settings, state_provider=lambda: self.state, chitchat=self.chitchat,
                           facts=getattr(self.ask, "facts", None), mining=self.miner, prices=self.prices, ask=self.ask, merit=self.merit, services=self.services, stats=self.stats,
                           profile=self.profile, llm=self.llm, lookup=self.lookup, unanswered=self.unanswered, people=self.people, ships=ShipInfo())
        self.brain.tastes = self.tastes
        self.brain.eoc = self.eoc
        self.brain.activity = self.activity
        self.brain.live.travel = getattr(self, "ship_travel", None)       # 'how far has my Caspian travelled?'
        self.brain.mood_engine = self.mood
        self.brain.on_cleaned = lambda: self.bus.publish("ShipCleaned", {}, "low")
        return True

    def cpu_is_free(self):
        """True when the game is not running, you are in a menu, or you are docked: a good time to prepare her voice."""
        try:
            return (not self.game_is_active()) or bool(self.state and self.state.docked)
        except Exception:
            return False

    def prepare_voice_now(self):
        """Dashboard button. Returns a sentence for the screen (the dashboard also shows a progress bar)."""
        if self.warmer is None:
            return "Her voice is not set up, so there is nothing to prepare."
        if self.warmer.finished and not self.warmer.force:
            return self.warmer.status()
        if not self.warmer.force:
            self.warmer.run_now()
        return "Preparing her voice in the background. It uses some CPU for a few minutes, and you can keep using the dashboard."

    def game_is_active(self):
        """True while you are in the cockpit or on foot and Elite is still writing Status.json."""
        import time as _time
        try:
            if not (self.state and self.state.status_seen) or self.monitor is None:
                return False
            return _time.time() - self.monitor.status.path.stat().st_mtime < 600
        except (OSError, AttributeError):
            return False

    def start_listening(self):
        """
        Give STARLING ears. Returns (True, "") or (False, "why not").
        Needs start_speech() first, so she can answer, and a microphone.
        """
        if self.listener is not None:
            return True, ""            # already listening: never start a second pair of ears
        from stt.listener import Listener
        from stt.microphone import MicrophoneStream, find_microphone
        from stt.providers import build_stt_providers, choose_stt
        self.stt_providers = build_stt_providers(self.settings)
        stt = choose_stt(self.stt_providers, self.settings)
        if stt is None:
            reasons = "; ".join("%s: %s" % (n, p.available()[1]) for n, p in self.stt_providers.items()
                                if not p.available()[0])
            return False, "No listening provider is available (%s)" % reasons
        device = find_microphone(self.settings.get("stt.microphone", ""))
        runner = self.ensure_commands()
        if hasattr(stt, "hint_words"):          # give the recogniser her name and this player's own phrases
            from core.identity import wake_phrase
            stt.hint_words = lambda: (wake_phrase(self.settings),
                                      self.learning.top_phrases() if self.learning is not None else [],
                                      self._names_to_hear())
        gate = self.start_push_to_talk()
        self.listener = Listener(self.bus, stt, self.settings, lambda: MicrophoneStream(device), gate=gate)
        self.listener.on_barge = lambda: self.speech.interrupt() if self.speech is not None else None
        if self.ask is not None:
            self.listener.interceptor = self.ask.handle_heard
        if self.speech is not None and self.dialogue is not None:
            self.voice_replies = VoiceReplies(self.bus, self.speech, self.dialogue, self.settings,
                                              commands_active=runner is not None)
            self.voice_replies.attach()
            from personality.manners import Manners
            self.manners = Manners(self.bus, self.speech, self.dialogue, self.settings, mood=self.mood)
            if self.interest is not None:
                self.manners.on_praise = self.interest.praised
            self.manners.attach()
        self.listener.start()
        return True, ""

    def ensure_buttons(self):
        """The reader for keyboard / mouse / joystick (X52) buttons. None if this computer cannot do it."""
        if self.buttons is None:
            try:
                from control.inputs import ButtonReader
                self.buttons = ButtonReader()
            except Exception as error:      # not Windows, or the joystick service is missing
                self.log.warning("Button reading is not available here: %s", error)
                return None
        return self.buttons

    def start_push_to_talk(self):
        """Start watching the push-to-talk button. Returns the PushToTalk object or None."""
        if self.ptt is not None:
            return self.ptt
        reader = self.ensure_buttons()
        if reader is None:
            return None
        from control.ptt import PushToTalk, windows_beep
        self.ptt = PushToTalk(self.settings, reader, beep=windows_beep,
                              on_open=lambda: self.speech.interrupt() if self.speech is not None else None)
        self.ptt.start()
        return self.ptt

    def ensure_commands(self):
        """Voice commands: understands a sentence and presses your Elite key. Safe to call twice."""
        if self.commands is not None:
            return self.commands
        try:
            from control.binds import BindingBook
            from control.runner import CommandRunner
            from control.sender import KeySender
            from control.learning import VoiceLearning
            from control.matcher import Matcher
            self.learning = VoiceLearning(paths.DATA_DIR / "voice_learning.json",
                                          enabled=lambda: bool(self.settings.get("stt.learning", True)))
            self.commands = CommandRunner(
                self.bus, self.speech, self.dialogue, self.settings, book=BindingBook(), sender=KeySender(),
                matcher=Matcher(learning=self.learning),
                state_provider=lambda: self.state, flavour=self.flavour, echo=self.echo, route=self.ensure_route(),
                macro_hooks=self._macro_hooks(),
                memory=self.memory_recall, smalltalk=self.smalltalk, brain=self.brain)
            self.commands.background_chat = True       # a slow chat answer (3-6 s) must not make a key-press command wait behind it
            from control.teach import TeachHelper
            self.commands.extra_helpers.append(TeachHelper(lambda: self.commands))
            try:                                              # the quiz (0.96.273): "ask me a quiz question" / "quiz me"
                from personality.quiz import Quiz
                self.quiz = Quiz(self.dialogue, self.settings, paths.CONFIG_DIR / "quiz.json")
                self.commands.quiz = self.quiz
                self.commands.add_helper(self.quiz, first=True)
            except Exception:
                self.log.exception("The quiz could not start")
            self.commands.experiment_path = paths.DATA_DIR / "subtarget_experiment.jsonl"       # sub-target experiment (0.96.287)
            try:                                              # shadow mode (0.96.268): she guesses what you meant by a sentence she missed, and only writes it down
                from control.freeform import Freeform
                self.freeform = Freeform(self.settings, self.llm, self.commands.matcher, paths.DATA_DIR / "freeform_shadow.jsonl")
                self.commands.freeform = self.freeform
            except Exception:
                self.log.exception("Free-form shadow mode could not start")
            self.commands.journal_boost = lambda seconds: self.monitor.look_fast(seconds) if self.monitor is not None else None
            # Void Compass overlays: the runner makes its own client from settings voidcompass.port on first use
            try:
                from control.bio_voice import BioOverlayVoice
                from navigation.voice import Narrator
                self.commands.extra_helpers.append(BioOverlayVoice(
                    lambda: self.state, Narrator(lambda: self.speech, lambda: self.dialogue, self.settings)))
            except Exception:
                self.log.exception("The biology overlay voice command could not start")
            try:
                from control.settlement_voice import SettlementMapVoice
                if self.settlement_maps is not None:
                    tracker = getattr(self, "settlement_tracker", None)
                    say_it = lambda text: self.speech.say(text=text, priority="normal", event_name="settlement.map")
                    if tracker is not None:
                        tracker.say = say_it
                    self.commands.extra_helpers.append(SettlementMapVoice(self.settlement_maps, self.settlement_view,
                                                                          suggest=tracker.suggestion if tracker is not None else None,
                                                                          dismissed=tracker.set_dismissed if tracker is not None else None,
                                                                          options=tracker.options if tracker is not None else None,
                                                                          say=say_it))
                    if tracker is not None:
                        self.commands.extra_helpers.append(tracker)
                if getattr(self, "settlement_recorder", None) is not None:
                    self.commands.extra_helpers.append(self.settlement_recorder)
                try:
                    from navigation.radar_test import RadarTest
                    recorder = getattr(self, "settlement_recorder", None)
                    self.commands.extra_helpers.append(RadarTest(
                        lambda: self.state,
                        settlement_name=(lambda: ((recorder.current or {}).get("settlement") or {}).get("Name")) if recorder is not None else None,
                        say=lambda text: self.speech.say(text=text, priority="normal", event_name="radar.test")))
                except Exception:
                    self.log.exception("The radar test could not start")
                try:
                    self._start_hack()
                except Exception:
                    self.log.exception("The base hack could not start")
            except Exception:
                self.log.exception("The settlement map voice command could not start")
            try:
                from core.red_alert import RedAlert
                from navigation.voice import Narrator
                self.red_alert = RedAlert(self.settings, lambda: self.speech, lambda: self.providers.get("kokoro"), lambda: self.flavour,
                                          Narrator(lambda: self.speech, lambda: self.dialogue, self.settings), combat_mode=self._red_alert_combat_mode)
                self.commands.extra_helpers.insert(0, self.red_alert)
            except Exception:
                self.log.exception("Red alert could not start")
            try:
                from ui.window_voice import WindowVoice
                from navigation.voice import Narrator
                self.commands.extra_helpers.append(WindowVoice(
                    self.settings, self.request_ui, Narrator(lambda: self.speech, lambda: self.dialogue, self.settings)))
            except Exception:
                self.log.exception("The window voice commands could not start")
            try:
                from streaming.voice import StreamChatVoice
                from navigation.voice import Narrator
                self.commands.extra_helpers.append(StreamChatVoice(
                    self.settings, Narrator(lambda: self.speech, lambda: self.dialogue, self.settings)))
            except Exception:
                self.log.exception("The stream chat voice command could not start")
            try:
                from control.quiet_voice import ChatModeVoice
                from navigation.voice import Narrator as _CNarrator
                self.commands.extra_helpers.insert(0, ChatModeVoice(lambda: getattr(self, "brain", None),
                                                                    _CNarrator(lambda: self.speech, lambda: self.dialogue, self.settings)))
            except Exception:
                self.log.exception("The chat mode voice command could not start")
            try:
                from control.quiet_voice import QuietVoice
                from navigation.voice import Narrator as _Narrator
                self.commands.extra_helpers.insert(0, QuietVoice(self.settings, lambda: self.speech,
                                                                _Narrator(lambda: self.speech, lambda: self.dialogue, self.settings),
                                                                on_quiet=lambda: self.interest.silenced() if self.interest is not None else None))
            except Exception:
                self.log.exception("The quiet voice command could not start")
            try:
                from streaming.intro import IntroVoice
                from navigation.voice import Narrator
                self.commands.extra_helpers.append(IntroVoice(
                    lambda: getattr(self, "stream_intro", None), Narrator(lambda: self.speech, lambda: self.dialogue, self.settings)))
            except Exception:
                self.log.exception("The stream intro voice command could not start")
            try:
                from control.route_map_voice import RouteMapVoice
                from navigation.voice import Narrator
                self.commands.extra_helpers.append(RouteMapVoice(
                    lambda: self.state, Narrator(lambda: self.speech, lambda: self.dialogue, self.settings)))
            except Exception:
                self.log.exception("The route map voice command could not start")
            try:
                from stt.training import VoiceTrainer, load_phrases
                self.trainer = VoiceTrainer(load_phrases(), self.learning, self.commands._speak, self.settings)
                self.commands.trainer = self.trainer
                self.commands.extra_helpers.append(self.trainer)
            except Exception:
                self.log.exception("Voice training could not start")
            self.commands.attach()
            self._connect_auto_plot()
            if self.settings.get("voidcompass.enabled", True):
                self.commands.learn_overlays_in_background(log=self.log)
        except Exception:
            self.log.exception("Voice commands could not start")
            self.commands = None
        return self.commands

    def start_stream_chat(self):
        """Viewers' chat (Twitch now). Does nothing until it is switched on on the Streaming page."""
        if getattr(self, "stream_chat", None) is not None:
            return self.stream_chat
        try:
            from streaming.wiring import build
            self.stream_chat = build(self)
            self.stream_chat.start()
        except Exception:
            self.log.exception("Stream chat could not start")
            self.stream_chat = None
        return self.stream_chat

    def start_watcher_bridge(self):
        if getattr(self, "watcher", None) is not None:
            return self.watcher
        try:
            from control.voidcompass import DEFAULT_PORT, VoidCompass
            from personality.watcher import WatcherBridge
            try:
                port = int(str(self.settings.get("voidcompass.port", DEFAULT_PORT)).strip())
            except ValueError:
                port = DEFAULT_PORT
            self.watcher = WatcherBridge(self.bus, self.speech, self.dialogue, self.settings, VoidCompass(port=port),
                                         state_provider=lambda: self.state, ask_provider=lambda: self.ask)
            self.watcher.attach()
            self.watcher.start()
        except Exception:
            self.log.exception("The Watcher bridge could not start")
            self.watcher = None
        return self.watcher

    def _macro_hooks(self):
        voice = self.route_voice
        hooks = {"plot_waypoint": voice.prepare_plot} if voice is not None else {}
        hooks["auto_launch"] = self._launch_check
        hooks["show_off"] = self._showoff_check
        return hooks

    def _showoff_check(self):
        """Showing off opens and closes screens, so only from the cockpit and only when it is calm."""
        state = getattr(self, "state", None)
        if state is None or not getattr(state, "status_seen", False):
            return True, ""
        flags = getattr(state, "status_flags", 0) or 0
        flags2 = getattr(state, "status_flags2", 0) or 0
        if flags2 & 1:
            return False, "I can only show off from the cockpit, Commander."
        if flags & ((1 << 25) | (1 << 26)):
            return False, "Not from the SRV or a fighter, Commander."
        if flags & ((1 << 22) | (1 << 23) | (1 << 17) | (1 << 30)):
            return False, "Not now, Commander. We are busy."
        return True, ""

    def _launch_check(self):
        """'Launch' only works while docked, so she never presses Select somewhere else by mistake."""
        state = getattr(self, "state", None)
        if state is None or not getattr(state, "status_seen", False):
            return True, ""                                    # no Status.json yet: trust the commander
        if (getattr(state, "status_flags", 0) or 0) & 1:       # bit 0 = docked
            return True, ""
        return False, "We are not docked, Commander."

    def _connect_auto_plot(self):
        """Lets the route follower start the galaxy map macro by itself (when the setting is on)."""
        follower, runner = self.route_follower, self.commands
        if follower is None or runner is None:
            return
        import threading

        def go():
            threading.Thread(target=lambda: runner.run_text("plot the next waypoint", speak_unknown=False, auto=True),
                             name="auto-plot", daemon=True).start()
        follower.auto_plot = go

    def ensure_history_scan(self):
        """Reads all your old journals once so she learns your codex, real prices and what lives where. Safe to call twice."""
        if getattr(self, "history_scan", None) is not None:
            return self.history_scan
        from journal.history_scan import HistoryScan
        bio = self.state.bio
        self.history_scan = HistoryScan(
            lambda: getattr(self, "journal_folder", None) or find_journal_folder(self.settings.get("journal.folder", "")),
            bio.codex, bio.learned, self.state.exobiology, paths.DATA_DIR / "history_scan.json",
            store=self.memory_store, owned=self.state.owned)
        return self.history_scan

    def memory_text(self):
        """Everything she remembers, as plain text for the Memory page."""
        store = self.memory_store
        if store is None:
            return "Memory is not running."
        stats = store.stats()
        lines = ["Hours together: %.1f   Jumps: %s   Missions: %s   Times destroyed: %s" % (
            stats.get("hours_together", 0) or 0, stats.get("systems_visited", 0), stats.get("missions_completed", 0),
            stats.get("times_destroyed", 0))]
        for memory in store.all(30):
            lines.append("- %s" % memory["summary"])
        if len(lines) == 1:
            lines.append("Nothing remembered yet.")
        return "\n".join(lines)

    def forget_memories(self):
        if getattr(self, "profile", None) is not None:
            self.profile.clear()                 # what you told her about yourself goes too
        if getattr(self, "people", None) is not None:
            self.people.clear()                  # and the people you told her about
        if getattr(self, "habits", None) is not None:
            self.habits.clear()                  # and what she noticed you keep doing
        if getattr(self, "stats", None) is not None:
            self.stats.forget_sessions()         # and the one-line records of your play sessions
        if self.memory_store is None:
            return "Memory is not running."
        self.memory_store.forget_everything()
        return "Done. She has forgotten everything."

    def request_ui(self, name):
        """Her voice asks the dashboard to do something with a window (it looks every half second; see Dashboard._poll_ui_requests)."""
        self.ui_requests.append(str(name))
        del self.ui_requests[:-10]

    def knowledge(self):
        """Everything she has kept about you, for the 'What she knows about you' window (memory/knowledge.py)."""
        from memory.knowledge import Knowledge
        return Knowledge(self.memory_store, getattr(self, "profile", None), getattr(self, "people", None),
                         getattr(self, "habits", None), getattr(self, "stats", None))

    # ---- the optional AI chat (Personality page buttons) ----
    def install_ai_chat(self, progress=print):
        """Downloads the engine and the small model, then switches the AI chat on. Returns (ok, sentence for the screen)."""
        from personality import llm_server

        def note(text):
            self.log.info("AI chat install: %s", str(text).strip())          # so the log shows how far it got
            progress(text)
        ok, message = llm_server.install_all(progress=note, size=str(self.settings.get("llm.model_size", "small") or "small"))
        self.log.info("AI chat install %s: %s", "finished" if ok else "FAILED", message)
        if ok:
            self.settings.set("llm.enabled", True)
            self.settings.save()
            if getattr(self, "llm", None) is not None:
                self.llm.unload()
        return ok, message

    def install_ai_gpu(self, progress=print):
        """Downloads the graphics-card (Vulkan) AI engine (about 50 MB) and switches "AI chat on the graphics card" on. Returns (ok, sentence)."""
        from personality import llm_server

        def note(text):
            self.log.info("AI graphics-card engine install: %s", str(text).strip())
            progress(text)
        ok, message = llm_server.install_engine(progress=note, gpu=True)
        self.log.info("AI graphics-card engine install %s: %s", "finished" if ok else "FAILED", message)
        if ok:
            self.settings.set("llm.use_gpu", True)
            self.settings.save()
            if getattr(self, "llm", None) is not None:
                self.llm._gpu_failed = False
                self.llm.unload()
            message = "The AI chat will now run on your graphics card. Press 'Test the AI chat' to try it; if it fails she falls back to the processor by herself."
        return ok, message

    def install_voice_gpu(self, progress=print):
        """Voice page: installs the graphics-card torch into data/torch_gpu (see tts/gpu_torch.py). Returns (ok, sentence)."""
        from tts import gpu_torch

        def note(text):
            self.log.info("Graphics-card voice install: %s", str(text).strip())
            progress(text)
        ok, message = gpu_torch.install(progress=note)
        self.log.info("Graphics-card voice install %s: %s", "finished" if ok else "FAILED", message)
        return ok, message

    def remove_voice_gpu(self):
        from tts import gpu_torch
        gpu_torch.remove()
        return "The graphics-card voice library was deleted. Restart Starling and her voice uses the processor again."

    def install_australian_voice(self, progress=print):
        """Installs the Australian voice (MeloTTS) into its own private folder and picks it. Returns (ok, sentence for the screen)."""
        from tts import melo_install

        def note(text):
            self.log.info("Australian voice install: %s", str(text).strip())
            progress(text)
        ok, message = melo_install.install(progress=note)
        self.log.info("Australian voice install %s: %s", "finished" if ok else "FAILED", message)
        if ok:
            self.settings.set("tts.voice", "melo_en_au")
            self.settings.save()
        return ok, message

    def clear_voice_lines(self):
        """Deletes the saved voice lines (a speed-up only: they are made again when needed). Returns a sentence for the screen."""
        from tts import voice_space
        files, freed = voice_space.clear_cache()
        self.log.info("Cleared %d saved voice lines (%s)", files, voice_space.gb(freed))
        again = str(self.settings.get("tts.warm_cache", "idle")).lower() != "off"
        return ("Cleared %d saved voice lines and freed %s. " % (files, voice_space.gb(freed)) +
                ("She will slowly make them again when the PC is quiet; set 'Get new lines ready in the background' to off to keep the space." if again else
                 "Lines are made again as she needs them."))

    def test_ai_chat(self):
        """Starts the AI chat and asks for one sentence. Returns (ok, sentence for the screen)."""
        from personality.llm import LocalLLM
        llm = getattr(self, "llm", None) or LocalLLM(self.settings)
        ok, message = llm.test()
        self.log.info("AI chat test %s: %s", "worked" if ok else "FAILED", message)
        return ok, message

    def ensure_updates(self):
        if getattr(self, "updates", None) is None:
            from core.update_service import UpdateService
            self.updates = UpdateService(self.settings)
        return self.updates

    # ---- the Navigation page buttons (the same things you can say, for when you don't want to talk) ----
    def plot_route_now(self, destination=""):
        """Plot a neutron route. Empty destination = the one saved in settings. Returns a sentence for the screen."""
        voice = self.ensure_route()
        if voice is None:
            return "The neutron plotter could not start. Check the log."
        if not voice.enabled():
            return "The neutron route plotter is switched off in the settings."
        text = (destination or "").strip() or "my destination"
        return voice.plot(text)

    def run_command_now(self, text, delay=4.0, sleep=None, doing="do that"):
        """Runs a voice command (for example 'open the galaxy map') after a short wait, so you can click back into Elite."""
        runner = self.ensure_commands()
        if runner is None:
            return "Voice commands could not start. Check the log."
        import threading
        import time
        wait = sleep or time.sleep

        def go():
            wait(delay)
            runner.run_text(text, speak_unknown=False)
        threading.Thread(target=go, name="run-command", daemon=True).start()
        return "Switch to Elite now. I will %s in %d seconds." % (doing, int(delay))

    def plot_next_now(self, delay=4.0, sleep=None):
        """Runs the galaxy map macro for the next waypoint after a short wait, so you can click back into Elite."""
        return self.run_command_now("plot the next waypoint", delay, sleep, doing="plot the next waypoint")

    def plot_system_by_macro(self, system):
        """Copies a system name to the clipboard and runs the galaxy map macro ('plot the next waypoint') for it.
        No Spansh route is worked out. Returns (ok, reason)."""
        system = str(system or "").strip()
        if not system:
            return False, "I don't have a system name."
        voice = self.ensure_route()
        runner = self.ensure_commands()
        if voice is None or runner is None:
            return False, "voice commands are not running"
        from navigation.route import UNSAFE_BITS
        flags = getattr(self.state, "status_flags", 0) or 0
        if any((flags >> bit) & 1 for bit in UNSAFE_BITS):
            return False, "this is not a safe moment to open the galaxy map"
        voice.set_target(system)
        import threading
        threading.Thread(target=lambda: runner.run_text("plot the next waypoint", speak_unknown=False),
                         name="plot-system", daemon=True).start()
        return True, ""

    def clear_route_now(self):
        voice = self.ensure_route()
        if voice is None:
            return "The neutron plotter could not start."
        return voice.try_handle("cancel the route") or "There was no route."

    def ensure_route(self):
        """The neutron route follower and the 'plot a route' voice command. Safe to call twice."""
        if getattr(self, "route_voice", None) is not None:
            return self.route_voice
        try:
            from navigation.route import RouteFollower
            from navigation.spansh import Spansh
            from navigation.voice import Narrator, RouteVoice
            narrator = Narrator(lambda: self.speech, lambda: self.dialogue, self.settings)
            self.route_follower = RouteFollower(self.bus, self.settings, narrator, lambda: self.state)
            self.route_follower.attach()
            self.state.route_active = lambda: self.route_follower is not None and self.route_follower.active
            from navigation.jump_countdown import JumpCountdown
            self.jump_countdown = JumpCountdown(self.bus, lambda: self.speech, lambda: self.dialogue, self.settings,
                                                lambda: getattr(self, "monitor", None))
            self.jump_countdown.attach()
            self.route_voice = RouteVoice(self.route_follower, Spansh(), narrator, self.settings, lambda: self.state)
            from navigation.game_target import choose_target
            self.route_voice.plot_macro = lambda system: self.plot_system_by_macro(system)
            self.route_voice.game_target = lambda: choose_target(getattr(self, "journal_folder", None), self.state)
            self.bus.subscribe("FSDJump", self.route_voice.on_arrival)
            self.bus.subscribe("FuelScoop", self.route_voice.on_scoop)
            self._start_visited_backfill()
            self.route_voice.journal_folder_provider = lambda: getattr(self, "journal_folder", None)
            self.bus.subscribe("CollectCargo", self.route_voice.on_cargo)
        except Exception:
            self.log.exception("The neutron plotter could not start")
            self.route_voice = None
        return self.route_voice

    def ensure_bio_distance(self):
        """Beep and speak when you have walked far enough from a biological sample. Needs the monitor (Status.json)."""
        try:
            from journal.bio_distance import BioDistance
            from navigation.voice import Narrator
            narrator = Narrator(lambda: self.speech, lambda: self.dialogue, self.settings)
            self.bio_distance = BioDistance(self.bus, narrator, self.settings, lambda: self.state)
            self.bio_distance.attach()
            self.monitor.status.listeners.append(self.bio_distance.check)
        except Exception:
            self.log.exception("The biology distance alert could not start")
            self.bio_distance = None

    def start_bio_codex_scan(self):
        """Once, in the background: reads your old journals to learn which species are already in your codex."""
        try:
            codex = self.state.bio.codex
            if codex.history_done and codex.regions_done:
                return
            import threading
            threading.Thread(target=codex.scan_history, args=(self.journal_folder,), name="bio-codex", daemon=True).start()
        except Exception:
            self.log.exception("The codex history scan could not start")

    def hours_together(self):
        """Hours you have flown with her: everything saved before, plus this session so far."""
        try:
            saved = float((self.memory_store.stats().get("hours_together", 0) or 0)) if self.memory_store is not None else 0.0
            started = getattr(self.memory_keeper, "started", None)
            now = self.memory_keeper.clock() if started is not None else None
            return saved + (max(0.0, (now - started) / 3600.0) if started is not None else 0.0)
        except Exception:
            return 0.0

    def _names_to_hear(self):
        """Your carrier(s) and squadron, so the listening part spells them right (it hears "Battlestar Pegasus" as something odd otherwise)."""
        try:
            state = self.state
            names = [getattr(state, "fleet_carrier_name", None), getattr(state, "squadron", None)]
            names += list((getattr(state, "carrier_names", None) or {}).values())
            seen, out = set(), []
            for name in names:
                if name and name.casefold() not in seen:
                    seen.add(name.casefold())
                    out.append(name)
            return out
        except Exception:
            return []

    def _start_visited_backfill(self):
        """Once, in the background: reads the old journals for every star you have been to and every place you scooped fuel."""
        try:
            visited = self.route_voice.visited
            folder = getattr(self, "journal_folder", None) or find_journal_folder(self.settings.get("journal.folder", ""))
            if visited.backfilled or not folder:
                return
            import threading

            def work():
                try:
                    added = visited.backfill(folder, stop=lambda: getattr(self, "_stopping", False))
                    self.log.info("Visited stars: read the old journals, %d systems known, %d with a fuel scoop", len(visited), visited.scoop_count())
                except Exception:
                    self.log.exception("Reading the old journals for visited stars failed")
            threading.Thread(target=work, name="visited-backfill", daemon=True).start()
        except Exception:
            self.log.exception("The visited-stars reader could not start")

    def start_stats_history(self):
        """Once, in the background: reads the old journals so she knows which systems you have been in and scanned."""
        try:
            if self.stats is None or self.stats.history_done:
                return
            import threading
            threading.Thread(target=self.stats.scan_history, args=(self.journal_folder,), name="stats-history", daemon=True).start()
        except Exception:
            self.log.exception("The visited-systems scan could not start")

    def start_ship_travel_scan(self):
        """Once, in the background: adds up the light years of every jump in your old journals, ship by ship (journal/ship_travel.py)."""
        try:
            travel = getattr(self, "ship_travel", None)
            if travel is None or travel.scanned or not self.journal_folder:
                return
            import threading
            threading.Thread(target=travel.scan_folder, args=(self.journal_folder,), name="ship-travel", daemon=True).start()
        except Exception:
            self.log.exception("The ship distance scan could not start")

    def ensure_auto_shields(self):
        """Raises the suit shields when you draw a weapon or take damage on foot (dashboard setting, off by default)."""
        try:
            from control.auto_shields import AutoShields
            from control.binds import BindingBook
            from control.sender import KeySender
            book, sender = BindingBook(), KeySender()
            self.auto_shields = AutoShields(self.settings, book, sender)
            self.monitor.status.listeners.append(self.auto_shields.check)
            from events.shield_state import ShieldState
            ShieldState.own_press = self.auto_shields.caused
            for name in ("FactionKillBond", "Bounty"):              # signs of a fight on foot
                self.bus.subscribe(name, self.auto_shields.on_combat_event)
            from control.onfoot_care import OnFootCare
            from navigation.voice import Narrator
            narrator = Narrator(lambda: self.speech, lambda: self.dialogue, self.settings)
            self.onfoot_care = OnFootCare(self.settings, book, sender, narrator, lambda: self.journal_folder)
            self.monitor.status.listeners.append(self.onfoot_care.check)
        except Exception:
            self.log.exception("Auto shields could not start")
            self.auto_shields = None
        self.onfoot_care = None

    def ensure_mission_reminder(self):
        """Warns when a mission is about to run out and when you dock where one is due. Safe to call twice."""
        if getattr(self, "mission_reminder", None) is not None:
            return self.mission_reminder
        try:
            from control.mission_reminder import MissionReminder
            from navigation.voice import Narrator
            narrator = Narrator(lambda: self.speech, lambda: self.dialogue, self.settings)
            self.mission_reminder = MissionReminder(self.bus, self.settings, narrator, lambda: self.state, paths.DATA_DIR / "missions.json")
            self.mission_reminder.attach()
        except Exception:
            self.log.exception("The mission reminder could not start")
            self.mission_reminder = None
        return self.mission_reminder

    def ensure_bind_backup(self):
        """Keeps safe copies of your key bindings (copy only; never changes them). Safe to call twice."""
        if getattr(self, "bind_backup", None) is not None:
            return self.bind_backup
        try:
            from control.bind_backup import BindBackup
            from control.binds import bindings_folder
            self.bind_backup = BindBackup(self.bus, self.settings, bindings_folder, paths.DATA_DIR / "bind_backups")
            self.bind_backup.attach()
        except Exception:
            self.log.exception("The keybind backup could not start")
            self.bind_backup = None
        return self.bind_backup

    def ensure_limpet_reminder(self):
        """Reminds you to buy limpets when you dock in a mining ship. Safe to call twice."""
        if getattr(self, "limpet_reminder", None) is not None:
            return self.limpet_reminder
        try:
            from control.limpet_reminder import LimpetReminder
            from navigation.voice import Narrator
            narrator = Narrator(lambda: self.speech, lambda: self.dialogue, self.settings)
            self.limpet_reminder = LimpetReminder(self.bus, self.settings, narrator, lambda: self.state,
                                                  lambda: self.journal_folder)
            self.limpet_reminder.attach()
        except Exception:
            self.log.exception("The limpet reminder could not start")
            self.limpet_reminder = None
        return self.limpet_reminder

    def ensure_material_fill(self):
        """Says how full a material store is after you collect materials. Safe to call twice."""
        if getattr(self, "material_fill", None) is not None:
            return self.material_fill
        try:
            from control.material_fill import MaterialFill
            from navigation.voice import Narrator
            narrator = Narrator(lambda: self.speech, lambda: self.dialogue, self.settings)
            self.material_fill = MaterialFill(self.bus, self.settings, narrator, lambda: self.state)
            self.material_fill.attach()
        except Exception:
            self.log.exception("The material callout could not start")
            self.material_fill = None
        return self.material_fill

    def ensure_synthesis_talk(self):
        """Says a line when you synthesise ammo, repairs and so on. Safe to call twice."""
        if getattr(self, "synthesis_talk", None) is not None:
            return self.synthesis_talk
        try:
            from control.synthesis_talk import SynthesisTalk
            from navigation.voice import Narrator
            narrator = Narrator(lambda: self.speech, lambda: self.dialogue, self.settings)
            self.synthesis_talk = SynthesisTalk(self.bus, self.settings, narrator)
            self.synthesis_talk.attach()
        except Exception:
            self.log.exception("The synthesis lines could not start")
            self.synthesis_talk = None
        return self.synthesis_talk

    def ensure_regions(self):
        """Announces the galaxy region you jump into (and the first time you are in it). Safe to call twice."""
        if getattr(self, "region_tracker", None) is not None:
            return self.region_tracker
        try:
            from navigation.regions import RegionTracker
            from navigation.voice import Narrator
            narrator = Narrator(lambda: self.speech, lambda: self.dialogue, self.settings)
            self.region_tracker = RegionTracker(self.bus, narrator, self.settings, lambda: self.state,
                                                journal_folder=self.journal_folder)
            self.region_tracker.attach()
        except Exception:
            self.log.exception("The region announcer could not start")
            self.region_tracker = None
        return self.region_tracker

    def ensure_autohonk(self):
        """Auto honk on arrival. Always attached; the dashboard setting decides whether it does anything."""
        if self.autohonk is not None:
            return self.autohonk
        try:
            from control.autohonk import AutoHonk
            from control.binds import BindingBook
            from control.sender import KeySender
            self.autohonk = AutoHonk(self.bus, self.settings, BindingBook(), KeySender(),
                                     lambda: self.state, speech=self.speech)
            self.autohonk.attach()
        except Exception:
            self.log.exception("Auto honk could not start")
            self.autohonk = None
        return self.autohonk

    def on_nomad_docked(self, _event=None):
        """The Nomad is back aboard: put the hardpoints away. The game switches the ship's hardpoints back out a little AFTER you
        sit down, so she keeps watching for half a minute and sends 'weapons away' (at most 3 times) as soon as they are out."""
        if not self.settings.get("nomad.stow_hardpoints", True):
            return
        runner = self.ensure_commands()
        if runner is None:
            self.log.info("Nomad is home but voice commands are off, so the hardpoints stay as they are")
            return
        import threading
        import time

        def go():
            self.log.info("Nomad is back aboard: watching the hardpoints for 30 seconds")
            sent, last_sent, end = 0, 0.0, time.monotonic() + 30.0
            while time.monotonic() < end and sent < 3:
                time.sleep(0.5)
                flags = getattr(self.state, "status_flags", 0) or 0
                if not flags & (1 << 24):                         # not in the main ship (any more)
                    continue
                if flags & (1 << 6) and time.monotonic() - last_sent > 4.0:
                    self.log.info("Hardpoints are out after the Nomad came home: sending 'weapons away' (try %d)", sent + 1)
                    runner.run_text("weapons away", speak_unknown=False)
                    sent += 1
                    last_sent = time.monotonic()
        threading.Thread(target=go, name="nomad-stow", daemon=True).start()

    def _say_line(self, key, fields=None):
        """Speak a line of dialogue in her current mood, filling in {gaps} (used by the favourite ship)."""
        if self.speech is None or self.dialogue is None or not self.settings.get("speech.enabled", True):
            return False
        from core.identity import personalise
        from personality.mood_engine import effective_mood
        info = self.settings.get("personality.style", "personality") == "info"
        line = self.dialogue.pick(key, "" if info else effective_mood(self.settings), bool(self.settings.get("speech.allow_mature", False)), False)
        if line is None:
            return False

        class _Quiet(dict):
            def __missing__(self, k):
                return ""
        try:
            text = line.text.format_map(_Quiet(fields or {}))
        except (ValueError, IndexError):
            text = line.text
        return bool(self.speech.say(text=personalise(text, self.settings), priority="normal", event_name="personality.favourite"))

    def honk_now(self):
        """The dashboard's test button. Returns a sentence for the screen."""
        honk = self.ensure_autohonk()
        if honk is None:
            return "Auto honk could not start. Check the log."
        return honk.test_now()

    def ensure_combat_assist(self):
        """Auto pips, shield cells and heat sinks in a fight. Always attached; the dashboard toggles decide."""
        if self.combat_assist is not None:
            return self.combat_assist
        reader = self.ensure_buttons()
        if reader is None:
            return None
        try:
            from control.binds import BindingBook
            from control.combat_assist import CombatAssist
            from control.sender import KeySender
            self.combat_assist = CombatAssist(self.bus, self.settings, BindingBook(), KeySender(), reader,
                                              lambda: self.state, speech=self.speech, dialogue=self.dialogue)
            self.combat_assist.attach()
        except Exception:
            self.log.exception("Combat assist could not start")
            self.combat_assist = None
        return self.combat_assist

    def _in_combat(self):
        """True while you are in a fight (shot at in the last two minutes, or a ship is locked): she drops pet names and remarks."""
        import time
        state = self.state
        if state is None:
            return False
        if getattr(state, "target_locked", False):
            return True
        return time.monotonic() - getattr(state, "attacked_at", -999.0) < 120.0

    def _start_hack(self):
        """The EOC base hack game (navigation/hack.py) and what follows it (story, mood, next target). Optional: any failure leaves her as before."""
        import json
        from core import paths
        from navigation.hack import HackMode
        from navigation.hack_after import AfterHack
        from navigation.hack_next import NextTarget
        from navigation.radar_points import PointStore
        from navigation.voice import Narrator
        from personality.hack_lore import HackLore
        tracker = getattr(self, "settlement_tracker", None)
        recorder = getattr(self, "settlement_recorder", None)

        def settlement():
            s = getattr(tracker, "settlement", None) if tracker is not None else None
            if s is None:
                return None
            out = dict(s)
            out["market"] = s.get("market") or s.get("name")
            try:
                out["candidate_ids"] = [c["id"] for c in tracker.candidates()]
            except Exception:
                out["candidate_ids"] = []
            return out

        def read(name):
            try:
                with open(paths.ROOT / "maps" / name, encoding="utf-8") as handle:
                    return json.load(handle)
            except (OSError, ValueError):
                return {}
        narrator = Narrator(lambda: self.speech, lambda: self.dialogue, self.settings)
        store = PointStore()
        hack = HackMode(self.settings, lambda: self.state, settlement, store, getattr(self, "settlement_maps", None), narrator,
                        known_layouts=read("known_settlements.json"), survey=read("radar_survey.json"))
        lore = HackLore(lambda: self.speech, lambda: self.dialogue, self.settings, path=paths.DATA_DIR / "hack_lore.json")
        hack.on_complete.append(AfterHack(self.settings, lore, self.mood, narrator, store, next_target=NextTarget(),
                                          system_provider=lambda: getattr(self.state, "system", None)))
        if tracker is not None:
            hack.on_layout.append(tracker.adopt_layout)
            tracker.layout_hint = lambda market: (store.get(market) or {}).get("layout") if (store.get(market) or {}).get("done") else None
        self.hack = hack
        self.hack_lore = lore
        self.commands.extra_helpers.append(hack)
        self.commands.extra_helpers.append(lore)
        if getattr(self, "processor", None) is not None:
            self.processor.raw_listeners.append(hack.on_entry)
        try:
            self.bus.subscribe("GlideStarted", hack.on_glide)
        except Exception:
            self.log.exception("The hack could not hear the glide")

    def _red_alert_combat_mode(self):
        """Red alert: switch the cockpit to combat mode in the background (it says nothing and does nothing if it already is)."""
        import threading

        def work():
            try:
                self.commands.run_text("switch to combat mode", speak=False, auto=True)
            except Exception:
                self.log.exception("Red alert could not switch to combat mode")
        threading.Thread(target=work, name="red-alert-combat", daemon=True).start()

    def start_monitor(self):
        """Start watching the real game. Returns the journal folder, or None."""
        self.journal_folder = find_journal_folder(self.settings.get("journal.folder", ""))
        if self.journal_folder is None:
            return None
        self.ensure_autohonk()
        self.bus.subscribe("NomadDocked", self.on_nomad_docked)
        self.ensure_combat_assist()
        self.ensure_limpet_reminder()
        self.ensure_mission_reminder()
        self.ensure_bind_backup()
        self.ensure_material_fill()
        self.ensure_synthesis_talk()
        self.ensure_route()
        self.ensure_regions()
        poll = self.settings.get("journal.poll_seconds", 1.0)
        self.monitor = JournalMonitor(self.journal_folder, self.processor, self.bus, poll)
        if getattr(self, "settlement_recorder", None) is not None:
            self.monitor.status.listeners.append(self.settlement_recorder.on_status)
        if getattr(self, "settlement_tracker", None) is not None:
            self.monitor.status.listeners.append(self.settlement_tracker.on_status)
        if getattr(self, "clean_watch", None) is not None:
            self.monitor.status.listeners.append(self.clean_watch.on_status)
            if getattr(self, "law_notes", None) is not None:
                self.monitor.status.listeners.append(self.law_notes.on_status)       # credits dropping silently in a notorious ship = Record Cleaner
        self.ensure_bio_distance()
        self.start_bio_codex_scan()
        self.start_stats_history()
        self.start_ship_travel_scan()
        self.ensure_auto_shields()
        self.monitor.start()
        return self.journal_folder

    # ---- shutting down ----
    def _start_vram_guard(self):
        """core/vram_guard.py: listens to the graphics-card log's readings and steps her AI chat back when the card's memory is nearly full."""
        from core import gpu_limit
        from core.vram_guard import VramGuard

        def apply(level):
            gpu_limit.set_chat_level(level)
            if self.llm.reload_for_memory():
                return True
            gpu_limit.set_chat_level(self.vram_guard.level)         # she is mid-answer: keep the old level and try again at the next reading
            return False

        self.vram_guard = VramGuard(apply, busy=lambda: self.llm._busy, enabled=lambda: bool(self.settings.get("gpu.guard", True)),
                                    possible=lambda: self.llm.gpu_possible())
        if self.gpu_watch is not None:
            self.gpu_watch.on_reading.append(self.vram_guard.feed)

    def stop(self):
        self._stopping = True
        if getattr(self, "scan_watch", None) is not None:
            self.scan_watch.stop()
        if getattr(self, "crime_watch", None) is not None:
            self.crime_watch.stop()
        if getattr(self, "jump_countdown", None) is not None:
            self.jump_countdown.stop()
        try:
            self.bus.timer.report()                      # one last line: where her time went since the last report
        except Exception:
            _dbg.debug("ignored error (line 1409)", exc_info=True)
            pass
        try:
            self.dialogue.save_memory()
        except Exception:
            _dbg.debug("ignored error (line 1413)", exc_info=True)
            pass
        if getattr(self, "stream_chat", None) is not None:
            self.stream_chat.stop()
            self.stream_chat = None
        if getattr(self, "llm", None) is not None:
            self.llm.unload()                              # stops the AI chat engine program too
        if self.chitchat is not None:
            self.chitchat.stop()
            self.chitchat = None
        if self.warmer is not None:
            self.warmer.stop()
            self.warmer = None
        if getattr(self, "bio_distance", None) is not None:
            self.bio_distance.detach()
            self.bio_distance = None
        if getattr(self, "region_tracker", None) is not None:
            self.region_tracker.detach()
            self.region_tracker = None
        if getattr(self, "message_reader", None) is not None:
            self.message_reader.detach()
            self.message_reader = None
        if getattr(self, "watcher", None) is not None:
            self.watcher.detach()
            self.watcher = None
        if self.mood is not None:
            self.mood.stop_timer()
            self.mood.save()
            for kept in (self.tastes, self.interest, getattr(getattr(self, "activity", None), "history", None)):
                if kept is not None:
                    kept.save()
        if getattr(self, "gpu_watch", None) is not None:
            self.gpu_watch.stop()
            self.gpu_watch = None
        if self.listener is not None:
            self.listener.stop()
            self.listener = None
        if self.combat_assist is not None:
            self.combat_assist.detach()
            self.combat_assist = None
        if self.ptt is not None:
            self.ptt.stop()
            self.ptt = None
        if self.speech is not None:
            self.speech.stop()
            self.speech = None
        if self.monitor is not None:
            self.monitor.stop()
            self.monitor = None
            self._save_ignored_report()
        if self.database is None:
            return
        try:
            self.bus.publish("app.stopping")
            if self.event_logger is not None:
                self.event_logger.stop()          # write the last events before the database closes
                self.event_logger = None
            if self.session_id is not None:
                self.database.execute(
                    "UPDATE sessions SET ended_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (self.session_id,),
                )
            self.log.info("%s shut down cleanly.", APP_NAME)
        finally:
            self.database.close()
            self.database = None
            shutdown_logging()

    # ---- helpers ----
    def _save_ignored_report(self):
        """Write logs/ignored_events.txt: journal events STARLING doesn't know yet."""
        try:
            lines = self.processor.ignored_report()
            if not lines:
                return
            target = (self._logs_dir or paths.LOGS_DIR) / "ignored_events.txt"
            text = "Journal events STARLING ignored this session (name: count)\n\n" + "\n".join(lines) + "\n"
            target.write_text(text, encoding="utf-8")
        except OSError:
            self.log.exception("Could not save the ignored events report")

    def _log_event(self, event):
        self.log.debug("event %s [%s] %s", event.name, event.priority, event.data)

    def status_report(self):
        """A short, friendly report shown when STARLING starts."""
        relationship = self.database.fetch_one("SELECT * FROM relationship WHERE id = 1")
        critical = [n for n, i in self.event_config.items() if i["priority"] == "critical"]
        enabled = [n for n, i in self.event_config.items() if i["enabled"]]
        return [
            "",
            "==============================",
            "  %s is online." % APP_NAME,
            "==============================",
            "Version:          %s" % APP_VERSION,
            "Python:           %s" % sys.version.split()[0],
            "Project folder:   %s" % paths.ROOT,
            "Database:         %s (design version %d, %d tables)"
            % (paths.DATABASE_FILE.name, self.database.schema_version(), len(self.database.table_names())),
            "Relationship:     trust %d, patience %d, affection %d, respect %d"
            % (relationship["trust"], relationship["patience"], relationship["affection"], relationship["respect"]),
            "Events:           %d known, %d enabled, %d critical (always on)"
            % (len(self.event_config), len(enabled), len(critical)),
            "Event files:      %d loaded" % len(self.registry),
            "Log files:        %s" % paths.LOGS_DIR,
            "",
        ]
