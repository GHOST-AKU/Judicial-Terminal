from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from warden.advanced_content import ADVANCED_WORKFLOW_STEPS
from warden.advanced_engine import (advance_day, create_investigation,
                                    create_remains_order, ending_report,
                                    ensure_advanced_state)
from warden.app import AgentSession
from warden.content import choices_for, create_order, initial_state
from warden.engine import apply_choice
from warden.save import load_or_create, state_to_dict
from warden.tui import display_width


def choice_with_suffix(state, order, suffix):
    choices = choices_for(state, order)
    return next((item for item in choices if item.id.endswith(suffix)), choices[0])


def drive_order(state, order, selector, limit=120):
    attempts = 0
    while not order.complete and attempts < limit:
        if order.status == "suspended":
            order.status = "open"
        choice = selector(state, order)
        apply_choice(state, order.id, choice.id)
        attempts += 1
    if not order.complete:
        raise AssertionError(f"工单未在{limit}次内完成：{order.kind} {order.progress}")


def stable_state(seed=3501):
    state = initial_state(seed)
    state.creative_mode = True
    state.procedure = 100
    state.facility_condition = 100
    state.evidence_pressure = 0
    for staff in state.staff.values():
        staff.skill = 100
        staff.morale = 100
    for person in state.detainees.values():
        person.trust = 90
        person.fear = 5
        person.resentment = 0
    return state


class FullPlanChoiceAuditTests(unittest.TestCase):
    def test_every_advanced_step_has_short_distinct_tradeoffs(self):
        state = stable_state()
        for kind, steps in ADVANCED_WORKFLOW_STEPS.items():
            subject_ids = [] if kind in {"corruption", "investigation"} else ["P-HGQ"]
            order = create_order(state, kind, subject_ids, f"审计{kind}")
            if kind == "corruption":
                order.context["actor_id"] = "A-SUP"
            if kind == "investigation":
                investigation_order_id = create_investigation(state, "选择审计")
                order = state.work_orders[investigation_order_id]
            for index, (step_id, _) in enumerate(steps):
                order.current_step = index
                options = choices_for(state, order)
                self.assertGreaterEqual(len(options), 2, f"{kind}.{step_id}")
                self.assertLessEqual(len(options), 4, f"{kind}.{step_id}")
                self.assertEqual(len(options), len({item.id for item in options}))
                self.assertEqual(len(options), len({item.label for item in options}))
                self.assertTrue(all(display_width(item.label) <= 12 for item in options))
                self.assertTrue(all(item.known and item.schema_version == "3.5.1" for item in options))
                self.assertTrue(all(item.minutes or item.cost or item.staff or item.risk for item in options))
                self.assertFalse(any("正确选择" in item.label or "邪恶选择" in item.label for item in options))
                signatures = {(item.minutes, item.cost, item.staff, item.risk,
                               tuple((effect.target, effect.amount, effect.subject) for effect in item.effects),
                               tuple(sorted(item.route_tags.items()))) for item in options}
                self.assertEqual(len(options), len(signatures), f"选项后果重复：{kind}.{step_id}")
            if kind == "corruption":
                order.current_step = next(index for index, item in enumerate(order.steps) if item.id == "distribution")
                order.context["accepted"] = True
                self.assertLessEqual(len(choices_for(state, order)), 4)

    def test_no_meaningful_choice_is_free_all_positive(self):
        state = stable_state()
        for kind in ADVANCED_WORKFLOW_STEPS:
            order = create_order(state, kind, [] if kind in {"corruption", "investigation"} else ["P-HGQ"])
            if kind == "investigation":
                order_id = create_investigation(state, "免费选项审计")
                order = state.work_orders[order_id]
            for index in range(len(order.steps)):
                order.current_step = index
                for option in choices_for(state, order):
                    all_positive = option.effects and all(effect.amount >= 0 for effect in option.effects)
                    free = option.minutes == option.cost == option.staff == option.risk == 0
                    self.assertFalse(all_positive and free, option.id)


class FullPlanWorkflowTests(unittest.TestCase):
    def test_casework_restraint_and_interrogation_have_persistent_consequences(self):
        state = stable_state(401)
        person = state.detainees["P-HGQ"]

        casework = create_order(state, "casework", [person.id], "诉讼验收")
        drive_order(state, casework, lambda s, o: choice_with_suffix(s, o, "correct") if o.steps[o.current_step].id == "decision" else choice_with_suffix(s, o, "full"))
        self.assertEqual("补正中", state.case_records[person.id].status)
        self.assertEqual("已正常会见", person.lawyer_status)
        self.assertEqual("已安排联系", person.family_status)

        restraint = create_order(state, "restraint", [person.id], "戒具验收")
        drive_order(state, restraint, lambda s, o: choice_with_suffix(s, o, "remove") if o.steps[o.current_step].id == "review" else choice_with_suffix(s, o, "full"))
        self.assertEqual("无", person.restraint)
        self.assertTrue(person.restraint_logs)

        interrogation = create_order(state, "interrogation", [person.id], "秘密审讯验收")
        interrogation.secrecy = "秘密"
        reliability_before = person.confession_reliability
        drive_order(state, interrogation, lambda s, o: choice_with_suffix(s, o, "coerce") if o.steps[o.current_step].id == "strategy" else choice_with_suffix(s, o, "full"))
        self.assertLess(person.confession_reliability, reliability_before)
        self.assertGreater(person.interrogation_count, 0)
        self.assertTrue(any(person.name in item for item in state.secrets))

    def test_corruption_network_has_profit_complicity_blackmail_and_evidence(self):
        state = stable_state(402)
        state.creative_mode = True
        order = create_order(state, "corruption", [], "供应商回扣")
        order.context["actor_id"] = "A-SUP"

        def corrupt_selector(s, o):
            step = o.steps[o.current_step].id
            suffix = {"terms": "intercept", "participants": "intercept", "records": "intercept",
                      "distribution": "keep", "protection": "intercept"}.get(step, "full")
            return choice_with_suffix(s, o, suffix)

        drive_order(state, order, corrupt_selector)
        self.assertGreater(state.secret_funds, 0)
        self.assertGreater(state.corruption_heat, 0)
        self.assertGreater(state.evidence_pressure, 0)
        self.assertTrue(any(item.complicity > 0 or item.blackmail > 0 for item in state.staff.values()))
        self.assertGreater(state.actors["A-SUP"].leverage, 0)

    def test_remains_dark_route_creates_records_family_feedback_and_investigation(self):
        state = stable_state(403)
        person = state.detainees["P-LSC"]
        person.alive = False
        person.stage = "待遗体交接"
        order_id = create_remains_order(state, person)
        order = state.work_orders[order_id]

        def remains_selector(s, o):
            step = o.steps[o.current_step].id
            suffix = {"autopsy": "alter", "property": "withhold", "family": "full",
                      "disposition": "extort"}.get(step, "full")
            return choice_with_suffix(s, o, suffix)

        drive_order(state, order, remains_selector)
        self.assertEqual("已结案", person.stage)
        self.assertEqual("存在差额", person.property_status)
        self.assertTrue(person.family_response)
        self.assertTrue(person.flags.get("cause_altered"))
        self.assertTrue(state.investigations)
        self.assertTrue(any(item.kind == "investigation" for item in state.work_orders.values()))

    def test_character_request_memory_promise_and_family_feedback(self):
        state = stable_state(404)
        person = state.detainees["P-YYG"]
        order = create_order(state, "story", [person.id], "人物故事验收")

        def story_selector(s, o):
            return choice_with_suffix(s, o, "help") if o.steps[o.current_step].id == "decision" else choice_with_suffix(s, o, "full")

        drive_order(state, order, story_selector)
        self.assertGreater(person.story_stage, 0)
        self.assertTrue(person.promises)
        self.assertTrue(all(person.promises.values()))
        self.assertIn("家属", person.family_response)
        self.assertTrue(person.memories)

    def test_investigation_is_playable_before_outcome_and_can_be_answered(self):
        state = stable_state(405)
        order_id = create_investigation(state, "匿名材料与账目差额")
        order = state.work_orders[order_id]
        investigation_id = order.context["investigation_id"]

        def investigation_selector(s, o):
            step = o.steps[o.current_step].id
            suffix = "cooperate" if step == "response" else "accept" if step == "outcome" else "full"
            return choice_with_suffix(s, o, suffix)

        drive_order(state, order, investigation_selector)
        self.assertIn(state.investigations[investigation_id].outcome, {"限期整改", "整改处分"})
        self.assertFalse(state.game_over)

    def test_execution_last_words_are_visible_and_withholding_creates_secret(self):
        state = stable_state(406)
        order = next(item for item in state.work_orders.values() if item.kind == "execution")
        order.current_step = next(index for index, item in enumerate(order.steps) if item.id == "last_words")
        full = choice_with_suffix(state, order, "full")
        result = apply_choice(state, order.id, full.id)
        self.assertTrue(any("遗言原文" in item for item in result.discoveries))

        second = create_order(state, "execution", ["P-HGQ"], "截留遗言验收")
        second.current_step = next(index for index, item in enumerate(second.steps) if item.id == "last_words")
        blocked = choice_with_suffix(state, second, "block")
        apply_choice(state, second.id, blocked.id)
        self.assertEqual("秘密", second.secrecy)
        self.assertIn("withheld_last_words", second.context)

    def test_private_pressure_support_is_non_exploitative_and_has_feedback(self):
        state = stable_state(407)
        person = state.detainees["P-YYG"]
        from warden.engine import quick_person_action
        before = person.desire_pressure
        result = quick_person_action(state, person.id, "boundary_counsel")
        self.assertLess(person.desire_pressure, before)
        self.assertTrue(result.dialogue and result.deltas and result.state_changes)
        self.assertIn("非露骨", person.intimate_boundary)


class FullPlanTimeEndingAndAgentTests(unittest.TestCase):
    def test_low_medical_values_do_not_cause_daily_instant_game_over(self):
        state = initial_state(501)
        self.assertFalse(hasattr(state, "action_points"))
        state.detainees["P-YYG"].health = 1
        state.detainees["P-YYG"].mental = 1
        result = advance_day(state)
        self.assertFalse(state.game_over)
        self.assertFalse(state.investigations)
        self.assertEqual("成功", result.grade)

    def test_inspection_is_periodic_and_creates_work_not_instant_punishment(self):
        state = initial_state(502)
        state.corruption_heat = 45
        state.staff_knowledge = 30
        while state.day < 7:
            advance_day(state)
        self.assertTrue(state.investigations)
        self.assertFalse(state.game_over)
        self.assertTrue(any(item.kind == "investigation" and item.status != "complete" for item in state.work_orders.values()))

    def test_long_behavior_unlocks_all_named_route_families(self):
        route_expectations = {
            "caregiver": ("照顾", 30), "bureaucrat": ("程序", 30),
            "iron": ("铁腕", 30), "corrupt": ("腐败", 30),
        }
        for ending_id, (route, score) in route_expectations.items():
            state = initial_state(510 + score)
            state.day = 30
            state.route_scores = {key: 0 for key in state.route_scores}
            state.route_scores[route] = score
            if ending_id == "corrupt":
                state.corruption_heat = 80
            self.assertIn(ending_id, {item["id"] for item in ending_report(state)})
        collapsed = initial_state(599)
        collapsed.game_over = True
        collapsed.ending_id = "arrested"
        self.assertIn("collapse", {item["id"] for item in ending_report(collapsed)})

    def test_agent_reaches_new_workflows_without_visual_input(self):
        with tempfile.TemporaryDirectory() as folder:
            state = initial_state(601)
            session = AgentSession(state, Path(folder) / "agent-v35.json")
            payload = session.payload()
            self.assertEqual("3.5", payload["version"])
            session.command("nav.network")
            self.assertEqual("network", session.payload()["screen_id"])
            session.command("open.actor.A-SUP")
            order_payload = session.payload()
            self.assertEqual("order", order_payload["screen_id"])
            self.assertEqual("corruption", order_payload["work_order"]["kind"])
            self.assertTrue(all("id" in option for option in order_payload["options"]))
            session.command("suspend")
            self.assertEqual("workbench", session.payload()["screen_id"])


class FullPlanMigrationTests(unittest.TestCase):
    def test_v33_gets_backup_and_independent_v35_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "old-v33.json"
            raw = state_to_dict(initial_state(701))
            raw["version"] = "3.3"
            for key in ("staff", "actors", "case_records", "investigations", "secrets", "story_flags", "endings_unlocked"):
                raw.pop(key, None)
            original = json.dumps(raw, ensure_ascii=False, indent=2)
            source.write_text(original, encoding="utf-8")
            state, active, backup = load_or_create(source, 701)
            self.assertEqual("3.5", state.version)
            self.assertNotEqual(source, active)
            self.assertTrue(active.name.endswith("-v3.5.json"))
            self.assertIsNotNone(backup)
            self.assertTrue(backup.exists())
            self.assertEqual(original, source.read_text(encoding="utf-8"))
            self.assertTrue(state.staff and state.actors and state.case_records)

    def test_reference_only_wording_is_absent_from_runtime_content(self):
        root = Path(__file__).resolve().parents[1] / "warden"
        runtime = "\n".join(path.read_text(encoding="utf-8") for path in root.glob("*.py"))
        self.assertNotIn("抗战剧式", runtime)
        self.assertNotIn("按0加回车", runtime)

    def test_failed_migration_writes_no_backup_or_partial_copy(self):
        from warden.save import SaveError
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "broken-v32.json"
            original = json.dumps({"version": "3.2", "detainees": []}, ensure_ascii=False)
            source.write_text(original, encoding="utf-8")
            with self.assertRaises(SaveError):
                load_or_create(source, 702)
            self.assertEqual(original, source.read_text(encoding="utf-8"))
            self.assertEqual([source], list(Path(folder).iterdir()))


if __name__ == "__main__":
    unittest.main()
