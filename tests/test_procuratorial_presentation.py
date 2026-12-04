from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "main.py"


def load_entry():
    sys.modules.pop("warden_procuratorial_presentation", None)
    spec = importlib.util.spec_from_file_location("warden_procuratorial_presentation", ENTRY)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法载入正式入口 main.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class ProcuratorialPresentationTests(unittest.TestCase):
    def setUp(self):
        self.module = load_entry()
        self.state = self.module.initial_state("测试看守所", "测试所长", "2")
        self.state.investigation_reason = "匿名材料指向伤情与秘密账异常"

    def test_each_review_stage_has_four_dynamic_beats_without_mutating_state(self):
        self.state.coercion_deaths = 1
        before = self.state.to_dict()

        for stage in range(1, 5):
            with self.subTest(stage=stage):
                beats = self.module.procuratorial_review_beats(self.state, stage)
                self.assertEqual(4, len(beats))
                rendered = "\n".join(
                    text for beat in beats for text in (beat.source, beat.title, *beat.lines)
                )
                self.assertIn("检察", rendered)
                self.assertIn(f"第{stage}阶段", rendered)
                self.assertIn("强制处置死亡", rendered)

        self.assertEqual(before, self.state.to_dict())

    def test_review_entry_plays_once_until_stage_changes(self):
        with patch.object(self.module, "play_tui_sequence") as play:
            self.assertTrue(self.module.play_procuratorial_review_scene(self.state, 2))
            self.assertFalse(self.module.play_procuratorial_review_scene(self.state, 2))
            self.assertTrue(self.module.play_procuratorial_review_scene(self.state, 3))

        self.assertEqual(2, play.call_count)
        self.assertEqual(3, self.state.investigation_scene_stage)
        self.assertTrue(any("检察机关第3阶段" in item for item in self.state.logs))

    def test_investigation_response_wraps_existing_choice_with_scenes(self):
        self.state.investigation_stage = 1
        order: list[str] = []

        def choose(*_args, **_kwargs):
            order.append("choice")
            return "1"

        with (
            patch.object(
                self.module,
                "play_procuratorial_review_scene",
                side_effect=lambda *_: order.append("entry"),
            ),
            patch.object(self.module, "clear"),
            patch.object(self.module, "banner"),
            patch.object(self.module, "panel"),
            patch.object(self.module, "ask", side_effect=choose),
            patch.object(
                self.module,
                "play_procuratorial_result_scene",
                side_effect=lambda *_: order.append("result"),
            ) as result_scene,
            patch.object(self.module, "pause", side_effect=AssertionError("阶段演出不应额外等待回车")),
        ):
            self.module.investigation_response(self.state)

        self.assertEqual(["entry", "choice", "result"], order)
        self.assertEqual(1, result_scene.call_args.args[1])
        self.assertEqual("1", result_scene.call_args.args[2])
        self.assertLess(self.state.evidence_pressure, 1)

    def test_terminal_result_has_full_downfall_sequence(self):
        self.state.game_over_reason = "调查组取得完整证据链；你被当场停职并随后逮捕。"

        beats = self.module.procuratorial_result_beats(
            self.state,
            4,
            "3",
            self.state.game_over_reason,
        )

        self.assertEqual(4, len(beats))
        rendered = "\n".join(
            text for beat in beats for text in (beat.source, beat.title, *beat.lines)
        )
        self.assertIn("权限与材料被接管", rendered)
        self.assertIn("身份发生不可逆变化", rendered)
        self.assertIn(self.state.game_over_reason, rendered)

    def test_update_investigation_plays_notice_when_review_opens(self):
        self.state.investigation_stage = 0
        self.state.evidence_pressure = 100

        with (
            patch.object(self.state, "chance", return_value=True),
            patch.object(self.module, "play_procuratorial_review_scene") as scene,
        ):
            self.module.update_investigation(self.state)

        self.assertEqual(1, self.state.investigation_stage)
        scene.assert_called_once_with(self.state, 1)

    def test_final_automatic_escalation_plays_terminal_scene(self):
        self.state.investigation_stage = 4
        self.state.investigation_days = 2
        terminal_reason = "知情下属集体倒向调查组，你被正式逮捕。"

        with (
            patch.object(self.module, "investigation_risk", return_value=100),
            patch.object(self.module, "investigation_response"),
            patch.object(self.state, "choice", return_value=terminal_reason),
            patch.object(self.module, "play_procuratorial_result_scene") as scene,
        ):
            self.module.update_investigation(self.state)

        self.assertEqual(terminal_reason, self.state.game_over_reason)
        scene.assert_called_once_with(self.state, 4, "final", terminal_reason)

    def test_console_review_preview_is_read_only(self):
        before = self.state.to_dict()
        commands = iter(["scene preview review 3", "exit"])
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
        self.assertEqual(4, len(play.call_args.args[1]))

    def test_old_save_defaults_review_scene_marker_to_zero(self):
        data = self.state.to_dict()
        data.pop("investigation_scene_stage")

        restored = self.module.GameState.from_dict(data)

        self.assertEqual(0, restored.investigation_scene_stage)


if __name__ == "__main__":
    unittest.main()
