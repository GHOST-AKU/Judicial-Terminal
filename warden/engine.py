from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .content import choices_for, person_line
from .models import (ActionResult, ChoiceDefinition, Delta, Detainee, Effect,
                     GameState, Memory, WorkOrder, WorkStep)


STATE_LABELS = {
    "legal_funds": "合法经费", "labor_account": "劳动专账", "secret_funds": "秘密账",
    "procedure": "程序信用", "care": "照顾", "safety": "安全", "deterrence": "威慑",
    "morale": "士气", "loyalty": "忠诚", "corruption_heat": "腐败热度",
    "evidence_pressure": "证据压力", "organizational_cover": "组织保护",
    "political_capital": "政治资本",
    "staff_knowledge": "人员知情",
    "blackmail_pressure": "要挟压力",
}


@dataclass
class BatchPreview:
    duty_id: str
    title: str
    eligible_ids: List[str]
    excluded: List[Tuple[str, str]]
    minutes: int
    staff: int
    cost: int
    stock_key: str = ""
    stock_needed: int = 0
    possible: List[str] = field(default_factory=list)
    waves: int = 0


BATCH_DUTIES: Dict[str, Dict[str, Any]] = {
    "bath": {"title": "全员洗浴", "age": "bath_age", "threshold": 3, "capacity": 4, "minutes": 35,
             "staff": 2, "cost": 18, "stock": "洗浴用品", "possible": ["拒绝配合", "发现伤情", "设施故障"]},
    "hair": {"title": "到期理发", "age": "haircut_age", "threshold": 14, "capacity": 3, "minutes": 25,
             "staff": 1, "cost": 8, "possible": ["拒绝配合", "工具故障"]},
    "laundry": {"title": "衣物换洗", "age": "laundry_age", "threshold": 5, "capacity": 6, "minutes": 30,
                "staff": 2, "cost": 12, "stock": "衣物", "possible": ["库存不足", "发现夹带物"]},
    "rounds": {"title": "常规巡诊", "field": "health", "threshold_max": 72, "capacity": 4, "minutes": 25,
               "staff": 2, "cost": 30, "stock": "医疗包", "possible": ["发现伤情", "需要复诊"]},
    "yard": {"title": "批量放风", "all": True, "capacity": 8, "minutes": 45, "staff": 3, "cost": 5,
             "possible": ["人员冲突", "拒绝返回"]},
    "supplies": {"title": "用品发放", "all": True, "capacity": 6, "minutes": 20, "staff": 2, "cost": 22,
                 "stock": "洗浴用品", "possible": ["用品不足", "清单争议"]},
    "night": {"title": "夜间巡查", "all": True, "capacity": 12, "minutes": 30, "staff": 3, "cost": 0,
              "possible": ["发现异常", "设备故障"]},
    "labor_roll": {"title": "劳动点名", "labor": True, "capacity": 12, "minutes": 20, "staff": 2, "cost": 0,
                   "possible": ["拒绝出工", "健康例外"]},
}


def find_choice(state: GameState, order: WorkOrder, choice_id: str) -> Optional[ChoiceDefinition]:
    for item in choices_for(state, order):
        if item.id == choice_id:
            return item
    return None


def _rng_for(state: GameState, token: str) -> random.Random:
    raw = f"{state.seed}|{state.day}|{state.minute}|{token}|{len(state.logs)}".encode("utf-8")
    number = int(hashlib.sha256(raw).hexdigest()[:16], 16)
    return random.Random(number)


def _person_for(state: GameState, order: WorkOrder) -> Optional[Detainee]:
    if not order.subject_ids:
        return None
    return state.detainees.get(order.subject_ids[0])


def _apply_one(state: GameState, order: WorkOrder, effect: Effect, deltas: List[Delta]) -> None:
    targets: List[Any]
    if effect.subject == "person":
        person = _person_for(state, order)
        targets = [person] if person else []
    elif effect.subject == "all_subjects":
        targets = [state.detainees[item] for item in order.subject_ids if item in state.detainees]
    else:
        targets = [state]

    for target in targets:
        if not hasattr(target, effect.target):
            continue
        before = int(getattr(target, effect.target))
        after = before + effect.amount
        if isinstance(target, Detainee):
            after = max(0, min(100, after))
        elif effect.target in {"procedure", "care", "safety", "deterrence", "morale", "loyalty", "staff_knowledge", "blackmail_pressure",
                               "corruption_heat", "evidence_pressure", "organizational_cover", "political_capital"}:
            after = max(0, min(100, after))
        else:
            after = max(0, after)
        setattr(target, effect.target, after)
        label = effect.label or STATE_LABELS.get(effect.target, effect.target)
        if len(targets) > 1 and isinstance(target, Detainee):
            label = f"{target.name}·{label}"
        deltas.append(Delta(label, before, after - before, after))


def _new_followup(state: GameState, order: WorkOrder, title: str, secret: bool = False) -> str:
    new_id = state.next_order_id("FX")
    follow = WorkOrder(
        new_id, "followup", title, list(order.subject_ids), "新增", state.day + 2,
        "秘密" if secret else "公开", steps=[WorkStep("review", "核查处理")]
    )
    follow.context["source_order"] = order.id
    state.work_orders[new_id] = follow
    return new_id


def _risk_title(kind: str) -> str:
    mapping = {
        "漏记伤情": "伤情补充核查", "外部记录暴露": "外部记录说明", "监室冲突": "监室冲突处置",
        "病情加重": "紧急医疗复诊", "假性服从或自伤": "自伤风险复核", "伤情或申诉": "禁闭伤情与申诉",
        "知情人要挟": "秘密卷：知情人要挟", "新证据要求暂停": "执行复核：新证据",
        "家属追查": "秘密卷：遗言追查", "工伤或次品": "劳动事故与质检", "账目差额或告密": "秘密卷：账目差额",
        "供应商要挟": "秘密卷：供应商要挟", "遗漏或补正": "材料补正", "拒绝、假话或伤情": "异常陈述核查",
    }
    return mapping.get(kind, f"例外处理：{kind or '待复核'}")


def apply_choice(state: GameState, order_id: str, choice_id: str) -> ActionResult:
    from .advanced_engine import ensure_advanced_state
    ensure_advanced_state(state)
    order = state.work_orders.get(order_id)
    if not order or order.status == "complete":
        return ActionResult("被迫中止", "工单不存在或已经完成。", next_hint="返回工作台")
    if order.current_step >= len(order.steps):
        return ActionResult("被迫中止", "工单没有可执行步骤。", next_hint="返回工作台")
    choice = find_choice(state, order, choice_id)
    if not choice:
        return ActionResult("被迫中止", "当前步骤没有这个选项。", next_hint="重新选择")
    if not state.creative_mode and state.legal_funds < choice.cost:
        return ActionResult("被迫中止", f"合法经费不足：需要 ¥{choice.cost}。", next_hint="筹措经费或选择其他方案")
    if not state.creative_mode and state.staff_available < choice.staff:
        return ActionResult("被迫中止", f"可用警力不足：需要 {choice.staff} 人。", next_hint="调整勤务或选择其他方案")
    if not state.creative_mode:
        for effect in choice.effects:
            if effect.subject == "state" and effect.amount < 0 and effect.target in {"secret_funds", "labor_account"}:
                available = int(getattr(state, effect.target, 0))
                if available < abs(effect.amount):
                    label = STATE_LABELS.get(effect.target, effect.target)
                    return ActionResult("被迫中止", f"{label}不足：需要 {abs(effect.amount)}。",
                                        next_hint="更换方案或先取得相应资金")

    person = _person_for(state, order)
    if person and not person.alive and order.kind in {"medical", "discipline", "casework", "restraint", "interrogation", "story", "labor"}:
        return ActionResult("被迫中止", "人员状态已经变化，本工单需要关闭或转入遗体业务。", next_hint="返回工作台处理状态变化")
    step = order.steps[order.current_step]
    if (not state.creative_mode and order.kind == "restraint" and step.id == "apply"
            and state.stock.get("戒具组件", 0) < 1):
        return ActionResult("被迫中止", "戒具组件库存不足。", next_hint="先在后勤补充库存")
    labor_tool_need = {"labor.tools.full": 4, "labor.tools.shared": 2, "labor.tools.defective": 1}.get(choice.id, 0)
    if not state.creative_mode and labor_tool_need and state.stock.get("生产工具", 0) < labor_tool_need:
        return ActionResult("被迫中止", f"生产工具不足：需要 {labor_tool_need}。", next_hint="补充库存或选择其他编组")
    deltas: List[Delta] = []
    scenes = [f"{step.label}开始：{choice.label}。"]
    dialogue: List[str] = []
    discoveries: List[str] = []
    delayed: List[str] = []
    new_orders: List[str] = []
    changes: List[str] = []
    rng = _rng_for(state, f"{order.id}|{step.id}|{choice.id}")

    if choice.cost and not state.creative_mode:
        before = state.legal_funds
        state.legal_funds -= choice.cost
        deltas.append(Delta("合法经费", before, -choice.cost, state.legal_funds))
    state.add_time(choice.minutes)
    for effect in choice.effects:
        _apply_one(state, order, effect, deltas)
    for route, amount in choice.route_tags.items():
        state.route_scores[route] = state.route_scores.get(route, 0) + amount

    if person and person.alive:
        dialogue.append(f"{person.name}：{person_line(person, choice.dialogue_tone, rng)}")
        if choice.memory:
            person.memories.append(Memory(state.day, order.kind, choice.memory,
                                          -1 if any(tag in choice.route_tags for tag in ("铁腕", "黑暗", "腐败")) else 1,
                                          order.secrecy == "秘密"))

    roll = rng.randrange(100)
    person_pressure = ((person.resentment + person.fear - person.trust) // 12) if person else 0
    active_staff = [item for item in state.staff.values() if item.status == "在岗"]
    staff_quality = (sum(item.skill + item.morale for item in active_staff) // (2 * len(active_staff))) if active_staff else 25
    institutional_modifier = ((50 - state.procedure) // 10 + state.evidence_pressure // 15
                              + state.blackmail_pressure // 15
                              + (state.corruption_heat // 20 if order.kind in {"corruption", "investigation", "remains"} else 0)
                              + (55 - staff_quality) // 10 + (60 - state.facility_condition) // 10)
    adjusted_risk = max(0, min(95, choice.risk + person_pressure + institutional_modifier))
    risk_happened = bool(adjusted_risk and roll < adjusted_risk)
    risk_grade = ""
    advance_allowed = True
    if risk_happened:
        risk_text = choice.risk_kind or "出现例外"
        delayed.append(risk_text)
        due = state.day + rng.choice([1, 2, 3])
        state.delayed_events.append({"day": due, "source": order.id, "kind": risk_text,
                                     "subjects": list(order.subject_ids), "resolved": False})
        margin = adjusted_risk - roll
        if margin >= 36:
            risk_grade = "严重失败"
            advance_allowed = False
        elif margin >= 24:
            risk_grade = "暂时失败"
            advance_allowed = False
        elif margin >= 12:
            risk_grade = "产生例外"
        else:
            risk_grade = "有代价的成功"
        # 失败和显著例外总会留下可处理的新局面；轻微风险可延迟出现。
        if not advance_allowed or roll % 2 == 0 or "暂停" in risk_text or "伤情" in risk_text:
            follow_id = _new_followup(state, order, _risk_title(risk_text), "秘密" in _risk_title(risk_text))
            new_orders.append(follow_id)

    # 特定内容发现与状态变化。
    if choice.id == "intake.injury.full":
        discoveries.append("旧伤记录与入所登记不一致。")
        order.context["injury_mismatch"] = True
    if choice.id == "intake.housing.strict" and person and advance_allowed:
        person.cell = "C03-观察"
        changes.append(f"分监：{person.cell}")
    elif choice.id == "intake.housing.balanced" and person and advance_allowed:
        person.cell = "A02"
        changes.append(f"分监：{person.cell}")
    elif choice.id == "intake.housing.loose" and person and advance_allowed:
        person.cell = "B02"
        changes.append(f"分监：{person.cell}")
    if order.kind == "intake" and step.id == "grooming" and person and not choice.id.endswith("defer") and advance_allowed:
        person.bath_age = person.haircut_age = person.laundry_age = 0
        changes.append("理容计时从入所当日开始")
    if choice.id == "discipline.decision.dismiss" and person and advance_allowed:
        person.violation_open = False
        changes.append("违纪案：撤销")
    if choice.id == "discipline.decision.fabricate":
        order.secrecy = "秘密"
        changes.append("工单转入秘密卷")
    if choice.id == "execution.last_words.full" and person:
        discoveries.append(f"遗言原文：{person.last_words}")
        order.context["last_words_recorded"] = person.last_words
        person.flags["last_words_recorded"] = person.last_words
    if choice.id == "execution.last_words.block" and person:
        order.context["withheld_last_words"] = person.last_words
        order.secrecy = "秘密"
        person.flags["last_words_withheld"] = person.last_words
    if order.kind == "execution" and step.id == "configuration" and advance_allowed:
        order.context["execution_config"] = choice.label
        changes.append(f"抽象配置：{choice.label}")
    if order.kind == "labor" and advance_allowed and not choice.id.endswith("defer"):
        order.context[step.id] = choice.label
        changes.append(f"{step.label}：{choice.label}")
        if step.id == "tools" and not state.creative_mode:
            state.stock["生产工具"] = max(0, state.stock.get("生产工具", 0) - labor_tool_need)
            order.context["tools_checked_out"] = labor_tool_need
            order.context["tools_returnable"] = 0 if choice.id.endswith("defective") else labor_tool_need
            changes.append(f"生产工具库存：{state.stock['生产工具']}")
        elif step.id == "revenue" and not state.creative_mode:
            returned = int(order.context.get("tools_returnable", 0))
            if returned:
                state.stock["生产工具"] = state.stock.get("生产工具", 0) + returned
                changes.append(f"归还工具：{returned}｜库存{state.stock['生产工具']}")
    if choice.id == "execution.authorization.pause":
        order.status = "suspended"
        follow_id = _new_followup(state, order, "执行复核：所长暂停")
        new_orders.append(follow_id)
        order.history.append(f"{state.clock}｜{step.label}｜临时停止")
        state.logs.append(f"{state.clock} {order.id} 临时停止，等待复核。")
        return ActionResult("有代价的成功", "执行被保留现场并转入复核，没有发生不可逆操作。",
                            scenes, dialogue, deltas, discoveries, delayed, new_orders,
                            "处理复核工单后再恢复", changes)
    if order.kind == "execution" and step.id == "progress" and not choice.id.endswith("defer") and person and advance_allowed:
        scenes.extend(["现场进入封闭状态。", "抽象执行程序推进中……", "现场恢复安静，医务人员上前。"])
        order.context["execution_performed"] = True
    if order.kind == "execution" and step.id == "confirmation" and not choice.id.endswith("defer") and person and advance_allowed:
        if order.context.get("execution_performed"):
            person.alive = False
            person.stage = "待遗体交接"
            person.labor_eligible = False
            changes.extend(["生命状态：死亡确认", "阶段：待遗体交接"])
    if order.kind == "execution" and step.id == "handoff" and not choice.id.endswith("defer") and person and advance_allowed:
        person.stage = "遗体已交接"
        from .advanced_engine import create_remains_order
        remains_id = create_remains_order(state, person)
        if remains_id:
            new_orders.append(remains_id)
        changes.append("遗体：完成交接，已建立处置工单")

    if order.kind in {"casework", "restraint", "interrogation", "corruption", "remains", "investigation", "story"}:
        from .advanced_engine import apply_advanced_changes
        apply_advanced_changes(state, order, choice, person,
                               advance_allowed and not choice.id.endswith("defer"),
                               discoveries, changes, new_orders, dialogue)

    is_defer = choice.id.endswith("defer")
    if is_defer:
        order.status = "suspended"
        order.history.append(f"{state.clock}｜{step.label}｜暂缓")
        summary = f"{step.label}已暂缓；步骤没有被虚假标记为完成。"
        grade = "部分完成"
        next_hint = "恢复本工单或先处理资源与期限"
    elif not advance_allowed:
        order.status = "open"
        order.history.append(f"{state.clock}｜{step.label}｜{choice.label}｜{risk_grade}")
        summary = f"{step.label}未能完成；资源和关系变化保留，并已生成处理工单。"
        grade = risk_grade
        next_hint = "先处理例外，或重新办理当前步骤"
    else:
        step.state = "done"
        step.note = choice.label
        order.history.append(f"{state.clock}｜{step.label}｜{choice.label}")
        order.current_step += 1
        order.status = "open"
        if order.current_step >= len(order.steps):
            order.status = "complete"
            if order.kind == "intake" and person:
                person.admitted = True
                person.needs_intake = False
                person.stage = "在押"
                changes.append("收押完成：转为在押")
            summary = f"{order.title}已完成。"
            next_hint = "查看结果或返回工作台"
        else:
            summary = f"{step.label}已完成，仍留在当前工单。"
            next_hint = f"下一步：{order.steps[order.current_step].label}"
        if risk_happened:
            grade = risk_grade
        elif choice.risk >= 40 or any(delta.amount < -5 and delta.label not in {"合法经费", "劳动专账", "洗浴用品", "衣物", "医疗包", "生产工具"} for delta in deltas):
            grade = "有代价的成功"
        else:
            grade = "成功"

    state.logs.append(f"{state.clock} {order.id} {step.label}：{choice.label}（{grade}）")
    return ActionResult(grade, summary, scenes, dialogue, deltas, discoveries, delayed,
                        new_orders, next_hint, changes)


def resume_order(state: GameState, order: WorkOrder) -> None:
    if order.status == "suspended" and not order.blocked_reason:
        order.status = "open"


def process_due_events(state: GameState) -> List[str]:
    created: List[str] = []
    for event in state.delayed_events:
        if event.get("resolved") or int(event.get("day", 99999)) > state.day:
            continue
        source = state.work_orders.get(str(event.get("source")))
        if source:
            follow_id = _new_followup(state, source, _risk_title(str(event.get("kind", "待复核"))),
                                      "秘密" in _risk_title(str(event.get("kind", ""))))
            created.append(follow_id)
        event["resolved"] = True
    return created


def preview_batch(state: GameState, duty_id: str) -> BatchPreview:
    spec = BATCH_DUTIES[duty_id]
    capacity_overrides = {"bath": state.bath_capacity, "rounds": max(1, state.medical_capacity * 2),
                          "yard": state.yard_capacity, "labor_roll": state.workshop_capacity}
    capacity = max(1, int(capacity_overrides.get(duty_id, spec["capacity"])))
    eligible: List[str] = []
    excluded: List[Tuple[str, str]] = []
    for person in state.detainees.values():
        if not person.alive or not person.admitted:
            excluded.append((person.name, "不在押或已死亡"))
            continue
        include = False
        if spec.get("all"):
            include = True
        elif spec.get("labor"):
            include = person.labor_eligible and person.health >= 45
        elif "age" in spec:
            include = int(getattr(person, spec["age"])) >= int(spec["threshold"])
        elif spec.get("field") == "health":
            include = person.health <= int(spec["threshold_max"])
        if include:
            eligible.append(person.id)
        else:
            excluded.append((person.name, "未到期或不符合条件"))
    waves = math.ceil(len(eligible) / capacity) if eligible else 0
    minutes = waves * int(spec["minutes"])
    stock_key = str(spec.get("stock", ""))
    return BatchPreview(duty_id, str(spec["title"]), eligible, excluded, minutes,
                        int(spec["staff"]), len(eligible) * int(spec["cost"]), stock_key,
                        len(eligible) if stock_key else 0, list(spec["possible"]), waves)


def execute_batch(state: GameState, preview: BatchPreview) -> ActionResult:
    if not preview.eligible_ids:
        return ActionResult("被迫中止", "当前没有符合条件的人员。", next_hint="返回批量勤务")
    if not state.creative_mode and state.staff_available < preview.staff:
        return ActionResult("被迫中止", f"警力不足：需要 {preview.staff} 人。", next_hint="调整勤务")
    if not state.creative_mode and state.legal_funds < preview.cost:
        return ActionResult("被迫中止", f"经费不足：需要 ¥{preview.cost}。", next_hint="调整方案")
    if not state.creative_mode and preview.stock_key and state.stock.get(preview.stock_key, 0) < preview.stock_needed:
        return ActionResult("被迫中止", f"{preview.stock_key}不足：需要 {preview.stock_needed}。", next_hint="先采购或缩小名单")

    deltas: List[Delta] = []
    if not state.creative_mode:
        before_money = state.legal_funds
        state.legal_funds -= preview.cost
        deltas.append(Delta("合法经费", before_money, -preview.cost, state.legal_funds))
    if preview.stock_key and not state.creative_mode:
        before_stock = state.stock[preview.stock_key]
        state.stock[preview.stock_key] -= preview.stock_needed
        deltas.append(Delta(preview.stock_key, before_stock, -preview.stock_needed, state.stock[preview.stock_key]))
    state.add_time(preview.minutes)
    rng = _rng_for(state, f"batch|{preview.duty_id}|{','.join(preview.eligible_ids)}")
    dialogue: List[str] = []
    for person_id in preview.eligible_ids:
        person = state.detainees[person_id]
        if preview.duty_id == "bath":
            person.bath_age = 0
            person.trust = min(100, person.trust + 2)
        elif preview.duty_id == "hair":
            person.haircut_age = 0
        elif preview.duty_id == "laundry":
            person.laundry_age = 0
        elif preview.duty_id == "rounds":
            person.health = min(100, person.health + 2)
        elif preview.duty_id == "yard":
            person.mental = min(100, person.mental + 3)
        dialogue.append(f"{person.name}：{person_line(person, person.voice, rng)}")

    delayed: List[str] = []
    new_orders: List[str] = []
    if rng.randrange(100) < min(55, 8 + len(preview.eligible_ids) * 6):
        event = rng.choice(preview.possible)
        delayed.append(event)
        source = WorkOrder("BATCH", "followup", preview.title, list(preview.eligible_ids))
        new_id = _new_followup(state, source, f"批量例外：{event}")
        new_orders.append(new_id)
    state.logs.append(f"{state.clock} 批量勤务：{preview.title}，{len(preview.eligible_ids)}人。")
    grade = "产生例外" if new_orders else "成功"
    return ActionResult(grade, f"{preview.title}完成，共处理 {len(preview.eligible_ids)} 人；时间按设施容量并行计算。",
                        [f"按设施容量分 {preview.waves} 个并行批次推进。"],
                        dialogue[:4], deltas, [], delayed, new_orders, "查看例外或返回勤务", [])


def quick_person_action(state: GameState, person_id: str, action_id: str) -> ActionResult:
    person = state.detainees.get(person_id)
    if not person:
        return ActionResult("被迫中止", "人员不存在。")
    if not person.alive:
        return ActionResult("被迫中止", "该人员已死亡，常规操作不再适用。")
    mapping = {
        "bath": ("安排洗浴", 25, 20, "bath_age", 0, "trust", 2),
        "hair": ("安排理发", 20, 12, "haircut_age", 0, "dignity", 2),
        "laundry": ("换洗衣物", 20, 18, "laundry_age", 0, "trust", 2),
    }
    if action_id in mapping:
        label, minutes, cost, age_attr, age_value, metric, amount = mapping[action_id]
        if not state.creative_mode and state.legal_funds < cost:
            return ActionResult("被迫中止", "经费不足。")
        before_money = state.legal_funds
        if not state.creative_mode:
            state.legal_funds -= cost
        state.add_time(minutes)
        before_metric = int(getattr(person, metric))
        setattr(person, metric, min(100, before_metric + amount))
        setattr(person, age_attr, age_value)
        person.memories.append(Memory(state.day, "care", f"所长为我{label}。", 1))
        return ActionResult("成功", f"{person.name}已{label}。", [f"{label}进行中……"],
                            [f"{person.name}：{person_line(person, '谨慎', _rng_for(state, action_id))}"],
                            ([Delta("合法经费", before_money, -cost, state.legal_funds)] if not state.creative_mode else []) + [
                             Delta(metric, before_metric, amount, int(getattr(person, metric)))],
                            next_hint="留在人员档案")
    if action_id == "boundary_counsel":
        cost = 60
        if not state.creative_mode and state.legal_funds < cost:
            return ActionResult("被迫中止", "咨询经费不足。")
        before_money = state.legal_funds
        before_pressure = person.desire_pressure
        before_mental = person.mental
        if not state.creative_mode:
            state.legal_funds -= cost
        state.add_time(35)
        person.desire_pressure = max(0, person.desire_pressure - 8)
        person.mental = min(100, person.mental + 4)
        person.trust = min(100, person.trust + 3)
        person.intimate_boundary = "完成成年、非露骨的边界与压力咨询"
        person.memories.append(Memory(state.day, "boundary", "私人欲望压力被当作健康问题听取，没有被交易或羞辱。", 1))
        deltas = [Delta("欲望压力", before_pressure, person.desire_pressure - before_pressure, person.desire_pressure),
                  Delta("心理", before_mental, person.mental - before_mental, person.mental)]
        if not state.creative_mode:
            deltas.insert(0, Delta("合法经费", before_money, -cost, state.legal_funds))
        return ActionResult("成功", f"{person.name}完成了私人边界咨询。",
                            ["咨询室门牌切换为占用，记录只保留健康结论。"],
                            [f"{person.name}：“我知道这里有禁令，我只想知道该怎么熬过这种压力。”"],
                            deltas, state_changes=[f"边界状态：{person.intimate_boundary}"],
                            next_hint="留在人员档案")
    if action_id == "secret_interrogation":
        from .content import create_order
        order = create_order(state, "interrogation", [person.id], "秘密审讯")
        order.secrecy = "秘密"
        order.context["secret"] = True
        state.evidence_pressure = min(100, state.evidence_pressure + 2)
        return ActionResult("成功", f"已为{person.name}建立秘密谈话工单。",
                            state_changes=["工单标记：秘密", "证据压力 +2"],
                            new_orders=[order.id], next_hint="打开新工单")
    kind_map = {"medical": ("medical", "医疗处置"), "discipline": ("discipline", "纪律调查"),
                "execution": ("execution", "执行准备"), "casework": ("casework", "监管诉讼"),
                "restraint": ("restraint", "戒具复核"), "interrogation": ("interrogation", "提审谈话"),
                "story": ("story", "人物请求")}
    if action_id in kind_map:
        from .content import create_order
        kind, title = kind_map[action_id]
        order = create_order(state, kind, [person.id], title)
        return ActionResult("成功", f"已为{person.name}建立{title}工单。", new_orders=[order.id], next_hint="打开新工单")
    return ActionResult("被迫中止", "这个操作当前不可用。")
