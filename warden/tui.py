from __future__ import annotations

import json
import os
import shutil
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .models import ActionResult, GameState


def display_width(text: str) -> int:
    total = 0
    for char in str(text):
        total += 2 if unicodedata.east_asian_width(char) in {"W", "F", "A"} else 1
    return total


def fit(text: str, width: int) -> str:
    result = ""
    used = 0
    for char in str(text):
        step = 2 if unicodedata.east_asian_width(char) in {"W", "F", "A"} else 1
        if used + step > width:
            break
        result += char
        used += step
    if display_width(str(text)) > width and width >= 2:
        while result and display_width(result) > width - 2:
            result = result[:-1]
        result += "…"
    return result + " " * max(0, width - display_width(result))


def wrap(text: str, width: int) -> List[str]:
    output: List[str] = []
    current = ""
    for char in str(text):
        if char == "\n":
            output.append(current)
            current = ""
            continue
        if display_width(current + char) > width:
            output.append(current)
            current = char
        else:
            current += char
    output.append(current)
    return output or [""]


def clear() -> None:
    if not sys.stdout.isatty():
        return
    if os.name == "nt":
        os.system("cls")
    else:
        print("\033[2J\033[H", end="")


def term_width() -> int:
    return max(80, min(120, shutil.get_terminal_size((96, 30)).columns))


def read_key() -> str:
    if os.name != "nt":
        raw = input("> ").strip().lower()
        return raw or "ENTER"
    import msvcrt
    char = msvcrt.getwch()
    if char in ("\x00", "\xe0"):
        code = msvcrt.getwch()
        return {"H": "UP", "P": "DOWN", "K": "LEFT", "M": "RIGHT", ";": "F1"}.get(code, "UNKNOWN")
    return {"\r": "ENTER", "\x1b": "ESC", "\t": "TAB", " ": "SPACE"}.get(char, char)


class TUI:
    def __init__(self, plain: bool = False, no_animation: bool = False, transcript: Optional[Path] = None):
        self.plain = plain or not sys.stdin.isatty()
        self.no_animation = no_animation
        self.transcript = transcript
        self._transcript_lines: List[str] = []
        self._frame_lines: List[str] = []

    def _emit(self, lines: Iterable[str], record: bool = True) -> None:
        text = "\n".join(lines)
        print(text)
        if self.transcript and record:
            self._transcript_lines.append(text)
            self.transcript.parent.mkdir(parents=True, exist_ok=True)
            self.transcript.write_text("\n\n".join(self._transcript_lines), encoding="utf-8")

    def header(self, state: GameState, breadcrumb: str, active_tab: int = 0) -> None:
        clear()
        width = term_width()
        tabs = ["工作台", "人员", "监区", "案件", "医务", "执行", "遗体", "后勤", "档案"]
        tab_line = "  ".join((f"[{name}]" if index == active_tab else name) for index, name in enumerate(tabs))
        lines = ["═" * width, fit(f"死刑犯看守所 v3.5　{state.clock}　路线：{state.route}", width),
                 fit(tab_line, width), "─" * width, fit(breadcrumb, width)]
        self._frame_lines = list(lines)
        self._emit(lines)

    def status(self, state: GameState) -> None:
        line = (f"经费 ¥{state.legal_funds}　劳动账 ¥{state.labor_account}　秘密账 ¥{state.secret_funds}　"
                f"警力 {state.staff_available}/{state.staff_total}　程序 {state.procedure}　"
                f"士气 {state.morale}　证据 {state.evidence_pressure}　腐败 {state.corruption_heat}　知情 {state.staff_knowledge}　要挟 {state.blackmail_pressure}"
                + ("　[创造]" if state.creative_mode else ""))
        lines = [fit(line, term_width()), "─" * term_width()]
        self._frame_lines.extend(lines)
        self._emit(lines)

    def menu(self, title: str, options: Sequence[Tuple[str, str, str]], allow_tab: bool = True,
             start: int = 0, details: Optional[Sequence[str]] = None) -> str:
        if not options:
            self._emit(["（暂无可用项目）", "Esc 返回"])
            if self.plain:
                input("回车返回：")
            else:
                while read_key() != "ESC":
                    pass
            return "__back__"
        cursor = max(0, min(start, len(options) - 1))
        if self.plain:
            self._emit([title])
            for index, (_, label, detail) in enumerate(options, 1):
                self._emit([f"{index}. {label}" + (f"｜{detail}" if detail else "")])
            raw = input("输入序号、选项ID或 esc：").strip()
            if raw.lower() in {"esc", "back", "q"}:
                return "__back__"
            if raw.lower() == "tab" and allow_tab:
                return "__tab__"
            if raw.isdigit() and 1 <= int(raw) <= len(options):
                return options[int(raw) - 1][0]
            for option_id, _, _ in options:
                if raw == option_id:
                    return option_id
            return "__stay__"

        first_render = True
        expanded = False
        while True:
            # 光标菜单采用局部重绘的简单策略，避免旧版层层 input。
            if not first_render:
                clear()
                self._emit(self._frame_lines, record=False)
            self._emit(["", title], record=first_render)
            for index, (_, label, detail) in enumerate(options):
                marker = "▶" if index == cursor else " "
                suffix = f"　{detail}" if detail else ""
                self._emit([fit(f"{marker} {label}{suffix}", term_width())], record=first_render)
            if details:
                shown_details = list(details) if expanded or len(details) <= 5 else list(details[:3]) + ["……Space 展开完整记录"]
                self._emit(["─" * term_width()] + [fit(item, term_width()) for item in shown_details], record=first_render)
            self._emit(["↑↓ 移动　Enter 确认　Esc 返回　Tab 切换　Space 展开　F1 帮助"], record=first_render)
            first_render = False
            key = read_key()
            if key in {"UP", "LEFT"}:
                cursor = (cursor - 1) % len(options)
            elif key in {"DOWN", "RIGHT"}:
                cursor = (cursor + 1) % len(options)
            elif key == "ENTER":
                return options[cursor][0]
            elif key == "ESC":
                return "__back__"
            elif key == "TAB" and allow_tab:
                return "__tab__"
            elif key == "SPACE" and details and len(details) > 5:
                expanded = not expanded
            elif key == "F1":
                return "__help__"

    def progress(self, label: str, seconds: float = 0.7) -> None:
        if self.no_animation:
            self._emit([f"{label}……完成"])
            return
        steps = 12
        if self.plain:
            self._emit([f"{label}……完成"])
            return
        import msvcrt
        duration = max(0.3, min(2.0, seconds))
        for index in range(steps + 1):
            bar = "█" * index + "░" * (steps - index)
            print(f"\r{label} [{bar}] {index * 100 // steps:3d}%", end="", flush=True)
            stop = False
            until = time.monotonic() + duration / steps
            while time.monotonic() < until:
                if msvcrt.kbhit() and msvcrt.getwch() == " ":
                    stop = True
                    break
                time.sleep(0.01)
            if stop:
                break
        print("\r" + fit(f"{label}……完成", term_width()))

    def show_result(self, result: ActionResult) -> None:
        self.progress(result.scenes[0] if result.scenes else "正在处理")
        lines = ["", f"【{result.grade}】{result.summary}"]
        for scene in result.scenes[1:]:
            lines.append(f"  {scene}")
        for line in result.dialogue[:3]:
            lines.append(f"  {line}")
        if result.deltas:
            lines.append("立即结果")
            for delta in result.deltas:
                sign = "+" if delta.amount >= 0 else ""
                lines.append(f"  {delta.label}　{delta.before} {sign}{delta.amount} → {delta.after}")
        if result.discoveries:
            lines.append("发现事项")
            lines.extend(f"  {item}" for item in result.discoveries)
        if result.state_changes:
            lines.append("状态变化")
            lines.extend(f"  {item}" for item in result.state_changes)
        if result.delayed_risks:
            lines.append("延迟风险")
            lines.extend(f"  {item}" for item in result.delayed_risks)
        if result.new_orders:
            lines.append("新增工单　" + "、".join(result.new_orders))
        if result.next_hint:
            lines.append("建议下一步　" + result.next_hint)
        self._emit(lines)
        if self.plain:
            input("回车继续：")
        else:
            self._emit(["Enter 继续　Space 展开完整记录"])
            while True:
                key = read_key()
                if key in {"ENTER", "ESC"}:
                    break
                if key == "SPACE":
                    self._emit(["完整结果 JSON：", json.dumps(result.to_dict(), ensure_ascii=False, indent=2)])


def agent_emit(payload: Dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False), flush=True)
