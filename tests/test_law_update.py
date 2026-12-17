"""0.96.274: criminal systems, and the notes that show what Law and Disorder writes in the journal."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from core.event_bus import Event, EventBus
from events.fsd_jump import is_criminal_system
from journal.law_notes import LawNotes, MAX_LINES
from journal.game_state import GameState
from journal.processor import EventProcessor
from events.registry import load_registry
from tests.test_law_calls import JUMP, of, run


class CriminalSystemTests(unittest.TestCase):
    def test_the_word_is_found_in_any_of_the_fields(self):
        self.assertTrue(is_criminal_system({"SystemGovernment": "$government_Criminal;"}))
        self.assertTrue(is_criminal_system({"SystemGovernment_Localised": "Criminal Government"}))
        self.assertTrue(is_criminal_system({"SystemGovernment": "$government_Anarchy;", "SystemGovernment_Localised": "Anarchy"}))
        self.assertTrue(is_criminal_system({"SystemSecurity_Localised": "Low Criminal Security"}))
        self.assertFalse(is_criminal_system({"SystemGovernment": "$government_Democracy;", "SystemSecurity": "$SYSTEM_SECURITY_high;"}))
        self.assertFalse(is_criminal_system({}))

    def test_arriving_in_a_criminal_system_is_announced_once(self):
        got, _ = run([dict(JUMP, SystemGovernment="$government_Criminal;", SystemGovernment_Localised="Criminal")])
        self.assertEqual([d["StarSystem"] for d in of(got, "CriminalSystemHere")], ["Wolf 359"])

    def test_an_ordinary_system_says_nothing(self):
        got, _ = run([dict(JUMP, SystemGovernment="$government_Corporate;")])
        self.assertEqual(of(got, "CriminalSystemHere"), [])

    def test_a_quiet_history_read_never_speaks(self):
        got, _ = run([dict(JUMP, SystemGovernment="$government_Criminal;")], silent=True)
        self.assertEqual(of(got, "CriminalSystemHere"), [])

    def test_the_lines_exist_and_the_switch_silences_it(self):
        data = json.loads(Path("voicepacks/default/crime.json").read_text(encoding="utf-8"))
        self.assertTrue(data["CriminalSystemHere"])
        for text in data["CriminalSystemHere"] + data["CriminalSystemHere_Sarcastic"] + data["CriminalSystemHere_Close"]:
            text.format(StarSystem="Wolf 359")
        events = json.loads(Path("config/events.json").read_text(encoding="utf-8"))["events"]
        speech = json.loads(Path("config/speech.json").read_text(encoding="utf-8"))["cooldown_seconds"]
        self.assertIn("CriminalSystemHere", events)
        self.assertIn("CriminalSystemHere", speech)
        self.assertIn("CriminalSystemHere", load_registry())


class NotesTests(unittest.TestCase):
    def make(self, folder, **kw):
        return LawNotes(Path(folder) / "n.jsonl", **kw)

    def lines(self, folder):
        try:
            return [json.loads(l) for l in (Path(folder) / "n.jsonl").read_text(encoding="utf-8").splitlines()]
        except OSError:
            return []

    def test_crime_like_lines_are_kept_whole_and_ordinary_ones_are_not(self):
        with tempfile.TemporaryDirectory() as folder:
            notes = self.make(folder)
            notes.on_line("CrimeConfirm", '{"event":"CrimeConfirm","X":1}')
            notes.on_line("ShipNotoriety", '{"event":"ShipNotoriety","Level":3}')
            notes.on_line("Docked", '{"event":"Docked"}')
            notes.on_line("MiningRefined", '{"event":"MiningRefined"}')
            notes.on_line("FSSSignalDiscovered", "{}")
            kept = [n["event"] for n in self.lines(folder)]
            self.assertEqual(kept, ["CrimeConfirm", "ShipNotoriety"])
            self.assertIn('"Level":3', self.lines(folder)[1]["line"])

    def test_only_a_few_samples_of_each_name(self):
        with tempfile.TemporaryDirectory() as folder:
            notes = self.make(folder)
            for _ in range(20):
                notes.on_line("PirateDemand", '{"event":"PirateDemand"}')
            self.assertEqual(len(self.lines(folder)), 4)

    def test_government_and_security_pairs_are_kept_once_each(self):
        with tempfile.TemporaryDirectory() as folder:
            notes = self.make(folder)
            jump = json.dumps({"event": "FSDJump", "StarSystem": "A", "SystemGovernment": "$government_Criminal;", "SystemSecurity": "$GAlAXY_MAP_INFO_state_anarchy;", "Wanted": True})
            for _ in range(3):
                notes.on_line("FSDJump", jump)
            notes.on_line("FSDJump", json.dumps({"event": "FSDJump", "StarSystem": "B", "SystemGovernment": "$government_Corporate;", "SystemSecurity": "x"}))
            found = self.lines(folder)
            self.assertEqual(len(found), 2)
            self.assertEqual(found[0]["SystemGovernment"], "$government_Criminal;")
            self.assertIn("keys", found[0])

    def test_each_legal_state_word_is_kept_once(self):
        with tempfile.TemporaryDirectory() as folder:
            notes = self.make(folder)
            for word in ("Clean", "Clean", "Wanted", None, ""):
                notes.on_status(SimpleNamespace(legal_state=word))
            self.assertEqual([n["value"] for n in self.lines(folder)], ["Clean", "Wanted"])

    def test_targeted_ships_one_line_per_legal_status(self):
        with tempfile.TemporaryDirectory() as folder:
            notes = self.make(folder)
            for status in ("Clean", "Wanted", "Wanted", "Omnipol"):
                notes.on_line("ShipTargeted", json.dumps({"event": "ShipTargeted", "LegalStatus": status, "PilotName": "secret"}))
            found = self.lines(folder)
            self.assertEqual([n["LegalStatus"] for n in found], ["Clean", "Wanted", "Omnipol"])
            self.assertNotIn("secret", json.dumps(found))

    def test_it_stops_at_the_limit_and_survives_a_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            notes = self.make(folder)
            for number in range(MAX_LINES + 50):
                notes.on_line("CommitCrime", '{"event":"CommitCrime","n":%d}' % number) if number < 40 else notes._write({"note": "x"})
            self.assertEqual(len(self.lines(folder)), MAX_LINES)
            again = self.make(folder)
            again._write({"note": "after restart"})
            self.assertEqual(len(self.lines(folder)), MAX_LINES)             # a restart does not start counting from zero

    def test_a_broken_line_or_folder_never_raises(self):
        notes = LawNotes(None)
        notes.on_line("CrimeConfirm", "not json")
        notes.on_line("FSDJump", "not json")
        notes.on_line(None, "")
        notes.on_status(SimpleNamespace(legal_state="Wanted"))
        LawNotes("/proc/definitely/not/writable/n.jsonl").on_line("CrimeConfirm", "{}")

    def test_it_can_be_switched_off(self):
        with tempfile.TemporaryDirectory() as folder:
            notes = self.make(folder, enabled=lambda: False)
            notes.on_line("CrimeConfirm", "{}")
            self.assertEqual(self.lines(folder), [])


class ProcessorTests(unittest.TestCase):
    def test_every_line_reaches_the_line_listeners_even_unknown_ones(self):
        proc = EventProcessor(EventBus(), {}, GameState(), load_registry())
        seen = []
        proc.line_listeners.append(lambda name, line, silent: seen.append((name, silent)))
        proc.line_listeners.append(lambda *a: 1 / 0)                          # a broken listener must not stop the others or the line
        proc.handle_line('{"timestamp":"2026-12-17T10:00:00Z","event":"SomeBrandNewThing","x":1}')
        proc.handle_line('{"timestamp":"2026-12-17T10:00:01Z","event":"FSDJump","StarSystem":"A","JumpDist":1,"FuelUsed":1,"FuelLevel":1,"StarClass":"M"}', silent=True)
        self.assertEqual(seen, [("SomeBrandNewThing", False), ("FSDJump", True)])

    def test_the_legal_state_is_remembered_from_status(self):
        self.assertTrue(hasattr(GameState(), "legal_state"))

    def test_the_diagnostics_zip_carries_the_notes(self):
        import zipfile
        from core import diagnostics
        with tempfile.TemporaryDirectory() as folder:
            data, logs, out = Path(folder, "data"), Path(folder, "logs"), Path(folder, "out")
            data.mkdir(); logs.mkdir(); out.mkdir()
            (data / "law_notes.jsonl").write_text('{"note":"x"}\n', encoding="utf-8")
            (logs / "ignored_events.txt").write_text("Foo: 1\n", encoding="utf-8")
            settings = Path(folder, "s.json")
            settings.write_text("{}", encoding="utf-8")
            path = diagnostics.make_bundle(settings, logs, data, "0", out, commander="x")
            names = zipfile.ZipFile(path).namelist()
            self.assertIn("law_notes.jsonl", names)
            self.assertIn("logs/ignored_events.txt", names)


if __name__ == "__main__":
    unittest.main()


class NotesFromOthers(unittest.TestCase):
    def test_the_clean_watch_can_write_a_note(self):
        import json
        import tempfile
        from pathlib import Path
        from journal.law_notes import LawNotes
        with tempfile.TemporaryDirectory() as tmp:
            notes = LawNotes(Path(tmp) / "n.jsonl")
            notes.note({"note": "credits dropped while docked in a notorious ship", "drop": 4000})
            lines = (Path(tmp) / "n.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(json.loads(lines[0])["drop"], 4000)
            notes.enabled = lambda: False
            notes.note({"note": "x"})
            self.assertEqual(len((Path(tmp) / "n.jsonl").read_text(encoding="utf-8").splitlines()), 1)


class WiderNet(unittest.TestCase):
    """0.96.278: a stream where crimes are committed on purpose: ship data, whole Status.json and any legal-looking field are kept."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "n.jsonl"
        self.notes = LawNotes(self.path, folder=lambda: self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def rows(self):
        return [json.loads(x) for x in self.path.read_text(encoding="utf-8").splitlines()] if self.path.exists() else []

    def test_one_loadout_per_ship_and_long_lines_kept_whole(self):
        for ship in (1, 1, 2):
            self.notes.on_line("Loadout", json.dumps({"event": "Loadout", "ShipID": ship, "Modules": ["x" * 100] * 30, "Notoriety": 3}))
        rows = [r for r in self.rows() if r.get("event") == "Loadout"]
        self.assertEqual(len(rows), 2)
        self.assertIn('"Notoriety": 3', rows[0]["line"])

    def test_a_legal_looking_field_in_any_line_is_noted_once(self):
        line = json.dumps({"event": "Cargo", "Inventory": [{"Name": "x", "StolenWanted": 1}], "Heat": 2})
        self.notes.on_line("Cargo", line)
        self.notes.on_line("Cargo", line)
        fields = [r["field"] for r in self.rows() if r["note"] == "journal field that looks legal"]
        self.assertIn("Heat", fields)
        self.assertEqual(len(fields), len(set(fields)))

    def test_status_gets_the_whole_file_and_every_new_field_once(self):
        state = SimpleNamespace(legal_state="Wanted", status_raw={"Flags": 4, "LegalState": "Wanted", "Notoriety": 2})
        self.notes.on_status(state)
        self.notes.on_status(state)
        rows = self.rows()
        self.assertEqual(rows[0]["whole_file"]["Notoriety"], 2)
        self.assertEqual(sorted(r["field"] for r in rows if r["note"] == "Status.json field seen"), ["Flags", "LegalState", "Notoriety"])

    def test_shipyard_json_is_read(self):
        (Path(self.tmp.name) / "Shipyard.json").write_text('{"event":"Shipyard","PriceList":[]}', encoding="utf-8")
        self.notes.on_line("Shipyard", '{"event":"Shipyard"}')
        self.assertTrue([r for r in self.rows() if r["note"] == "Shipyard.json"])

    def test_the_file_still_has_a_cap(self):
        for n in range(MAX_LINES + 50):
            self.notes.note({"note": "x", "n": n})
        self.assertLessEqual(len(self.rows()), MAX_LINES)
