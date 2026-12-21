"""0.96.285: per-event speak / quiet / ignore, and the presets."""
import json
import tempfile
import unittest
from pathlib import Path

from core import event_modes, presets
from core.event_bus import EventBus
from core.settings import DEFAULTS, Settings, load_event_config
from events.registry import load_registry
from journal.game_state import GameState
from journal.processor import EventProcessor


def settings():
    tmp = tempfile.TemporaryDirectory()
    return tmp, Settings(Path(tmp.name) / "s.json").load()


class Modes(unittest.TestCase):
    def test_unknown_or_missing_means_speak_and_critical_always_speaks(self):
        self.assertEqual(event_modes.mode_of({}, "Docked"), "speak")
        self.assertEqual(event_modes.mode_of({"Docked": "nonsense"}, "Docked"), "speak")
        self.assertEqual(event_modes.mode_of({"Docked": "quiet"}, "Docked"), "quiet")
        self.assertEqual(event_modes.mode_of({"HullDamage": "ignore"}, "HullDamage", critical=True), "speak")

    def test_friendly_names(self):
        self.assertEqual(event_modes.friendly("DockingDenied"), "Docking denied")
        self.assertEqual(event_modes.friendly("FSSAllBodiesFound"), "FSS all bodies found")

    def test_the_list_has_no_safety_warnings_and_no_silent_events(self):
        rows = {name for name, _l, _h in event_modes.reaction_list(load_event_config(), load_registry())}
        self.assertIn("Docked", rows)
        self.assertNotIn("HullDamage", rows)
        self.assertNotIn("StoredShips", rows)


class Processing(unittest.TestCase):
    def run_with(self, modes):
        bus, heard = EventBus(), []
        bus.subscribe("*", heard.append)
        config = load_event_config()
        processor = EventProcessor(bus, config, GameState(), load_registry())
        processor.modes = lambda: modes
        processor.handle_line(json.dumps({"event": "JoinedSquadron", "SquadronName": "X Y"}))
        processor.handle_line(json.dumps({"event": "HullDamage", "Health": 0.5, "PlayerPilot": True}))
        return processor, heard

    def test_speak_quiet_ignore(self):
        _, heard = self.run_with({})
        joined = [e for e in heard if e.name == "JoinedSquadron"]
        self.assertEqual(len(joined), 1)
        self.assertFalse(joined[0].data.get("quiet"))
        processor, heard = self.run_with({"JoinedSquadron": "quiet"})
        joined = [e for e in heard if e.name == "JoinedSquadron"]
        self.assertTrue(joined and joined[0].data.get("quiet"))
        self.assertEqual(processor.state.squadron, "X Y")
        processor, heard = self.run_with({"JoinedSquadron": "ignore"})
        self.assertFalse([e for e in heard if e.name == "JoinedSquadron"])
        self.assertEqual(processor.state.squadron, "X Y")                # she still knows

    def test_a_safety_warning_cannot_be_silenced(self):
        _, heard = self.run_with({"HullDamage": "ignore"})
        hull = [e for e in heard if e.name == "HullDamage"]
        self.assertTrue(hull)
        self.assertFalse(hull[0].data.get("quiet"))

    def test_the_speaker_skips_quiet_events(self):
        from personality.speaker import EventSpeaker as Speaker
        import inspect
        self.assertIn('event.data.get("quiet")', inspect.getsource(Speaker.on_event))

    def test_the_mood_engine_does_not_speak_a_quiet_reaction(self):
        import inspect
        from personality.mood_engine import MoodEngine
        self.assertIn('.get("quiet")', inspect.getsource(MoodEngine._react))


class Presets(unittest.TestCase):
    def test_every_preset_key_exists_and_none_is_a_keybind_or_secret(self):
        for preset in presets.PRESETS.values():
            for key in preset["values"]:
                node = DEFAULTS
                for part in key.split("."):
                    self.assertIn(part, node, key)
                    node = node[part]
                self.assertFalse(key.startswith(("keybinds", "updates", "streaming.twitch", "streaming.youtube", "tts.voice", "tts.clone")), key)

    def test_apply_then_undo_restores_everything(self):
        tmp, s = settings()
        with tmp:
            s.set("llm.use_gpu", True)
            s.set("hologram.sparks", True)
            before = {k: s.get(k) for k in presets.PRESETS["lowgpu"]["values"]}
            changed = presets.apply(s, "lowgpu")
            self.assertIn("llm.use_gpu", changed)
            self.assertFalse(s.get("llm.use_gpu"))
            self.assertTrue(s.get("gpu.gentle"))
            self.assertEqual(sorted(presets.undo(s)), sorted(changed))
            self.assertEqual({k: s.get(k) for k in before}, before)

    def test_unknown_preset_changes_nothing(self):
        tmp, s = settings()
        with tmp:
            self.assertEqual(presets.apply(s, "nope"), [])
            self.assertEqual(presets.undo(s), [])


class Page(unittest.TestCase):
    def test_page_and_choice_fields(self):
        from ui.settings_model import SettingsModel
        tmp, s = settings()
        with tmp:
            model = SettingsModel(s)
            page = next(p for p in model.pages if p.id == "reactions")
            self.assertGreater(len(page.fields), 100)
            field = next(f for f in page.fields if f.key == "events.modes.Docked")
            self.assertEqual(model.current_label(field), "She speaks")
            self.assertTrue(model.set_choice(field, "Quiet: remembers it, says nothing"))
            self.assertEqual(s.get("events.modes.Docked"), "quiet")
            self.assertIn("reactions", [p.id for _t, group in model.groups() for p in group])

    def test_preset_choice_applies_and_marks_restart(self):
        from ui.settings_model import SettingsModel
        tmp, s = settings()
        with tmp:
            model = SettingsModel(s)
            field = next(f for f in model.pages[-1].fields if f.key == "presets.apply") if False else next(f for p in model.pages for f in p.fields if f.key == "presets.apply")
            self.assertTrue(model.set_choice(field, "Low graphics card use (for a busy 8 GB card)"))
            self.assertTrue(model.restart_needed())
            self.assertTrue(model.dirty())
            self.assertTrue(model.set_choice(field, "Undo the last preset"))
            self.assertFalse(model.dirty())


if __name__ == "__main__":
    unittest.main()
