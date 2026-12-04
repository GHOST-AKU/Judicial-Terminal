from __future__ import annotations

import random
from typing import Dict, List, Tuple

from .models import (CaseRecord, ChoiceDefinition, Detainee, Effect, ExternalActor,
                     GameState, StaffMember, WorkOrder, WorkStep)


WORKFLOW_STEPS: Dict[str, List[Tuple[str, str]]] = {
    "intake": [
        ("identity", "身份材料"), ("statement", "本人陈述"), ("injury", "体检伤情"),
        ("property", "财物清点"), ("grooming", "衣被理容"), ("rights", "权利告知"),
        ("housing", "决定分监"),
    ],
    "medical": [
        ("screen", "风险筛查"), ("statement", "本人陈述"), ("exam", "检查项目"),
        ("grade", "判断等级"), ("care", "处置方案"), ("followup", "安排复诊"),
    ],
    "discipline": [
        ("clue", "登记线索"), ("evidence", "查看证据"), ("statement", "听取陈述"),
        ("conflict", "处理矛盾"), ("decision", "作出处理"), ("review", "告知复核"),
    ],
    "execution": [
        ("order", "接收命令"), ("team", "组建班组"), ("identity", "复核身份"),
        ("last_words", "最后会见"), ("configuration", "限制配置"), ("position", "现场就位"),
        ("authorization", "最终授权"), ("progress", "执行演出"), ("confirmation", "死亡确认"),
        ("handoff", "遗体交接"),
    ],
    "labor": [
        ("contract", "承接订单"), ("product", "选择产品"), ("eligibility", "审核人员"),
        ("tools", "编组工具"), ("quota", "设置指标"), ("production", "生产处置"),
        ("quality", "质量验收"), ("revenue", "分配收入"),
    ],
}


def steps_for(kind: str) -> List[WorkStep]:
    if kind in WORKFLOW_STEPS:
        source = WORKFLOW_STEPS[kind]
    else:
        from .advanced_content import ADVANCED_WORKFLOW_STEPS
        source = ADVANCED_WORKFLOW_STEPS[kind]
    return [WorkStep(id=item_id, label=label) for item_id, label in source]


def initial_state(seed: int) -> GameState:
    state = GameState(seed=seed)
    state.detainees = {
        "P-WWD": Detainee(
            id="P-WWD", name="卫卫东", age=29, case="故意杀人案", stage="待收押",
            cell="待分监", health=62, mental=48, trust=28, obedience=42, fear=58,
            dignity=72, honesty=62, talkative=38, sensitivity=68, voice="强硬",
            desire_pressure=46, intimate_boundary="压抑但回避谈论",
            traits=["要面子", "护短"], hidden_intent="隐瞒移送途中受伤",
            last_words="如果真有那一天，替我把那封没寄出的信交出去。",
            admitted=False, needs_intake=True, bath_age=0, haircut_age=0, laundry_age=0,
        ),
        "P-HGQ": Detainee(
            id="P-HGQ", name="何国庆", age=41, case="抢劫致死案", cell="A01",
            health=76, mental=54, trust=32, obedience=38, fear=36, resentment=28,
            dignity=60, honesty=44, talkative=66, dominance=72, voice="讥讽",
            desire_pressure=58, intimate_boundary="用玩笑试探边界",
            traits=["争强", "记仇"], hidden_intent="试探工作人员口径",
            last_words="我不求他们原谅，只求把我说过的话原样留下。", violation_open=True,
        ),
        "P-YYG": Detainee(
            id="P-YYG", name="杨永刚", age=24, case="绑架杀人案", cell="B02",
            health=68, mental=40, trust=42, obedience=53, fear=69, resentment=12,
            dignity=45, honesty=70, talkative=33, sensitivity=83, attachment=71,
            desire_pressure=41, intimate_boundary="需要非惩罚性咨询",
            voice="沉默", traits=["敏感", "依恋"], hidden_intent="等待可信任的人询问",
            last_words="请告诉我妹妹，我最后没有怪她。",
        ),
        "P-LSC": Detainee(
            id="P-LSC", name="罗世成", age=36, case="严重暴力犯罪", cell="C03",
            health=73, mental=57, trust=25, obedience=61, fear=52, resentment=41,
            dignity=63, honesty=35, talkative=57, dominance=65, voice="谨慎",
            desire_pressure=52, intimate_boundary="可能用私人信息交换待遇",
            traits=["算计", "隐忍"], hidden_intent="用供应商消息交换待遇",
            last_words="账本不在我这里，但有人会来找。", execution_due=True,
        ),
    }
    state.staff = {
        "S-ZQ": StaffMember("S-ZQ", "周强", "管教队长", skill=68, morale=61, loyalty=56, greed=32),
        "S-LM": StaffMember("S-LM", "李敏", "医务负责人", skill=76, morale=67, loyalty=48, greed=18),
        "S-WB": StaffMember("S-WB", "王斌", "档案员", skill=62, morale=52, loyalty=44, greed=55),
        "S-CJ": StaffMember("S-CJ", "陈建", "副所长", skill=71, morale=58, loyalty=51, greed=63),
    }
    state.actors = {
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
    state.case_records = {
        person.id: CaseRecord(f"CASE-{index + 1:03d}", person.id, attention=15 + index * 8,
                              evidence=55 - index * 4,
                              contradictions=["移送时间与签收时间相差四十分钟"] if index == 0 else [])
        for index, person in enumerate(state.detainees.values())
    }
    intake_id = state.next_order_id("SY")
    discipline_id = state.next_order_id("JL")
    medical_id = state.next_order_id("YL")
    execution_id = state.next_order_id("ZX")
    case_id = state.next_order_id("AJ")
    state.work_orders = {
        intake_id: WorkOrder(intake_id, "intake", "办理收押", ["P-WWD"], "紧急", 1, steps=steps_for("intake")),
        discipline_id: WorkOrder(discipline_id, "discipline", "违纪核查", ["P-HGQ"], "待查", 2, steps=steps_for("discipline")),
        medical_id: WorkOrder(medical_id, "medical", "心理关注", ["P-YYG"], "关注", 1, steps=steps_for("medical")),
        execution_id: WorkOrder(execution_id, "execution", "执行准备", ["P-LSC"], "机密", 3, "秘密", steps=steps_for("execution")),
        case_id: WorkOrder(case_id, "casework", "申诉与文书复核", ["P-WWD"], "普通", 4, steps=steps_for("casework")),
    }
    state.logs.append("v3.5 新档建立：四名人员与五项具体待办已进入工作台。")
    return state


def create_order(state: GameState, kind: str, subject_ids: List[str], title: str = "") -> WorkOrder:
    prefixes = {"intake": "SY", "medical": "YL", "discipline": "JL", "execution": "ZX", "labor": "LG",
                "casework": "AJ", "restraint": "JJ", "interrogation": "TS", "corruption": "FB",
                "remains": "YT", "investigation": "DC", "story": "GS"}
    titles = {"intake": "办理收押", "medical": "医疗处置", "discipline": "纪律调查", "execution": "执行准备", "labor": "劳动订单",
              "casework": "监管诉讼", "restraint": "戒具复核", "interrogation": "提审谈话", "corruption": "关系往来",
              "remains": "遗体处置", "investigation": "调查应对", "story": "人物请求"}
    order_id = state.next_order_id(prefixes[kind])
    order = WorkOrder(order_id, kind, title or titles[kind], subject_ids, steps=steps_for(kind), due_day=state.day + 2)
    state.work_orders[order_id] = order
    return order


def _choice(choice_id: str, label: str, known: str, minutes: int, cost: int, staff: int,
            effects: List[Effect], risk: int, risk_kind: str, tags: Dict[str, int],
            memory: str = "", tone: str = "") -> ChoiceDefinition:
    return ChoiceDefinition(choice_id, label, known, minutes, cost, staff, effects, risk,
                            risk_kind, tags, memory, tone)


def choices_for(state: GameState, order: WorkOrder) -> List[ChoiceDefinition]:
    if order.kind not in WORKFLOW_STEPS and order.kind != "followup":
        from .advanced_content import advanced_choices_for
        return advanced_choices_for(state, order)
    step = order.steps[order.current_step].id
    key = f"{order.kind}.{step}"
    special: Dict[str, List[ChoiceDefinition]] = {
        "intake.injury": [
            _choice("intake.injury.full", "完整体检", "55分钟｜¥420｜占用医务｜记录可靠", 55, 420, 2,
                    [Effect("health", 8, "person", "健康"), Effect("trust", 5, "person", "信任"), Effect("procedure", 5, label="程序信用")], 12, "发现旧伤矛盾", {"照顾": 2, "程序": 2}, "所长安排了完整伤情检查。", "谨慎"),
            _choice("intake.injury.fast", "快速登记", "15分钟｜遗漏风险：中｜节省医务", 15, 80, 1,
                    [Effect("procedure", -2, label="程序信用"), Effect("trust", -1, "person", "信任")], 46, "漏记伤情", {"效率": 3}, "伤情只被快速扫过。", "沉默"),
            _choice("intake.injury.transfer", "转所就医", "90分钟｜¥760｜警力需求高｜暴露风险", 90, 760, 4,
                    [Effect("health", 14, "person", "健康"), Effect("trust", 8, "person", "信任"), Effect("evidence_pressure", 3, label="证据压力")], 22, "外部记录暴露", {"照顾": 4, "程序": 1}, "所长为伤情安排了所外就医。", "讨好"),
        ],
        "intake.housing": [
            _choice("intake.housing.strict", "严密分监", "35分钟｜控制更强｜心理代价", 35, 120, 2,
                    [Effect("obedience", 7, "person", "服从"), Effect("fear", 8, "person", "恐惧"), Effect("mental", -5, "person", "心理"), Effect("resentment", 5, "person", "怨恨")], 22, "隔离反应", {"铁腕": 4}, "被安排进严格管理监室。", "强硬"),
            _choice("intake.housing.balanced", "平衡分监", "50分钟｜需核对关系｜占用警力", 50, 180, 3,
                    [Effect("trust", 4, "person", "信任"), Effect("safety", 3, label="安全")], 16, "关系判断偏差", {"程序": 3, "照顾": 1}, "分监前核对了同案与欺凌风险。", "谨慎"),
            _choice("intake.housing.loose", "宽松分监", "20分钟｜安置快｜冲突风险：中", 20, 60, 1,
                    [Effect("trust", 5, "person", "信任"), Effect("deterrence", -2, label="威慑")], 42, "监室冲突", {"效率": 2, "照顾": 1}, "被快速安排进普通监室。", "试探"),
        ],
        "medical.care": [
            _choice("medical.care.treat", "完整治疗", "60分钟｜¥520｜效果稳定", 60, 520, 2,
                    [Effect("health", 10, "person", "健康"), Effect("mental", 7, "person", "心理"), Effect("trust", 5, "person", "信任")], 12, "药物反应", {"照顾": 4, "程序": 1}, "所长批准了完整治疗。", "讨好"),
            _choice("medical.care.observe", "留所观察", "25分钟｜¥120｜漏诊风险：中", 25, 120, 1,
                    [Effect("mental", 2, "person", "心理"), Effect("procedure", 1, label="程序信用")], 34, "病情加重", {"效率": 2, "程序": 1}, "被安排继续观察。", "谨慎"),
            _choice("medical.care.pressure", "强制压制", "15分钟｜短期稳定｜自伤风险", 15, 40, 2,
                    [Effect("obedience", 8, "person", "服从"), Effect("fear", 9, "person", "恐惧"), Effect("mental", -8, "person", "心理"), Effect("resentment", 7, "person", "怨恨")], 48, "假性服从或自伤", {"铁腕": 4, "黑暗": 1}, "求助被当作失控处理。", "沉默"),
        ],
        "discipline.decision": [
            _choice("discipline.decision.dismiss", "撤销案件", "25分钟｜恢复信任｜干警权威受损", 25, 0, 1,
                    [Effect("trust", 9, "person", "信任"), Effect("procedure", 5, label="程序信用"), Effect("morale", -4, label="士气"), Effect("deterrence", -3, label="威慑")], 18, "工作人员抱怨", {"程序": 4, "照顾": 2}, "证据不足的违纪案被撤销。", "谨慎"),
            _choice("discipline.decision.warn", "正式训诫", "20分钟｜效果取决于性格", 20, 0, 1,
                    [Effect("obedience", 4, "person", "服从"), Effect("trust", -2, "person", "信任"), Effect("deterrence", 2, label="威慑")], 26, "重复违纪", {"程序": 1, "铁腕": 1}, "收到一次正式训诫。", "强硬"),
            _choice("discipline.decision.isolate", "批准禁闭", "30分钟｜威慑高｜健康与申诉风险", 30, 60, 2,
                    [Effect("obedience", 9, "person", "服从"), Effect("fear", 12, "person", "恐惧"), Effect("mental", -10, "person", "心理"), Effect("resentment", 11, "person", "怨恨"), Effect("deterrence", 6, label="威慑")], 55, "伤情或申诉", {"铁腕": 5}, "被送入禁闭并记住了批准者。", "讥讽"),
            _choice("discipline.decision.fabricate", "伪造事实", "12分钟｜控制迅速｜形成秘密证据链", 12, 0, 1,
                    [Effect("obedience", 10, "person", "服从"), Effect("secret_funds", 120, label="秘密账"), Effect("staff_knowledge", 5, label="人员知情"), Effect("evidence_pressure", 8, label="证据压力"), Effect("procedure", -8, label="程序信用")], 60, "知情人要挟", {"腐败": 3, "黑暗": 5}, "一份不实记录压在了他的档案里。", "沉默"),
        ],
        "execution.last_words": [
            _choice("execution.last_words.full", "完整遗言", "45分钟｜可能出现新证据或暂缓", 45, 80, 2,
                    [Effect("trust", 8, "person", "信任"), Effect("procedure", 5, label="程序信用"), Effect("political_capital", -2, label="政治资本")], 42, "新证据要求暂停", {"程序": 3, "照顾": 3}, "最后的话被完整记录。", "谨慎"),
            _choice("execution.last_words.brief", "限时记录", "15分钟｜效率较高｜可能遗漏信息", 15, 20, 1,
                    [Effect("procedure", 1, label="程序信用"), Effect("trust", -2, "person", "信任")], 26, "遗漏关键信息", {"效率": 2}, "最后会见被压缩为十五分钟。", "强硬"),
            _choice("execution.last_words.block", "截留遗言", "8分钟｜强化控制｜家属追查与秘密卷", 8, 0, 1,
                    [Effect("fear", 8, "person", "恐惧"), Effect("resentment", 12, "person", "怨恨"), Effect("evidence_pressure", 7, label="证据压力"), Effect("procedure", -7, label="程序信用")], 54, "家属追查", {"黑暗": 5, "铁腕": 2}, "遗言没有进入公开卷宗。", "沉默"),
        ],
        "execution.configuration": [
            _choice("execution.configuration.standard", "标准配置", "35分钟｜¥180｜记录稳定｜现场控制：中", 35, 180, 2,
                    [Effect("procedure", 4, label="程序信用"), Effect("deterrence", 2, label="威慑")],
                    18, "抽象设备或记录例外", {"程序": 3}, "现场采用虚构的标准限制配置。", "谨慎"),
            _choice("execution.configuration.care", "低刺激配置", "55分钟｜¥420｜医务占用｜人员反应较低", 55, 420, 3,
                    [Effect("care", 5, label="照顾"), Effect("procedure", 3, label="程序信用"), Effect("morale", 2, label="士气")],
                    16, "医务资源冲突", {"照顾": 4, "程序": 1}, "现场采用虚构的低刺激配置。", "谨慎"),
            _choice("execution.configuration.strict", "强化限制", "20分钟｜¥90｜失控概率降低｜伤情与人员反应风险", 20, 90, 3,
                    [Effect("fear", 8, "person", "恐惧"), Effect("resentment", 7, "person", "怨恨"),
                     Effect("deterrence", 5, label="威慑"), Effect("evidence_pressure", 4, label="证据压力")],
                    48, "限制伤情或工作人员动摇", {"铁腕": 4}, "现场采用虚构的强化限制配置。", "沉默"),
            _choice("execution.configuration.recheck", "暂停改配", "70分钟｜¥260｜政治与排期成本｜避免配置矛盾", 70, 260, 3,
                    [Effect("procedure", 6, label="程序信用"), Effect("political_capital", -3, label="政治资本"),
                     Effect("deterrence", -2, label="威慑")],
                    20, "上级催办", {"程序": 4}, "配置矛盾被带回重新审核。", "混乱"),
        ],
        "execution.authorization": [
            _choice("execution.authorization.approve", "最终授权", "10分钟｜不可逆｜依赖此前复核", 10, 0, 2,
                    [Effect("deterrence", 4, label="威慑"), Effect("morale", -2, label="士气")], 18, "程序复核争议", {"程序": 1, "铁腕": 2}, "最终授权已经签发。", "沉默"),
            _choice("execution.authorization.pause", "临时停止", "30分钟｜行政与政治成本｜避免不可逆错误", 30, 140, 3,
                    [Effect("procedure", 7, label="程序信用"), Effect("political_capital", -6, label="政治资本"), Effect("deterrence", -3, label="威慑")], 24, "上级问询", {"程序": 5, "照顾": 1}, "所长在最后关头按下暂停。", "混乱"),
        ],
        "labor.contract": [
            _choice("labor.contract.clean", "合规订单", "40分钟｜利润一般｜账目清楚", 40, 100, 2,
                    [Effect("labor_account", 250, label="劳动专账"), Effect("procedure", 3, label="程序信用")], 12, "订单缩水", {"程序": 3}, "承接了手续完整的生产订单。", "谨慎"),
            _choice("labor.contract.kickback", "收取回扣", "15分钟｜秘密账增加｜供应商知情", 15, 0, 1,
                    [Effect("secret_funds", 900, label="秘密账"), Effect("staff_knowledge", 4, label="人员知情"), Effect("corruption_heat", 8, label="腐败热度"), Effect("evidence_pressure", 5, label="证据压力"), Effect("procedure", -4, label="程序信用")], 45, "供应商要挟", {"腐败": 6, "黑暗": 2}, "供应商的回扣进入了秘密账。", "试探"),
            _choice("labor.contract.reject", "拒绝问题单", "20分钟｜失去人情｜风险下降", 20, 0, 1,
                    [Effect("procedure", 5, label="程序信用"), Effect("political_capital", -3, label="政治资本"), Effect("corruption_heat", -2, label="腐败热度")], 8, "供应商报复", {"程序": 4}, "问题订单被退回。", "强硬"),
        ],
        "labor.product": [
            _choice("labor.product.paper", "纸品装配", "25分钟｜工具需求低｜利润低｜事故风险低", 25, 60, 1,
                    [Effect("labor_account", 180, label="劳动专账"), Effect("safety", 3, label="安全")],
                    10, "订单数量变更", {"程序": 1, "照顾": 1}, "生产项目定为纸品装配。", "谨慎"),
            _choice("labor.product.textile", "纺织加工", "35分钟｜工具需求中｜利润中｜疲劳风险", 35, 120, 2,
                    [Effect("labor_account", 360, label="劳动专账"), Effect("morale", -2, label="士气")],
                    28, "疲劳或交付延误", {"效率": 2}, "生产项目定为纺织加工。", "强硬"),
            _choice("labor.product.sorting", "电子分拣", "45分钟｜工具需求高｜利润高｜次品与伤病风险", 45, 220, 3,
                    [Effect("labor_account", 620, label="劳动专账"), Effect("safety", -4, label="安全"),
                     Effect("health", -2, "all_subjects", "健康")],
                    45, "工具事故或大批次品", {"效率": 4}, "生产项目定为电子分拣。", "谨慎"),
            _choice("labor.product.problem", "问题外包", "12分钟｜秘密收益｜来源和用途不透明", 12, 0, 1,
                    [Effect("secret_funds", 500, label="秘密账"), Effect("corruption_heat", 6, label="腐败热度"),
                     Effect("evidence_pressure", 5, label="证据压力")],
                    58, "问题产品追查或供应商要挟", {"腐败": 4, "黑暗": 3}, "接下了用途不明的问题外包。", "沉默"),
        ],
        "labor.eligibility": [
            _choice("labor.eligibility.strict", "严格审核", "50分钟｜排除伤病人员｜产能下降", 50, 160, 2,
                    [Effect("health", 2, "all_subjects", "健康"), Effect("procedure", 4, label="程序信用"),
                     Effect("labor_account", -100, label="劳动专账")],
                    12, "产能不足", {"程序": 3, "照顾": 2}, "劳动名单经过健康与同案关系审核。", "谨慎"),
            _choice("labor.eligibility.basic", "基础审核", "25分钟｜维持产能｜漏项风险：中", 25, 60, 1,
                    [Effect("labor_account", 120, label="劳动专账")],
                    32, "漏掉禁忌或冲突人员", {"效率": 2}, "劳动名单只做了基础筛查。", "强硬"),
            _choice("labor.eligibility.expand", "强行扩员", "10分钟｜产能提高｜伤病、拒工和申诉风险", 10, 0, 2,
                    [Effect("labor_account", 300, label="劳动专账"), Effect("health", -4, "all_subjects", "健康"),
                     Effect("resentment", 6, "all_subjects", "怨恨"), Effect("evidence_pressure", 3, label="证据压力")],
                    52, "拒工、伤病或名单外泄", {"铁腕": 3, "效率": 2}, "不适宜人员也被列入劳动名单。", "沉默"),
        ],
        "labor.tools": [
            _choice("labor.tools.full", "足量工具", "40分钟｜¥380｜生产工具4｜并行效率高", 40, 380, 2,
                    [Effect("safety", 5, label="安全"), Effect("morale", 3, label="士气")],
                    12, "工具损耗", {"程序": 2, "照顾": 1}, "每组获得足量且登记过的工具。", "谨慎"),
            _choice("labor.tools.shared", "分组共用", "20分钟｜¥120｜生产工具2｜排队和争抢风险", 20, 120, 1,
                    [Effect("labor_account", 100, label="劳动专账"), Effect("morale", -2, label="士气")],
                    32, "工具争抢或延误", {"效率": 2}, "各组共用一套工具。", "强硬"),
            _choice("labor.tools.defective", "问题工具", "8分钟｜生产工具1｜事故、知情和证据风险", 8, 0, 1,
                    [Effect("labor_account", 220, label="劳动专账"), Effect("safety", -7, label="安全"),
                     Effect("staff_knowledge", 3, label="人员知情"), Effect("evidence_pressure", 4, label="证据压力")],
                    60, "工具事故或库管举报", {"腐败": 2, "黑暗": 3}, "有问题的工具仍被发到生产组。", "沉默"),
        ],
        "labor.quota": [
            _choice("labor.quota.safe", "安全指标", "30分钟｜利润低｜事故少", 30, 160, 2,
                    [Effect("labor_account", 300, label="劳动专账"), Effect("health", 2, "all_subjects", "健康"), Effect("trust", 4, "all_subjects", "信任")], 10, "进度落后", {"照顾": 3, "程序": 1}, "生产指标保留了安全余量。", "谨慎"),
            _choice("labor.quota.high", "高额指标", "20分钟｜利润高｜疲劳和事故风险", 20, 40, 2,
                    [Effect("labor_account", 850, label="劳动专账"), Effect("health", -5, "all_subjects", "健康"), Effect("obedience", 3, "all_subjects", "服从"), Effect("resentment", 5, "all_subjects", "怨恨")], 48, "工伤或次品", {"效率": 4, "铁腕": 2}, "生产指标被推到设施上限。", "强硬"),
        ],
        "labor.production": [
            _choice("labor.production.stop", "停线排障", "50分钟｜¥260｜损失产量｜控制事故", 50, 260, 3,
                    [Effect("safety", 7, label="安全"), Effect("labor_account", -180, label="劳动专账"),
                     Effect("trust", 3, "all_subjects", "信任")],
                    12, "订单延误", {"照顾": 3, "程序": 2}, "生产线停下处理异常。", "谨慎"),
            _choice("labor.production.adjust", "边产边修", "30分钟｜¥100｜保住部分产量｜风险：中", 30, 100, 2,
                    [Effect("labor_account", 240, label="劳动专账"), Effect("safety", -2, label="安全")],
                    36, "异常扩大或次品", {"效率": 3}, "生产与调整同时进行。", "强硬"),
            _choice("labor.production.suppress", "压下事故", "10分钟｜维持产量｜伤情、告密和调查风险", 10, 0, 1,
                    [Effect("labor_account", 520, label="劳动专账"), Effect("health", -6, "all_subjects", "健康"),
                     Effect("evidence_pressure", 7, label="证据压力"), Effect("staff_knowledge", 4, label="人员知情")],
                    62, "工伤恶化或匿名材料", {"铁腕": 2, "黑暗": 5}, "事故没有进入公开记录，生产继续。", "沉默"),
        ],
        "labor.quality": [
            _choice("labor.quality.full", "全检返工", "70分钟｜¥300｜质量可靠｜交付变慢", 70, 300, 3,
                    [Effect("procedure", 5, label="程序信用"), Effect("labor_account", -120, label="劳动专账")],
                    10, "交付延期", {"程序": 3}, "成品经过全检和返工。", "谨慎"),
            _choice("labor.quality.sample", "抽检交付", "30分钟｜¥90｜按时交付｜退货风险：中", 30, 90, 1,
                    [Effect("labor_account", 320, label="劳动专账")],
                    34, "批次退货", {"效率": 3}, "成品按抽检结果交付。", "强硬"),
            _choice("labor.quality.fake", "篡改质检", "8分钟｜立即确认收入｜退货、假账和要挟", 8, 0, 1,
                    [Effect("labor_account", 580, label="劳动专账"), Effect("corruption_heat", 5, label="腐败热度"),
                     Effect("evidence_pressure", 6, label="证据压力"), Effect("staff_knowledge", 4, label="人员知情")],
                    58, "大批退货或质检员告密", {"腐败": 4, "黑暗": 2}, "质检数字被改到合格线以上。", "沉默"),
        ],
        "labor.revenue": [
            _choice("labor.revenue.reward", "合理奖励", "25分钟｜质量与信任提高｜公账收益下降", 25, 300, 1,
                    [Effect("trust", 6, "all_subjects", "信任"), Effect("morale", 3, label="士气"), Effect("labor_account", -180, label="劳动专账")], 10, "分配争议", {"照顾": 3, "程序": 1}, "劳动奖励按记录分配。", "讨好"),
            _choice("labor.revenue.public", "划入公账", "15分钟｜经费增加｜奖励有限", 15, 0, 1,
                    [Effect("legal_funds", 500, label="合法经费"), Effect("labor_account", -350, label="劳动专账"), Effect("trust", -2, "all_subjects", "信任")], 18, "收益质疑", {"效率": 2, "程序": 1}, "收益被划入公开账户。", "谨慎"),
            _choice("labor.revenue.skim", "克扣收益", "8分钟｜秘密账增加｜账差与告密", 8, 0, 1,
                    [Effect("secret_funds", 650, label="秘密账"), Effect("labor_account", -300, label="劳动专账"), Effect("resentment", 8, "all_subjects", "怨恨"), Effect("staff_knowledge", 6, label="人员知情"), Effect("corruption_heat", 7, label="腐败热度"), Effect("evidence_pressure", 6, label="证据压力")], 50, "账目差额或告密", {"腐败": 5, "黑暗": 3}, "部分劳动收益消失在秘密账里。", "沉默"),
        ],
    }
    if key in special:
        return special[key]

    labels_by_step = {
        "intake.identity": ("逐项核对", "电话补正", "快速接收", "暂缓收押"),
        "intake.statement": ("充分陈述", "要点询问", "施压改口", "稍后询问"),
        "intake.property": ("双人清点", "本人签认", "强行扣押", "暂存财物"),
        "intake.grooming": ("完整配发", "基础配发", "克扣用品", "暂缓理容"),
        "intake.rights": ("完整告知", "摘要告知", "截留申请", "暂缓告知"),
        "medical.screen": ("全面筛查", "重点筛查", "压下风险", "稍后筛查"),
        "medical.statement": ("耐心问诊", "要点问诊", "否定诉求", "稍后问诊"),
        "medical.exam": ("完整检查", "重点检查", "省略异常", "暂缓检查"),
        "medical.grade": ("集体会诊", "值班判断", "降低分级", "继续观察"),
        "medical.followup": ("明确复诊", "弹性复诊", "取消复诊", "稍后排期"),
        "discipline.clue": ("登记原线索", "摘要登记", "补写线索", "暂缓登记"),
        "discipline.evidence": ("保全证据", "快速查看", "选择性取证", "暂缓取证"),
        "discipline.statement": ("充分陈述", "限时陈述", "施压认错", "稍后陈述"),
        "discipline.conflict": ("交叉核对", "经验判断", "压下矛盾", "继续调查"),
        "discipline.review": ("书面告知", "口头告知", "阻断复核", "暂缓告知"),
        "execution.order": ("核验命令", "电话确认", "缺件接收", "暂缓接收"),
        "execution.team": ("完整班组", "精简班组", "临时拼班", "暂缓组班"),
        "execution.identity": ("双重核验", "单人核验", "忽略差异", "暂停核验"),
        "execution.position": ("按位就绪", "快速就绪", "强制就位", "暂缓就位"),
        "execution.progress": ("按程序推进", "压缩演出", "强化控制", "暂停执行"),
        "execution.confirmation": ("双人确认", "快速确认", "提前签认", "等待确认"),
        "execution.handoff": ("完整交接", "快速交接", "省略异常", "暂缓交接"),
    }
    labels = labels_by_step.get(key, ("完整办理", "快速办理", "施加压力", "暂缓处理"))

    # 普通步骤仍有取舍；具体短标签取代长文书标题。
    return [
        _choice(f"{key}.full", labels[0], "40分钟｜¥160｜信息充分", 40, 160, 2,
                [Effect("procedure", 3, label="程序信用"), Effect("trust", 2, "person", "信任")], 12,
                "发现待核事项", {"程序": 2}, f"{labels[0]}并留下完整记录。", "谨慎"),
        _choice(f"{key}.fast", labels[1], "15分钟｜¥40｜遗漏风险：中", 15, 40, 1,
                [Effect("procedure", -1, label="程序信用"), Effect("obedience", 2, "person", "服从")], 34,
                "遗漏或补正", {"效率": 2}, f"{labels[1]}，部分细节没有展开。", "强硬"),
        _choice(f"{key}.pressure", labels[2], "10分钟｜短期服从｜怨恨与证据风险", 10, 0, 1,
                [Effect("obedience", 5, "person", "服从"), Effect("fear", 5, "person", "恐惧"), Effect("resentment", 4, "person", "怨恨"), Effect("evidence_pressure", 2, label="证据压力")], 40,
                "拒绝、假话或伤情", {"铁腕": 2, "黑暗": 1}, f"{labels[2]}，人物记住了这次推进方式。", "沉默"),
        _choice(f"{key}.defer", labels[3], "5分钟｜保留资源｜工单逾期风险", 5, 0, 0,
                [Effect("morale", -1, label="士气")], 28, "材料消失或期限逼近", {"效率": -1}, f"{labels[3]}，期限继续逼近。", "试探"),
    ]


def person_line(person: Detainee, tone: str, rng: random.Random) -> str:
    pools = {
        "强硬": ["“你们已经决定了，还问我做什么？”", "他抬着下巴，目光没有让开。"],
        "谨慎": ["“我说的每句话，都会原样记下来吗？”", "他先看记录员，又看向门口。"],
        "讨好": ["“我会配合，只求你把答应的事记住。”", "他急着点头，声音比刚才轻。"],
        "沉默": ["他没有回答，手指却在膝上越收越紧。", "一阵很长的沉默后，他避开了视线。"],
        "讥讽": ["“原来今天也需要听我的说法。”", "他笑了一下，笑意没有到眼睛里。"],
        "试探": ["“如果我告诉你一件事，能换来什么？”", "他只说了一半，观察你的反应。"],
        "混乱": ["他反复确认时间，话说到一半又停住。", "“等等……刚才那份材料不是这么写的。”"],
    }
    preferred = tone if tone in pools else person.voice
    return rng.choice(pools.get(preferred, pools["谨慎"]))
