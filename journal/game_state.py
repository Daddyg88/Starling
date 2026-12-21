"""What STARLING currently knows about the game. Updated by the event files."""

from dataclasses import dataclass, field
from typing import Optional

from journal.exobiology import ExobiologyTracker
from journal.bio_predict import BioPredictor
from journal.owned_systems import OwnedSystems
from journal.milestones import GameMilestones


@dataclass
class GameState:
    commander: Optional[str] = None
    ship: Optional[str] = None
    ship_name: Optional[str] = None
    ship_model: Optional[str] = None          # the model the game names ("Caspian Explorer"), as opposed to ship_name (your own name for it)
    system: Optional[str] = None
    station: Optional[str] = None
    docked: bool = False
    in_supercruise: bool = False
    slot_fit: Optional[dict] = None          # what is fitted, counted from the Loadout event: weapons by size, utility mounts, internals
    max_jump_range: Optional[float] = None  # ly, from the Loadout event (used for neutron routes)
    legal_state: Optional[str] = None       # Status.json LegalState ("Clean", "Wanted"...; Law and Disorder may add new words)
    balance: Optional[int] = None           # your credits (Status.json Balance, LoadGame Credits)
    ranks: dict = field(default_factory=dict)   # {"Combat": 5, "Trade": 3, ...} from the Rank and Promotion lines
    fuel_capacity: Optional[float] = None   # main tank size in tonnes
    hull_health: float = 1.0                # 1.0 = 100 percent
    shields_up: bool = True
    latitude: Optional[float] = None        # Status.json, while you are close to a planet (otherwise None)
    longitude: Optional[float] = None
    planet_radius: Optional[float] = None   # metres
    heading: Optional[float] = None         # Status.json, degrees (0 = north), while close to a planet
    altitude: Optional[float] = None        # Status.json, metres
    fuel_main: Optional[float] = None       # tonnes in the main tank now (Status.json), for the Home page
    cargo_tons: Optional[float] = None      # tonnes of cargo carried now (Status.json)
    cargo_capacity: Optional[float] = None  # from the Loadout event
    modules: list = field(default_factory=list)   # item names of the ship you fly now (Loadout event), for the limpet reminder
    system_security: Optional[str] = None   # "Low Security" ... from FSDJump / Location
    system_allegiance: Optional[str] = None
    factions: list = field(default_factory=list)        # the minor factions here, strongest first (journal/bgs.py)
    controlling_faction: Optional[str] = None           # SystemFaction: who controls the system
    conflicts: list = field(default_factory=list)       # wars and elections going on here
    station_faction: Optional[str] = None               # the faction that owns the station you last docked at
    status_raw: Optional[dict] = None                   # the last Status.json as read (journal/law_notes.py writes it to the diagnostics when the legal state changes)
    cleaner_here: bool = False                          # the station you are docked at lists a Record Cleaner (events/docked.py)
    red_alert_provider: object = None                   # () -> True while red alert is on (set by the app); the target call-outs use it
    my_faction_provider: object = None                  # () -> your own minor faction's name (the 'bgs.my_faction' setting), set by the app
    system_population: Optional[int] = None
    exobiology: ExobiologyTracker = field(default_factory=ExobiologyTracker)   # replaced by a saving one in app.py
    bio: BioPredictor = field(default_factory=BioPredictor)   # guesses what lives on planets with biological signals (replaced in app.py)
    milestones: GameMilestones = field(default_factory=GameMilestones)   # round numbers from the Statistics event (saving one in app.py)
    owned: OwnedSystems = field(default_factory=OwnedSystems)   # colonies you own (replaced by a saving one in app.py)
    wanted: bool = False                    # the game says you are wanted where you are (notoriety)
    mining_until: float = 0.0               # time.monotonic() until which she treats you as mining (set by limpet / prospector / refinery events)
    attacked_at: float = -999.0             # time.monotonic() of the last UnderAttack or hull damage
    in_nomad: bool = False                  # the Nomad (a ship-launched vessel) is out; the game reports it as an SRV
    status_flags: int = 0                   # the raw "Flags" from Status.json (gear, lights...), used by voice commands
    status_flags2: int = 0
    fire_group: Optional[int] = None         # Status.json FireGroup (0 = group A, 1 = B ...); None when the game does not say
    selected_weapon: str = ""        # Status.json SelectedWeapon (on foot); empty when none
    suit_energy: object = None        # Status.json suit energy 0-1, only if the game provides one (the manual lists none)
    health: object = None             # Status.json Health, 0-1 on foot (None when absent)
    bodies: dict = field(default_factory=dict)       # body name -> {"temperature": kelvin, "gravity": g} from Scan events
    notable: dict = field(default_factory=dict)      # body name -> {"kind": "terraformable water world", "system": ...}: what is worth remembering from Scan events
    current_body: Optional[str] = None      # the planet or moon you are near (ApproachBody / SupercruiseExit / Status.json)
    awaiting_discovery: bool = False        # just arrived: the first Scan tells us whether anyone discovered this system
    jet_boosts: int = 0                     # jet cone boosts in the current run (events/jet_cone_boost.py)
    jet_boost_time: Optional[float] = None  # when the last one happened
    game_quit: bool = False                 # the journal said Shutdown: the game is closed, so the overlay hides until you load in again
    star_pos: Optional[tuple] = None        # galaxy coordinates (x, y, z) of the system you are in, from FSDJump / Location
    favourite_ship: Optional[str] = None    # code name of the ship she likes best (personality/favourite_ship.py)
    ship_id: Optional[int] = None           # the game's number for the ship you fly (Loadout ShipID): notoriety is kept per ship (journal/notoriety.py)
    notoriety: object = None                # journal.notoriety.NotoriousShips, set by the app
    facts: object = None                    # journal.session_facts.SessionFacts, set by the app: missions, bodies mapped, rebuy, bounty total, landing pad
    fsd_target: Optional[str] = None        # the system selected as the jump target (FSDTarget): what "Set Target" does
    jump_star: Optional[tuple] = None           # (system, star class) of the jump being charged (StartJump): the star we arrive at
    fsd_target_address: Optional[int] = None    # its SystemAddress: the game's number for it, which holds its position
    route_jumps_left: Optional[int] = None  # RemainingJumpsInRoute from the last FSDTarget
    fleet_carrier_callsign: Optional[str] = None   # your own fleet carrier (CarrierStats), so we know which carrier is yours
    fleet_carrier_name: Optional[str] = None       # its name (CarrierStats), which she says instead of the serial
    fleet_carrier_id: Optional[int] = None         # its id; the same number is the MarketID when you dock at it
    carriers: dict = field(default_factory=dict)       # carrier id -> what the journal said (name, type, tritium, where): fleet AND squadron carriers
    carrier_names: dict = field(default_factory=dict)  # callsign -> name, for other carriers when the journal tells us
    fleet_carrier_pos: Optional[tuple] = None      # galaxy coordinates of that system when the journal gave them (for 'how far is my carrier')
    fleet_carrier_system: Optional[str] = None     # where it is now (CarrierLocation, CarrierJump, or docking at it)
    power_rank: Optional[int] = None               # your rank in it (Powerplay, PowerplayRank)
    power_merits: Optional[int] = None             # your merit total (Powerplay, PowerplayMerits)
    merits_session: int = 0                        # merits earned since you loaded in
    system_power: Optional[dict] = None            # whose space this system is (journal/power_here.py)
    power: Optional[str] = None                    # the Power you are pledged to (Powerplay events)
    storage: object = None                         # journal.storage.StorageBook (stored ships and modules), set by the app
    carrier_fuel: Optional[int] = None             # tritium in your fleet carrier's tank (CarrierDepositFuel), tonnes
    carrier_balance: Optional[int] = None          # credits in your fleet carrier's bank (CarrierBankTransfer, CarrierFinance)
    carrier_scrapping: bool = False                # your carrier is being decommissioned (CarrierDecommission, until CarrierCancelDecommission)
    community_goals: list = field(default_factory=list)   # [{title, system, contributed, tier, complete}] from the CommunityGoal line
    squadron: Optional[str] = None                 # your squadron's name, if you are in one (SquadronStartup)
    hge_system: object = None       # the system she last called out High Grade Emissions in (once per system)
    materials: dict = field(default_factory=dict)   # engineering materials held: {"iron": 120, ...} (journal/materials.py)
    nsp_seen: set = field(default_factory=set)   # names of notable stellar phenomena she already told you about this session
    nsp_system: object = None        # the system she last said "there is an NSP here" in
    route_active: object = None             # a function the neutron route follower sets: True while she is following a neutron route
    pending_events: list = field(default_factory=list)   # (name, data) she should announce after this journal line
    route_map_hidden: bool = False          # "hide the route map" (the overlay on the right of the screen)
    target_locked: bool = False             # a ship is locked (ShipTargeted)
    target_scan: int = 0                    # its ScanStage: 3 = fully scanned, which is what sub targeting needs
    target_subsystem: str = ""              # the game's name for the selected subsystem ("" = none); see control/subsystems.py
    target_subsystem_readable: str = ""
    target_seq: int = 0                     # counts ShipTargeted lines, so a command can tell a new one arrived
    target_history: list = field(default_factory=list)   # the last ShipTargeted lines: (seq, subsystem, readable). Press-ahead sub targeting reads several at once
    altitude: Optional[float] = None        # Status.json Altitude in metres (only near a planet)
    gui_focus: int = 0                      # which screen is open (Status.json GuiFocus): 6 = galaxy map
    in_world: bool = False                  # Status.json shows a ship, SRV, fighter or on-foot switch: you are in the game world, not at the main menu or a loading screen
    at_main_menu: bool = False              # the journal's Music event says MainMenu (cleared by any other track or LoadGame)
    status_seen: bool = False               # True once Status.json has been read
