from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "main.py"


def load_entry():
    sys.modules.pop("warden_incremental", None)
    spec = importlib.util.spec_from_file_location("warden_incremental", ENTRY)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法载入正式入口 main.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class IncrementalFeatureTests(unittest.TestCase):
    def setUp(self):
        self.module = load_entry()
        self.state = self.module.initial_state("测试看守所", "测试所长", "2")
        self.people = list(self.state.in_custody_detainees)
        self.person = self.people[0]

    def test_people_have_voice_memory_and_last_words(self):
        self.assertIn(self.person.temperament, self.module.TEMPERAMENTS)
        self.assertTrue(self.person.speech_style)
        self.assertTrue(self.person.last_words)
        line = self.module.person_reaction(self.person, "medical")
        self.assertIn(self.person.name, line)
        self.assertTrue(self.person.memories)

    def test_new_intake_person_does_not_start_with_fake_99_day_hygiene_alert(self):
        intake = next(person for person in self.state.detainees if person.stage is self.module.Stage.INTAKE)
        self.assertEqual(0, intake.bath_age)
        self.assertEqual(0, intake.shave_age)
        self.assertEqual(0, intake.haircut_age)
        self.assertFalse(any(intake.name in item and "99 日" in item for item in self.module.alerts(self.state)))

    def test_v32_save_migration_creates_backup_and_separate_v33_copy(self):
        legacy_payload = self.state.to_dict()
        legacy_payload["version"] = "3.2.0"
        for key in [
            "pending_tasks", "labor_order", "labor_orders_completed", "secret_funds",
            "corruption_heat", "staff_loyalty", "staff_knowledge",
        ]:
            legacy_payload.pop(key, None)
        for person in legacy_payload["detainees"]:
            for key in ["temperament", "speech_style", "current_emotion", "memories", "last_words"]:
                person.pop(key, None)
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / self.module.LEGACY_SAVE_FILENAME
            source.write_text(json.dumps(legacy_payload, ensure_ascii=False), encoding="utf-8")
            original = source.read_bytes()
            migrated = self.module.migrate_legacy_save(source)
            self.assertIsNotNone(migrated)
            self.assertEqual(original, source.read_bytes())
            self.assertTrue((root / self.module.SAVE_FILENAME).exists())
            backups = list(root.glob("死刑犯看守所存档.v3.2-backup-*.json"))
            self.assertEqual(1, len(backups))
            self.assertEqual(original, backups[0].read_bytes())

    def test_agent_mode_plays_without_screen_reading_and_uses_stable_ids(self):
        commands = "\n".join([
            json.dumps({"option_id": "new.standard", "seed": 77}, ensure_ascii=False),
            json.dumps({"option_id": "people.list"}, ensure_ascii=False),
            json.dumps({"option_id": "batch.preview.bath"}, ensure_ascii=False),
            json.dumps({"option_id": "quit"}, ensure_ascii=False),
        ]) + "\n"
        output = io.StringIO()
        with (
            patch.object(self.module.sys, "stdin", io.StringIO(commands)),
            patch.object(self.module.sys, "stdout", output),
        ):
            self.module.run_agent_mode()
        pages = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(["title", "workbench", "people", "batch_preview", "quit"], [item["page"] for item in pages])
        self.assertTrue(all("id" in option for option in pages[1]["options"]))
        self.assertIn("known_cost", pages[3]["duty"])

    def test_person_file_visibly_shows_voice_emotion_and_memory(self):
        self.person.memories.append("曾被承诺安排一次复诊")
        captured = []
        with (
            patch.object(self.module, "clear", lambda: None),
            patch.object(self.module, "banner", lambda *args, **kwargs: None),
            patch.object(self.module, "panel", lambda title, lines, *args, **kwargs: captured.append((title, list(lines)))),
            patch.object(self.module, "ask", lambda *args, **kwargs: ""),
        ):
            self.module.show_person(self.state, self.person)
        person_panels = [lines for title, lines in captured if title == "人物状态"]
        self.assertEqual(1, len(person_panels))
        joined = " ".join(person_panels[0])
        self.assertIn(self.person.temperament, joined)
        self.assertIn("曾被承诺安排一次复诊", joined)

    def test_action_delta_lines_show_old_delta_and_new_values(self):
        before = self.module.action_snapshot(self.state, self.person)
        self.state.funds -= 120
        self.person.health += 4
        lines = self.module.action_delta_lines(before, self.state, self.person)
        self.assertTrue(any("经费" in line and "-120" in line for line in lines))
        self.assertTrue(any("健康" in line and "+4" in line for line in lines))

    def test_successful_intake_feedback_auto_continues_without_enter(self):
        rendered = []
        with (
            patch.object(self.module, "panel", lambda title, lines, *args, **kwargs: rendered.append((title, list(lines)))),
            patch.object(self.module, "pause", side_effect=AssertionError("成功反馈不应要求按回车")),
            patch.object(self.module.time, "sleep", lambda seconds: None),
            patch.object(self.module, "print", create=True),
        ):
            self.module.intake_feedback(self.state, self.person, "身份核验已经完成。")
        self.assertEqual("即时反馈", rendered[0][0])
        self.assertTrue(any("身份核验已经完成" in line for line in rendered[0][1]))

    def test_blocked_intake_feedback_still_waits_for_acknowledgement(self):
        pauses = []
        with (
            patch.object(self.module, "panel", lambda *args, **kwargs: None),
            patch.object(self.module, "pause", lambda *args, **kwargs: pauses.append(True)),
        ):
            self.module.intake_feedback(
                self.state,
                self.person,
                "库存不足。",
                tone=self.module.Ink.YELLOW,
                wait_for_input=True,
            )
        self.assertEqual([True], pauses)

    def test_batch_preview_uses_parallel_capacity_and_lists_exclusions(self):
        for index, person in enumerate(self.people):
            person.bath_age = 5 if index < max(1, len(self.people) - 1) else 1
        preview = self.module.batch_preview(self.state, "bath")
        self.assertGreaterEqual(len(preview["eligible"]), 1)
        self.assertGreaterEqual(len(preview["excluded"]), 1)
        self.assertLess(preview["minutes"], len(preview["eligible"]) * 35 + 1)
        self.assertGreater(preview["cost"], 0)

    def test_full_batch_updates_all_eligible_people_without_reselection(self):
        for person in self.people:
            person.bath_age = 5
        preview = self.module.batch_preview(self.state, "bath")
        with (
            patch.object(self.module, "play_progress", lambda *args, **kwargs: None),
            patch.object(self.module, "pause", lambda *args, **kwargs: None),
        ):
            result = self.module.execute_batch_duty(self.state, preview, "full")
        self.assertIn(result["grade"], {"成功", "有代价的成功", "产生例外"})
        self.assertTrue(all(person.bath_age == 0 for person in self.people))
        self.assertTrue(all(any("批量洗浴" in item for item in person.history) for person in self.people))

    def test_deferred_batch_creates_followup_instead_of_fake_completion(self):
        for person in self.people:
            person.haircut_age = 40
        preview = self.module.batch_preview(self.state, "grooming")
        result = self.module.execute_batch_duty(self.state, preview, "defer")
        self.assertEqual("部分完成", result["grade"])
        self.assertTrue(self.state.pending_tasks)
        self.assertTrue(all(person.haircut_age == 40 for person in self.people))
        self.assertTrue(any("待补办" in item for item in self.module.alerts(self.state)))

    def test_daily_menu_uses_enter_to_return_and_opens_batch_duties(self):
        calls = []
        commands = iter(["2", ""])
        with (
            patch.object(self.module, "clear", lambda: None),
            patch.object(self.module, "banner", lambda *args, **kwargs: None),
            patch.object(self.module, "panel", lambda *args, **kwargs: None),
            patch.object(self.module, "ask", lambda *args, **kwargs: next(commands)),
            patch.object(self.module, "action_batch_duties", lambda state: calls.append(state)),
        ):
            self.module.action_daily_life(self.state)
        self.assertEqual([self.state], calls)

    def test_primary_business_submenus_all_use_enter_to_return(self):
        functions = [
            self.module.action_legal,
            self.module.action_security,
            self.module.action_execution,
            self.module.action_postmortem,
            self.module.action_force,
        ]
        blocked = [
            "action_interrogation", "action_rights", "action_facility_security",
            "action_restraints", "action_discipline", "conduct_coercion",
            "action_execution_preparation", "action_execution_day",
            "action_mortuary", "action_aftercare",
        ]
        for function in functions:
            with self.subTest(function=function.__name__):
                with patch.object(self.module, "clear", lambda: None), patch.object(
                    self.module, "banner", lambda *args, **kwargs: None
                ), patch.object(
                    self.module, "panel", lambda *args, **kwargs: None
                ), patch.object(
                    self.module, "ask", lambda *args, **kwargs: ""
                ):
                    patches = [
                        patch.object(
                            self.module,
                            name,
                            side_effect=AssertionError("回车应直接返回，不应打开子业务"),
                        )
                        for name in blocked
                        if hasattr(self.module, name)
                    ]
                    for active in patches:
                        active.start()
                    try:
                        function(self.state)
                    finally:
                        for active in reversed(patches):
                            active.stop()

    def test_medical_complete_quick_and_defer_have_different_costs(self):
        cases = {
            "full": (["1", "1", ""], 100, 35),
            "quick": (["1", "2", ""], 55, 15),
            "defer": (["1", "3", ""], 0, 0),
        }
        outcomes = {}
        for name, (answers, expected_cost, expected_minutes) in cases.items():
            module = load_entry()
            state = module.initial_state("测试看守所", "测试所长", "2")
            person = next(item for item in state.detainees if item.in_custody)
            person.health = 60
            start_funds = state.funds
            start_time = state.clock_minutes
            start_trust = person.trust
            commands = iter(answers)
            with (
                patch.object(module, "clear", lambda: None),
                patch.object(module, "banner", lambda *args, **kwargs: None),
                patch.object(module, "panel", lambda *args, **kwargs: None),
                patch.object(module, "pause", lambda *args, **kwargs: None),
                patch.object(module, "play_progress", lambda *args, **kwargs: None),
                patch.object(module, "ask", lambda *args, **kwargs: next(commands)),
            ):
                module.action_medical(state, person)
            self.assertEqual(expected_cost, start_funds - state.funds, name)
            self.assertEqual(expected_minutes, state.clock_minutes - start_time, name)
            outcomes[name] = (person.health, person.trust - start_trust, list(state.pending_tasks))
        self.assertGreater(outcomes["full"][0], outcomes["quick"][0])
        self.assertTrue(outcomes["defer"][2])
        self.assertLess(outcomes["defer"][1], 0)

    def test_confinement_gains_control_but_creates_person_and_review_costs(self):
        person = self.person
        person.violation_pending = "拒不服从点名并推搡同监人员"
        person.violation_severity = 3
        person.violation_evidence = 80
        person.discipline_reviewed = True
        before_fear = person.fear
        before_resentment = person.resentment
        before_mental = person.mental
        commands = iter(["2", "4", "5", ""])
        with (
            patch.object(self.module, "clear", lambda: None),
            patch.object(self.module, "banner", lambda *args, **kwargs: None),
            patch.object(self.module, "panel", lambda *args, **kwargs: None),
            patch.object(self.module, "pause", lambda *args, **kwargs: None),
            patch.object(self.module, "play_progress", lambda *args, **kwargs: None),
            patch.object(self.module, "ask", lambda *args, **kwargs: next(commands)),
        ):
            self.module.action_discipline(self.state, person)
        self.assertEqual(5, person.confinement_days)
        self.assertGreater(person.fear, before_fear)
        self.assertGreater(person.resentment, before_resentment)
        self.assertLess(person.mental, before_mental)
        self.assertTrue(any(person.name in task and "禁闭" in task for task in self.state.pending_tasks))

    def test_execution_preparation_keeps_person_and_shows_last_words(self):
        person = self.person
        person.stage = self.module.Stage.APPROVED
        person.event_due = 2
        person.exec_tasks = {key: False for key in self.module.EXEC_TASK_LABELS}
        commands = iter(["1", "6", "1", ""])
        panels = []
        with (
            patch.object(self.module, "clear", lambda: None),
            patch.object(self.module, "banner", lambda *args, **kwargs: None),
            patch.object(self.module, "panel", lambda title, lines, *args, **kwargs: panels.append((title, list(lines)))),
            patch.object(self.module, "pause", lambda *args, **kwargs: None),
            patch.object(self.module, "play_progress", lambda *args, **kwargs: None),
            patch.object(self.module, "ask", lambda *args, **kwargs: next(commands)),
            patch.object(
                self.module,
                "select_detainee",
                side_effect=AssertionError("连续工单不应重新选择人员"),
            ),
        ):
            self.module.action_execution_preparation(self.state, person)
        self.assertTrue(person.exec_tasks["order"])
        self.assertTrue(person.exec_tasks["letters"])
        self.assertTrue(any(person.last_words in " ".join(lines) for _, lines in panels))

    def test_labor_order_is_multistep_and_dark_profit_has_long_term_cost(self):
        commands = iter(["1", "1", "3", "2", "3", "2", "4", "5", "3", "6", "3", ""])
        with (
            patch.object(self.module, "clear", lambda: None),
            patch.object(self.module, "banner", lambda *args, **kwargs: None),
            patch.object(self.module, "panel", lambda *args, **kwargs: None),
            patch.object(self.module, "pause", lambda *args, **kwargs: None),
            patch.object(self.module, "play_progress", lambda *args, **kwargs: None),
            patch.object(self.module, "ask", lambda *args, **kwargs: next(commands)),
        ):
            self.module.action_labor(self.state)
        self.assertEqual({}, self.state.labor_order)
        self.assertEqual(1, self.state.labor_orders_completed)
        self.assertGreater(self.state.secret_funds, 0)
        self.assertGreater(self.state.corruption_heat, 0)
        self.assertGreater(self.state.evidence_pressure, 0)
        self.assertGreater(self.state.staff_knowledge, 0)

    def test_corruption_risk_feeds_investigation_chain_not_instant_game_over(self):
        self.state.evidence_pressure = 0
        self.state.blackmail_pressure = 0
        self.state.exposure = 0
        self.state.corruption_heat = 80
        self.state.staff_knowledge = 4
        self.state.staff_loyalty = 25
        risk = self.module.investigation_risk(self.state)
        self.assertGreaterEqual(risk, 45)
        self.module.check_game_over(self.state)
        self.assertEqual("", self.state.game_over_reason)

    def test_full_coercion_catalog_is_restored_without_reference_style_labels(self):
        self.assertEqual(18, len(self.module.COERCION_METHODS))
        names = {item["name"] for item in self.module.COERCION_METHODS}
        for restored in ["轮番疲劳审讯", "冷水刺激与水牢", "老虎凳式体位折磨", "电击", "模拟处决与死亡威胁"]:
            self.assertIn(restored, names)
        self.assertNotIn("抗战剧", repr(self.module.COERCION_METHODS))
        self.assertTrue(all(item.get("summary") for item in self.module.COERCION_METHODS))
        self.assertTrue(all(1 <= self.module.coercion_level(item) <= 4 for item in self.module.COERCION_METHODS))

    def test_coercion_detail_and_result_show_level_known_cost_and_person_reaction(self):
        person = self.person
        person.temperament = "强硬"
        panels = []
        commands = iter(["3", "10"])
        with (
            patch.object(self.module, "clear", lambda: None),
            patch.object(self.module, "banner", lambda *args, **kwargs: None),
            patch.object(
                self.module,
                "panel",
                lambda title, lines, *args, **kwargs: panels.append((title, list(lines))),
            ),
            patch.object(self.module, "pause", lambda *args, **kwargs: None),
            patch.object(self.module, "play_progress", lambda *args, **kwargs: None),
            patch.object(self.module, "ask", lambda *args, **kwargs: next(commands)),
            patch.object(self.module, "confirm", lambda *args, **kwargs: True),
            patch.object(self.module, "select_detainee", lambda *args, **kwargs: person),
            patch.object(self.state, "randint", lambda low, high: 0),
            patch.object(self.state, "chance", lambda probability: False),
        ):
            self.module.conduct_coercion(self.state)
        detail = " ".join(
            " ".join(lines) for title, lines in panels if title == "处刑项目详情"
        )
        reaction = " ".join(
            " ".join(lines) for title, lines in panels if title == "人物反应"
        )
        self.assertIn("老虎凳式体位折磨", detail)
        self.assertIn("严重等级", detail)
        self.assertIn("已知影响", detail)
        self.assertIn(person.name, reaction)
        self.assertIn("老虎凳式体位折磨", reaction)
        self.assertTrue(any("老虎凳式体位折磨" in item for item in person.memories))

    def test_interrogation_steps_leave_dialogue_memory_and_stay_on_person(self):
        person = self.person
        commands = iter(["1", "2", "6", ""])
        with (
            patch.object(self.module, "clear", lambda: None),
            patch.object(self.module, "banner", lambda *args, **kwargs: None),
            patch.object(self.module, "panel", lambda *args, **kwargs: None),
            patch.object(self.module, "pause", lambda *args, **kwargs: None),
            patch.object(self.module, "play_progress", lambda *args, **kwargs: None),
            patch.object(self.module, "ask", lambda *args, **kwargs: next(commands)),
            patch.object(self.state, "chance", lambda probability: False),
            patch.object(
                self.module,
                "select_detainee",
                side_effect=AssertionError("提审工单不应重新选择人员"),
            ),
        ):
            self.module.action_interrogation(self.state, person)
        self.assertEqual(0, person.interrogation_step)
        self.assertEqual("无待办提讯", person.interrogation_status)
        self.assertTrue(any("interrogation" in item for item in person.memories))
        self.assertTrue(any("提审管理" in item for item in person.history))


if __name__ == "__main__":
    unittest.main()
