"""Stored ships and modules (0.96.284): the game lists them when you open the shipyard or module storage. She keeps the list (journal/storage.py).
None of these are spoken."""
from core.event_bus import LOW
from events.base_event import BaseEvent
from journal.storage import StorageBook


def book(state):
    if getattr(state, "storage", None) is None:
        state.storage = StorageBook()
    return state.storage


class StoredShips(BaseEvent):
    name = "StoredShips"
    priority = LOW
    announce = False

    def update_state(self, entry, state):
        book(state).on_stored_ships(entry)


class StoredModules(BaseEvent):
    name = "StoredModules"
    priority = LOW
    announce = False

    def update_state(self, entry, state):
        book(state).on_stored_modules(entry)


class ModuleStore(BaseEvent):
    name = "ModuleStore"
    priority = LOW
    announce = False

    def update_state(self, entry, state):
        book(state).on_module_store(entry, getattr(state, "system", None), getattr(state, "station", None))


class ModuleRetrieve(BaseEvent):
    name = "ModuleRetrieve"
    priority = LOW
    announce = False

    def update_state(self, entry, state):
        book(state).on_module_retrieve(entry)
