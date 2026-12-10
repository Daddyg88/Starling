"""Your ship's equipment. Not announced; used to learn your fuel tank size."""

from events.base_event import BaseEvent
from core.event_bus import LOW
from core.ships import is_ship, ship_name


_WEAPON_SIZES = {"tiny": "utility", "small": "small", "medium": "medium", "large": "large", "huge": "huge"}


def count_fit(modules):
    """What is fitted, by kind: {"weapons": {"large": 2, "medium": 4}, "utility": 4, "internal": 10}. The journal only lists fitted modules, so an empty
    slot is not counted. Slot names look like LargeHardpoint1, TinyHardpoint2, Slot03_Size5."""
    weapons, utility, internal = {}, 0, 0
    for module in modules or []:
        slot = str(module.get("Slot", "") if isinstance(module, dict) else "").lower()
        if "hardpoint" in slot:
            size = _WEAPON_SIZES.get(slot.split("hardpoint")[0])
            if size == "utility":
                utility += 1
            elif size:
                weapons[size] = weapons.get(size, 0) + 1
        elif slot.startswith("slot") and "_size" in slot or slot.startswith("military"):
            internal += 1
    return {"weapons": weapons, "utility": utility, "internal": internal}


class Loadout(BaseEvent):
    name = "Loadout"
    priority = LOW
    announce = False

    def update_state(self, entry, state):
        if entry.get("Ship") and not is_ship(entry.get("Ship")):
            return                                  # the Nomad or an SRV: not a ship, so nothing about your ship changes
        health = entry.get("HullHealth")
        if isinstance(health, (int, float)) and 0.0 <= health <= 1.0:
            state.hull_health = float(health)       # the real figure, written at start-up and on every ship swap
        state.ship = entry.get("Ship") or state.ship
        if isinstance(entry.get("ShipID"), int):
            state.ship_id = entry["ShipID"]
        state.ship_name = entry.get("ShipName") or state.ship_name
        state.ship_model = entry.get("Ship_Localised") or state.ship_model or (ship_name(entry.get("Ship")) or None)     # the Copperhead's Loadout has no Ship_Localised
        capacity = entry.get("FuelCapacity")
        if isinstance(capacity, dict) and isinstance(capacity.get("Main"), (int, float)):
            state.fuel_capacity = capacity["Main"]
        mods = entry.get("Modules")
        if isinstance(mods, list):
            state.modules = [str(m.get("Item", "")) for m in mods if isinstance(m, dict)]
            state.slot_fit = count_fit(mods)
        cargo = entry.get("CargoCapacity")
        if isinstance(cargo, (int, float)):
            state.cargo_capacity = float(cargo)
        jump_range = entry.get("MaxJumpRange")
        if isinstance(jump_range, (int, float)) and jump_range > 0:
            state.max_jump_range = float(jump_range)
