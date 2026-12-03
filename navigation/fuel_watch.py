"""FUEL WATCH on a plotted route. She cannot pick the scoop stops (her neutron list has no scoopable stars), but she can tell you
WHEN to scoop: she learns how much fuel one jump costs from your own jumps, then compares it with your tank and with how far the
route still goes.

  * at plot time: "this route needs about 12 tonnes more than the tank holds: plan about 2 scoops";
  * on each arrival, at a star you can scoop (O B A F G K M) with the tank getting low and more route than fuel left: "scoop here";
  * on each arrival at a star you CANNOT scoop (neutron, white dwarf, black hole...) with only a few jumps of fuel left and more
    route to go: a warning, before you jump on.

It only reads what the game tells her; it never presses a key. Her words are in voicepacks/default/route.json (FuelWatch*, RouteFuelNeed)."""
import math

SCOOPABLE = frozenset("OBAFGKM")       # the journal's StarClass for the stars a fuel scoop works on
LOW_PERCENT = 60                       # say "scoop here" below this much tank
WARN_JUMPS = 5                         # warn at an unscoopable star when this few jumps of fuel are left
HALF_PERCENT = 50                      # one gentle nudge when the tank drops to half: the best time to START looking for a scoopable star
REARM_PERCENT = 60                     # the nudge can speak again after the tank has been filled above this
RECENT = 5                             # the dearest of the last few jumps is the safe guess for the next one


class FuelWatch:
    def __init__(self):
        self.used = []
        self.half_said = False

    def per_jump(self):
        return max(self.used[-RECENT:]) if self.used else None

    def jumps_possible(self, level):
        per = self.per_jump()
        if not per or level is None:
            return None
        return int(level / per)

    def plan(self, level, capacity, jumps):
        """At plot time: ('RouteFuelNeed', values) when the route needs more fuel than the tank has, else None."""
        per = self.per_jump()
        if not per or not jumps or level is None:
            return None
        need = per * jumps
        if need <= level * 0.95:
            return None
        full = float(capacity or level)
        scoops = max(1, int(math.ceil((need - level) / max(full * 0.9, per))))
        return "RouteFuelNeed", {"jumps": jumps, "possible": int(level / per), "scoops": scoops, "s": "" if scoops == 1 else "s"}

    def on_jump(self, data, capacity, jumps_left):
        """Called on each arrival with the FSDJump data. Returns (dialogue key, values) or None."""
        used = data.get("FuelUsed")
        if isinstance(used, (int, float)) and used > 0:
            self.used.append(float(used))
            del self.used[:-20]
        level = data.get("FuelLevel")
        if not isinstance(level, (int, float)) or not jumps_left:
            return None
        possible = self.jumps_possible(level)
        if possible is None or jumps_left <= possible:
            return None                                    # the tank covers the rest of the route
        star = str(data.get("StarClass") or "").strip()
        percent = int(round(100.0 * level / float(capacity))) if capacity else None
        if percent is not None and percent >= REARM_PERCENT:
            self.half_said = False
        if star in SCOOPABLE:
            if percent is not None and percent < LOW_PERCENT:
                self.half_said = True              # "scoop here" is better than a nudge
                return "FuelWatchScoop", {"percent": percent, "jumps": possible, "star": star}
            return None
        if percent is not None and percent <= HALF_PERCENT and not self.half_said and possible > WARN_JUMPS:
            self.half_said = True
            return "FuelWatchHalf", {"percent": percent, "jumps": possible}
        if possible <= WARN_JUMPS:
            return "FuelWatchNoScoop", {"jumps": possible, "s": "" if possible == 1 else "s"}
        return None
