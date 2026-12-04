from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="v3.5 单次综合验收")
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--legacy-source", type=Path, required=True)
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    suite = unittest.defaultTestLoader.discover(str(root / "tests"), pattern="test_*.py", top_level_dir=str(root))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    if not result.wasSuccessful():
        return 1

    if not args.exe.exists() or args.exe.stat().st_size < 1_000_000:
        raise AssertionError(f"EXE 不存在或尺寸异常：{args.exe}")
    if not args.legacy_source.exists() or args.legacy_source.stat().st_size != 271_521:
        raise AssertionError("原 v3.2 源码缺失或尺寸发生变化")

    with tempfile.TemporaryDirectory() as folder:
        save_path = Path(folder) / "exe-smoke-v35.json"
        completed = subprocess.run(
            [str(args.exe), "--agent", "--no-animation", "--seed", "3505", "--save-path", str(save_path)],
            input="nav.network\nopen.actor.A-SUP\nsuspend\nquit\n",
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            timeout=30,
            check=False,
        )
        if completed.returncode != 0:
            raise AssertionError(f"EXE 代理冒烟失败：{completed.returncode}\n{completed.stderr}")
        rows = [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]
        screens = [row for row in rows if row.get("type") == "screen"]
        if not screens or screens[0].get("version") != "3.5":
            raise AssertionError("EXE 未输出 v3.5 工作台")
        if not any(row.get("screen_id") == "network" for row in screens):
            raise AssertionError("EXE 代理无法进入关系网络")
        if not any(row.get("work_order", {}).get("kind") == "corruption" for row in screens):
            raise AssertionError("EXE 代理无法建立腐败关系工单")
        if rows[-1].get("type") != "session_end" or not save_path.exists():
            raise AssertionError("EXE 未正常保存退出")

    print(json.dumps({
        "acceptance": "passed",
        "tests_run": result.testsRun,
        "exe": str(args.exe),
        "exe_bytes": args.exe.stat().st_size,
        "legacy_source_bytes": args.legacy_source.stat().st_size,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
