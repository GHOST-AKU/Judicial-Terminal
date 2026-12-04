from __future__ import annotations

import builtins
import importlib.util
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "main.py"


def load_entry():
    sys.modules.pop("warden_game_entry", None)
    spec = importlib.util.spec_from_file_location("warden_game_entry", ENTRY)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法载入正式入口 main.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class V32BaselineTests(unittest.TestCase):
    def test_formal_entry_keeps_original_application_shell(self):
        module = load_entry()
        self.assertTrue(callable(getattr(module, "title_screen", None)))
        self.assertTrue(callable(getattr(module, "new_game_setup", None)))
        self.assertTrue(callable(getattr(module, "main_menu", None)))

    def test_title_screen_starts_new_game_through_original_setup(self):
        module = load_entry()
        sentinel = object()
        commands = iter(["1", "0"])
        opened = []

        with (
            patch.object(module, "enable_terminal", lambda: None),
            patch.object(module, "clear", lambda: None),
            patch.object(module, "banner", lambda *args, **kwargs: None),
            patch.object(module, "panel", lambda *args, **kwargs: None),
            patch.object(module, "ask", lambda *args, **kwargs: next(commands)),
            patch.object(module, "new_game_setup", lambda: sentinel),
            patch.object(module, "main_menu", lambda state: opened.append(state)),
        ):
            module.title_screen()

        self.assertEqual([sentinel], opened)

    def test_new_game_setup_keeps_mode_difficulty_and_identity_steps(self):
        module = load_entry()
        answers = iter(["1", "2"])
        text_inputs = iter(["东河重刑看守所", "测试所长"])

        with (
            patch.object(module, "clear", lambda: None),
            patch.object(module, "banner", lambda *args, **kwargs: None),
            patch.object(module, "panel", lambda *args, **kwargs: None),
            patch.object(module, "pause", lambda *args, **kwargs: None),
            patch.object(module, "save_game", lambda *args, **kwargs: None),
            patch.object(module, "ask", lambda *args, **kwargs: next(answers)),
            patch.object(builtins, "input", lambda *args, **kwargs: next(text_inputs)),
        ):
            state = module.new_game_setup()

        self.assertEqual("标准值班", state.mode)
        self.assertEqual("常态值守", state.difficulty)
        self.assertEqual("东河重刑看守所", state.facility_name)
        self.assertEqual("测试所长", state.warden_name)


if __name__ == "__main__":
    unittest.main()
