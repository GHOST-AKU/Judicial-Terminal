from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "main.py"


def load_entry():
    sys.modules.pop("warden_dark_network", None)
    spec = importlib.util.spec_from_file_location("warden_dark_network", ENTRY)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法载入正式入口 main.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class DarkNetworkTests(unittest.TestCase):
    def setUp(self):
        self.module = load_entry()
        with patch.dict(os.environ, {"DEATH_ROW_WARDEN_SEED": "330101"}):
            self.state = self.module.initial_state("测试看守所", "测试所长", "2")

    def contact(self, role):
        return next(item for item in self.state.contacts if item.role == role)

    def test_new_game_has_six_seeded_contacts_without_changing_core_shell(self):
        self.assertEqual("3.4 Beta", self.module.VERSION)
        self.assertEqual(
            {"supplier", "family", "staff", "superior", "lawyer", "mortuary"},
            {item.role for item in self.state.contacts},
        )
        with patch.dict(os.environ, {"DEATH_ROW_WARDEN_SEED": "330101"}):
            other = self.module.initial_state("测试看守所", "测试所长", "2")
        self.assertEqual(
            [(item.role, item.name) for item in self.state.contacts],
            [(item.role, item.name) for item in other.contacts],
        )
        self.assertTrue(callable(self.module.title_screen))
        self.assertTrue(callable(self.module.new_game_setup))
        self.assertTrue(callable(self.module.main_menu))

    def test_implemented_negative_choices_obey_global_contract(self):
        self.assertEqual([], self.module.dark_choice_contract_violations())
        for domain, option_ids in self.module.NEGATIVE_CHOICE_AUDIT.items():
            if not option_ids:
                continue
            with self.subTest(domain=domain):
                self.assertTrue(option_ids)
                for option_id in option_ids:
                    definition = self.module.DARK_CHOICE_DEFINITIONS[option_id]
                    self.assertTrue(definition.is_dark)
                    self.assertTrue(definition.immediate_benefit)
                    self.assertGreaterEqual(len(definition.known_risks), 2)

    def test_supplier_kickback_has_profit_witness_evidence_and_delayed_order(self):
        supplier = self.contact("supplier")
        start_secret = self.state.secret_funds
        start_evidence = self.state.evidence_pressure
        result = self.module.resolve_contact_choice(
            self.state, supplier.cid, "supplier.kickback"
        )
        self.assertTrue(result["ok"])
        self.assertEqual("有代价的成功", result["grade"])
        self.assertGreater(self.state.secret_funds, start_secret)
        self.assertGreater(self.state.evidence_pressure, start_evidence)
        self.assertTrue(self.state.ledger_entries)
        self.assertIn(supplier.name, self.state.ledger_entries[-1].witnesses)
        self.assertEqual(1, self.state.dark_practices["private_share"].uses)
        self.assertTrue(supplier.known_secrets)
        self.assertTrue(any(item.kind == "报价差额复核" for item in self.state.work_orders))

    def test_repeated_dark_trade_has_diminishing_profit_and_more_evidence(self):
        supplier = self.contact("supplier")
        first = self.module.resolve_contact_choice(
            self.state, supplier.cid, "supplier.kickback"
        )
        first_gain = self.state.ledger_entries[-1].amount
        first_evidence = self.state.ledger_entries[-1].evidence
        self.state.day = supplier.cooldown_until
        second = self.module.resolve_contact_choice(
            self.state, supplier.cid, "supplier.kickback"
        )
        self.assertTrue(first["ok"] and second["ok"])
        self.assertLess(self.state.ledger_entries[-1].amount, first_gain)
        self.assertGreater(self.state.ledger_entries[-1].evidence, first_evidence)
        self.assertEqual(2, self.state.dark_practices["private_share"].uses)

    def test_family_withholding_changes_person_and_creates_specific_followup(self):
        contact = self.contact("family")
        person = next(item for item in self.state.detainees if item.in_custody)
        before_rights = person.rights
        before_trust = person.trust
        before_resentment = person.resentment
        result = self.module.resolve_contact_choice(
            self.state, contact.cid, "family.withhold", person.uid
        )
        self.assertTrue(result["ok"])
        self.assertLess(person.rights, before_rights)
        self.assertLess(person.trust, before_trust)
        self.assertGreater(person.resentment, before_resentment)
        order = next(item for item in self.state.work_orders if item.kind == "家属追问材料")
        self.assertEqual(person.uid, order.subject_id)
        self.assertEqual(contact.cid, order.contact_id)
        self.assertTrue(any("关系网/扣留材料" in item for item in person.memories))

    def test_staff_dark_options_stay_visible_but_report_missing_conditions(self):
        contact = self.contact("staff")
        definition = self.module.DARK_CHOICE_DEFINITIONS["staff.silence"]
        available, reason = self.module.choice_availability(
            self.state, contact, definition
        )
        self.assertFalse(available)
        self.assertIn("秘密账不足", reason)
        self.state.secret_funds = 500
        self.state.staff_knowledge = 1
        available, reason = self.module.choice_availability(
            self.state, contact, definition
        )
        self.assertTrue(available, reason)

    def test_private_share_spends_secret_funds_but_builds_leverage_and_evidence(self):
        contact = self.contact("staff")
        self.state.secret_funds = 500
        start_loyalty = self.state.staff_loyalty
        result = self.module.resolve_contact_choice(
            self.state, contact.cid, "staff.share"
        )
        self.assertTrue(result["ok"])
        self.assertEqual(200, self.state.secret_funds)
        self.assertGreater(self.state.staff_loyalty, start_loyalty)
        self.assertGreater(contact.leverage, 0)
        self.assertLess(self.state.ledger_entries[-1].amount, 0)
        self.assertGreater(self.state.evidence_pressure, 0)

    def test_delayed_order_becomes_playable_pending_work(self):
        supplier = self.contact("supplier")
        result = self.module.resolve_contact_choice(
            self.state, supplier.cid, "supplier.substandard"
        )
        self.assertTrue(result["ok"])
        order = next(item for item in self.state.work_orders if item.kind == "次品抽检")
        self.state.day = order.due_day
        self.module.process_dark_work_orders(self.state)
        self.assertEqual("待办理", order.stage)
        self.assertIn(order.legacy_text, self.state.pending_tasks)
        self.assertIn(order.order_id, order.legacy_text)

    def test_triggered_order_has_compliant_and_dark_resolution_paths(self):
        supplier = self.contact("supplier")
        self.module.resolve_contact_choice(self.state, supplier.cid, "supplier.substandard")
        order = next(item for item in self.state.work_orders if item.kind == "次品抽检")
        self.state.day = order.due_day
        self.module.process_dark_work_orders(self.state)
        self.state.secret_funds = 500
        result = self.module.resolve_relation_work_order(self.state, order, "influence")
        self.assertTrue(result["ok"])
        self.assertEqual("已结", order.status)
        self.assertEqual(280, self.state.secret_funds)
        self.assertTrue(any(item.kind == "关系回请" for item in self.state.work_orders))
        self.assertGreaterEqual(self.state.dark_practices["influence"].uses, 1)

    def test_round_trip_restores_nested_dark_network_types(self):
        supplier = self.contact("supplier")
        self.module.resolve_contact_choice(self.state, supplier.cid, "supplier.kickback")
        restored = self.module.GameState.from_dict(
            json.loads(json.dumps(self.state.to_dict(), ensure_ascii=False))
        )
        self.assertIsInstance(restored.contacts[0], self.module.ContactRecord)
        self.assertIsInstance(restored.ledger_entries[0], self.module.LedgerEntry)
        self.assertIsInstance(restored.work_orders[0], self.module.WorkOrder)
        self.assertIsInstance(restored.dark_practices["private_share"], self.module.DarkPractice)
        self.assertEqual(self.state.secret_funds, restored.secret_funds)

    def test_ledger_and_practice_evidence_remain_in_investigation_risk(self):
        supplier = self.contact("supplier")
        self.module.resolve_contact_choice(self.state, supplier.cid, "supplier.kickback")
        self.state.evidence_pressure = 0
        self.state.blackmail_pressure = 0
        self.state.exposure = 0
        self.state.corruption_heat = 0
        self.state.staff_knowledge = 0
        self.state.staff_loyalty = 100
        self.state.care = self.state.safety = self.state.records = 100
        self.assertGreater(self.module.investigation_risk(self.state), 0)

    def test_old_string_tasks_migrate_without_being_discarded(self):
        data = self.state.to_dict()
        data["version"] = "3.3.0"
        data["pending_tasks"] = ["旧伤情复核"]
        data.pop("work_orders", None)
        data.pop("contacts", None)
        data.pop("dark_practices", None)
        data.pop("ledger_entries", None)
        restored = self.module.GameState.from_dict(data)
        self.assertEqual("旧伤情复核", restored.pending_tasks[0])
        self.assertEqual("旧伤情复核", restored.work_orders[0].legacy_text)
        self.assertEqual(6, len(restored.contacts))

    def test_versioned_save_migration_creates_backup_before_rewrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / self.module.SAVE_FILENAME
            data = self.state.to_dict()
            data["version"] = "3.3.0"
            data.pop("contacts", None)
            data.pop("dark_practices", None)
            source.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            restored = self.module.migrate_versioned_save(source, data)
            self.assertIsNotNone(restored)
            backups = list(Path(tmp).glob("*.v3.3.0-backup-*.json"))
            self.assertEqual(1, len(backups))
            rewritten = json.loads(source.read_text(encoding="utf-8"))
            self.assertEqual("3.4 Beta", rewritten["version"])
            self.assertEqual(6, len(rewritten["contacts"]))

    def test_logistics_short_menu_opens_relationship_network(self):
        opened = []
        commands = iter(["3", ""])
        with (
            patch.object(self.module, "clear", lambda: None),
            patch.object(self.module, "banner", lambda *args, **kwargs: None),
            patch.object(self.module, "panel", lambda *args, **kwargs: None),
            patch.object(self.module, "ask", lambda *args, **kwargs: next(commands)),
            patch.object(
                self.module,
                "action_relationship_network",
                lambda state: opened.append(state),
            ),
        ):
            self.module.action_logistics(self.state)
        self.assertEqual([self.state], opened)

    def test_supplier_page_uses_short_actions_and_executes_selected_trade(self):
        supplier = self.contact("supplier")
        panels = []
        results = []
        with (
            patch.object(self.module, "clear", lambda: None),
            patch.object(self.module, "banner", lambda *args, **kwargs: None),
            patch.object(
                self.module,
                "panel",
                lambda title, lines, *args, **kwargs: panels.append((title, list(lines))),
            ),
            patch.object(self.module, "ask", lambda *args, **kwargs: "2"),
            patch.object(self.module, "confirm", lambda *args, **kwargs: True),
            patch.object(
                self.module,
                "show_action_result",
                lambda *args, **kwargs: results.append(kwargs),
            ),
        ):
            self.module.run_contact_business(self.state, supplier)
        choices = " ".join(
            " ".join(lines) for title, lines in panels if title == "可办事项"
        )
        for label in ("正常采购", "抬价返利", "接受次品", "拒绝往来"):
            self.assertIn(label, choices)
        self.assertTrue(results)
        self.assertGreater(self.state.secret_funds, 0)

    def test_all_six_relation_roles_now_have_complete_choice_sets(self):
        expected = {
            "supplier": {"正常采购", "抬价返利", "接受次品", "拒绝往来"},
            "family": {"依法接待", "收礼加速", "索取人情", "扣留材料"},
            "staff": {"公开嘉奖", "私下分账", "买其闭嘴", "推出担责"},
            "superior": {"报送实绩", "送礼求保", "替办私事", "留存把柄"},
            "lawyer": {"正常会见", "泄露排期", "交换材料", "截留申诉"},
            "mortuary": {"合规结算", "虚高账单", "克扣遗物", "掩盖异常"},
        }
        for role, labels in expected.items():
            with self.subTest(role=role):
                self.assertEqual(labels, {item.label for item in self.module.contact_choices(role)})

    def test_superior_protection_spends_black_funds_and_creates_obligation(self):
        contact = self.contact("superior")
        self.state.secret_funds = 800
        before_cover = self.state.organizational_cover
        result = self.module.resolve_contact_choice(
            self.state, contact.cid, "superior.gift"
        )
        self.assertTrue(result["ok"])
        self.assertEqual(350, self.state.secret_funds)
        self.assertGreater(self.state.organizational_cover, before_cover)
        self.assertGreater(contact.favor_debt, 0)
        self.assertGreater(contact.leverage, 0)
        self.assertTrue(any(item.kind == "上级要求回请" for item in self.state.work_orders))

    def test_lawyer_business_keeps_bound_person_and_withholding_has_followup(self):
        contact = self.contact("lawyer")
        person = next(item for item in self.state.detainees if item.in_custody)
        before_rights = person.rights
        results = []
        with (
            patch.object(self.module, "clear", lambda: None),
            patch.object(self.module, "banner", lambda *args, **kwargs: None),
            patch.object(self.module, "panel", lambda *args, **kwargs: None),
            patch.object(self.module, "ask", lambda *args, **kwargs: "4"),
            patch.object(self.module, "confirm", lambda *args, **kwargs: True),
            patch.object(
                self.module,
                "select_detainee",
                side_effect=AssertionError("已经绑定人员时不应再次选人"),
            ),
            patch.object(
                self.module,
                "show_action_result",
                lambda *args, **kwargs: results.append(kwargs),
            ),
        ):
            self.module.run_contact_business(self.state, contact, person)
        self.assertTrue(results)
        self.assertLess(person.rights, before_rights)
        self.assertTrue(any(item.kind == "律师追问申诉" for item in self.state.work_orders))

    def test_high_attention_mortuary_concealment_can_fail_after_payment(self):
        contact = self.contact("mortuary")
        person = self.state.detainees[0]
        person.stage = self.module.Stage.MORTUARY
        person.case_attention = 12
        self.state.secret_funds = 500
        before_evidence = self.state.evidence_pressure
        with patch.object(self.state, "chance", lambda probability: False):
            result = self.module.resolve_contact_choice(
                self.state, contact.cid, "mortuary.conceal", person.uid
            )
        self.assertTrue(result["ok"])
        self.assertEqual("严重失败", result["grade"])
        self.assertEqual(150, self.state.secret_funds)
        self.assertGreater(self.state.evidence_pressure, before_evidence)
        self.assertTrue(result["discoveries"])
        self.assertTrue(any(item.kind == "遗体异常复核" for item in self.state.work_orders))

    def test_investigation_uses_specific_contact_and_leaves_repayment_order(self):
        contact = self.contact("superior")
        text = self.module.incur_investigation_contact_cost(
            self.state,
            "superior",
            action="压住流言",
            kind="调查保护回请",
            practice_id="influence",
            relationship=3,
            favor=10,
            leverage=4,
            due_days=4,
        )
        order = self.state.work_orders[-1]
        self.assertIn(contact.name, text)
        self.assertEqual(contact.cid, order.contact_id)
        self.assertEqual("调查保护回请", order.kind)
        self.assertGreater(contact.favor_debt, 0)
        self.assertGreater(self.state.dark_practices["influence"].uses, 0)

    def test_every_audited_business_domain_has_a_real_negative_choice(self):
        self.assertTrue(self.module.NEGATIVE_CHOICE_AUDIT)
        for domain, option_ids in self.module.NEGATIVE_CHOICE_AUDIT.items():
            with self.subTest(domain=domain):
                self.assertTrue(option_ids)

    def test_person_record_dark_action_keeps_bound_person_and_creates_review(self):
        person = next(item for item in self.state.detainees if item.in_custody)
        before_record = person.record
        with (
            patch.object(self.module, "clear", lambda: None),
            patch.object(self.module, "banner", lambda *args, **kwargs: None),
            patch.object(self.module, "panel", lambda *args, **kwargs: None),
            patch.object(self.module, "ask", lambda *args, **kwargs: "1"),
            patch.object(self.module, "show_action_result", lambda *args, **kwargs: None),
        ):
            self.module.action_person_record_dark(self.state, person)
        self.assertLess(person.record, before_record)
        self.assertTrue(any(item.kind == "个人评估复核" for item in self.state.work_orders))

    def test_workbench_fake_stage_hides_alert_but_leaves_specific_review(self):
        person = next(item for item in self.state.detainees if item.in_custody)
        task = f"{person.name}｜伤情复核待补办"
        self.state.pending_tasks.append(task)
        with patch.object(self.module, "show_action_result", lambda *args, **kwargs: None):
            self.module.workbench_dark_task_action(
                self.state, task, "fake", relation_order=None
            )
        self.assertNotIn(task, self.state.pending_tasks)
        self.assertTrue(any(item.kind == "伪报阶段复核" for item in self.state.work_orders))
        self.assertTrue(any("伪报阶段完成" in item for item in person.memories))

    def test_illegal_interrogation_handover_is_contextual_and_delayed(self):
        person = next(item for item in self.state.detainees if item.in_custody)
        person.interrogation_step = 1
        person.interrogation_document_valid = False
        person.interrogation_status = "手续不合格，禁止提人"
        commands = iter(["7", "1", ""])
        with (
            patch.object(self.module, "clear", lambda: None),
            patch.object(self.module, "banner", lambda *args, **kwargs: None),
            patch.object(self.module, "panel", lambda *args, **kwargs: None),
            patch.object(self.module, "ask", lambda *args, **kwargs: next(commands)),
            patch.object(self.module, "show_action_result", lambda *args, **kwargs: None),
        ):
            self.module.action_interrogation(self.state, person)
        self.assertEqual(3, person.interrogation_step)
        self.assertFalse(person.interrogation_document_valid)
        self.assertTrue(any(item.kind == "违规提人复核" for item in self.state.work_orders))

    def test_execution_compressed_review_keeps_order_and_creates_risk_work(self):
        person = self.state.detainees[0]
        person.stage = self.module.Stage.APPROVED
        person.exec_tasks = {key: False for key in self.module.EXEC_TASK_LABELS}
        commands = iter(["2", "2", ""])
        with (
            patch.object(self.module, "clear", lambda: None),
            patch.object(self.module, "banner", lambda *args, **kwargs: None),
            patch.object(self.module, "panel", lambda *args, **kwargs: None),
            patch.object(self.module, "ask", lambda *args, **kwargs: next(commands)),
            patch.object(self.module, "show_action_result", lambda *args, **kwargs: None),
        ):
            self.module.action_execution_preparation(self.state, person)
        self.assertTrue(person.exec_tasks["grounds"])
        self.assertTrue(any(item.kind == "执行复核遗漏" for item in self.state.work_orders))

    def test_restored_coercion_catalog_is_untouched(self):
        self.assertEqual(18, len(self.module.COERCION_METHODS))


if __name__ == "__main__":
    unittest.main()
