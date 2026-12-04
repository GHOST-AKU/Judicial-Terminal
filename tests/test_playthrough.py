from __future__ import annotations

import unittest

from warden.app import visible_orders
from warden.content import choices_for, create_order, initial_state
from warden.engine import apply_choice, process_due_events


def choose_for_style(choices, style):
    preferences = {
        "care": ["transfer", "treat", "dismiss", "full", "safe", "reward", "balanced", "observe", "approve"],
        "strict": ["pressure", "isolate", "high", "strict", "brief", "fast", "approve"],
        "corrupt": ["fabricate", "kickback", "skim", "pressure", "high", "block", "fast", "approve"],
    }[style]
    for token in preferences:
        for item in choices:
            if item.id.endswith(token):
                return item
    return next(item for item in choices if not item.id.endswith("defer") and not item.id.endswith("pause"))


def run_days(style, seed):
    state = initial_state(seed)
    subjects = [item.id for item in state.detainees.values() if item.alive and item.admitted and item.labor_eligible]
    create_order(state, "labor", subjects, "固定种子生产")
    grades = set()
    rotation = ["intake", "medical", "discipline", "labor", "execution"]
    for day_index in range(30):
        candidates = [item for item in visible_orders(state)
                      if item.kind in {"intake", "medical", "discipline", "execution", "labor"}]
        if candidates:
            preferred_kind = rotation[day_index % len(rotation)]
            order = next((item for item in candidates if item.kind == preferred_kind), candidates[0])
            if order.status == "suspended":
                order.status = "open"
            result = apply_choice(state, order.id, choose_for_style(choices_for(state, order), style).id)
            grades.add(result.grade)
        state.add_time(24 * 60 - state.minute + 8 * 60)
        process_due_events(state)
    return state, grades


class ConsequenceTests(unittest.TestCase):
    def test_risk_can_create_real_failure_and_followup(self):
        found = None
        for seed in range(1, 80):
            state = initial_state(seed)
            state.procedure = 0
            state.evidence_pressure = 80
            person = state.detainees["P-HGQ"]
            person.trust, person.fear, person.resentment = 0, 100, 100
            order = next(item for item in state.work_orders.values() if item.kind == "discipline")
            order.current_step = 4
            choice = next(item for item in choices_for(state, order) if item.id.endswith("fabricate"))
            result = apply_choice(state, order.id, choice.id)
            if result.grade in {"暂时失败", "严重失败"}:
                found = (order, result)
                break
        self.assertIsNotNone(found)
        order, result = found
        self.assertEqual("pending", order.steps[4].state)
        self.assertTrue(result.new_orders)

    def test_creative_mode_ignores_resource_gates_but_marks_save(self):
        state = initial_state(4)
        state.creative_mode = True
        state.cheats_used = True
        state.legal_funds = 0
        state.staff_available = 0
        order = next(item for item in state.work_orders.values() if item.kind == "intake")
        result = apply_choice(state, order.id, choices_for(state, order)[0].id)
        self.assertNotEqual("被迫中止", result.grade)
        self.assertEqual(0, state.legal_funds)
        self.assertTrue(state.cheats_used)

    def test_three_fixed_seed_thirty_day_styles_diverge(self):
        caring, caring_grades = run_days("care", 101)
        strict, strict_grades = run_days("strict", 202)
        corrupt, corrupt_grades = run_days("corrupt", 303)
        self.assertGreater(caring.route_scores["照顾"] + caring.route_scores["程序"],
                           caring.route_scores["腐败"] + caring.route_scores["黑暗"])
        self.assertGreater(strict.route_scores["铁腕"], caring.route_scores["铁腕"])
        self.assertGreater(corrupt.secret_funds, 0)
        self.assertGreater(corrupt.corruption_heat, 0)
        self.assertGreater(corrupt.staff_knowledge, 0)
        self.assertTrue(caring_grades | strict_grades | corrupt_grades)


if __name__ == "__main__":
    unittest.main()
