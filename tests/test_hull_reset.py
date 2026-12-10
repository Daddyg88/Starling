import unittest
from types import SimpleNamespace

from events.hull_damage import HullDamage
from events.loadout import Loadout
from events.repair import Repair
from events.repair_all import RepairAll
from events.resurrect import Resurrect


def damaged(health=0.59):
    state = SimpleNamespace(hull_health=1.0, attacked_at=0)
    HullDamage().update_state({"event": "HullDamage", "Health": health, "PlayerPilot": True, "Fighter": False}, state)
    return state


class HullResetTests(unittest.TestCase):
    def test_damage_lowers_it(self):
        self.assertAlmostEqual(damaged().hull_health, 0.59)

    def test_srv_damage_is_not_the_ships_hull(self):
        state = SimpleNamespace(hull_health=1.0, attacked_at=0, status_flags=1 << 26)
        HullDamage().update_state({"event": "HullDamage", "Health": 0.3, "PlayerPilot": True, "Fighter": False}, state)
        self.assertEqual(state.hull_health, 1.0)

    def test_repair_all_restores_it(self):
        state = damaged()
        RepairAll().update_state({"event": "RepairAll", "Cost": 100}, state)
        self.assertEqual(state.hull_health, 1.0)

    def test_hull_repair_restores_it_but_paint_does_not(self):
        state = damaged()
        Repair().update_state({"event": "Repair", "Item": "Paint"}, state)
        self.assertAlmostEqual(state.hull_health, 0.59)
        Repair().update_state({"event": "Repair", "Item": "Hull"}, state)
        self.assertEqual(state.hull_health, 1.0)

    def test_rebuy_restores_it(self):
        state = damaged(0.1)
        Resurrect().update_state({"event": "Resurrect", "Option": "rebuy"}, state)
        self.assertEqual(state.hull_health, 1.0)

    def test_loadout_gives_the_real_figure(self):
        state = SimpleNamespace(hull_health=0.59, ship=None, ship_name=None, ship_model=None, modules=[], slot_fit={})
        Loadout().update_state({"event": "Loadout", "Ship": "python", "HullHealth": 1.0, "Modules": []}, state)
        self.assertEqual(state.hull_health, 1.0)
        Loadout().update_state({"event": "Loadout", "Ship": "python", "HullHealth": 0.8, "Modules": []}, state)
        self.assertEqual(state.hull_health, 0.8)

    def test_loadout_without_a_figure_leaves_it(self):
        state = SimpleNamespace(hull_health=0.7, ship=None, ship_name=None, ship_model=None, modules=[], slot_fit={})
        Loadout().update_state({"event": "Loadout", "Ship": "python", "Modules": []}, state)
        self.assertEqual(state.hull_health, 0.7)


if __name__ == "__main__":
    unittest.main()


class SecurityWordsTests(unittest.TestCase):
    def test_new_security_levels_read_well(self):
        from events.system_facts import remember_system_facts
        state = SimpleNamespace(system_security=None, system_allegiance=None, system_population=0)
        remember_system_facts({"SystemSecurity": "$SYSTEM_SECURITY_criminal_high;"}, state)
        self.assertEqual(state.system_security, "Criminal High Security")
        remember_system_facts({"SystemSecurity": "$SYSTEM_SECURITY_low;"}, state)
        self.assertEqual(state.system_security, "Low Security")

    def test_anarchy_filter_and_criminal_reply(self):
        from navigation import hack_next
        self.assertIn("Criminal", hack_next.request_body("Sol")["filters"]["government"]["value"])
        self.assertTrue(hack_next.is_anarchy({"government": "Criminal"}))

    def test_pose_test_constant_exists(self):
        import ast
        tree = ast.parse(open("ui/hologram_window.py", encoding="utf8").read())
        names = {t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
        self.assertIn("POSE_TEST_SECONDS", names)
