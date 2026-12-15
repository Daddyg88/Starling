"""You pressed Play and loaded into the game."""

from events.base_event import BaseEvent
from core.event_bus import LOW
from core.ships import is_ship


class LoadGame(BaseEvent):
    name = "LoadGame"
    priority = LOW
    keep = ("Commander", "Ship", "Ship_Localised", "ShipName", "FuelLevel", "FuelCapacity",)
    summary = "Game loaded. Flying the {Ship_Localised}"

    def update_state(self, entry, state):
        state.game_quit = False
        state.at_main_menu = False
        state.commander = entry.get("Commander", state.commander)
        if not entry.get("Ship") or is_ship(entry.get("Ship")):      # logging in inside the Nomad or an SRV does not change which ship is yours
            state.ship = entry.get("Ship_Localised") or entry.get("Ship") or state.ship
            state.ship_name = entry.get("ShipName") or state.ship_name
            state.ship_model = entry.get("Ship_Localised") or state.ship_model
        if isinstance(entry.get("Credits"), (int, float)) and not isinstance(entry.get("Credits"), bool):
            state.balance = int(entry["Credits"])
        capacity = entry.get("FuelCapacity")
        if isinstance(capacity, (int, float)):
            state.fuel_capacity = capacity
