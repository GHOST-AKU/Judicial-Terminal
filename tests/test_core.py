from __future__ import annotations

import copy
import unittest

from warden.app import AgentSession, visible_orders
from warden.content import choices_for, create_order, initial_state
from warden.engine import apply_choice, execute_batch, preview_batch, quick_person_action
from warden.tui import display_width, fit


class WorkOrderTests(unittest.TestCase):
    def setUp(self):
        self.state = initial_state(3301)

    def order(self, kind):
        return next(item for item in self.state.work_orders.values() if item.kind == kind)

    def test_workbench_orders_bind_exact_subjects(self):
        intake = self.order("intake")
        self.assertEqual(["P-WWD"], intake.subject_ids)
        self.assertEqual("卫卫东", self.state.detainees[intake.subject_ids[0]].name)

    def test_step_completion_stays_inside_same_order(self):
        order = self.order("intake")
        first_choice = choices_for(self.state, order)[0]
        result = apply_choice(self.state, order.id, first_choice.id)
        self.assertEqual("done", order.steps[0].state)
        self.assertEqual(1, order.current_step)
        self.assertEqual("open", order.status)
        self.assertIn("仍留在当前工单", result.summary)

    def test_defer_does_not_fake_completion(self):
        order = self.order("medical")
        defer = next(item for item in choices_for(self.state, order) if item.id.endswith("defer"))
        result = apply_choice(self.state, order.id, defer.id)
        self.assertEqual("pending", order.steps[0].state)
        self.assertEqual(0, order.current_step)
        self.assertEqual("suspended", order.status)
        self.assertEqual("部分完成", result.grade)

    def test_person_action_keeps_selected_person(self):
        result = quick_person_action(self.state, "P-YYG", "medical")
        order = self.state.work_orders[result.new_orders[0]]
        self.assertEqual(["P-YYG"], order.subject_ids)

    def test_new_intake_has_no_stale_99_day_alert(self):
        person = self.state.detainees["P-WWD"]
        self.assertEqual((0, 0, 0), (person.bath_age, person.haircut_age, person.laundry_age))

    def test_batch_time_is_parallel_by_capacity(self):
        for person in self.state.detainees.values():
            person.admitted = True
            person.bath_age = 4
        preview = preview_batch(self.state, "bath")
        self.assertEqual(4, len(preview.eligible_ids))
        self.assertEqual(35, preview.minutes)
        result = execute_batch(self.state, preview)
        self.assertIn(result.grade, {"成功", "产生例外"})
        self.assertTrue(all(self.state.detainees[item].bath_age == 0 for item in preview.eligible_ids))

    def test_resource_shortage_aborts_without_advancing(self):
        order = self.order("intake")
        while order.steps[order.current_step].id != "injury":
            apply_choice(self.state, order.id, choices_for(self.state, order)[0].id)
        self.state.legal_funds = 0
        result = apply_choice(self.state, order.id, "intake.injury.full")
        self.assertEqual("被迫中止", result.grade)
        self.assertEqual("pending", order.steps[order.current_step].state)

    def test_positive_and_dark_choices_both_have_costs(self):
        # 审计所有当前步骤：每个选项至少有时间/费用/警力/风险/负面效果之一。
        for order in self.state.work_orders.values():
            for choice in choices_for(self.state, order):
                negative = any(effect.amount < 0 for effect in choice.effects)
                has_cost = choice.minutes > 0 or choice.cost > 0 or choice.staff > 0 or choice.risk > 0 or negative
                self.assertTrue(has_cost, choice.id)
        discipline = self.order("discipline")
        discipline.current_step = 4
        fake = next(item for item in choices_for(self.state, discipline) if item.id.endswith("fabricate"))
        self.assertGreater(fake.effects[1].amount, 0)  # 真实短期收益
        self.assertGreater(fake.risk, 0)
        self.assertTrue(any(item.target == "evidence_pressure" and item.amount > 0 for item in fake.effects))

    def test_same_choice_context_can_produce_different_person_result(self):
        first = create_order(self.state, "medical", ["P-HGQ"], "甲")
        second = create_order(self.state, "medical", ["P-YYG"], "乙")
        self.state.detainees["P-HGQ"].trust = 99
        self.state.detainees["P-YYG"].trust = 20
        r1 = apply_choice(self.state, first.id, choices_for(self.state, first)[0].id)
        r2 = apply_choice(self.state, second.id, choices_for(self.state, second)[0].id)
        trust_1 = next(item for item in r1.deltas if item.label == "信任")
        trust_2 = next(item for item in r2.deltas if item.label == "信任")
        self.assertNotEqual(trust_1.amount, trust_2.amount)

    def test_execution_is_continuous_and_abstract(self):
        order = self.order("execution")
        while not order.complete:
            choices = choices_for(self.state, order)
            non_defer = next(item for item in choices if not item.id.endswith("defer") and item.id != "execution.authorization.pause")
            result = apply_choice(self.state, order.id, non_defer.id)
            self.assertNotIn("枪口", " ".join(result.scenes))
        person = self.state.detainees["P-LSC"]
        self.assertFalse(person.alive)
        self.assertEqual("遗体已交接", person.stage)


class LayoutTests(unittest.TestCase):
    def test_chinese_layout_widths(self):
        text = "工作台｜人员｜监区｜案件｜医务｜执行｜遗体｜后勤｜档案"
        for width in (80, 96, 120):
            rendered = fit(text, width)
            self.assertEqual(width, display_width(rendered))


if __name__ == "__main__":
    unittest.main()

