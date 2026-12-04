from __future__ import annotations

import importlib.util
import sys
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "main.py"


def load_entry():
    sys.modules.pop("warden_person_actions", None)
    spec = importlib.util.spec_from_file_location("warden_person_actions", ENTRY)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法载入正式入口 main.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class PersonArchiveActionTests(unittest.TestCase):
    def setUp(self):
        self.module = load_entry()
        self.state = self.module.initial_state("测试看守所", "测试所长", "2")
        self.person = next(person for person in self.state.detainees if person.in_custody)

    def quiet_ui(self):
        return (
            patch.object(self.module, "clear", lambda: None),
            patch.object(self.module, "banner", lambda *args, **kwargs: None),
            patch.object(self.module, "panel", lambda *args, **kwargs: None),
            patch.object(self.module, "pause", lambda *args, **kwargs: None),
        )

    def test_person_archive_opens_business_with_same_selected_person(self):
        opened = []
        commands = iter(["1", ""])
        with ExitStack() as stack:
            for context in self.quiet_ui():
                stack.enter_context(context)
            stack.enter_context(patch.object(self.module, "ask", lambda *args, **kwargs: next(commands)))
            stack.enter_context(patch.object(
                self.module,
                "action_clothing",
                lambda state, person=None: opened.append((state, person)),
            ))
            self.module.show_person(self.state, self.person)

        self.assertEqual([(self.state, self.person)], opened)

    def test_person_bound_business_does_not_reselect_person(self):
        with ExitStack() as stack:
            for context in self.quiet_ui():
                stack.enter_context(context)
            stack.enter_context(patch.object(self.module, "ask", lambda *args, **kwargs: ""))
            stack.enter_context(patch.object(
                self.module,
                "select_detainee",
                side_effect=AssertionError("已从档案选定人员，不应再次选择"),
            ))
            self.module.action_clothing(self.state, self.person)
            self.module.action_medical(self.state, self.person)
            self.module.action_interrogation(self.state, self.person)
            self.module.action_rights(self.state, self.person)
            self.module.action_restraints(self.state, self.person)
            self.module.action_discipline(self.state, self.person)

    def test_person_file_opens_execution_work_with_same_person(self):
        self.person.stage = self.module.Stage.APPROVED
        opened = []
        commands = iter(["6", ""])
        with ExitStack() as stack:
            for context in self.quiet_ui():
                stack.enter_context(context)
            stack.enter_context(patch.object(self.module, "ask", lambda *args, **kwargs: next(commands)))
            stack.enter_context(patch.object(
                self.module,
                "action_execution_preparation",
                lambda state, person=None: opened.append((state, person)),
            ))
            self.module.show_person(self.state, self.person)
        self.assertEqual([(self.state, self.person)], opened)


if __name__ == "__main__":
    unittest.main()
