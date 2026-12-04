from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from warden.app import AgentSession
from warden.content import choices_for, initial_state
from warden.engine import apply_choice
from warden.save import load_or_create, save_state


class SaveMigrationTests(unittest.TestCase):
    def test_v35_roundtrip_preserves_current_step(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "save.json"
            state = initial_state(11)
            order = next(item for item in state.work_orders.values() if item.kind == "intake")
            apply_choice(state, order.id, choices_for(state, order)[0].id)
            order.status = "suspended"
            save_state(state, path)
            loaded, active, backup = load_or_create(path, 99)
            restored = loaded.work_orders[order.id]
            self.assertEqual(1, restored.current_step)
            self.assertEqual("suspended", restored.status)
            self.assertEqual(path, active)
            self.assertIsNone(backup)

    def test_v32_migration_creates_backup_and_new_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "legacy.json"
            old = {
                "version": "3.2", "seed": 7, "day": 4, "funds": 1234,
                "detainees": [{"uid": "OLD-1", "name": "旧档人员", "age": 31,
                                "charge": "旧案", "health": 61, "mental": 52,
                                "intake_tasks": {"identity": True, "medical": False},
                                "history": ["旧记录"]}],
            }
            original = json.dumps(old, ensure_ascii=False)
            source.write_text(original, encoding="utf-8")
            state, active, backup = load_or_create(source, 99)
            self.assertEqual("3.5", state.version)
            self.assertNotEqual(source, active)
            self.assertIsNotNone(backup)
            self.assertTrue(active.exists())
            self.assertTrue(backup.exists())
            self.assertEqual(original, source.read_text(encoding="utf-8"))
            self.assertIn("OLD-1", state.detainees)
            intake = next(item for item in state.work_orders.values() if item.kind == "intake")
            self.assertEqual("done", intake.steps[0].state)
            self.assertEqual("pending", next(item for item in intake.steps if item.id == "injury").state)
            loaded_again, active_again, backup_again = load_or_create(source, 99)
            self.assertEqual(active, active_again)
            self.assertIsNone(backup_again)


class AgentParityTests(unittest.TestCase):
    def test_agent_and_direct_engine_match(self):
        with tempfile.TemporaryDirectory() as folder:
            direct = initial_state(42)
            via_agent = initial_state(42)
            direct_order = next(item for item in direct.work_orders.values() if item.kind == "intake")
            agent_order = next(item for item in via_agent.work_orders.values() if item.kind == "intake")
            choice_id = choices_for(direct, direct_order)[0].id
            expected = apply_choice(direct, direct_order.id, choice_id).to_dict()
            session = AgentSession(via_agent, Path(folder) / "agent.json")
            session.page = "order"
            session.subject = agent_order.id
            session.command(choice_id)
            self.assertEqual(expected, session.last_result)
            self.assertEqual(direct.legal_funds, via_agent.legal_funds)
            self.assertEqual(direct_order.current_step, agent_order.current_step)


if __name__ == "__main__":
    unittest.main()
