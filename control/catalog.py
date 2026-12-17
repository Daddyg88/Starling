"""
EVERYTHING STARLING CAN DO BY VOICE - one entry per command.

TO ADD A COMMAND: add one  C(...)  entry to CATALOG below. Nothing else needs touching.

    C("galaxy_map",                      a short id (unique)
      "GalaxyMapOpen",                   the action's name in Elite's .binds file (see docs/PHASE6_GUIDE.md)
      "the galaxy map",                  how she names it when she answers
      on=[...], off=[...], toggle=[...], press=[...],     what you can say (templates, see below)
      doing={...},                       what she says she is doing
      flag=(field, bit),  words=("down", "up"),           OPTIONAL: lets her notice "already down"
      strict=True)                       OPTIONAL: only act on a near-perfect hearing (for big actions)

Templates are short and get expanded into every combination:
    (a|b|c)   pick one of these          [the]   optional word
    {OPEN_V}  a shared list of verbs (see MACROS)
So  "{OPEN_V} [the] galaxy map"  covers "open the galaxy map", "pull up galaxy map", "show galaxy map"...
Words like "the", "my", "please", "could you" are ignored automatically, and a few nouns are merged
(wheels / undercarriage / landing gear -> gear), so you rarely need to list those.

Intents:  on = switch on / open / lower / deploy     off = switch off / close / raise / retract
          toggle = flip it whatever it is now        press = just press the key
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

MACROS = {
    "OPEN_V": "(open|show|display|bring up|pull up|launch|access|load|go to|check|look at|view|call up|take me to|get)",
    "CLOSE_V": "(close|hide|dismiss|exit|leave|shut|get rid of|back out of|cancel|remove|put away|stop showing)",
    "ON_V": "(turn on|switch on|enable|activate|engage|start|power up|fire up|put on|use|bring on)",
    "OFF_V": "(turn off|switch off|disable|deactivate|disengage|stop|shut off|kill|cut|power down|put off|end)",
    "DEPLOY_V": "(deploy|extend|lower|drop|put out|release|arm|bring out|put down|let down|open)",
    "RETRACT_V": "(retract|raise|stow|pull in|withdraw|close|lift|fold|tuck|disarm|holster|put away|bring in|pull up)",
    "FIRE_V": "(fire|launch|deploy|use|drop|pop|activate|release|throw out|shoot|send)",
    "REQUEST_V": "(request|ask for|get|call for|put in for|send|make|do|can I get|I need|I want|I would like|give me)",
    "TOGGLE_V": "(toggle|flip|switch|change|swap)",
    "SUB_V": "(sub target|subtarget|sub-target|sub targeting|sub targets|sub targeted|target|lock on to|lock|select|go for|aim for|aim at|attack)",
    "TARGET_V": "(target|select|lock|lock on to|lock onto|cycle to|switch to|go to|pick)",
    "SET_V": "(set|change|put|move|go to|select|use|give me|bring)",
}


# Macros are lists of steps. A step is an Elite action name from your controls ("FocusLeftPanel"),
# "Name x3" to press it three times, or "wait 0.5" to pause. You can replace any macro in config/settings.json:
#   "macros": { "request_docking": ["FocusLeftPanel", "wait 0.8", "UI_Select"] }
# Docking, taken from a real recording of the commander on the X52 (0.10.4): focus the left panel, wait for it to open,
# Next Tab twice (Navigation to Contacts), Right, Select (that sends the request; the game answered 0.35 s later),
# wait, then Back to close the panel. The waits are the commander's own pace: lower them in config/settings.json if
# you want it faster (macros.request_docking).
# 0.34.10: the commander's 12:38 recording (no Right press: Right shares a key with Yaw Right), with every key held 0.15 s
# and much more patient waits. The 17:03 log showed the left panel was still not open (Status.json GuiFocus 0) when the first
# Next Tab was pressed 0.85 s after Focus Left Panel, so that press, and the next, could land on the wrong tab.
# 0.45.4: the 15:13 and 15:28 logs showed the left panel CLOSING (screen 0) right after UI Up (key W, the same key as Forward Thrust):
# a key that is also a flight control seems to drop the panel focus. So after each UI key she looks at the screen
# (Status.json, which updates about once a second, hence the 1.2 s waits) and presses Focus Left Panel again if it closed.
# Steps: your recording (Next Tab x2, Up, Right, Select, Left, Previous Tab x2, Back).
# 0.82.0: she gets the left panel open from WHATEVER is on screen ("open left panel": nothing if it is already open, Back out of a map
# first) and LOOKS at the tab bar ("tab 2") so it works whichever tab the game opened on. If she cannot see the screen she counts the
# Next Tab / Previous Tab presses exactly as before.
# 0.82.2: NO MORE UI_Up. In the logs UI_Up closed the panel every time (gui 0) and the panel then reopened with the cursor somewhere else.
# The station is the first contact, so Right goes straight to its Request Docking button; 'select button' presses Select only if she
# can SEE that bright button.
# 0.82.9 (speed): the way back is two plain Previous Tab presses again (no looking, about 9 s saved), the waits are shorter because she
# looks before she acts anyway, and she does not wait for the game to close the panel before tidying up.
DOCKING_MACRO = ("talk Docking_Start", "open left panel", "tab 2", "talk Docking_Contacts", "wait 0.3",
                 "hold UI_Right 0.15", "wait 0.6", "select button", "stop if closed",
                 "hold UI_Left 0.15", "wait 0.4", "ensure FocusLeftPanel 2",
                 "hold CyclePreviousPanel 0.15", "wait 0.35", "hold CyclePreviousPanel 0.15", "wait 0.45", "hold UI_Back 0.15")
# 0.48.0: SHOW OFF. She talks through what she can do while she opens and closes the screens herself: galaxy map, left panel
# (a couple of tabs), right panel. Only screens: nothing that moves the ship. "talk" queues a plain line (no extra remarks, so it
# starts at once) and the steps go on while she speaks; "finish" waits for her;
# "leave" closes a screen only if it is open. Change or add steps under macros.show_off in config/settings.json.
SHOWOFF_MACRO = ("talk ShowOff_Start", "finish",
                 "GalaxyMapOpen", "talk ShowOff_Map", "finish", "leave UI_Back 6", "wait 1.0",
                 "FocusLeftPanel", "talk ShowOff_Left", "talk ShowOff_Contacts", "wait 1.6", "hold CycleNextPanel 0.15", "wait 1.2",
                 "hold CycleNextPanel 0.15", "finish", "hold CyclePreviousPanel 0.15", "wait 0.5",
                 "hold CyclePreviousPanel 0.15", "wait 0.5", "leave UI_Back 2", "wait 0.8",
                 "FocusRightPanel", "talk ShowOff_Right", "wait 1.6", "hold CycleNextPanel 0.15", "wait 1.2",
                 "hold CycleNextPanel 0.15", "finish", "hold CyclePreviousPanel 0.15", "wait 0.5",
                 "hold CyclePreviousPanel 0.15", "wait 0.5", "leave UI_Back 1", "wait 0.6",
                 "talk ShowOff_Voice", "talk ShowOff_Care", "finish",
                 "talk ShowOff_New", "talk ShowOff_Find", "finish",
                 "talk ShowOff_Know", "talk ShowOff_Friends", "finish",
                 "talk ShowOff_End", "finish")
# Nomad, as the commander described it: look down at the helm menu (the bottom / role panel), press down once, then right once.
# Then Select to launch it. You can change these steps in config/settings.json (macros.deploy_nomad).
# Auto launch from a station: Select on the Launch button of the station menu. Only works while docked (see core/app.py). If
# your menu needs more presses, put your own steps in config/settings.json under macros.auto_launch.
# 0.34.2: the commander's second recording (13:25). Left panel: Next Tab x2, Previous Tab x2, Back to close it. Right
# panel: Next Tab x5, Previous Tab x5, Back to close it. Then wait for the panels to go, Down and Select (Launch). The last
# two are the menu keys (UI_Down / UI_Select), the same buttons the recorder showed as ResetPowerDistribution / SelectTarget.
# (0.34.0/0.34.1 closed the panels with the focus button instead of Back, so the Down and Select probably hit the panel.)
# 0.34.4: "say Launch_Start" and friends make her talk her way through it ("I have control", "checking systems"...).
LAUNCH_MACRO = ("say Launch_Start", "FocusLeftPanel", "wait 1.35", "CycleNextPanel x2", "wait 0.9", "CyclePreviousPanel x2",
                "wait 1.1", "UI_Back", "wait 0.9", "FocusRightPanel", "say Launch_Systems", "wait 1.25", "CycleNextPanel x5",
                "wait 0.25", "CyclePreviousPanel x5", "wait 0.9", "UI_Back", "say Launch_Go", "wait 2", "UI_Down", "wait 0.6",
                "UI_Select")
# 0.85.0: the role panel is READ now (control/role_walk.py): open it, go to the right tab, put the cursor on the right row, press
# Deploy only when the button is lit. A missing vessel or a greyed-out button makes her say so instead.
ROLE_PICK = lambda tab, row, kind: ("open role panel", "role tab " + tab, "role pick %s %s" % (row, kind), "wait 0.6", "close panels")
NOMAD_MACRO = ROLE_PICK("launch", "1", "nomad")

# Plot the next neutron waypoint, hands free (the clipboard already holds its name, see navigation/route.py).
# Taken from a real recording of the commander on the X52 (0.10.5): open the galaxy map, Up to the search box, Select to
# click into it, paste, Select the result, wait while the map flies there, HOLD Select to set it as
# the target (the game then reports NavRoute), wait, then Back twice to close the map. The waits are the commander's own
# pace; tune them in config/settings.json under macros.plot_waypoint.
PLOT_MACRO = ("GalaxyMapOpen", "wait 2.5", "UI_Up", "wait 1.2", "UI_Select", "wait 1.3", "paste", "wait 1.5",
              "UI_Select", "wait 4.0", "hold CamZoomIn 0.2", "wait 0.8", "hold UI_Select 1.2", "wait 3.0", "UI_Back", "wait 0.6",
              "UI_Back")


@dataclass
class Command:
    id: str
    action: str                       # the name in Elite's .binds file
    label: str                        # how she refers to it: "the landing gear"
    phrases: Dict[str, List[str]] = field(default_factory=dict)
    doing: Dict[str, str] = field(default_factory=dict)
    flag: Optional[Tuple[str, int, bool]] = None   # (Status.json field, bit, inverted)
    words: Tuple[str, str] = ("on", "off")         # what "on" and "off" mean for "already ..." answers
    strict: bool = False
    echo: Tuple[str, ...] = ()                     # game events this causes (she will not announce them again)
    macro: Tuple[str, ...] = ()                    # several steps instead of one key (see control/macros.py)
    service: Tuple[str, ...] = ()                  # ("voidcompass", overlay id): talks to another app instead of pressing a key
    needs_state: bool = False                      # never press unless Status.json says whether it applies (a jump key pressed blind could START a jump)
    needs: Optional[Tuple[str, int, str]] = None   # (Status.json field, bit, "the SRV"): only works there; anywhere else she says so and presses nothing

    def do_text(self, intent):
        if intent in self.doing:
            return self.doing[intent]
        return {"on": "Switching on %s", "off": "Switching off %s", "toggle": "Toggling %s",
                "press": "Using %s"}[intent] % self.label


# 0.84.0: the right-hand panel tabs, in order: home icon, Modules, Fire Groups, Ship, Inventory, Storage, Status. She opens the panel from
# whatever is on screen and LOOKS at the tab bar to walk to the tab (like docking, no blind fallback: if she cannot see, she says so).
def LEFT_TAB(number):
    return ("open left panel", "tab " + number)


def RIGHT_TAB(name):
    return ("open right panel", "right tab " + name)


def C(id, action, label, on=None, off=None, toggle=None, press=None, doing=None, flag=None, words=("on", "off"),
      strict=False, macro=(), service=(), needs_state=False, needs=None):
    phrases = {k: v for k, v in (("on", on), ("off", off), ("toggle", toggle), ("press", press)) if v}
    return Command(id, action, label, phrases, doing or {}, flag, words, strict, macro=tuple(macro), service=tuple(service),
                   needs_state=needs_state, needs=needs)


CATALOG = [
    # ------------------------------------------------------------------ maps and screens
    C("galaxy_map", "GalaxyMapOpen", "the galaxy map",
      on=["{OPEN_V} [the] galaxy map", "{OPEN_V} [the] galaxy", "galaxy map", "galaxy", "let me see [the] galaxy map", "I want to plot a route",
          "plot [a] (route|course)", "route plotter"],
      off=["{CLOSE_V} [the] galaxy map", "{CLOSE_V} [the] galaxy"],
      toggle=["{TOGGLE_V} [the] galaxy map"],
      doing={"on": "Opening the galaxy map", "off": "Closing the galaxy map", "toggle": "Toggling the galaxy map"}),
    C("system_map", "SystemMapOpen", "the system map",
      on=["{OPEN_V} [the] system map", "system map", "let me see [the] system map", "show [me] [the] system"],
      off=["{CLOSE_V} [the] system map"],
      toggle=["{TOGGLE_V} [the] system map"],
      doing={"on": "Opening the system map", "off": "Closing the system map", "toggle": "Toggling the system map"}),
    C("codex", "OpenCodexGoToDiscovery", "the codex",
      on=["{OPEN_V} [the] codex", "codex", "discovery codex"],
      doing={"on": "Opening the codex"}),
    C("fss_enter", "ExplorationFSSEnter", "the full spectrum scanner",
      on=["{OPEN_V} fss", "(enter|start|use|begin|activate|engage|go into) fss", "fss", "scan the system"],
      off=["{CLOSE_V} fss", "(leave|quit|exit|stop|finish) fss", "fss (off|closed|done|finished)", "(turn|switch) off (the )?fss"],
      doing={"on": "Opening the full spectrum scanner", "off": "Closing the full spectrum scanner"}),

    # ------------------------------------------------------------------ ship systems with a known on/off state
    C("gear", "LandingGearToggle", "The landing gear",
      on=["{DEPLOY_V} gear", "gear (down|out|deployed)", "put gear down", "(lower|drop) [the] landing gear",
          "get [the] gear down", "prepare [the] gear", "ready [the] gear", "landing gear down"],
      off=["{RETRACT_V} gear", "gear (up|in|away|retracted)", "put gear up", "get [the] gear (up|in)",
           "gear up please", "landing gear up"],
      toggle=["{TOGGLE_V} gear", "gear toggle", "toggle landing gear", "gear"],
      doing={"on": "Lowering the landing gear", "off": "Raising the landing gear", "toggle": "Toggling the landing gear"},
      flag=("Flags", 2, False), words=("down", "up")),
    C("weapons", "DeployHardpointToggle", "The weapons",
      on=["{DEPLOY_V} weapons", "weapons (out|deployed|up|hot)", "(arm|ready|prepare) weapons", "weapons online",
          "(get|make) weapons ready", "battle stations", "combat ready", "go weapons hot"],
      off=["{RETRACT_V} weapons", "weapons (away|retracted|in|down|safe|cold)", "(stand|stand down) weapons",
           "safe weapons", "stand down", "weapons offline"],
      toggle=["{TOGGLE_V} weapons", "weapons toggle", "hardpoints"],
      doing={"on": "Deploying hardpoints", "off": "Retracting hardpoints", "toggle": "Toggling hardpoints"},
      flag=("Flags", 6, False), words=("deployed", "retracted")),
    C("scoop", "ToggleCargoScoop", "The cargo scoop",
      on=["{DEPLOY_V} scoop", "{ON_V} scoop", "scoop (out|open|on|deployed|down)", "(open|extend) [the] scoop"],
      off=["{RETRACT_V} scoop", "{OFF_V} scoop", "scoop (in|up|closed|off|away|retracted)", "(close|retract) [the] scoop"],
      toggle=["{TOGGLE_V} scoop", "scoop toggle", "scoop"],
      doing={"on": "Deploying the cargo scoop", "off": "Retracting the cargo scoop", "toggle": "Toggling the cargo scoop"},
      flag=("Flags", 9, False), words=("deployed", "retracted")),
    C("lights", "ShipSpotLightToggle", "The ship lights",
      on=["{ON_V} lights", "lights (on|up)", "(light|lights) it up", "(let there be|give me) light",
          "(put|get) lights on", "(it is|it's) dark in here"],
      off=["{OFF_V} lights", "lights (off|out)", "(kill|cut) [the] lights", "(put|get) lights off", "(it is|it's) too bright"],
      toggle=["{TOGGLE_V} lights", "lights toggle", "lights"],
      doing={"on": "Lights on", "off": "Lights off", "toggle": "Toggling the lights"},
      flag=("Flags", 8, False)),
    C("night_vision", "NightVisionToggle", "Night vision",
      on=["{ON_V} night vision", "night vision on", "I can't see", "I cannot see"],
      off=["{OFF_V} night vision", "night vision off"],
      toggle=["{TOGGLE_V} night vision", "night vision"],
      doing={"on": "Night vision on", "off": "Night vision off", "toggle": "Toggling night vision"},
      flag=("Flags", 28, False)),
    C("silent_running", "ToggleButtonUpInput", "Silent running",
      on=["{ON_V} silent running", "(go|run) silent", "go dark", "run silent", "silent running on",
          "(rig|set) (for|to) silent running", "stealth", "(go|run) quiet"],
      off=["{OFF_V} silent running", "silent running off", "(stop|end) running silent", "(go|run) loud", "come out of silent running"],
      toggle=["{TOGGLE_V} silent running", "silent running"],
      doing={"on": "Silent running on", "off": "Silent running off", "toggle": "Toggling silent running"},
      flag=("Flags", 10, False)),
    C("flight_assist", "ToggleFlightAssist", "Flight assist",
      on=["{ON_V} flight assist", "flight assist on", "assist on", "(get|put) flight assist back on"],
      off=["{OFF_V} flight assist", "flight assist off", "assist off", "go (manual|dark flight)", "(kill|drop) flight assist"],
      toggle=["{TOGGLE_V} flight assist", "flight assist toggle"],
      doing={"on": "Flight assist on", "off": "Flight assist off", "toggle": "Toggling flight assist"},
      flag=("Flags", 5, True)),
    C("hud_mode", "PlayerHUDModeToggle", "The HUD",
      on=["(switch|change|go) to analysis [mode]", "analysis mode", "{ON_V} analysis mode", "discovery mode", "exploration mode",
          "(switch|change|go) to discovery [mode]"],
      off=["(switch|change|go) to combat [mode]", "combat mode", "{ON_V} combat mode", "fighting mode"],
      toggle=["{TOGGLE_V} (hud|hud mode|cockpit mode)", "(change|swap|switch) hud [mode]", "hud mode"],
      doing={"on": "Switching to analysis mode", "off": "Switching to combat mode", "toggle": "Switching HUD mode"},
      flag=("Flags", 27, False), words=("in analysis mode", "in combat mode")),
    C("head_look", "HeadLookToggle", "Head look",
      on=["{ON_V} head look", "head look on"], off=["{OFF_V} head look", "head look off"],
      toggle=["{TOGGLE_V} head look", "head look"],
      doing={"on": "Head look on", "off": "Head look off", "toggle": "Toggling head look"}),

    # ------------------------------------------------------------------ one-shot actions
    C("heatsink", "DeployHeatSink", "a heat sink",
      press=["{FIRE_V} heatsink", "heatsink", "(dump|vent) heat", "get rid of [the] heat", "(it is|it's) too hot",
             "(cool|cool down) [the] ship", "I need a heatsink"],
      doing={"press": "Deploying a heat sink"}),
    C("shield_cell", "UseShieldCell", "a shield cell",
      press=["{FIRE_V} shield cell", "shield cell", "(recharge|restore|boost|refill) [the] shields", "(I need|give me) (shields|a shield cell)"],
      doing={"press": "Using a shield cell"}),
    C("chaff", "FireChaffLauncher", "chaff",
      press=["{FIRE_V} chaff", "chaff", "(confuse|jam|spoof) [the] (missiles|enemy|hostile)"],
      doing={"press": "Launching chaff"}),
    C("boost", "UseBoostJuice", "the engine boost",
      press=["boost", "(hit|use|engage|fire|activate) [the] (boost|afterburner|afterburners)", "afterburners", "engine boost", "(burn|punch) it",
             "speed boost", "give me a boost"],
      doing={"press": "Boosting"}),
    C("supercruise", "Supercruise", "supercruise",
      press=["supercruise", "(engage|enter|start|go to|jump to|go into|activate) supercruise", "(go|jump) (into|to) supercruise"],
      doing={"press": "Engaging supercruise"}, strict=True),
    C("hyperspace", "Hyperspace", "the hyperspace jump",
      press=["hyperspace", "(engage|start|begin|initiate|activate) hyperspace",
             "(engage|start|charge|activate|initiate) [the] (fsd|f s d|frame shift drive|frameshift drive|jump drive)",
             "(fsd|frame shift drive|frameshift drive) jump", "charge [the] jump", "jump to hyperspace", "hyperspace jump",
             "make a hyperspace jump", "engage jump", "{ON_V} jump", "(initiate|begin|start|commence) [the] jump", "jump",
             "make [the] jump", "hit [the] jump", "jump now", "ready to jump"],
      doing={"press": "Engaging hyperspace"}, strict=True),

    # ------------------------------------------------------------------ 0.96.270: dropping out, cancelling a jump, the SRV, the camera
    # Status.json Flags: 4 supercruise, 12 SRV handbrake, 13 SRV turret view, 15 SRV drive assist, 17 FSD charging, 26 in an SRV.
    # The jump keys TOGGLE. A jump key pressed when nothing is charging would START a jump, so these two only exist as "off" and are only
    # pressed when Status.json says there is something to stop (needs_state: unknown = she presses nothing and says so).
    C("supercruise_exit", "Supercruise", "supercruise",
      off=["(drop|come|get|fall|step|pull) out of supercruise", "(exit|leave|disengage|cancel|end|stop) supercruise",
           "supercruise (off|exit)", "(drop|exit) (to|into) normal space", "(drop|come) out"],
      doing={"off": "Dropping out of supercruise"}, flag=("Flags", 4, False), strict=True, needs_state=True),
    C("jump_cancel", "Hyperspace", "the jump countdown",
      off=["(cancel|abort|stop|scrub|stand down) [the] (jump|hyperspace|hyperspace jump|countdown|jump countdown|fsd|jump charge)",
           "(cancel|abort|scrub) [the] (jump|charge)", "(cancel|abort) fsd", "(abort|scrub) the jump"],
      doing={"off": "Cancelling the jump"}, flag=("Flags", 17, False), words=("running", "stopped"), strict=True, needs_state=True),
    C("photo_camera", "PhotoCameraToggle", "the camera",
      on=["{OPEN_V} [the] (camera|external camera|photo camera|camera suite|photo mode)", "(take|let me take) (a photo|photos|a picture|pictures)",
          "external camera", "photo mode"],
      off=["{CLOSE_V} [the] (camera|external camera|photo camera|camera suite|photo mode)", "(done|finished) with [the] camera"],
      toggle=["{TOGGLE_V} [the] (camera|external camera|photo camera)"],
      doing={"on": "Opening the camera", "off": "Closing the camera", "toggle": "Toggling the camera"}),
    C("reverse_throttle", "ToggleReverseThrottleInput", "reverse thrust",
      toggle=["{TOGGLE_V} [the] reverse (thrust|thrusters|throttle)", "(go|put it) in reverse", "reverse (thrust|thrusters|throttle)",
              "(come out of|leave|stop) reverse", "forwards? again"],
      doing={"toggle": "Toggling reverse thrust"}),
    C("quick_comms", "QuickCommsPanel", "quick comms",
      on=["{OPEN_V} [the] quick comms", "quick comms", "(send|type) a (message|chat)"],
      doing={"on": "Opening quick comms"}),
    C("srv_handbrake", "AutoBreakBuggyButton", "the handbrake",
      on=["(apply|set|pull|engage|put on|{ON_V}) [the] (handbrake|hand brake|parking brake)", "park [the] (srv|buggy|rover)"],
      off=["(release|drop|let off|{OFF_V}) [the] (handbrake|hand brake|parking brake)", "(unpark|let go of the brake)"],
      toggle=["{TOGGLE_V} [the] (handbrake|hand brake)"],
      doing={"on": "Applying the handbrake", "off": "Releasing the handbrake", "toggle": "Toggling the handbrake"},
      flag=("Flags", 12, False), needs=("Flags", 26, "the SRV")),
    C("srv_drive_assist", "ToggleDriveAssist", "drive assist",
      on=["{ON_V} [the] [srv] drive assist", "drive assist on", "(srv|buggy|rover) assist on"],
      off=["{OFF_V} [the] [srv] drive assist", "drive assist off", "(srv|buggy|rover) assist off"],
      toggle=["{TOGGLE_V} [the] [srv] drive assist"],
      doing={"on": "Drive assist on", "off": "Drive assist off", "toggle": "Toggling drive assist"},
      flag=("Flags", 15, False), needs=("Flags", 26, "the SRV")),
    C("srv_turret", "ToggleBuggyTurretButton", "the SRV turret",
      # "turret" is heard as "weapons" (the matcher's synonyms), so every phrase here needs "srv"-type words or "view" to stay apart from the ship's weapons.
      on=["(use|man|take|switch to|go to|enter) [the] (srv|buggy|rover) turret [view]", "(use|man|take|switch to|go to|enter) [the] turret view", "turret view on", "(srv|buggy|rover) turret"],
      off=["(leave|exit|stop using|put away|retract|come out of) [the] (srv|buggy|rover) turret [view]", "(leave|exit|stop using|come out of) [the] turret view", "turret view off"],
      toggle=["{TOGGLE_V} [the] (srv|buggy|rover) turret [view]", "{TOGGLE_V} [the] turret view"],
      doing={"on": "Taking the turret", "off": "Leaving the turret", "toggle": "Toggling the turret"},
      flag=("Flags", 13, False), needs=("Flags", 26, "the SRV")),
    C("srv_lights", "HeadlightsBuggyButton", "the SRV lights",
      toggle=["{TOGGLE_V} [the] (srv|buggy|rover) (lights|headlights)", "(srv|buggy|rover) (lights|headlights)", "(srv|buggy|rover) (lights|headlights) (on|off)"],
      doing={"toggle": "Toggling the SRV lights"}, needs=("Flags", 26, "the SRV")),

    # ------------------------------------------------------------------ throttle
    C("speed_0", "SetSpeedZero", "zero throttle",
      press=["(all|full) stop", "stop [the] (ship|engines)", "(throttle|speed) (to )?0", "{SET_V} (throttle|speed|engines) (to )?0",
             "0 (throttle|speed)", "cut [the] (throttle|engines)", "(come to|bring to) a (halt|stop)", "halt", "(kill|stop) [the] throttle"],
      doing={"press": "Stopping the ship"}),
    C("speed_50", "SetSpeed50", "half throttle",
      press=["{SET_V} (throttle|speed|engines) (to )?50", "50 (throttle|speed|power)", "(throttle|speed) 50", "slow (it )?down to 50",
             "half (throttle|speed|power|ahead)"],
      doing={"press": "Setting throttle to fifty percent"}),
    C("speed_75", "SetSpeed75", "three quarter throttle",
      press=["{SET_V} (throttle|speed|engines) (to )?75", "75 (throttle|speed|power)", "(throttle|speed) 75"],
      doing={"press": "Setting throttle to seventy five percent"}),
    C("speed_100", "SetSpeed100", "full throttle",
      press=["{SET_V} (throttle|speed|engines) (to )?100", "100 (throttle|speed|power)", "(throttle|speed) 100", "full (throttle|speed|power|ahead)",
             "max (throttle|speed|power)", "maximum (throttle|speed|power)", "(throttle|speed) (to )?(full|max|maximum)", "ahead full", "flat out"],
      doing={"press": "Full throttle"}),

    # ------------------------------------------------------------------ targeting
    C("next_target", "CycleNextTarget", "the next target",
      press=["{TARGET_V} next [target]", "next target", "cycle (targets|target)", "(change|switch) target", "another target", "(new|different) target"],
      doing={"press": "Next target"}),
    C("prev_target", "CyclePreviousTarget", "the previous target",
      press=["{TARGET_V} previous [target]", "previous target", "cycle (targets|target) (backwards|back)", "(previous|go back to previous) target"],
      doing={"press": "Previous target"}),
    C("next_hostile", "CycleNextHostileTarget", "the next hostile",
      press=["{TARGET_V} next hostile", "next hostile", "{TARGET_V} [a] hostile", "hostile", "{TARGET_V} [the] closest hostile", "(find|get) me [a] hostile",
             "(find|get) [the] next hostile", "cycle hostiles", "who is trying to kill me", "(what is|who is) attacking us", "{TARGET_V} [a] threat"],
      doing={"press": "Targeting next hostile"}),
    C("prev_hostile", "CyclePreviousHostileTarget", "the previous hostile",
      press=["{TARGET_V} previous hostile", "previous hostile", "hostile previous", "cycle hostiles (backwards|back)"],
      doing={"press": "Targeting previous hostile"}),
    C("highest_threat", "SelectHighestThreat", "the highest threat",
      press=["{TARGET_V} [the] highest threat", "highest threat", "(biggest|worst|most dangerous) threat", "(what is|who is) the biggest threat",
             "{TARGET_V} [the] most dangerous (hostile|ship|target)"],
      doing={"press": "Targeting the highest threat"}),
    C("next_route_system", "TargetNextRouteSystem", "the next system on the route",
      press=["{TARGET_V} next system", "next system", "next (jump|waypoint|hop)", "{TARGET_V} next (jump|waypoint)",
             "{TARGET_V} [the] next system on [the] route", "(point|aim|face) [at] [the] next system", "{TARGET_V} [the] route"],
      doing={"press": "Targeting the next system on the route"}),
    C("targets_target", "SelectTargetsTarget", "the target's target",
      press=["{TARGET_V} (its|their|his|her) target", "{TARGET_V} (target's|targets) target", "who is it targeting", "(what|who) is it (shooting|targeting|attacking)"],
      doing={"press": "Targeting its target"}),
    # ---- sub targeting: "sub target the power plant" (needs a scanned ship; she checks the journal after each press) ----
    C("sub_powerplant", "CycleNextSubsystem", "the power plant",
      press=["{SUB_V} [the] (power plant|powerplant|power plants|reactor|power generator)"],
      doing={"press": "Targeting the power plant"}, strict=True, macro=("subsystem powerplant",)),
    C("sub_engines", "CycleNextSubsystem", "the engines",
      press=["{SUB_V} [the] (engines|engine|thrusters|thruster|drives|drive)"],
      doing={"press": "Targeting the engines"}, strict=True, macro=("subsystem engines",)),
    C("sub_fsd", "CycleNextSubsystem", "the frame shift drive",
      press=["{SUB_V} [the] (frame shift drive|frame shift|fsd|f s d|hyperdrive|hyper drive)"],
      doing={"press": "Targeting the frame shift drive"}, strict=True, macro=("subsystem fsd",)),
    C("sub_shields", "CycleNextSubsystem", "the shield generator",
      press=["{SUB_V} [the] (shield generator|shield generators|shield gen|shields|shield)"],
      doing={"press": "Targeting the shield generator"}, strict=True, macro=("subsystem shields",)),
    C("sub_lifesupport", "CycleNextSubsystem", "life support",
      press=["{SUB_V} [the] life support"],
      doing={"press": "Targeting life support"}, strict=True, macro=("subsystem lifesupport",)),
    C("sub_distributor", "CycleNextSubsystem", "the power distributor",
      press=["{SUB_V} [the] (power distributor|distributor|power distribution)"],
      doing={"press": "Targeting the power distributor"}, strict=True, macro=("subsystem distributor",)),
    C("sub_sensors", "CycleNextSubsystem", "the sensors",
      press=["{SUB_V} [the] (sensors|sensor)"],
      doing={"press": "Targeting the sensors"}, strict=True, macro=("subsystem sensors",)),
    C("sub_weapons", "CycleNextSubsystem", "the weapons",
      press=["{SUB_V} [the] (weapons|weapon|guns|gun)"],
      doing={"press": "Targeting the weapons"}, strict=True, macro=("subsystem weapons",)),
    C("sub_next_weapon", "CycleNextSubsystem", "the next weapon",
      press=["(next|another|different|other) (weapon|gun|hardpoint) (subsystem|sub system|part)", "(next|another|different|other) (subsystem|sub system) (weapon|gun|hardpoint)"],        # plain "next weapon" is the on-foot command
      doing={"press": "Targeting the next weapon"}, strict=True, macro=("subsystem nextweapon",)),
    C("sub_cargo", "CycleNextSubsystem", "the cargo hatch",
      press=["{SUB_V} [the] (cargo hatch|cargo bay|cargo bay door|cargo hold|hatch)"],
      doing={"press": "Targeting the cargo hatch"}, strict=True, macro=("subsystem cargo",)),

    C("sub_chaff", "CycleNextSubsystem", "the chaff launcher",
      press=["{SUB_V} [the] (chaff launcher|chaff|chaff launchers)"],
      doing={"press": "Targeting the chaff launcher"}, strict=True, macro=("subsystem chaff",)),
    C("sub_heatsink", "CycleNextSubsystem", "the heat sink launcher",
      press=["{SUB_V} [the] (heat sink launcher|heat sink|heatsink launcher|heatsink|heat sinks)"],
      doing={"press": "Targeting the heat sink launcher"}, strict=True, macro=("subsystem heatsink",)),
    C("sub_pointdefence", "CycleNextSubsystem", "the point defence",
      press=["{SUB_V} [the] (point defence|point defense|point defence turret|point defense turret)"],
      doing={"press": "Targeting the point defence"}, strict=True, macro=("subsystem pointdefence",)),
    C("sub_shieldbooster", "CycleNextSubsystem", "the shield booster",
      press=["{SUB_V} [the] (shield booster|shield boosters|booster)"],
      doing={"press": "Targeting the shield booster"}, strict=True, macro=("subsystem shieldbooster",)),
    C("sub_ecm", "CycleNextSubsystem", "the electronic countermeasure",
      press=["{SUB_V} [the] (e c m|ecm|electronic countermeasure|electronic countermeasures)"],
      doing={"press": "Targeting the electronic countermeasure"}, strict=True, macro=("subsystem ecm",)),
    C("sub_scanner", "CycleNextSubsystem", "the manifest scanner",
      press=["{SUB_V} [the] (manifest scanner|cargo scanner)"],
      doing={"press": "Targeting the manifest scanner"}, strict=True, macro=("subsystem scanner",)),
    C("next_subsystem", "CycleNextSubsystem", "the next subsystem",
      press=["{TARGET_V} next subsystem", "next subsystem", "(cycle|change) subsystem", "{TARGET_V} [a] subsystem"],
      doing={"press": "Next subsystem"}),
    C("prev_subsystem", "CyclePreviousSubsystem", "the previous subsystem",
      press=["{TARGET_V} previous subsystem", "previous subsystem"],
      doing={"press": "Previous subsystem"}),
    # wingmen: "target wingman 2", "lock wing man two", "wingman 2s" (STT often adds an s or hears "to")
    C("wingman_1", "TargetWingman0", "wingman one",
      press=["{TARGET_V} [my] wingman 1", "wingman 1", "{TARGET_V} [my] wingman number 1", "wingman 1s"],
      doing={"press": "Targeting wingman one"}),
    C("wingman_2", "TargetWingman1", "wingman two",
      press=["{TARGET_V} [my] wingman 2", "wingman 2", "{TARGET_V} [my] wingman number 2", "wingman 2s", "{TARGET_V} [my] wingman to"],
      doing={"press": "Targeting wingman two"}),
    C("wingman_3", "TargetWingman2", "wingman three",
      press=["{TARGET_V} [my] wingman 3", "wingman 3", "{TARGET_V} [my] wingman number 3", "wingman 3s"],
      doing={"press": "Targeting wingman three"}),
    # "assist wingman 2": lock your wingman, then lock whatever THEY are shooting at
    C("assist_1", "TargetWingman0", "wingman one's target",
      press=["assist wingman 1", "assist [my] wingman number 1", "{TARGET_V} wingman (1|1s|1 s) target", "wingman (1|1s|1 s) target",
             "what is wingman 1 (targeting|shooting|attacking)"],
      doing={"press": "Targeting what wingman one is shooting"}, macro=("TargetWingman0", "wait 0.4", "SelectTargetsTarget")),
    C("assist_2", "TargetWingman1", "wingman two's target",
      press=["assist wingman 2", "assist [my] wingman number 2", "{TARGET_V} wingman (2|2s|2 s) target", "wingman (2|2s|2 s) target",
             "what is wingman 2 (targeting|shooting|attacking)", "assist wingman to"],
      doing={"press": "Targeting what wingman two is shooting"}, macro=("TargetWingman1", "wait 0.4", "SelectTargetsTarget")),
    C("assist_3", "TargetWingman2", "wingman three's target",
      press=["assist wingman 3", "assist [my] wingman number 3", "{TARGET_V} wingman (3|3s|3 s) target", "wingman (3|3s|3 s) target",
             "what is wingman 3 (targeting|shooting|attacking)"],
      doing={"press": "Targeting what wingman three is shooting"}, macro=("TargetWingman2", "wait 0.4", "SelectTargetsTarget")),
    C("wing_nav_lock", "WingNavLock", "wing nav lock",
      press=["wing nav lock", "nav lock", "(lock|follow) (on to )?wingman", "follow wingman"],
      doing={"press": "Wing nav lock"}),
    C("next_fire_group", "CycleFireGroupNext", "the next fire group",
      press=["next fire group", "(switch|cycle|change|go to) [the] next fire group", "(switch|change|cycle) fire group",
             "(switch|change) weapons group", "next group"],
      doing={"press": "Next fire group"}),
    C("prev_fire_group", "CycleFireGroupPrevious", "the previous fire group",
      press=["previous fire group", "(switch|cycle|change|go to) [the] previous fire group", "previous group"],
      doing={"press": "Previous fire group"}),

    # ------------------------------------------------------------------ more combat (ship)
    C("ecm", "ChargeECM", "the ECM",
      press=["{FIRE_V} ecm", "ecm", "charge [the] ecm", "(shock|blast) [the] missiles", "electronic countermeasures"],
      doing={"press": "Charging the ECM"}),
    C("power_engines", "IncreaseEnginesPower", "power to engines",
      press=["(power|more power|pips|send power|divert power|increase power) (to )?engines", "engines (power|pips)", "pips to engines",
             "(power|boost) engines"],
      doing={"press": "More power to engines"}),
    C("power_weapons", "IncreaseWeaponsPower", "power to weapons",
      press=["(power|more power|pips|send power|divert power|increase power) (to )?weapons", "weapons (power|pips)", "pips to weapons",
             "(power|boost) weapons"],
      doing={"press": "More power to weapons"}),
    C("power_systems", "IncreaseSystemsPower", "power to systems",
      press=["(power|more power|pips|send power|divert power|increase power) (to )?systems", "systems (power|pips)",
             "pips to systems", "(power|boost) systems"],
      doing={"press": "More power to systems"}),
    C("power_reset", "ResetPowerDistribution", "balanced power",
      press=["(reset|balance|even out|equalise|equalize) (the )?(power|pips)", "balanced power", "power (reset|balance)", "reset pips"],
      doing={"press": "Balancing power"}),

    # ------------------------------------------------------------------ ship-launched fighter orders
    C("fighter_orders", "OpenOrders", "the fighter orders",
      press=["{OPEN_V} [the] (fighter|crew) orders", "(fighter|crew) orders", "orders menu"],
      doing={"press": "Opening the orders menu"}),
    C("fighter_attack", "OrderFocusTarget", "attack my target",
      press=["(fighter|crew) attack [my] target", "attack my target", "(fighter|crew) focus (on )?[my] target", "focus fire", "(fighter|crew) attack"],
      doing={"press": "Ordering the fighter to attack my target"}),
    C("fighter_defend", "OrderDefensiveBehaviour", "defensive behaviour",
      press=["(fighter|crew) defend", "(fighter|crew) defensive", "defend me", "(fighter|crew) protect me"],
      doing={"press": "Fighter on defence"}),
    C("fighter_aggressive", "OrderAggressiveBehaviour", "aggressive behaviour",
      press=["(fighter|crew) aggressive", "(fighter|crew) (go|be) aggressive", "(fighter|crew) free for all"],
      doing={"press": "Fighter on aggressive"}),
    C("fighter_hold_fire", "OrderHoldFire", "hold fire",
      press=["(fighter|crew) hold fire", "(fighter|crew) cease fire", "(fighter|crew) stop shooting"],
      doing={"press": "Fighter holding fire"}),
    C("fighter_hold_position", "OrderHoldPosition", "hold position",
      press=["(fighter|crew) hold position", "(fighter|crew) hold", "(fighter|crew) stay (there|put)"],
      doing={"press": "Fighter holding position"}),
    C("fighter_follow", "OrderFollow", "follow me",
      press=["(fighter|crew) follow [me]", "(fighter|crew) form up", "(fighter|crew) on me"],
      doing={"press": "Fighter following"}),
    C("fighter_recall", "OrderRequestDock", "recall the fighter",
      press=["(fighter|crew) (come back|return|dock|recall)", "recall [the] fighter", "(bring|call) [the] fighter back"],
      doing={"press": "Recalling the fighter"}),

    # ------------------------------------------------------------------ on foot (needs these keys set in Elite's on-foot controls)
    C("foot_primary", "HumanoidSelectPrimaryWeaponButton", "the primary weapon",
      press=["(draw|equip|select|switch to|pull out|get) [my] (primary|main) weapon", "primary weapon", "(draw|equip) [my] rifle"],
      doing={"press": "Drawing the primary weapon"}),
    C("foot_secondary", "HumanoidSelectSecondaryWeaponButton", "the secondary weapon",
      press=["(draw|equip|select|switch to|pull out|get) [my] (secondary|side) weapon", "secondary weapon", "(draw|equip) [my] (pistol|sidearm)"],
      doing={"press": "Drawing the secondary weapon"}),
    C("foot_holster", "HumanoidHideWeaponButton", "holstering the weapon",
      press=["holster", "(holster|sheathe) [my] (rifle|pistol|sidearm)"],
      doing={"press": "Holstering the weapon"}),
    C("foot_reload", "HumanoidReloadButton", "reloading",
      press=["reload", "reload [my] weapon", "(I need to|let me) reload"],
      doing={"press": "Reloading"}),
    C("foot_melee", "HumanoidMeleeButton", "a melee attack",
      press=["melee", "melee attack", "(hit|bash) (him|them)"],
      doing={"press": "Melee"}),

    # ------------------------------------------------------------------ macros (no single key in Elite)
    C("request_docking", "FocusLeftPanel", "the docking request",
      press=["request docking", "requesting (docking|landing) [(permission|clearance)]", "requesting permission to (dock|land)", "{REQUEST_V} (docking|landing) [(permission|clearance|request)]",
             "(ask|call|contact) [the] (station|port|control|tower|traffic control) for (docking|landing) (permission|clearance|request)",
             "(ask|call|contact) [the] (station|port|control|tower) for (docking|landing)",
             "request permission to (dock|land)", "permission to (dock|land)", "(send|make|open) [a] (docking|landing) request",
             "docking request", "can I (dock|land)", "request (a )?(dock|landing)", "request station docking", "dock request",
             "ask for (docking|landing)"],
      doing={"press": "Requesting docking"}, strict=True, macro=DOCKING_MACRO),
    C("show_off", "GalaxyMapOpen", "the show-off",
      press=["show off", "(go on|go ahead|ok|okay|alright|now) show off", "show (them|us|chat|everyone|the viewers|the stream) (what you can do|what you(ve| have) got|your skills|your features|how good you are)",
             "show (me|us) what you can do", "show your (skills|features)", "impress (me|us|chat|them|everyone|the viewers)", "(go on|come on) impress (me|us|chat|them)",
             "take (the ship|control) and show off", "show off (for|to) (chat|the viewers|the stream|everyone)"],
      doing={"press": "Showing off"}, strict=True, macro=SHOWOFF_MACRO),

    C("deploy_nomad", "FocusRadarPanel", "the Nomad",
      press=["(deploy|deployed|launch|launched|send out|release|drop|put out) [the|my|there] nomad", "nomad (deploy|launch)", "(deploy|launch) [the|my] (nomad shuttle|exploration shuttle)",
             "get the nomad out", "(deploy|launch) nomad"],
      doing={"press": "Deploying the Nomad"}, strict=True, macro=NOMAD_MACRO),

    C("deploy_slf", "FocusRadarPanel", "the fighter",
      press=["(deploy|deployed|launch|launched|send out|release|drop|put out) [the|my|there] (slf|fighter|ship launched fighter|ship-launched fighter)",
             "(slf|fighter) (deploy|launch)", "(launch|deploy) [the|my] (taipan|trident|javelin|gu-97|gu97)"],
      doing={"press": "Launching the fighter"}, strict=True, macro=ROLE_PICK("launch", "2", "slf")),
    C("deploy_srv", "FocusRadarPanel", "the SRV",
      press=["(deploy|deployed|launch|launched|send out|release|drop|put out) [the|my|there] (srv|buggy|rover)", "(srv|buggy|rover) (deploy|launch)"],
      doing={"press": "Deploying the SRV"}, strict=True, macro=ROLE_PICK("srv", "any", "srv")),
    C("deploy_rhino", "FocusRadarPanel", "the Rhino",
      press=["(deploy|deployed|launch|launched|send out|release|drop|put out) [the|my|there] [srv] rhino", "rhino (deploy|launch)"],
      doing={"press": "Deploying the Rhino"}, strict=True, macro=ROLE_PICK("srv", "1", "rhino")),
    C("deploy_scarab", "FocusRadarPanel", "the Scarab",
      press=["(deploy|deployed|launch|launched|send out|release|drop|put out) [the|my|there] [srv] (scarab|scorpion)", "(scarab|scorpion) (deploy|launch)"],
      doing={"press": "Deploying the Scarab"}, strict=True, macro=ROLE_PICK("srv", "2", "scarab")),
    C("disembark", "FocusRadarPanel", "disembarking",
      press=["disembark", "(disembark|get out) (of|from) [the] ship", "exit the ship", "step out [of the ship]", "go on foot"],
      doing={"press": "Disembarking"}, strict=True, macro=ROLE_PICK("suit", "any", "disembark")),

    C("auto_launch", "UI_Select", "the launch",
      press=["launch", "auto launch", "[(please|ok)] launch (the ship|us|now)", "(launch|take off|lift off|depart) (from|out of|off) [the] (station|port|pad|dock|starport|outpost)",
             "(auto|automatic) (launch|take off)", "{REQUEST_V} (launch|take off)", "undock", "(undock|launch) [the] ship", "take off", "launch us",
             "[(number one|number 1|number|one|ok|okay|alright|right|computer|starling)] (take|get|bring) (us|her|the ship) (out|off|away|underway)",
             "(take|get|bring) (us|her|the ship) out of (here|the station|the dock|the port|the hangar)",
             "(you|starling) (have|has) (control|the (helm|conn|con|ship|controls|wheel))", "you've got (control|the (helm|conn|ship|controls))",
             "(the )?(ship|helm|conn|controls) (is|are) yours", "take (control|the helm|the conn|the controls)",
             "(take|make) (it|us) (out|away) (please|now)", "(engage|begin|start) (the )?(launch|undock|undocking)( sequence)?",
             "(let's|lets) get out of here", "(launch|undock|take off) (please|now)"],
      doing={"press": "Launching"}, strict=True, macro=LAUNCH_MACRO),

    C("plot_waypoint", "GalaxyMapOpen", "the next waypoint",
      press=["(plot|set|put in|enter|load|lay in) [the] (next|neutron) (waypoint|stop|neutron|neutron star)",
             "(plot|set) [the] waypoint", "(plot|set) [the] next (waypoint|stop) [in] [the] (galaxy map|nav|navigation)",
             "(plot|set) [the] route [to] [the] next (waypoint|stop)", "next waypoint in [the] galaxy map"],
      doing={"press": "Plotting the next waypoint"}, strict=True, macro=PLOT_MACRO),

    # ------------------------------------------------------------------ cockpit panels and radar
    C("left_panel", "FocusLeftPanel", "the left panel",
      press=["{OPEN_V} [the] left panel", "left panel"],
      doing={"press": "Opening the left panel"}),
    # 0.86.1: the left-hand panel tabs, like the right-hand ones: she opens the panel from whatever is on screen and LOOKS at the tab
    # bar to walk to the tab. Tabs: 0 Navigation, 1 Transactions, 2 Contacts, 3 Target.
    C("panel_navigation", "FocusLeftPanel", "the navigation tab",
      press=["{OPEN_V} [the] (navigation|nav) [tab|panel|page|screen]", "(navigation|nav) (tab|panel|page|screen)", "(go|switch) to [the] (navigation|nav)"],
      doing={"press": "Opening the navigation tab"}, strict=True, macro=LEFT_TAB("0")),
    C("panel_transactions", "FocusLeftPanel", "the transactions tab",
      press=["{OPEN_V} [the] transactions [tab|panel|page|screen]", "transactions (tab|panel|page|screen)", "(go|switch) to [the] transactions"],
      doing={"press": "Opening the transactions tab"}, strict=True, macro=LEFT_TAB("1")),
    C("panel_contacts", "FocusLeftPanel", "the contacts tab",
      press=["{OPEN_V} [the] contacts [tab|panel|page|screen|list]", "contacts (tab|panel|page|screen|list)", "(go|switch) to [the] contacts"],
      doing={"press": "Opening the contacts tab"}, strict=True, macro=LEFT_TAB("2")),
    C("panel_target", "FocusLeftPanel", "the target tab",
      press=["{OPEN_V} [the] target (tab|panel|page|screen)", "target (tab|panel|page|screen)", "(go|switch) to [the] target (tab|panel)"],
      doing={"press": "Opening the target tab"}, strict=True, macro=LEFT_TAB("3")),
    C("comms_panel", "FocusCommsPanel", "the comms panel",
      press=["{OPEN_V} [the] (comms|chat|messages|communications) panel", "(comms|chat|communications) panel", "{OPEN_V} comms",
             "check (messages|comms)", "(any|new) messages"],
      doing={"press": "Opening the comms panel"}),
    C("radar_panel", "FocusRadarPanel", "the role panel",
      press=["{OPEN_V} [the] (radar|role|scanner) panel", "(radar|role) panel", "{OPEN_V} [the] radar", "{OPEN_V} (role|ship role) panel"],
      doing={"press": "Opening the role panel"}),
    C("right_panel", "FocusRightPanel", "the right panel",
      press=["{OPEN_V} [the] (right|systems|internal|functions|status) panel", "(right|systems|internal|status) panel",
             ],
      doing={"press": "Opening the right panel"}),
    # ------------------------------------------------------------------ right panel tabs (she looks at the panel to find them)
    C("panel_home", "FocusRightPanel", "the home tab",
      press=["{OPEN_V} [the] (right panel )?home [tab|page|screen]", "(right panel|panel) home", "go home on the panel"],
      doing={"press": "Opening the home tab"}, strict=True, macro=RIGHT_TAB("home")),
    C("panel_modules", "FocusRightPanel", "the modules tab",
      press=["{OPEN_V} [the] modules [tab|page|screen|list]", "modules (tab|page|screen)", "(go|switch) to [the] modules"],
      doing={"press": "Opening the modules tab"}, strict=True, macro=RIGHT_TAB("0")),
    C("panel_fire_groups", "FocusRightPanel", "the fire groups tab",
      press=["{OPEN_V} [the] (fire groups|firegroups|fire group) [tab|page|screen]", "(fire groups|firegroups|fire group) (tab|page|screen)", "(go|switch) to [the] (fire groups|firegroups|fire group)"],
      doing={"press": "Opening the fire groups tab"}, strict=True, macro=RIGHT_TAB("1")),
    C("panel_ship", "FocusRightPanel", "the ship functions tab",
      press=["{OPEN_V} [the] ship (functions|tab|page|screen)", "ship functions", "(go|switch) to [the] ship (functions|tab)"],
      doing={"press": "Opening the ship functions tab"}, strict=True, macro=RIGHT_TAB("2")),
    C("panel_inventory", "FocusRightPanel", "the inventory tab",
      press=["{OPEN_V} [the] (inventory|cargo hold|cargo tab) [tab|page|screen]", "inventory (tab|page|screen)", "(go|switch) to [the] inventory"],
      doing={"press": "Opening the inventory tab"}, strict=True, macro=RIGHT_TAB("3")),
    C("panel_storage", "FocusRightPanel", "the storage tab",
      press=["{OPEN_V} [the] storage [tab|page|screen]", "storage (tab|page|screen)", "(go|switch) to [the] storage"],
      doing={"press": "Opening the storage tab"}, strict=True, macro=RIGHT_TAB("4")),
    C("panel_status", "FocusRightPanel", "the status tab",
      press=["{OPEN_V} [the] [ship|system] status [tab|page|screen]", "[ship|system] status (tab|page|screen)", "(go|switch) to [the] status"],
      doing={"press": "Opening the status tab"}, strict=True, macro=RIGHT_TAB("5")),
    C("close_panels", "UI_Back", "closing the panels",
      press=["close [the] (panel|panels|panel tab|menu|screen|tab|ui|interface)", "close [the] (right|left|role|radar|comms|bottom|top) panel",
             "close (it|that|this)", "close", "(hide|dismiss|put away|get rid of) [the] (panel|panels|menu|ui|interface)",
             "(shut|exit) [the] (panel|panels|menu)"],
      doing={"press": "Closing the panels"}, strict=True, macro=("close panels",)),
    C("radar_range_up", "RadarIncreaseRange", "radar range",
      press=["(increase|extend|raise|expand|widen|zoom out) [the] radar [range]", "radar (range )?(up|out|bigger|longer)", "zoom radar out"],
      doing={"press": "Increasing radar range"}),
    C("radar_range_down", "RadarDecreaseRange", "radar range",
      press=["(decrease|reduce|lower|shrink|narrow|zoom in) [the] radar [range]", "radar (range )?(down|in|smaller|shorter)", "zoom radar in"],
      doing={"press": "Decreasing radar range"}),
    C("orbit_lines", "OrbitLinesToggle", "orbit lines",
      press=["{TOGGLE_V} orbit lines", "(show|hide|turn on|turn off) orbit lines", "orbit lines"],
      doing={"press": "Toggling orbit lines"}),
]


# ---------------------------------------------------------------------- Void Compass overlays (one command each)
def overlay_command(overlay_id, label, names, needs_word):
    """One on/off/toggle command for a Void Compass overlay."""
    if True:
        tail = "(overlay|hud)" if needs_word else "[overlay] [hud]"
        said = "(%s)" % "|".join(names)
        command = C(
            "vc_" + overlay_id.replace("-", "_"), "", label,
            on=["{OPEN_V} [the] %s %s" % (said, tail), "{ON_V} [the] %s %s" % (said, tail), "%s %s on" % (said, tail)],
            off=["{CLOSE_V} [the] %s %s" % (said, tail), "{OFF_V} [the] %s %s" % (said, tail), "%s %s off" % (said, tail)],
            toggle=["{TOGGLE_V} [the] %s %s" % (said, tail)],
            doing={"on": "Switching on " + label, "off": "Switching off " + label, "toggle": "Toggling " + label},
            words=("on", "off"), service=("voidcompass", overlay_id))
    return command


def _overlay_commands():
    from control.vc_overlays import HIDE_ALL, OVERLAYS, SHOW_ALL
    commands = [overlay_command(*row) for row in OVERLAYS]
    commands.append(C(
        "vc_hide_all", "", "the overlays",
        press=["(hide|clear|remove|dismiss|close|get rid of|turn off|switch off|disable|kill) [at] [every|all] overlays", "(height|hi) [all] overlays",
               "overlays (off|away|hidden|out of the way)", "(hide|clear) [the] screen"],
        doing={"press": "Hiding the overlays"}, service=("voidcompass", HIDE_ALL)))
    commands.append(C(
        "vc_show_all", "", "the overlays",
        press=["(show|bring back|restore|unhide|display|turn on|switch on|enable|bring up) [every|all] overlays",
               "overlays (on|back|visible)"],
        doing={"press": "Bringing the overlays back"}, service=("voidcompass", SHOW_ALL)))
    return commands


CATALOG.extend(_overlay_commands())
from control.onfoot import on_foot_commands   # noqa: E402  (the on-foot Humanoid commands live in control/onfoot.py)
CATALOG.extend(on_foot_commands(C))

# Game events each command causes. After she does it, she does not announce these again.
ECHO = {
    "galaxy_map": ("GalaxyMapOpened", "ScreenClosed"),
    "system_map": ("SystemMapOpened", "OrreryOpened", "ScreenClosed"),
    "codex": ("CodexOpened", "ScreenClosed"),
    "fss_enter": ("FssOpened", "ScreenClosed"),
    "gear": ("LandingGearDown", "LandingGearUp"),
    "weapons": ("HardpointsDeployed", "HardpointsRetracted"),
    "scoop": ("CargoScoopDeployed", "CargoScoopRetracted"),
    "lights": ("LightsOn", "LightsOff"),
    "night_vision": ("NightVisionOn", "NightVisionOff"),
    "silent_running": ("SilentRunningOn", "SilentRunningOff"),
    "flight_assist": ("FlightAssistOn", "FlightAssistOff"),
    "hud_mode": ("AnalysisModeOn", "CombatModeOn"),
    "supercruise": ("FsdCharging", "SupercruiseEntry", "SupercruiseExit"),
    "hyperspace": ("FsdCharging", "StartJump"),
    "supercruise_exit": ("FsdCharging", "SupercruiseExit"),
    "left_panel": ("ExternalPanelOpened", "ScreenClosed"),
    "comms_panel": ("CommsPanelOpened", "ScreenClosed"),
    "radar_panel": ("RolePanelOpened", "ScreenClosed"),
    "right_panel": ("InternalPanelOpened", "ScreenClosed"),
}
for _command in CATALOG:
    _command.echo = ECHO.get(_command.id, ())


def by_id(command_id):
    for command in CATALOG:
        if command.id == command_id:
            return command
    return None
