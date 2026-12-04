from __future__ import annotations

import importlib.util
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "main.py"


def load_entry():
    sys.modules.pop("warden_intake_presentation", None)
    spec = importlib.util.spec_from_file_location("warden_intake_presentation", ENTRY)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法载入正式入口 main.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class IntakePresentationTests(unittest.TestCase):
    def setUp(self):
        self.module = load_entry()
        self.state = self.module.initial_state("测试看守所", "测试所长", "2")
        self.person = next(
            person for person in self.state.detainees if person.stage is self.module.Stage.INTAKE
        )

    def test_new_intake_workflow_starts_with_both_scenes_unseen(self):
        self.person.intake_workflow = {}
        work = self.module.ensure_intake_workflow(self.state, self.person)

        self.assertFalse(work["arrival_scene_seen"])
        self.assertFalse(work["admission_scene_seen"])

    def test_started_legacy_workflow_does_not_receive_late_arrival_replay(self):
        self.person.intake_workflow = {
            "status": "办理中",
            "phase": 1,
            "documents_viewed": ["羁押凭证与移送清单"],
        }

        work = self.module.ensure_intake_workflow(self.state, self.person)

        self.assertTrue(work["arrival_scene_seen"])
        self.assertFalse(work["admission_scene_seen"])

    def test_arrival_scene_is_dynamic_and_only_plays_once(self):
        work = self.module.ensure_intake_workflow(self.state, self.person)
        with patch.object(self.module, "play_tui_sequence") as play:
            first = self.module.play_intake_arrival_scene(self.state, self.person, work)
            second = self.module.play_intake_arrival_scene(self.state, self.person, work)

        self.assertTrue(first)
        self.assertFalse(second)
        play.assert_called_once()
        beats = play.call_args.args[1]
        self.assertEqual(4, len(beats))
        rendered = "\n".join(line for beat in beats for line in beat.lines)
        self.assertIn(self.person.uid, rendered)
        self.assertIn(self.person.name, rendered)
        self.assertIn(work["property_item"], rendered)
        self.assertTrue(any("押送到所" in item for item in self.person.history))

    def test_admission_scene_requires_housing_and_only_plays_once(self):
        work = self.module.ensure_intake_workflow(self.state, self.person)
        with patch.object(self.module, "play_tui_sequence") as play:
            self.assertFalse(self.module.play_intake_admission_scene(self.state, self.person, work))
            self.person.intake_tasks["housing"] = True
            self.person.cell = "A01 重点监室"
            self.person.stage = self.module.Stage.APPEAL
            self.assertTrue(self.module.play_intake_admission_scene(self.state, self.person, work))
            self.assertFalse(self.module.play_intake_admission_scene(self.state, self.person, work))

        play.assert_called_once()
        beats = play.call_args.args[1]
        self.assertEqual(4, len(beats))
        rendered = "\n".join(
            text for beat in beats for text in (beat.title, *beat.lines)
        )
        self.assertIn(self.person.cell, rendered)

    def test_workflow_plays_arrival_before_first_identity_step(self):
        order: list[str] = []
        with (
            patch.object(
                self.module,
                "play_intake_arrival_scene",
                side_effect=lambda *_: order.append("arrival"),
            ),
            patch.object(
                self.module,
                "intake_identity_phase",
                side_effect=lambda *_: order.append("identity"),
            ),
            patch.object(self.module, "intake_body_phase") as body,
            patch.object(self.module, "intake_housing_phase") as housing,
            patch.object(self.module, "play_intake_admission_scene") as admission,
        ):
            self.module.run_intake_workflow(self.state, self.person)

        self.assertEqual(["arrival", "identity"], order)
        body.assert_not_called()
        housing.assert_not_called()
        admission.assert_not_called()

    def test_fast_renderer_expands_all_beats_without_waiting(self):
        beats = [
            self.module.PresentationBeat("08:00", "门岗", "车辆到达", ("第一幕",)),
            self.module.PresentationBeat("08:02", "门禁", "人员进入", ("第二幕",)),
        ]
        with (
            patch.dict(os.environ, {"NO_ANIMATION": "1"}),
            patch.object(self.module, "clear"),
            patch.object(self.module, "banner") as banner,
            patch.object(self.module, "panel") as panel,
            patch.object(
                self.module,
                "wait_presentation_beat",
                side_effect=AssertionError("快速模式不应等待"),
            ),
        ):
            self.module.play_tui_sequence("收押演出", beats)

        banner.assert_called_once()
        self.assertEqual(2, panel.call_count)

    def test_console_preview_is_read_only_and_does_not_mark_cheats(self):
        before = self.state.to_dict()
        commands = iter([f"scene preview intake {self.person.uid}", "exit"])
        with (
            patch("builtins.input", side_effect=lambda *_: next(commands)),
            patch.object(self.module, "clear"),
            patch.object(self.module, "banner"),
            patch.object(self.module, "panel"),
            patch.object(self.module, "pause"),
            patch.object(self.module, "play_tui_sequence") as play,
        ):
            self.module.admin_console(self.state)

        self.assertEqual(before, self.state.to_dict())
        self.assertFalse(self.state.cheats_used)
        play.assert_called_once()


if __name__ == "__main__":
    unittest.main()
