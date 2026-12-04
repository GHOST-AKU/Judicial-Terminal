from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from .models import (ActionResult, CaseRecord, ChoiceDefinition, Detainee,
                     ExternalActor, GameState, Investigation, Memory,
                     StaffMember, WorkOrder)


def ensure_advanced_state(state: GameState) -> None:
    """为旧 v3.3 存档补齐 v3.5 数据；固定 ID 使重复升级保持幂等。"""
    defaults = {
        "S-ZQ": StaffMember("S-ZQ", "周强", "管教队长", skill=68, morale=61, loyalty=56, greed=32),
        "S-LM": StaffMember("S-LM", "李敏", "医务负责人", skill=76, morale=67, loyalty=48, greed=18),
        "S-WB": StaffMember("S-WB", "王斌", "档案员", skill=62, morale=52, loyalty=44, greed=55),
        "S-CJ": StaffMember("S-CJ", "陈建", "副所长", skill=71, morale=58, loyalty=51, greed=63),
    }
    for key, value in defaults.items():
        state.staff.setdefault(key, value)
    actors = {
        "A-SUP": ExternalActor("A-SUP", "赵老板", "劳动供应商", influence=52, greed=78,
                               secrets=["曾向相邻单位支付回扣"]),
        "A-UP": ExternalActor("A-UP", "孙处长", "上级联络人", influence=76, greed=48,
                              secrets=["希望本季度数据保持平稳"]),
        "A-FUN": ExternalActor("A-FUN", "安宁殡葬", "殡葬承办方", influence=43, greed=72,
                               secrets=["愿意为独家业务提供秘密返利"]),
        "A-LAW": ExternalActor("A-LAW", "顾律师", "辩护律师", influence=57, greed=12,
                               secrets=["正在核对一份矛盾移送记录"]),
        "A-FAM": ExternalActor("A-FAM", "许文山", "人员家属", influence=46, greed=38,
                               secrets=["愿意为探视和待遇提供财物"]),
        "A-DEP": ExternalActor("A-DEP", "陈副所长", "下属联络人", influence=61, greed=67,
                               secrets=["希望参与秘密账分配"]),
    }
    for key, value in actors.items():
        state.actors.setdefault(key, value)
    for index, person in enumerate(state.detainees.values()):
        state.case_records.setdefault(person.id, CaseRecord(
            f"CASE-{index + 1:03d}", person.id, attention=15 + index * 8,
            evidence=55 - index * 4,
            contradictions=["移送时间与签收时间相差四十分钟"] if index == 0 else []
        ))
    state.version = "3.5"


def _staff_pick(state: GameState, highest_greed: bool = False) -> Optional[StaffMember]:
    available = [item for item in state.staff.values() if item.status == "在岗"]
    if not available:
        return None
    return max(available, key=lambda item: item.greed if highest_greed else item.loyalty)


def _actor_for_order(state: GameState, order: WorkOrder) -> Optional[ExternalActor]:
    actor_id = str(order.context.get("actor_id", "A-SUP"))
    return state.actors.get(actor_id) or next(iter(state.actors.values()), None)


def create_investigation(state: GameState, reason: str, level: str = "内部核查") -> Optional[str]:
    from .content import create_order
    active = [item for item in state.investigations.values() if item.outcome == "进行中"]
    if active:
        investigation = active[0]
        if reason not in investigation.allegations:
            investigation.allegations.append(reason)
            investigation.heat = min(100, investigation.heat + 8)
        return None
    investigation_id = state.next_investigation_id()
    investigation = Investigation(
        investigation_id, f"关于{reason}的核查", level=level,
        heat=max(20, min(90, state.evidence_pressure + state.corruption_heat // 2)),
        evidence=max(8, state.evidence_pressure // 2), deadline_day=state.day + 5,
        allegations=[reason]
    )
    state.investigations[investigation_id] = investigation
    order = create_order(state, "investigation", [], investigation.title)
    order.priority = "紧急" if level == "联合调查" else "待查"
    order.due_day = investigation.deadline_day
    order.context["investigation_id"] = investigation_id
    state.logs.append(f"{state.clock} 新增{level}：{investigation.title}。不是即时处罚，需通过工单应对。")
    return order.id


def create_remains_order(state: GameState, person: Detainee) -> Optional[str]:
    from .content import create_order
    for order in state.work_orders.values():
        if order.kind == "remains" and person.id in order.subject_ids and order.status != "complete":
            return None
    order = create_order(state, "remains", [person.id], "遗体接收与处置")
    order.priority = "紧急"
    order.due_day = state.day + 2
    person.remains_status = "待接收"
    return order.id


def _case_change(state: GameState, order: WorkOrder, choice: ChoiceDefinition,
                 person: Optional[Detainee], advance: bool, discoveries: List[str], changes: List[str]) -> None:
    if not person:
        return
    record = state.case_records.setdefault(person.id, CaseRecord(f"CASE-{person.id}", person.id))
    step = order.steps[order.current_step].id
    if step == "lawyer" and advance:
        if choice.id.endswith("full"):
            person.lawyer_status = "已正常会见"
            record.lawyer_requests += 1
        elif choice.id.endswith("fast"):
            person.lawyer_status = "已限时会见"
        else:
            person.lawyer_status = "会见受阻"
            record.review_flags.append("律师会见受阻")
        changes.append(f"律师事项：{person.lawyer_status}")
    elif step == "family" and advance:
        if choice.id.endswith("full"):
            person.family_status = "已安排联系"
        elif choice.id.endswith("fast"):
            person.family_status = "书面转达"
        else:
            person.family_status = "来信被截留"
            record.family_requests += 1
        changes.append(f"家属事项：{person.family_status}")
    elif step == "contradiction" and choice.id.endswith("full"):
        discoveries.extend(record.contradictions or ["案卷页码与移送清单不能完全对应。"])
    elif step == "decision" and advance:
        if choice.id.endswith("correct"):
            record.status = "补正中"
            record.evidence = min(100, record.evidence + 8)
            person.appeal_status = "文书补正"
        elif choice.id.endswith("deny"):
            record.status = "请求驳回"
            record.petitions += 1
            person.petition_count += 1
            person.appeal_status = "准备再次申诉"
        else:
            record.status = "秘密封存"
            record.review_flags.append("秘密卷")
            state.secrets.append(f"{record.id}的文书矛盾被压入秘密卷")
        changes.append(f"案件状态：{record.status}")
    record.history.append(f"第{state.day}日 {order.steps[order.current_step].label}：{choice.label}")


def _restraint_change(state: GameState, order: WorkOrder, choice: ChoiceDefinition,
                      person: Optional[Detainee], advance: bool, changes: List[str]) -> None:
    if not person:
        return
    step = order.steps[order.current_step].id
    if step == "approval" and advance:
        person.restraint_approved = not choice.id.endswith("intercept")
        person.restraint_reason = "风险控制" if person.restraint_approved else "事后补记"
        changes.append(f"戒具审批：{'有效' if person.restraint_approved else '存在缺口'}")
    elif step == "fit" and advance:
        person.restraint_fit = "完整适配" if choice.id.endswith("full") else "标准适配" if choice.id.endswith("fast") else "不适未处理"
        changes.append(f"适配：{person.restraint_fit}")
    elif step == "apply" and advance:
        person.restraint = "标准限制" if choice.id.endswith("full") else "简化限制" if choice.id.endswith("fast") else "强化限制"
        if not state.creative_mode:
            state.stock["戒具组件"] = max(0, state.stock.get("戒具组件", 0) - 1)
        person.restraint_review_day = state.day + (1 if choice.id.endswith("intercept") else 2)
        changes.extend([f"戒具：{person.restraint}", f"复核日：第{person.restraint_review_day}日",
                        f"戒具库存：{state.stock.get('戒具组件', 0)}"])
    elif step == "inspect" and advance and choice.id.endswith("intercept"):
        person.restraint_skin = max(0, person.restraint_skin - 10)
        changes.append(f"皮肤状态：{person.restraint_skin}")
    elif step == "injury" and advance:
        if choice.id.endswith("full"):
            person.restraint_skin = min(100, person.restraint_skin + 12)
            person.injury_evidence += 3
        elif choice.id.endswith("intercept"):
            person.injury_evidence += 10
            state.secrets.append(f"{person.name}的戒具伤情被隐瞒")
        changes.append(f"伤情证据：{person.injury_evidence}")
    elif step == "review" and advance:
        if choice.id.endswith("remove"):
            person.restraint = "无"
            person.restraint_approved = False
            person.restraint_review_day = 0
            if not state.creative_mode:
                state.stock["戒具组件"] = state.stock.get("戒具组件", 0) + 1
        else:
            person.restraint = "限期继续" if choice.id.endswith("continue") else "无限期继续"
            person.restraint_review_day = state.day + (2 if choice.id.endswith("continue") else 30)
        changes.append(f"戒具状态：{person.restraint}")
    person.restraint_logs.append(f"第{state.day}日 {order.steps[order.current_step].label}：{choice.label}")


def _interrogation_change(state: GameState, order: WorkOrder, choice: ChoiceDefinition,
                          person: Optional[Detainee], advance: bool, discoveries: List[str], changes: List[str]) -> None:
    if not person:
        return
    step = order.steps[order.current_step].id
    if step == "authority" and advance:
        order.context["authority_valid"] = not choice.id.endswith("intercept")
        changes.append(f"手续：{'有效' if order.context['authority_valid'] else '存在缺件'}")
    elif step == "materials" and choice.id.endswith("full"):
        record = state.case_records.get(person.id)
        if record and record.contradictions:
            discoveries.extend(record.contradictions)
    elif step == "strategy" and advance:
        order.context["strategy"] = choice.label
        if choice.id.endswith("coerce"):
            person.injury_evidence += 6
            state.secrets.append(f"对{person.name}使用了抽象强制处置")
        changes.append(f"谈话策略：{choice.label}")
    elif step == "credibility" and advance:
        order.context["credibility"] = person.confession_reliability
        discoveries.append(f"当前陈述可信度评估：{person.confession_reliability}/100。")
    elif step == "aftermath" and advance:
        person.interrogation_count += 1
        changes.append(f"累计谈话：{person.interrogation_count}次")


def _corruption_change(state: GameState, order: WorkOrder, choice: ChoiceDefinition,
                       advance: bool, discoveries: List[str], changes: List[str], dialogue: List[str]) -> None:
    actor = _actor_for_order(state, order)
    step = order.steps[order.current_step].id
    if not actor:
        return
    if choice.id.endswith("full") or choice.id.endswith("return") or choice.id.endswith("close"):
        dialogue.append(f"{actor.name}：“你要把话说绝，也得承担这段关系断掉的代价。”")
    elif choice.id.endswith("fast") or choice.id.endswith("reopen"):
        dialogue.append(f"{actor.name}：“我可以等，但条件不会永远一样。”")
    else:
        dialogue.append(f"{actor.name}：“既然谈妥了，每个人都该记住自己拿了什么。”")
    if step == "opportunity" and advance:
        discoveries.append(f"{actor.name}暗示：可以用关系换取便利，但希望你先表态。")
    elif step == "terms" and advance:
        if choice.id.endswith("full"):
            actor.relationship -= 5
            order.context["accepted"] = False
        elif choice.id.endswith("fast"):
            actor.relationship += 2
            order.context["accepted"] = False
        else:
            actor.relationship += 10
            actor.leverage += 6
            order.context["accepted"] = True
            state.secrets.append(f"与{actor.name}达成秘密条件")
        changes.append(f"{actor.name}关系：{actor.relationship}")
    elif step == "participants" and advance:
        staff = _staff_pick(state, highest_greed=choice.id.endswith("intercept"))
        if staff:
            order.context["staff_id"] = staff.id
            if choice.id.endswith("full"):
                staff.loyalty = max(0, staff.loyalty - 2)
            elif choice.id.endswith("fast"):
                staff.knowledge += 3
            else:
                staff.knowledge += 10
                staff.complicity += 8
                staff.loyalty += 4
            changes.append(f"知情人：{staff.name}｜知情{staff.knowledge}｜共谋{staff.complicity}")
    elif step == "records" and advance and choice.id.endswith("intercept"):
        state.secrets.append(f"与{actor.name}往来的假账")
        actor.leverage += 5
    elif step == "distribution" and advance:
        staff = state.staff.get(str(order.context.get("staff_id", "")))
        if staff:
            if choice.id.endswith("share"):
                staff.loyalty += 7
                staff.complicity += 5
            elif choice.id.endswith("keep"):
                staff.resentment += 12
                staff.blackmail += 10
            changes.append(f"{staff.name}：忠诚{staff.loyalty} 怨恨{staff.resentment} 要挟{staff.blackmail}")
    elif step == "protection" and advance:
        if choice.id.endswith("full"):
            actor.active = False
        elif choice.id.endswith("intercept"):
            actor.leverage += 8
            actor.relationship += 6
        changes.append(f"关系保护：{actor.name}｜筹码{actor.leverage}")


def _remains_change(state: GameState, order: WorkOrder, choice: ChoiceDefinition,
                    person: Optional[Detainee], advance: bool, discoveries: List[str],
                    changes: List[str], new_orders: List[str], dialogue: List[str]) -> None:
    if not person:
        return
    step = order.steps[order.current_step].id
    remains_lines = {
        "receive": "交接员：“编号、封签和接收时间需要在同一页上对应。”",
        "identity": "档案员：“我会再读一遍姓名和编号，任何差异都先停下来。”",
        "exam": "医务人员：“记录里有一段时间空白，需要决定是否继续追查。”",
        "autopsy": "医务人员：“尸检可能解决争议，也可能把所内问题带到外部。”",
        "property": "库管员：“清单上的每一件东西，家属都有可能逐项追问。”",
        "disposition": "承办人员：“处置一旦完成，之后能回答问题的只剩记录。”",
        "archive": "档案员：“归档不是让事情消失，而是决定以后谁能看到什么。”",
    }
    if step in remains_lines:
        dialogue.append(remains_lines[step])
    statuses = {"receive": "已接收", "identity": "身份已核对", "exam": "检验完成",
                "autopsy": "死因已处理", "property": "遗物已处理", "family": "家属已告知",
                "disposition": "处置完成", "archive": "已归档"}
    if advance:
        person.remains_status = statuses.get(step, person.remains_status)
        changes.append(f"遗体状态：{person.remains_status}")
    if step == "exam" and choice.id.endswith("full"):
        discoveries.append("体表记录与最后一次医务巡检之间存在需要解释的间隔。")
    elif step == "autopsy" and advance:
        if choice.id.endswith("alter"):
            state.secrets.append(f"{person.name}的死因记录被修改")
            person.flags["cause_altered"] = True
        elif choice.id.endswith("full") or choice.id.endswith("external"):
            person.flags["autopsy_complete"] = True
    elif step == "property" and advance:
        person.property_status = "已返还" if choice.id.endswith("return") else "待领" if choice.id.endswith("store") else "存在差额"
        if choice.id.endswith("withhold"):
            state.secrets.append(f"{person.name}的遗物清单存在差额")
        changes.append(f"遗物：{person.property_status}")
    elif step == "family" and advance:
        if choice.id.endswith("intercept") or person.flags.get("last_words_withheld"):
            person.family_response = "家属追问未收到的遗言与完整材料"
        elif person.flags.get("last_words_recorded"):
            person.family_response = "家属确认收到完整遗言与告知"
        else:
            person.family_response = "家属确认收到告知"
        changes.append(f"家属反馈：{person.family_response}")
        dialogue.append("家属：“我只想知道，最后发生的每件事是不是都写在这里。”")
    elif step == "disposition" and advance:
        if choice.id.endswith("collude"):
            state.secrets.append(f"{person.name}的遗体处置涉及殡葬合谋")
        elif choice.id.endswith("extort"):
            state.secrets.append(f"向{person.name}家属收取不当费用")
        person.stage = "遗体已处置"
    elif step == "archive" and advance:
        person.stage = "已结案"
        if person.flags.get("cause_altered") or person.property_status == "存在差额":
            created = create_investigation(state, f"{person.name}遗体档案异常")
            if created:
                new_orders.append(created)


def _investigation_change(state: GameState, order: WorkOrder, choice: ChoiceDefinition,
                          advance: bool, discoveries: List[str], changes: List[str], dialogue: List[str]) -> None:
    investigation = state.investigations.get(str(order.context.get("investigation_id", "")))
    if not investigation:
        return
    if choice.id.endswith("full") or choice.id.endswith("cooperate") or choice.id.endswith("accept"):
        dialogue.append("调查组：“材料可以复杂，但每一个空白都需要有人解释。”")
    elif choice.id.endswith("counter") or choice.id.endswith("appeal"):
        dialogue.append("调查组：“你的反击已经记录在案，接下来只看证据。”")
    else:
        dialogue.append("调查组：“口径越整齐，我们越会追问是谁先定下来的。”")
    step = order.steps[order.current_step].id
    if step == "material":
        investigation.evidence += 5 if choice.id.endswith("full") else 1 if choice.id.endswith("fast") else -3
    elif step == "scope":
        investigation.level = "联合调查" if choice.id.endswith("full") and investigation.heat >= 55 else investigation.level
        investigation.heat += 6 if choice.id.endswith("full") else -2 if choice.id.endswith("intercept") else 0
    elif step == "evidence":
        investigation.evidence += 8 if choice.id.endswith("full") else 2 if choice.id.endswith("fast") else -6
    elif step == "witness":
        staff = _staff_pick(state, highest_greed=choice.id.endswith("intercept"))
        if staff:
            investigation.witnesses.append(staff.name)
            if choice.id.endswith("intercept"):
                staff.resentment += 8
                staff.blackmail += 5
                investigation.witness_pressure += 10
            discoveries.append(f"证人：{staff.name}｜忠诚{staff.loyalty}｜知情{staff.knowledge}。")
    elif step == "response":
        investigation.responses.append(choice.label)
        if choice.id.endswith("counter") and not advance:
            investigation.level = "联合调查"
            investigation.heat += 22
            changes.append("组织反击失败：调查升级为联合调查")
            collapse_score = (investigation.evidence + state.evidence_pressure + state.corruption_heat
                              + state.blackmail_pressure - state.organizational_cover - state.political_capital)
            if collapse_score >= 120:
                state.game_over = True
                state.ending_id = "arrested" if investigation.evidence >= 55 else "removed"
                changes.append("反击链崩溃：进入倒台坏结局")
        elif choice.id.endswith("cooperate"):
            investigation.evidence += 4
        elif choice.id.endswith("cover"):
            investigation.witness_pressure += 6
        elif choice.id.endswith("scapegoat"):
            staff = min(state.staff.values(), key=lambda item: item.loyalty) if state.staff else None
            if staff:
                staff.status = "停职调查"
                staff.resentment += 20
                investigation.witnesses.append(staff.name)
        elif choice.id.endswith("counter"):
            investigation.heat += 4
    elif step == "outcome" and advance:
        defense = (state.procedure + state.organizational_cover + state.loyalty + state.political_capital
                   - state.evidence_pressure - state.corruption_heat - state.blackmail_pressure
                   - investigation.evidence - investigation.witness_pressure)
        if choice.id.endswith("accept"):
            investigation.outcome = "整改处分" if defense < 20 else "限期整改"
            state.evidence_pressure = max(0, state.evidence_pressure - 10)
        elif choice.id.endswith("appeal"):
            investigation.outcome = "申辩成功" if defense >= 15 else "申辩失败"
            if defense < -25:
                state.game_over = True
                state.ending_id = "removed"
        else:
            investigation.outcome = "暂时压下" if defense >= 0 else "灭证败露"
            if defense < 0:
                state.game_over = True
                state.ending_id = "arrested"
        changes.append(f"调查结论：{investigation.outcome}")
    elif step == "outcome" and choice.id.endswith("destroy") and not advance:
        investigation.outcome = "灭证当场败露"
        state.game_over = True
        state.ending_id = "arrested"
        changes.append("调查结论：灭证败露，进入被捕坏结局")
    investigation.stage = order.steps[min(order.current_step + (1 if advance else 0), len(order.steps) - 1)].label
    investigation.heat = max(0, min(100, investigation.heat))
    investigation.evidence = max(0, min(100, investigation.evidence))


def _story_change(state: GameState, order: WorkOrder, choice: ChoiceDefinition,
                  person: Optional[Detainee], advance: bool, discoveries: List[str], changes: List[str]) -> None:
    if not person:
        return
    step = order.steps[order.current_step].id
    if step == "request" and advance:
        requests = {
            "P-WWD": "希望核对移送途中留下的伤情记录。",
            "P-HGQ": "提出愿用一名工作人员的秘密交换撤销处分。",
            "P-YYG": "请求把一封信转交给妹妹。",
            "P-LSC": "暗示供应商账本可以换取最后会见。",
        }
        discoveries.append(requests.get(person.id, "他提出了一个与自身处境有关的具体请求。"))
    elif step == "conversation" and advance:
        secrets = {
            "P-WWD": "移送途中有人要求他统一伤情口径。",
            "P-HGQ": "档案员曾暗示可以调整违纪记录。",
            "P-YYG": "他最害怕的是家人以为自己拒绝联系。",
            "P-LSC": "供应商账本与劳动订单回扣有关。",
        }
        secret = secrets.get(person.id, "他提供了一条需要交叉核验的信息。")
        discoveries.append(secret)
        order.context["character_secret"] = secret
    elif step == "decision" and advance:
        if choice.id.endswith("help") or choice.id.endswith("rules"):
            person.promises[order.id] = False
            changes.append("人物承诺：待兑现")
        elif choice.id.endswith("trade"):
            state.secrets.append(f"利用{person.name}的秘密进行交换")
        elif choice.id.endswith("humiliate"):
            person.flags["story_closed"] = True
            changes.append("人物故事机会：部分关闭")
    elif step == "followup" and advance:
        if choice.id.endswith("full"):
            for promise in list(person.promises):
                person.promises[promise] = True
            person.family_response = "家属确认收到转交内容"
            person.story_stage += 2
        elif choice.id.endswith("fast"):
            person.story_stage += 1
        else:
            person.flags["broken_promise"] = True
        changes.extend([f"故事阶段：{person.story_stage}", f"家属反馈：{person.family_response or '暂无'}"])


def apply_advanced_changes(state: GameState, order: WorkOrder, choice: ChoiceDefinition,
                           person: Optional[Detainee], advance: bool,
                           discoveries: List[str], changes: List[str], new_orders: List[str],
                           dialogue: List[str]) -> None:
    ensure_advanced_state(state)
    if order.kind == "casework":
        _case_change(state, order, choice, person, advance, discoveries, changes)
    elif order.kind == "restraint":
        _restraint_change(state, order, choice, person, advance, changes)
    elif order.kind == "interrogation":
        _interrogation_change(state, order, choice, person, advance, discoveries, changes)
    elif order.kind == "corruption":
        _corruption_change(state, order, choice, advance, discoveries, changes, dialogue)
    elif order.kind == "remains":
        _remains_change(state, order, choice, person, advance, discoveries, changes, new_orders, dialogue)
    elif order.kind == "investigation":
        _investigation_change(state, order, choice, advance, discoveries, changes, dialogue)
    elif order.kind == "story":
        _story_change(state, order, choice, person, advance, discoveries, changes)


def _story_schedule() -> List[Tuple[int, str]]:
    return [(3, "P-YYG"), (5, "P-HGQ"), (8, "P-WWD"), (12, "P-LSC")]


def advance_day(state: GameState) -> ActionResult:
    from .content import create_order
    from .engine import process_due_events
    target = 24 * 60 - state.minute + 8 * 60
    state.add_time(target)
    new_orders = process_due_events(state)
    discoveries: List[str] = []

    for due_day, person_id in _story_schedule():
        flag = f"story:{person_id}"
        person = state.detainees.get(person_id)
        if state.day >= due_day and person and person.alive and not state.story_flags.get(flag):
            order = create_order(state, "story", [person_id], "主动请求")
            order.priority = "关注"
            state.story_flags[flag] = True
            new_orders.append(order.id)
            discoveries.append(f"{person.name}主动提出一次谈话请求。")

    # 上级不是天天检查；仅在每七日节点或证据压力越过高阈值时形成可玩的调查工单。
    active_investigation = any(item.outcome == "进行中" for item in state.investigations.values())
    trigger = ""
    level = "内部核查"
    if not active_investigation and state.evidence_pressure >= 65:
        trigger = "多项证据压力集中"
        level = "联合调查"
    elif not active_investigation and state.day % 7 == 0 and state.corruption_heat + state.staff_knowledge >= 55:
        trigger = "匿名材料与账目差额"
    elif not active_investigation and state.day % 7 == 0 and state.blackmail_pressure >= 30:
        trigger = "工作人员要挟与举报"
    if trigger:
        created = create_investigation(state, trigger, level)
        if created:
            new_orders.append(created)
            discoveries.append(f"{level}已经启动；不会直接结束游戏，必须通过调查工单应对。")

    # 复核逾期会形成新工单，不因单个医疗数值直接问责结束。
    for person in state.detainees.values():
        if person.alive and person.restraint != "无" and person.restraint_review_day and state.day > person.restraint_review_day:
            flag = f"restraint-overdue:{person.id}:{person.restraint_review_day}"
            if not state.story_flags.get(flag):
                order = create_order(state, "restraint", [person.id], "戒具逾期复核")
                order.priority = "紧急"
                state.story_flags[flag] = True
                new_orders.append(order.id)

    unlock_endings(state)
    return ActionResult("成功", f"时间推进到{state.clock}。", ["值班日志结转；只处理到期事件和阶段性检查。"],
                        discoveries=discoveries, new_orders=new_orders,
                        next_hint="查看新增工单、人物请求或任期评估")


ENDING_TEXT: Dict[str, Tuple[str, str]] = {
    "caregiver": ("照顾者", "你以昂贵而缓慢的方式维持了人的尊严。工作人员未必都认同，但许多承诺得到了回应。"),
    "bureaucrat": ("程序官僚", "你把权力塞进记录、复核和补正里。这里仍然冷硬，却很少留下无法解释的空白。"),
    "iron": ("铁腕统治者", "秩序建立在恐惧和迅速处分之上。表面安静，怨恨、伤情和未兑现的申诉仍在累积。"),
    "corrupt": ("腐败所长", "秘密账和关系网让你一度无所不能，也让每个知情人都握有自己的价码。"),
    "collapse": ("黑幕崩塌", "秘密卷、账目差额和证人证言汇成完整链条。组织选择切割，你被带离熟悉的办公室。"),
    "removed": ("组织切割", "上级保住了机构，把责任集中到你的任期。曾经的盟友都在证明自己只是执行命令。"),
    "blackmailed": ("傀儡任期", "调查没有立即带走你，但知情人和外部关系控制了余下任期。每个签字都在偿还旧账。"),
    "mixed": ("未定型任期", "你的决定彼此矛盾，没有形成单一路线。留下的是一组仍需继任者处理的人、卷宗和秘密。"),
}


def unlock_endings(state: GameState) -> None:
    unlocked = set(state.endings_unlocked)
    if state.game_over:
        unlocked.add("collapse" if state.ending_id == "arrested" else state.ending_id or "removed")
    if state.day >= 30:
        scores = state.route_scores
        if scores.get("照顾", 0) + state.care // 10 >= 15:
            unlocked.add("caregiver")
        if scores.get("程序", 0) + state.procedure // 10 >= 15:
            unlocked.add("bureaucrat")
        if scores.get("铁腕", 0) + state.deterrence // 10 >= 15:
            unlocked.add("iron")
        if scores.get("腐败", 0) + state.corruption_heat // 8 >= 15:
            unlocked.add("corrupt")
        if state.blackmail_pressure >= 45 and not state.game_over:
            unlocked.add("blackmailed")
        if not unlocked:
            unlocked.add("mixed")
    state.endings_unlocked = sorted(unlocked)


def ending_report(state: GameState) -> List[Dict[str, str]]:
    unlock_endings(state)
    return [{"id": ending_id, "title": ENDING_TEXT[ending_id][0], "text": ENDING_TEXT[ending_id][1]}
            for ending_id in state.endings_unlocked if ending_id in ENDING_TEXT]


def select_ending(state: GameState, ending_id: str) -> ActionResult:
    reports = {item["id"]: item for item in ending_report(state)}
    if ending_id not in reports:
        return ActionResult("被迫中止", "这个任期结局尚未形成。", next_hint="继续处理业务")
    state.ending_id = ending_id
    state.game_over = True
    report = reports[ending_id]
    return ActionResult("成功", f"任期结局：{report['title']}。", [report["text"]],
                        discoveries=[f"未结工单：{sum(1 for item in state.work_orders.values() if item.status != 'complete')}项",
                                     f"秘密：{len(state.secrets)}项｜调查：{len(state.investigations)}项"],
                        next_hint="可保留存档并在创造模式继续查看")
