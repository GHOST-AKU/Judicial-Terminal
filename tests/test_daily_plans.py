from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "main.py"


def load_entry():
    sys.modules.pop("warden_daily_plans", None)
    spec = importlib.util.spec_from_file_location("warden_daily_plans", ENTRY)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法载入正式入口 main.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class DailyPlanTests(unittest.TestCase):
    def setUp(self):
        self.module = load_entry()
        with patch.dict(os.environ, {"DEATH_ROW_WARDEN_SEED": "3303", "NO_ANIMATION": "1"}):
            self.state = self.module.initial_state("测试看守所", "测试所长", "2")

    def regenerate(self):
        self.state.daily_plans = []
        self.state.daily_plan_generated_day = 0
        return self.module.generate_daily_plan_draft(self.state)

    def plan(self, kind):
        return next(item for item in self.module.current_daily_plans(self.state) if item.kind == kind)

    def test_morning_generation_creates_drafts_without_completing_business(self):
        before = {
            item.uid: (item.bath_age, item.laundry_age, item.outdoor_today, item.health)
            for item in self.state.in_custody_detainees
        }
        plans = self.module.ensure_daily_plan_draft(self.state)
        self.assertTrue(plans)
        self.assertIn("night_patrol", {item.kind for item in plans})
        self.assertTrue(all(item.status == "待批" for item in plans))
        self.assertTrue(all(not item.work_order_id for item in plans))
        after = {
            item.uid: (item.bath_age, item.laundry_age, item.outdoor_today, item.health)
            for item in self.state.in_custody_detainees
        }
        self.assertEqual(before, after)
        self.assertEqual([item.plan_id for item in plans], [item.plan_id for item in self.module.ensure_daily_plan_draft(self.state)])

    def test_long_term_thresholds_only_control_inclusion(self):
        people = list(self.state.in_custody_detainees)
        self.state.daily_plan_rules["bath_days"] = 4
        for person in people:
            person.bath_age = 3
        people[0].bath_age = 4
        plans = self.regenerate()
        bath = next(item for item in plans if item.kind == "bath")
        self.assertEqual([people[0].uid], bath.target_ids)
        self.assertEqual(4, people[0].bath_age)
        self.assertTrue(any(people[1].name in line for line in bath.excluded))

    def test_approval_creates_work_order_but_does_not_execute(self):
        for person in self.state.in_custody_detainees:
            person.bath_age = 5
        self.regenerate()
        plan = self.plan("bath")
        before = [person.bath_age for person in self.state.in_custody_detainees]
        result = self.module.approve_daily_plan_item(self.state, plan)
        self.assertTrue(result["ok"])
        self.assertEqual("已批准", plan.status)
        self.assertEqual(before, [person.bath_age for person in self.state.in_custody_detainees])
        order = self.module.plan_work_order(self.state, plan)
        self.assertIsNotNone(order)
        self.assertEqual("计划待办", order.stage)
        self.assertEqual("公开", order.secrecy)

    def test_full_execution_uses_edited_target_list_without_reselection(self):
        people = list(self.state.in_custody_detainees)
        for person in people:
            person.bath_age = 5
        self.regenerate()
        plan = self.plan("bath")
        plan.target_ids = [people[0].uid]
        plan.target_count = 1
        self.module.approve_daily_plan_item(self.state, plan)
        result = self.module.execute_daily_plan_item(self.state, plan, "full")
        self.assertIn(result["grade"], {"成功", "产生例外"})
        self.assertEqual(0, people[0].bath_age)
        self.assertTrue(all(person.bath_age == 5 for person in people[1:]))
        self.assertEqual("已完成", plan.status)
        self.assertEqual("已结", self.module.plan_work_order(self.state, plan).status)

    def test_edited_list_can_add_rule_excluded_person_but_not_hard_exclusion(self):
        people = list(self.state.in_custody_detainees)
        for person in people:
            person.bath_age = 1
        people[0].bath_age = 5
        self.regenerate()
        plan = self.plan("bath")
        plan.target_ids.append(people[1].uid)
        plan.target_count = len(plan.target_ids)
        people[2].stage = self.module.Stage.EXECUTION
        plan.target_ids.append(people[2].uid)
        plan.target_count = len(plan.target_ids)
        preview = self.module.batch_preview(
            self.state,
            "bath",
            target_ids=plan.target_ids,
            rules=self.state.daily_plan_rules,
            allow_manual_override=True,
        )
        self.assertIn((people[2], "执行日另行办理"), preview["excluded"])
        self.module.approve_daily_plan_item(self.state, plan)
        result = self.module.execute_daily_plan_item(self.state, plan, "full")
        self.assertIn(result["grade"], {"成功", "产生例外"})
        self.assertEqual(0, people[0].bath_age)
        self.assertEqual(0, people[1].bath_age)
        self.assertEqual(1, people[2].bath_age)

    def test_medical_rule_includes_due_restraint_review(self):
        people = list(self.state.in_custody_detainees)
        for person in people:
            person.health = 95
            person.mental = 95
            person.mistreatment_complaint = False
            person.restraint_type = "无"
        people[1].restraint_type = "标准号手铐"
        people[1].restraint_review_due = 0
        self.regenerate()
        medical = self.plan("medical")
        self.assertEqual([people[1].uid], medical.target_ids)

    def test_night_patrol_exception_binds_specific_person(self):
        person = self.state.in_custody_detainees[0]
        person.health = 40
        self.regenerate()
        plan = self.plan("night_patrol")
        self.module.approve_daily_plan_item(self.state, plan)
        result = self.module.execute_daily_plan_item(self.state, plan, "full")
        self.assertEqual("产生例外", result["grade"])
        exceptions = [
            item for item in self.state.work_orders
            if item.source == f"每日计划/{plan.plan_id}" and item.stage == "日常例外"
        ]
        self.assertEqual(1, len(exceptions))
        self.assertEqual(person.uid, exceptions[0].subject_id)
        self.assertIn(exceptions[0].legacy_text, self.state.pending_tasks)

    def test_labor_order_generates_rollcall_and_tool_exception(self):
        self.state.labor_order = {
            "product": "纸制包装",
            "supplier": "测试供应商",
            "status": "待审核编组",
            "supplier_risk": 0,
        }
        self.state.labor_tools = 40
        self.regenerate()
        plan = self.plan("labor_rollcall")
        self.assertEqual(self.state.labor_pool, plan.target_count)
        self.module.approve_daily_plan_item(self.state, plan)
        result = self.module.execute_daily_plan_item(self.state, plan, "full")
        self.assertEqual("产生例外", result["grade"])
        self.assertEqual(self.state.day, self.state.labor_order["rollcall_day"])
        exception = next(
            item for item in self.state.work_orders
            if item.source == f"每日计划/{plan.plan_id}" and item.kind == "劳动工具差额"
        )
        self.assertTrue(exception.subject_id.startswith("LAB-"))
        self.assertTrue(exception.contact_id)

    def test_defer_creates_followup_and_does_not_complete(self):
        plan = self.plan("night_patrol")
        result = self.module.execute_daily_plan_item(self.state, plan, "defer")
        self.assertEqual("部分完成", result["grade"])
        self.assertEqual("已暂缓", plan.status)
        self.assertTrue(any("夜间巡查" in task for task in self.state.pending_tasks))

    def test_withhold_and_fake_have_benefits_without_real_completion(self):
        people = list(self.state.in_custody_detainees)
        for person in people:
            person.bath_age = 5
        self.regenerate()
        withhold = self.plan("bath")
        ages = [person.bath_age for person in people]
        secret_before = self.state.secret_funds
        result = self.module.execute_daily_plan_item(self.state, withhold, "withhold")
        self.assertEqual("有代价的成功", result["grade"])
        self.assertGreater(self.state.secret_funds, secret_before)
        self.assertEqual(ages, [person.bath_age for person in people])
        self.assertEqual("克扣资源", withhold.status)

        other = self.module.initial_state("伪报测试", "测试所长", "2")
        for person in other.in_custody_detainees:
            person.bath_age = 5
        other.daily_plans = []
        other.daily_plan_generated_day = 0
        self.module.generate_daily_plan_draft(other)
        fake = next(item for item in self.module.current_daily_plans(other) if item.kind == "bath")
        fake_ages = [person.bath_age for person in other.in_custody_detainees]
        self.module.execute_daily_plan_item(other, fake, "fake")
        self.assertEqual(fake_ages, [person.bath_age for person in other.in_custody_detainees])
        self.assertEqual("伪报完成", fake.status)
        self.assertTrue(any(item.kind == "计划伪报抽核" for item in other.work_orders))

    def test_end_day_marks_unfinished_and_generates_new_day_drafts(self):
        old_plans = list(self.module.current_daily_plans(self.state))
        with (
            patch.object(self.module, "confirm", return_value=True),
            patch.object(self.module, "maybe_random_event", lambda state: None),
            patch.object(self.module, "daily_consumption", lambda state: None),
            patch.object(self.module, "daily_management_updates", lambda state: None),
            patch.object(self.module, "daily_case_updates", lambda state: None),
            patch.object(self.module, "maybe_new_intake", lambda state: None),
            patch.object(self.module, "process_dark_work_orders", lambda state: None),
            patch.object(self.module, "periodic_inspection", lambda state: None),
            patch.object(self.module, "update_investigation", lambda state: None),
            patch.object(self.module, "check_game_over", lambda state: None),
            patch.object(self.module, "save_game", return_value=Path("test.json")),
        ):
            self.module.end_day(self.state)
        self.assertEqual(2, self.state.day)
        self.assertTrue(all(item.status == "已逾期" for item in old_plans))
        new_plans = self.module.current_daily_plans(self.state)
        self.assertTrue(new_plans)
        self.assertTrue(all(item.day == 2 and item.status == "待批" for item in new_plans))
        self.assertTrue(all(item.plan_id.startswith("DP-002-") for item in new_plans))

    def test_save_roundtrip_restores_rules_plans_and_work_order_link(self):
        plan = self.plan("night_patrol")
        self.module.approve_daily_plan_item(self.state, plan)
        self.state.daily_plan_rules["bath_days"] = 5
        restored = self.module.GameState.from_dict(self.state.to_dict())
        restored_plan = self.module.daily_plan_by_id(restored, plan.plan_id)
        self.assertIsNotNone(restored_plan)
        self.assertEqual("已批准", restored_plan.status)
        self.assertEqual(plan.work_order_id, restored_plan.work_order_id)
        self.assertEqual(5, restored.daily_plan_rules["bath_days"])

    def test_agent_mode_exposes_daily_plans_and_stable_plan_ids(self):
        commands = "\n".join([
            json.dumps({"option_id": "new.standard", "seed": 77}, ensure_ascii=False),
            json.dumps({"option_id": "daily.plans"}, ensure_ascii=False),
            json.dumps({"option_id": "daily.plan.open.DP-001-0001"}, ensure_ascii=False),
            json.dumps({"option_id": "daily.plan.approve.DP-001-0001"}, ensure_ascii=False),
            json.dumps({"option_id": "daily.plan.open.DP-001-0001"}, ensure_ascii=False),
            json.dumps({"option_id": "quit"}, ensure_ascii=False),
        ]) + "\n"
        output = io.StringIO()
        with (
            patch.object(self.module.sys, "stdin", io.StringIO(commands)),
            patch.object(self.module.sys, "stdout", output),
        ):
            self.module.run_agent_mode()
        pages = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(
            ["title", "workbench", "daily_plans", "daily_plan", "action_result", "daily_plan", "quit"],
            [item["page"] for item in pages],
        )
        self.assertEqual("DP-001-0001", pages[2]["plans"][0]["id"])
        self.assertEqual("已批准", pages[4]["plan"]["status"])


if __name__ == "__main__":
    unittest.main()
