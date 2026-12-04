from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .content import choices_for, create_order
from .engine import (BATCH_DUTIES, apply_choice, execute_batch, preview_batch,
                     process_due_events, quick_person_action, resume_order)
from .models import ActionResult, Detainee, GameState, WorkOrder
from .save import SaveError, load_or_create, save_state
from .tui import TUI, agent_emit, term_width, wrap


TABS = ["工作台", "人员", "监区", "案件", "医务", "执行", "遗体", "后勤", "档案"]
KIND_TAB = {"intake": 0, "discipline": 3, "followup": 3, "casework": 3, "restraint": 2,
            "interrogation": 3, "investigation": 3, "story": 1, "medical": 4,
            "execution": 5, "remains": 6, "labor": 7, "corruption": 7}
KIND_SHORT = {"intake": "收押", "discipline": "违纪", "followup": "例外", "casework": "诉讼",
              "restraint": "戒具", "interrogation": "提审", "investigation": "调查", "story": "请求",
              "medical": "医务", "execution": "执行", "remains": "遗体", "labor": "劳动", "corruption": "关系"}


def short_order_label(order: WorkOrder, continuing: bool = False) -> str:
    label = KIND_SHORT.get(order.kind, order.title[:4])
    return f"继续{label}" if continuing else label


def subject_names(state: GameState, order: WorkOrder) -> str:
    names = [state.detainees[item].name for item in order.subject_ids if item in state.detainees]
    return "、".join(names) or "机构事项"


def visible_orders(state: GameState, kinds: Optional[Sequence[str]] = None) -> List[WorkOrder]:
    orders = [item for item in state.work_orders.values() if item.status != "complete"]
    if kinds is not None:
        orders = [item for item in orders if item.kind in kinds]
    priority = {"紧急": 0, "机密": 1, "关注": 2, "待查": 3, "新增": 4, "普通": 5}
    return sorted(orders, key=lambda item: (priority.get(item.priority, 6), item.due_day, item.id))


class WardenApp:
    def __init__(self, state: GameState, save_path: Path, tui: TUI):
        self.state = state
        self.save_path = save_path
        self.tui = tui
        self.active_tab = 0
        self.running = True

    def save(self) -> None:
        save_state(self.state, self.save_path)

    def header(self, breadcrumb: str) -> None:
        self.tui.header(self.state, breadcrumb, self.active_tab)
        self.tui.status(self.state)

    def run(self) -> int:
        handlers = [self.workbench, self.people, self.ward, self.cases, self.medical,
                    self.executions, self.remains, self.logistics, self.archive]
        while self.running:
            result = handlers[self.active_tab]()
            if result == "__tab__":
                self.active_tab = (self.active_tab + 1) % len(TABS)
            elif result == "__quit__":
                self.running = False
            elif result == "__help__":
                self.help_screen()
        self.save()
        return 0

    def workbench(self) -> str:
        self.header("工作台")
        if self.state.game_over and not self.state.creative_mode:
            selected = self.tui.menu("当前任期已经结束", [("ending", "查看结局", "调查或长期行为已经形成终局"),
                                                          ("creative", "创造查看", "保留结局标记并继续浏览"),
                                                          ("quit", "保存退出", "")], allow_tab=False)
            if selected == "ending":
                self.ending_screen()
                return "__stay__"
            if selected == "creative":
                self.state.creative_mode = True
                self.state.cheats_used = True
                self.save()
                return "__stay__"
            return "__quit__" if selected in {"quit", "__back__"} else "__stay__"
        orders = visible_orders(self.state)
        options: List[Tuple[str, str, str]] = []
        for order in orders:
            options.append((f"open:{order.id}", f"[{order.priority}] {short_order_label(order)}",
                            f"{subject_names(self.state, order)}｜{order.progress}｜{order.status}"))
        options.extend([("advance", "推进一日", "处理延迟风险并生成新工单"), ("quit", "保存退出", "")])
        selected = self.tui.menu("具体待办", options)
        if selected.startswith("open:"):
            order = self.state.work_orders[selected.split(":", 1)[1]]
            self.active_tab = KIND_TAB.get(order.kind, 0)
            self.run_order(order)
            return "__stay__"
        if selected == "advance":
            from .advanced_engine import advance_day
            result = advance_day(self.state)
            self.save()
            self.tui.show_result(result)
        if selected == "quit" or selected == "__back__":
            return "__quit__"
        return selected

    def run_order(self, order: WorkOrder) -> None:
        resume_order(self.state, order)
        while self.running:
            person = self.state.detainees.get(order.subject_ids[0]) if order.subject_ids else None
            self.header(f"{TABS[KIND_TAB.get(order.kind, 3)]} > {order.title} > {subject_names(self.state, order)}")
            if order.complete:
                self.tui.menu("工单已经完成", [("back", "返回列表", order.progress)], allow_tab=False)
                return
            step = order.steps[order.current_step]
            step_line = "　".join(("✓" if item.state == "done" else "▶" if index == order.current_step else "·") + item.label
                                 for index, item in enumerate(order.steps))
            details = [f"工单 {order.id}｜{order.secrecy}｜当前：{step.label}"]
            details.extend(wrap(step_line, term_width() - 2))
            if person:
                details.append(f"{person.name}｜健康{person.health} 心理{person.mental}｜信任{person.trust} 服从{person.obedience} 恐惧{person.fear} 怨恨{person.resentment}")
                if step.id == "last_words":
                    details.append("他已经知道这次会见的意义，目光始终停在记录纸上。")
            elif order.kind == "corruption":
                actor = self.state.actors.get(str(order.context.get("actor_id", "A-SUP")))
                if actor:
                    details.append(f"外部联系：{actor.name}｜{actor.role}｜关系{actor.relationship} 筹码{actor.leverage}")
            elif order.kind == "investigation":
                investigation = self.state.investigations.get(str(order.context.get("investigation_id", "")))
                if investigation:
                    details.append(f"{investigation.level}｜热度{investigation.heat} 证据{investigation.evidence}｜期限第{investigation.deadline_day}日")
            options = [(item.id, item.label, item.known) for item in choices_for(self.state, order)]
            choice_id = self.tui.menu(f"{step.label}｜选择处理方式", options, allow_tab=False, details=details)
            if choice_id == "__back__":
                order.status = "suspended"
                order.history.append(f"{self.state.clock}｜暂存退出，保留在{step.label}")
                self.save()
                return
            if choice_id == "__help__":
                self.help_screen()
                continue
            if choice_id == "__stay__":
                continue
            if choice_id in {"execution.authorization.approve"} or (order.kind == "execution" and step.id == "progress"):
                self.header(f"{order.title} > 不可逆确认")
                confirm = self.tui.menu("该操作可能不可逆，Esc 取消。", [
                    ("yes", "确认继续", "将按抽象程序推进"), ("no", "取消", "保留当前步骤")
                ], allow_tab=False)
                if confirm != "yes":
                    continue
            result = apply_choice(self.state, order.id, choice_id)
            self.save()
            self.tui.show_result(result)

    def people(self) -> str:
        self.header("人员")
        options = []
        for person in self.state.detainees.values():
            status = "死亡" if not person.alive else person.stage
            options.append((f"person:{person.id}", person.name,
                            f"{person.cell}｜{status}｜健康{person.health} 心理{person.mental}"))
        selected = self.tui.menu("人员档案与操作", options)
        if selected.startswith("person:"):
            self.person_dossier(selected.split(":", 1)[1])
            return "__stay__"
        return selected

    def person_dossier(self, person_id: str) -> None:
        person = self.state.detainees[person_id]
        while True:
            self.header(f"人员 > {person.name}")
            details = [
                f"{person.age}岁｜{person.case}｜{person.stage}｜监室 {person.cell}",
                f"健康 {person.health}　心理 {person.mental}　自尊 {person.dignity}",
                f"信任 {person.trust}　服从 {person.obedience}　恐惧 {person.fear}　怨恨 {person.resentment}",
                f"欲望压力 {person.desire_pressure}　私人边界 {person.intimate_boundary}",
                f"口吻 {person.voice}　性格 {'、'.join(person.traits)}　记忆 {len(person.memories)}条",
            ]
            options: List[Tuple[str, str, str]] = []
            person_orders = [order for order in visible_orders(self.state) if person.id in order.subject_ids]
            open_kinds = {order.kind for order in person_orders}
            for order in person_orders:
                if person.id in order.subject_ids:
                    options.append((f"order:{order.id}", short_order_label(order, True), f"{order.progress}｜{order.status}"))
            if person.alive:
                options.extend([
                    ("act:bath", "洗浴", f"距上次{person.bath_age}日"),
                    ("act:hair", "理发", f"距上次{person.haircut_age}日"),
                    ("act:laundry", "换衣", f"距上次{person.laundry_age}日"),
                    ("act:boundary_counsel", "边界咨询", "成年、非露骨；不提供性服务"),
                ])
                if "medical" not in open_kinds:
                    options.append(("act:medical", "巡诊", "建立具体医疗工单"))
                if "casework" not in open_kinds:
                    options.append(("act:casework", "文书诉讼", "律师、家属、申诉和文书矛盾"))
                if "restraint" not in open_kinds:
                    options.append(("act:restraint", "戒具复核", f"当前：{person.restraint}"))
                if "interrogation" not in open_kinds:
                    options.extend([("act:interrogation", "提审谈话", "手续、对话、可信度和事后处置"),
                                    ("act:secret_interrogation", "秘密谈话", "秘密工单；证据与要挟风险更高")])
                if "discipline" not in open_kinds:
                    options.append(("act:discipline", "纪律", "建立具体纪律工单"))
                if person.execution_due and "execution" not in open_kinds:
                    options.append(("act:execution", "执行", "打开或建立执行工单"))
                if "story" not in open_kinds:
                    options.append(("act:story", "主动谈话", "人物请求、秘密与承诺"))
            options.extend([("memories", "人物记录", "查看遗言、情绪与记忆"), ("back", "返回人员", "")])
            selected = self.tui.menu("可用操作（已绑定此人）", options, allow_tab=False, details=details)
            if selected.startswith("order:"):
                self.run_order(self.state.work_orders[selected.split(":", 1)[1]])
            elif selected.startswith("act:"):
                result = quick_person_action(self.state, person.id, selected.split(":", 1)[1])
                self.save()
                self.tui.show_result(result)
                if result.new_orders:
                    self.run_order(self.state.work_orders[result.new_orders[0]])
            elif selected == "memories":
                self.header(f"人员 > {person.name} > 人物记录")
                lines = [f"遗言：{person.last_words or '尚未留下'}", f"当前隐藏意图（所长未必知情）：{person.hidden_intent}"]
                lines.extend(f"第{item.day}日｜{item.text}" for item in person.memories[-12:])
                self.tui.menu("记录", [("back", "返回档案", "")], allow_tab=False, details=lines)
            elif selected in {"back", "__back__"}:
                return

    def order_list(self, title: str, kinds: Sequence[str]) -> str:
        self.header(title)
        orders = visible_orders(self.state, kinds)
        options = [(f"open:{item.id}", short_order_label(item), f"{subject_names(self.state, item)}｜{item.progress}") for item in orders]
        selected = self.tui.menu("业务工单", options)
        if selected.startswith("open:"):
            self.run_order(self.state.work_orders[selected.split(":", 1)[1]])
            return "__stay__"
        return selected

    def ward(self) -> str:
        self.header("监区")
        counts: Dict[str, int] = {}
        for person in self.state.detainees.values():
            if person.alive:
                counts[person.cell] = counts.get(person.cell, 0) + 1
        details = [f"{cell}｜{count}人" for cell, count in sorted(counts.items())]
        selected = self.tui.menu("监区勤务", [("batch", "批量勤务", "洗浴、理发、放风、巡查"),
                                               ("people", "人员档案", "带入具体对象操作")], details=details)
        if selected == "batch":
            self.batch_menu()
            return "__stay__"
        if selected == "people":
            self.active_tab = 1
            return "__stay__"
        return selected

    def cases(self) -> str:
        return self.order_list("案件", ["discipline", "casework", "interrogation", "investigation", "followup"])

    def medical(self) -> str:
        return self.order_list("医务", ["medical"])

    def executions(self) -> str:
        return self.order_list("执行", ["execution"])

    def remains(self) -> str:
        self.header("遗体")
        people = [person for person in self.state.detainees.values() if not person.alive]
        options = [(f"order:{item.id}", short_order_label(item), f"{subject_names(self.state, item)}｜{item.progress}")
                   for item in visible_orders(self.state, ["remains"])]
        options.extend((f"person:{item.id}", item.name, f"{item.stage}｜{item.remains_status}") for item in people)
        selected = self.tui.menu("遗体接收、检验、遗物、家属、处置与归档", options)
        if selected.startswith("order:"):
            self.run_order(self.state.work_orders[selected.split(":", 1)[1]])
            return "__stay__"
        if selected.startswith("person:"):
            person = self.state.detainees[selected.split(":", 1)[1]]
            existing = [item for item in visible_orders(self.state, ["remains"]) if person.id in item.subject_ids]
            if existing:
                self.run_order(existing[0])
            else:
                from .advanced_engine import create_remains_order
                order_id = create_remains_order(self.state, person)
                if order_id:
                    self.save()
                    self.run_order(self.state.work_orders[order_id])
            return "__stay__"
        return selected

    def logistics(self) -> str:
        self.header("后勤")
        options = [("batch", "批量勤务", "高频安全业务"), ("rules", "长期规则", "只列入计划，仍需每日批准"),
                   ("labor", "劳动生产", "建立持续订单"),
                   ("network", "关系网络", "供应商、上级、律师和殡葬方"),
                   ("staff", "工作人员", "忠诚、知情、共谋、要挟"),
                   ("stock", "查看库存", "费用与物资")]
        selected = self.tui.menu("后勤业务", options)
        if selected == "batch":
            self.batch_menu()
        elif selected == "rules":
            self.standing_rules()
        elif selected == "labor":
            existing = visible_orders(self.state, ["labor"])
            if existing:
                self.run_order(existing[0])
            else:
                subjects = [item.id for item in self.state.detainees.values() if item.alive and item.labor_eligible and item.admitted]
                order = create_order(self.state, "labor", subjects, "生产订单")
                self.save()
                self.run_order(order)
        elif selected == "network":
            self.relationship_network()
        elif selected == "staff":
            self.staff_roster()
        elif selected == "stock":
            details = [f"{key}　{value}" for key, value in self.state.stock.items()]
            self.tui.menu("当前库存", [("back", "返回后勤", "")], allow_tab=False, details=details)
        elif selected == "__tab__":
            return selected
        return "__stay__"

    def relationship_network(self) -> None:
        while True:
            self.header("后勤 > 关系网络")
            options = [(f"actor:{item.id}", item.name,
                        f"{item.role}｜关系{item.relationship} 筹码{item.leverage}｜{'活跃' if item.active else '终止'}")
                       for item in self.state.actors.values()]
            selected = self.tui.menu("选择往来对象", options, allow_tab=False)
            if selected == "__back__":
                return
            actor = self.state.actors[selected.split(":", 1)[1]]
            existing = [item for item in visible_orders(self.state, ["corruption"])
                        if item.context.get("actor_id") == actor.id]
            if existing:
                order = existing[0]
            else:
                order = create_order(self.state, "corruption", [], f"与{actor.name}往来")
                order.context["actor_id"] = actor.id
                order.secrecy = "秘密"
                self.save()
            self.run_order(order)

    def staff_roster(self) -> None:
        self.header("后勤 > 工作人员")
        details = [f"{item.name}｜{item.role}｜能力{item.skill} 士气{item.morale} 忠诚{item.loyalty} 贪念{item.greed}｜知情{item.knowledge} 共谋{item.complicity} 怨恨{item.resentment} 要挟{item.blackmail}｜{item.status}"
                   for item in self.state.staff.values()]
        self.tui.menu("组织关系状态", [("back", "返回后勤", "")], allow_tab=False, details=details)

    def standing_rules(self) -> None:
        rules = [("bath", "三日洗浴", "超过三日列入计划"), ("hair", "到期理发", "超过十四日列入计划"),
                 ("laundry", "五日换洗", "超过五日列入计划"), ("rounds", "健康巡诊", "健康偏低列入计划")]
        while True:
            self.header("后勤 > 长期规则")
            options = [(f"toggle:{key}", ("✓" if self.state.standing_orders.get(key) else "·") + label, detail)
                       for key, label, detail in rules]
            options.append(("back", "返回后勤", "每日计划仍由玩家批准"))
            selected = self.tui.menu("自动列入，不自动执行", options, allow_tab=False)
            if selected.startswith("toggle:"):
                key = selected.split(":", 1)[1]
                self.state.standing_orders[key] = not self.state.standing_orders.get(key, False)
                self.save()
            elif selected in {"back", "__back__"}:
                return

    def batch_menu(self) -> None:
        while True:
            self.header("后勤 > 批量勤务")
            options = [(key, str(value["title"]), "预览名单与资源") for key, value in BATCH_DUTIES.items()]
            selected = self.tui.menu("选择计划", options, allow_tab=False)
            if selected == "__back__":
                return
            preview = preview_batch(self.state, selected)
            eligible = "、".join(self.state.detainees[item].name for item in preview.eligible_ids) or "无"
            excluded = "；".join(f"{name}（{reason}）" for name, reason in preview.excluded) or "无"
            details = [f"符合 {len(preview.eligible_ids)}人：{eligible}", f"排除 {len(preview.excluded)}人：{excluded}",
                       f"预计 {preview.minutes}分钟｜警力 {preview.staff}｜费用 ¥{preview.cost}",
                       f"库存 {preview.stock_key or '无'} {preview.stock_needed if preview.stock_key else ''}",
                       "可能例外：" + "、".join(preview.possible)]
            self.header(f"后勤 > 批量勤务 > {preview.title}")
            confirm = self.tui.menu("批准每日计划？", [("yes", "批准执行", "按设施容量并行"),
                                                        ("no", "暂不批准", "保留资源")], allow_tab=False, details=details)
            if confirm == "yes":
                result = execute_batch(self.state, preview)
                self.save()
                self.tui.show_result(result)

    def archive(self) -> str:
        self.header("档案")
        selected = self.tui.menu("档案与系统", [("logs", "值班日志", f"{len(self.state.logs)}条"),
                                                 ("investigation", "调查总览", f"{len(self.state.investigations)}项"),
                                                 ("secrets", "秘密卷", f"{len(self.state.secrets)}项"),
                                                 ("ending", "任期评估", "第30日后形成自然路线结局"),
                                                 ("save", "保存存档", str(self.save_path)),
                                                 ("console", "控制台", "创造模式与测试辅助"),
                                                 ("help", "操作帮助", "全局按键"),
                                                 ("quit", "保存退出", "")])
        if selected == "logs":
            self.header("档案 > 值班日志")
            self.tui.menu("最近记录", [("back", "返回档案", "")], allow_tab=False, details=self.state.logs[-15:] or ["暂无记录"])
        elif selected == "investigation":
            self.investigation_overview()
        elif selected == "secrets":
            self.header("档案 > 秘密卷")
            self.tui.menu("秘密、差额与隐瞒", [("back", "返回档案", "")], allow_tab=False,
                          details=self.state.secrets[-18:] or ["当前没有秘密卷事项"])
        elif selected == "ending":
            self.ending_screen()
        elif selected == "save":
            self.save()
            self.tui.show_result(ActionResult("成功", f"存档已写入 {self.save_path}。"))
        elif selected == "help":
            self.help_screen()
        elif selected == "console":
            self.console_screen()
        elif selected == "quit":
            return "__quit__"
        return selected if selected == "__tab__" else "__stay__"

    def investigation_overview(self) -> None:
        self.header("档案 > 调查总览")
        details = [f"{item.id}｜{item.level}｜{item.title}｜热度{item.heat} 证据{item.evidence}｜{item.outcome}"
                   for item in self.state.investigations.values()]
        options = [(f"order:{order.id}", short_order_label(order), f"{order.progress}｜{order.status}")
                   for order in visible_orders(self.state, ["investigation"])]
        options.append(("back", "返回档案", ""))
        selected = self.tui.menu("调查不会即时问责；从对应工单应对", options, allow_tab=False,
                                 details=details or ["当前没有调查"])
        if selected.startswith("order:"):
            self.run_order(self.state.work_orders[selected.split(":", 1)[1]])

    def ending_screen(self) -> None:
        from .advanced_engine import ending_report, select_ending
        self.header("档案 > 任期评估")
        reports = ending_report(self.state)
        if not reports:
            self.tui.menu("任期尚未形成结局", [("back", "返回档案", "")], allow_tab=False,
                          details=[f"当前第{self.state.day}日；第30日后根据长期行为解锁结局。",
                                   "调查失败形成的坏结局可能提前出现。"])
            return
        options = [(f"ending:{item['id']}", item["title"], item["text"]) for item in reports]
        selected = self.tui.menu("已形成的任期结局", options, allow_tab=False)
        if selected.startswith("ending:"):
            ending_id = selected.split(":", 1)[1]
            self.header("任期评估 > 最终确认")
            confirm = self.tui.menu("确认冻结当前任期结局？", [("yes", "确认结局", "存档仍可在创造模式查看"),
                                                                ("no", "继续任期", "暂不冻结")], allow_tab=False)
            if confirm == "yes":
                result = select_ending(self.state, ending_id)
                self.save()
                self.tui.show_result(result)

    def console_screen(self) -> None:
        while True:
            self.header("档案 > 控制台")
            label = "关闭创造" if self.state.creative_mode else "开启创造"
            selected = self.tui.menu("测试辅助会在存档中留下标记", [("creative", label, "忽略经费、警力和库存门槛"),
                                                                    ("funds", "补充经费", "合法经费 +10000"),
                                                                    ("risk", "清理风险", "清空延迟事件；不删除既有工单"),
                                                                    ("back", "返回档案", "")], allow_tab=False)
            if selected == "creative":
                self.state.creative_mode = not self.state.creative_mode
                self.state.cheats_used = True
                self.state.logs.append(f"{self.state.clock} 控制台：创造模式{'开启' if self.state.creative_mode else '关闭'}。")
                self.save()
            elif selected == "funds":
                self.state.legal_funds += 10000
                self.state.cheats_used = True
                self.save()
            elif selected == "risk":
                self.state.delayed_events.clear()
                self.state.cheats_used = True
                self.save()
            elif selected in {"back", "__back__"}:
                return

    def help_screen(self) -> None:
        self.header("帮助")
        details = ["↑↓←→ 移动　Enter 确认　Esc 返回一层或暂存工单", "Tab 切换一级栏目　Space 跳过演出或展开结果　F1 帮助",
                   "选项只显示玩家合理可知的时间、费用、警力和风险；隐藏后果在执行后揭示。",
                   "执行步骤后会留在当前工单。人员档案打开业务时不会再次选择人员。"]
        self.tui.menu("统一操作", [("back", "返回", "")], allow_tab=False, details=details)


class AgentSession:
    """无视觉 JSONL 接口。稳定 ID 与人类 TUI 调用同一领域函数。"""

    def __init__(self, state: GameState, save_path: Path):
        self.state = state
        self.save_path = save_path
        self.page = "workbench"
        self.subject = ""
        self.last_result: Optional[Dict[str, Any]] = None

    def payload(self) -> Dict[str, Any]:
        base: Dict[str, Any] = {
            "type": "screen", "version": "3.5", "screen_id": self.page,
            "clock": self.state.clock,
            "resources": {"legal_funds": self.state.legal_funds, "labor_account": self.state.labor_account,
                          "secret_funds": self.state.secret_funds, "staff": self.state.staff_available,
                          "procedure": self.state.procedure, "evidence_pressure": self.state.evidence_pressure,
                          "corruption_heat": self.state.corruption_heat, "staff_knowledge": self.state.staff_knowledge,
                          "blackmail_pressure": self.state.blackmail_pressure,
                          "creative_mode": self.state.creative_mode},
            "route": self.state.route, "last_result": self.last_result, "options": []
        }
        if self.page == "workbench":
            base["breadcrumb"] = ["工作台"]
            base["orders"] = [{"id": item.id, "title": item.title, "subjects": subject_names(self.state, item),
                               "progress": item.progress, "status": item.status, "priority": item.priority}
                              for item in visible_orders(self.state)]
            if self.state.game_over and not self.state.creative_mode:
                base["options"] = [{"id": "nav.ending", "label": "查看结局"},
                                   {"id": "cheat.creative.toggle", "label": "创造查看"},
                                   {"id": "quit", "label": "保存退出"}]
            else:
                base["options"] = ([{"id": f"open.order.{item.id}", "label": short_order_label(item),
                                 "known": f"{subject_names(self.state, item)}｜{item.progress}"}
                                for item in visible_orders(self.state)] +
                               [{"id": "nav.people", "label": "人员"}, {"id": "nav.batch", "label": "批量勤务"},
                                {"id": "nav.labor", "label": "劳动生产"}, {"id": "nav.network", "label": "关系网络"},
                                {"id": "nav.remains", "label": "遗体"}, {"id": "nav.ending", "label": "任期评估"},
                                {"id": "cheat.creative.toggle", "label": "切换创造模式"},
                                {"id": "advance.day", "label": "推进一日"}, {"id": "quit", "label": "保存退出"}])
        elif self.page == "order":
            order = self.state.work_orders[self.subject]
            person = self.state.detainees.get(order.subject_ids[0]) if order.subject_ids else None
            base["breadcrumb"] = [TABS[KIND_TAB.get(order.kind, 3)], order.title, subject_names(self.state, order)]
            base["work_order"] = {"id": order.id, "kind": order.kind, "progress": order.progress,
                                  "status": order.status, "current_step": None if order.complete else order.steps[order.current_step].id,
                                  "steps": [{"id": item.id, "label": item.label, "state": item.state} for item in order.steps]}
            if person:
                base["person"] = {"id": person.id, "name": person.name, "health": person.health, "mental": person.mental,
                                  "trust": person.trust, "obedience": person.obedience, "fear": person.fear, "resentment": person.resentment}
            if order.complete:
                base["options"] = [{"id": "back", "label": "返回工作台"}]
            else:
                base["options"] = [{"id": item.id, "label": item.label, "known": item.known,
                                     "minutes": item.minutes, "cost": item.cost, "staff": item.staff}
                                    for item in choices_for(self.state, order)] + [{"id": "suspend", "label": "暂存退出"}]
        elif self.page == "people":
            base["breadcrumb"] = ["人员"]
            base["people"] = [{"id": item.id, "name": item.name, "stage": item.stage, "alive": item.alive,
                               "health": item.health, "mental": item.mental} for item in self.state.detainees.values()]
            base["options"] = [{"id": f"open.person.{item.id}", "label": item.name} for item in self.state.detainees.values()] + [{"id": "back", "label": "返回工作台"}]
        elif self.page == "person":
            person = self.state.detainees[self.subject]
            base["breadcrumb"] = ["人员", person.name]
            base["person"] = {"id": person.id, "name": person.name, "stage": person.stage, "cell": person.cell,
                              "health": person.health, "mental": person.mental, "trust": person.trust,
                              "obedience": person.obedience, "fear": person.fear, "resentment": person.resentment,
                              "voice": person.voice, "traits": person.traits, "memories": [item.text for item in person.memories[-5:]]}
            options = [{"id": f"open.order.{item.id}", "label": short_order_label(item, True)} for item in visible_orders(self.state) if person.id in item.subject_ids]
            if person.alive:
                options += [{"id": f"person.action.{action}", "label": label} for action, label in
                            (("bath", "洗浴"), ("hair", "理发"), ("laundry", "换衣"), ("boundary_counsel", "边界咨询"), ("medical", "巡诊"),
                             ("discipline", "纪律"), ("casework", "文书诉讼"), ("restraint", "戒具复核"),
                             ("interrogation", "提审谈话"), ("secret_interrogation", "秘密谈话"), ("story", "主动谈话"))]
            base["options"] = options + [{"id": "back", "label": "返回人员"}]
        elif self.page == "batch":
            base["breadcrumb"] = ["后勤", "批量勤务"]
            base["options"] = [{"id": f"batch.preview.{key}", "label": value["title"]} for key, value in BATCH_DUTIES.items()] + [{"id": "back", "label": "返回工作台"}]
        elif self.page == "batch_confirm":
            preview = preview_batch(self.state, self.subject)
            base["breadcrumb"] = ["后勤", "批量勤务", preview.title]
            base["preview"] = {"eligible_ids": preview.eligible_ids, "excluded": preview.excluded,
                               "minutes": preview.minutes, "staff": preview.staff, "cost": preview.cost,
                               "stock": {preview.stock_key: preview.stock_needed} if preview.stock_key else {},
                               "possible_exceptions": preview.possible}
            base["options"] = [{"id": f"batch.execute.{preview.duty_id}", "label": "批准执行"},
                               {"id": "back", "label": "暂不批准"}]
        elif self.page == "network":
            base["breadcrumb"] = ["后勤", "关系网络"]
            base["actors"] = [{"id": item.id, "name": item.name, "role": item.role,
                               "relationship": item.relationship, "leverage": item.leverage,
                               "active": item.active} for item in self.state.actors.values()]
            base["options"] = [{"id": f"open.actor.{item.id}", "label": item.name,
                                "known": f"{item.role}｜关系{item.relationship} 筹码{item.leverage}"}
                               for item in self.state.actors.values()] + [{"id": "back", "label": "返回工作台"}]
        elif self.page == "ending":
            from .advanced_engine import ending_report
            reports = ending_report(self.state)
            base["breadcrumb"] = ["档案", "任期评估"]
            base["endings"] = reports
            base["options"] = [{"id": f"select.ending.{item['id']}", "label": item["title"], "known": item["text"]}
                               for item in reports] + [{"id": "back", "label": "返回工作台"}]
        return base

    def command(self, command: str) -> bool:
        self.last_result = None
        if command == "quit":
            save_state(self.state, self.save_path)
            return False
        if command == "back":
            if self.page == "person":
                self.page = "people"
            else:
                self.page = "workbench"
            return True
        if command == "nav.people":
            self.page = "people"
        elif command == "nav.batch":
            self.page = "batch"
        elif command == "nav.labor":
            existing = visible_orders(self.state, ["labor"])
            if existing:
                order = existing[0]
            else:
                subjects = [item.id for item in self.state.detainees.values() if item.alive and item.admitted and item.labor_eligible]
                order = create_order(self.state, "labor", subjects, "生产订单")
            self.page, self.subject = "order", order.id
        elif command == "nav.network":
            self.page = "network"
        elif command == "nav.remains":
            from .advanced_engine import create_remains_order
            existing = visible_orders(self.state, ["remains"])
            if existing:
                self.page, self.subject = "order", existing[0].id
            else:
                dead = next((item for item in self.state.detainees.values() if not item.alive), None)
                if dead:
                    order_id = create_remains_order(self.state, dead)
                    if order_id:
                        self.page, self.subject = "order", order_id
                else:
                    self.last_result = ActionResult("被迫中止", "当前没有待处置遗体。", next_hint="返回工作台").to_dict()
        elif command == "nav.ending":
            self.page = "ending"
        elif command.startswith("open.actor."):
            actor_id = command[len("open.actor."):]
            if actor_id in self.state.actors:
                existing = [item for item in visible_orders(self.state, ["corruption"])
                            if item.context.get("actor_id") == actor_id]
                order = existing[0] if existing else create_order(self.state, "corruption", [], f"与{self.state.actors[actor_id].name}往来")
                order.context["actor_id"] = actor_id
                order.secrecy = "秘密"
                self.page, self.subject = "order", order.id
        elif command.startswith("select.ending.") and self.page == "ending":
            from .advanced_engine import select_ending
            self.last_result = select_ending(self.state, command[len("select.ending."):]).to_dict()
        elif command == "cheat.creative.toggle":
            self.state.creative_mode = not self.state.creative_mode
            self.state.cheats_used = True
            self.last_result = ActionResult("成功", f"创造模式已{'开启' if self.state.creative_mode else '关闭'}。", next_hint="继续当前业务").to_dict()
        elif command == "advance.day":
            from .advanced_engine import advance_day
            self.last_result = advance_day(self.state).to_dict()
        elif command.startswith("open.order."):
            order_id = command[len("open.order."):]
            if order_id in self.state.work_orders:
                self.page, self.subject = "order", order_id
                resume_order(self.state, self.state.work_orders[order_id])
        elif command.startswith("open.person."):
            person_id = command[len("open.person."):]
            if person_id in self.state.detainees:
                self.page, self.subject = "person", person_id
        elif command.startswith("person.action.") and self.page == "person":
            result = quick_person_action(self.state, self.subject, command[len("person.action."):])
            self.last_result = result.to_dict()
        elif command.startswith("batch.preview."):
            self.page, self.subject = "batch_confirm", command[len("batch.preview."):]
        elif command.startswith("batch.execute.") and self.page == "batch_confirm":
            result = execute_batch(self.state, preview_batch(self.state, self.subject))
            self.last_result = result.to_dict()
            self.page = "batch"
        elif command == "suspend" and self.page == "order":
            self.state.work_orders[self.subject].status = "suspended"
            self.page = "workbench"
        elif self.page == "order":
            result = apply_choice(self.state, self.subject, command)
            self.last_result = result.to_dict()
        save_state(self.state, self.save_path)
        return True

    def run(self) -> int:
        agent_emit(self.payload())
        for line in sys.stdin:
            raw = line.strip()
            if not raw:
                continue
            try:
                parsed = json.loads(raw)
                command = str(parsed.get("option_id") or parsed.get("id") or "") if isinstance(parsed, dict) else str(parsed)
            except json.JSONDecodeError:
                command = raw
            if not self.command(command):
                agent_emit({"type": "session_end", "save_path": str(self.save_path)})
                return 0
            agent_emit(self.payload())
        save_state(self.state, self.save_path)
        return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="死刑犯看守所 v3.5 Windows TUI")
    parser.add_argument("--save-path", type=Path, default=Path("save-v3.5.json"))
    parser.add_argument("--seed", type=int, default=3301)
    parser.add_argument("--plain", action="store_true")
    parser.add_argument("--no-animation", action="store_true")
    parser.add_argument("--transcript", type=Path)
    parser.add_argument("--agent", action="store_true")
    parser.add_argument("--creative", action="store_true", help="开启创造模式并在存档中标记使用测试辅助")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    # Windows 管道默认可能是 GBK；JSONL、转录和人民币符号统一使用 UTF-8。
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdin, "reconfigure") and not sys.stdin.isatty():
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        state, active_path, backup = load_or_create(args.save_path, args.seed)
    except SaveError as exc:
        print(f"存档载入失败：{exc}", file=sys.stderr)
        return 2
    if args.agent:
        if args.creative:
            state.creative_mode = True
            state.cheats_used = True
        if backup:
            agent_emit({"type": "migration", "version": "3.5", "backup": str(backup), "active_save": str(active_path)})
        return AgentSession(state, active_path).run()
    if args.creative:
        state.creative_mode = True
        state.cheats_used = True
    tui = TUI(args.plain, args.no_animation, args.transcript)
    if backup:
        tui._emit([f"旧存档备份：{backup}", f"v3.5 独立副本：{active_path}"])
    return WardenApp(state, active_path, tui).run()
