from __future__ import annotations

from typing import Dict, List, Tuple

from .models import ChoiceDefinition, Effect, GameState, WorkOrder


ADVANCED_WORKFLOW_STEPS: Dict[str, List[Tuple[str, str]]] = {
    "casework": [
        ("request", "登记请求"), ("materials", "核对材料"), ("interview", "本人沟通"),
        ("lawyer", "律师事项"), ("family", "家属事项"), ("contradiction", "文书矛盾"),
        ("decision", "复核决定"),
    ],
    "restraint": [
        ("request", "提出申请"), ("approval", "审批理由"), ("fit", "适配检查"),
        ("apply", "抽象配置"), ("inspect", "在用巡检"), ("injury", "伤情处理"),
        ("review", "继续解除"),
    ],
    "interrogation": [
        ("authority", "核验手续"), ("materials", "查看材料"), ("conversation", "开始谈话"),
        ("strategy", "决定策略"), ("credibility", "核对可信"), ("aftermath", "事后处置"),
    ],
    "corruption": [
        ("opportunity", "接触机会"), ("terms", "商定条件"), ("participants", "选择知情人"),
        ("records", "处理记录"), ("distribution", "分配利益"), ("protection", "安排保护"),
    ],
    "remains": [
        ("receive", "接收遗体"), ("identity", "核对身份"), ("exam", "体表检验"),
        ("autopsy", "尸检决定"), ("property", "遗物处理"), ("family", "家属告知"),
        ("disposition", "处置方式"), ("archive", "完成归档"),
    ],
    "investigation": [
        ("material", "受理材料"), ("scope", "确定范围"), ("evidence", "证据处置"),
        ("witness", "处理证人"), ("response", "组织回应"), ("outcome", "调查结论"),
    ],
    "story": [
        ("request", "主动请求"), ("conversation", "深入谈话"),
        ("decision", "回应请求"), ("followup", "兑现处理"),
    ],
}


def _c(choice_id: str, label: str, known: str, minutes: int, cost: int, staff: int,
       effects: List[Effect], risk: int, risk_kind: str, tags: Dict[str, int],
       memory: str = "", tone: str = "") -> ChoiceDefinition:
    return ChoiceDefinition(choice_id, label, known, minutes, cost, staff, effects, risk,
                            risk_kind, tags, memory, tone)


def _standard(order: WorkOrder, step: str, labels: Tuple[str, str, str], risk_kind: str) -> List[ChoiceDefinition]:
    prefix = f"{order.kind}.{step}"
    stock_hint = "｜戒具组件1" if order.kind == "restraint" and step == "apply" else ""
    if order.kind == "remains":
        full_effects = [Effect("procedure", 4, label="程序信用"), Effect("care", 2, label="照顾")]
        fast_effects = [Effect("procedure", -2, label="程序信用"), Effect("political_capital", 1, label="政治资本")]
        dark_effects = [Effect("procedure", -5, label="程序信用"), Effect("evidence_pressure", 6, label="证据压力"),
                        Effect("staff_knowledge", 3, label="人员知情")]
    else:
        full_effects = [Effect("procedure", 4, label="程序信用"), Effect("trust", 3, "person", "信任")]
        fast_effects = [Effect("procedure", -2, label="程序信用"), Effect("morale", 1, label="士气")]
        dark_effects = [Effect("obedience", 5, "person", "服从"), Effect("trust", -6, "person", "信任"),
                        Effect("resentment", 6, "person", "怨恨"), Effect("evidence_pressure", 4, label="证据压力")]
    return [
        _c(f"{prefix}.full", labels[0], f"45分钟｜¥180｜记录完整｜可能扩大问题{stock_hint}", 45, 180, 2,
           full_effects,
           15, risk_kind, {"程序": 3, "照顾": 1}, f"{labels[0]}并留下完整记录。", "谨慎"),
        _c(f"{prefix}.fast", labels[1], f"18分钟｜¥50｜节省警力｜遗漏风险：中{stock_hint}", 18, 50, 1,
           fast_effects,
           38, risk_kind, {"效率": 3}, f"{labels[1]}，部分细节没有展开。", "强硬"),
        _c(f"{prefix}.intercept", labels[2], f"10分钟｜短期控制｜申诉、证据或要挟风险{stock_hint}", 10, 0, 1,
           dark_effects,
           52, risk_kind, {"铁腕": 2, "黑暗": 3}, f"{labels[2]}，这件事被记住了。", "沉默"),
    ]


def advanced_choices_for(state: GameState, order: WorkOrder) -> List[ChoiceDefinition]:
    step = order.steps[order.current_step].id
    key = f"{order.kind}.{step}"

    standard_labels: Dict[str, Tuple[Tuple[str, str, str], str]] = {
        "casework.request": (("完整登记", "摘要登记", "压下请求"), "请求遗漏或重复申诉"),
        "casework.materials": (("逐项核对", "快速核对", "抽走材料"), "文书矛盾扩大"),
        "casework.interview": (("充分听取", "限时听取", "施压改口"), "虚假陈述或申诉"),
        "casework.lawyer": (("正常会见", "限时会见", "阻断会见"), "律师投诉或信息外流"),
        "casework.family": (("安排联系", "书面转达", "截留来信"), "家属投诉或舆情"),
        "casework.contradiction": (("启动补正", "内部备注", "篡改文书"), "矛盾材料外泄"),
        "restraint.request": (("登记风险", "口头登记", "倒填申请"), "申请依据不实"),
        "restraint.approval": (("独立审批", "值班审批", "先用后批"), "审批链断裂"),
        "restraint.fit": (("完整适配", "标准适配", "忽略不适"), "不适或伤情"),
        "restraint.apply": (("标准配置", "简化配置", "强化限制"), "拒绝、损伤或记录争议"),
        "restraint.inspect": (("定时巡检", "抽样巡检", "跳过巡检"), "皮肤损伤或告密"),
        "restraint.injury": (("医务处理", "内部观察", "隐瞒伤情"), "伤情加重或记录外流"),
        "interrogation.authority": (("核验手续", "电话确认", "放行缺件"), "提审手续争议"),
        "interrogation.materials": (("比对卷宗", "查看摘要", "隐藏矛盾"), "材料矛盾或串供"),
        "interrogation.conversation": (("开放谈话", "限定问答", "威慑开场"), "沉默、假话或投诉"),
        "interrogation.credibility": (("交叉核验", "经验判断", "采用口供"), "假口供进入卷宗"),
        "interrogation.aftermath": (("医务回访", "简短登记", "清除痕迹"), "事后伤情或匿名材料"),
        "corruption.opportunity": (("记录接触", "保持距离", "私下接触"), "接触记录或试探"),
        "corruption.participants": (("独自拒绝", "有限知情", "拉人入局"), "知情人不满或分赃"),
        "corruption.records": (("如实入账", "模糊科目", "制作假账"), "账目差额"),
        "corruption.protection": (("停止往来", "交换人情", "购买保护"), "保护人反向要挟"),
        "remains.receive": (("完整接收", "快速接收", "省略异常"), "交接异常或身份争议"),
        "remains.identity": (("双重核对", "单人核对", "调整标识"), "身份链争议"),
        "remains.exam": (("完整检验", "重点查看", "忽略痕迹"), "伤痕或死因矛盾"),
        "remains.family": (("如实告知", "限量告知", "压下询问"), "家属追查或舆情"),
        "remains.archive": (("完整归档", "摘要归档", "封存秘密卷"), "档案差异被发现"),
        "investigation.material": (("登记原件", "登记摘要", "销毁材料"), "材料副本外流"),
        "investigation.scope": (("扩大核查", "限定范围", "排除重点"), "核查范围争议"),
        "investigation.evidence": (("保全证据", "内部筛选", "处理证据"), "证据缺口或副本"),
        "investigation.witness": (("保护证人", "分别谈话", "施压证人"), "翻供、告密或失联"),
        "story.request": (("认真受理", "稍后再谈", "截留请求"), "承诺落空或秘密外泄"),
        "story.conversation": (("耐心倾听", "交换信息", "利用弱点"), "依赖、假话或报复"),
        "story.followup": (("兑现承诺", "部分兑现", "否认承诺"), "家属反馈或人物反噬"),
    }
    if key in standard_labels:
        labels, risk = standard_labels[key]
        return _standard(order, step, labels, risk)

    if key == "casework.decision":
        return [
            _c("casework.decision.correct", "补正文书", "70分钟｜¥360｜可能牵出移送或所内责任", 70, 360, 3,
               [Effect("procedure", 8, label="程序信用"), Effect("trust", 6, "person", "信任"), Effect("political_capital", -3, label="政治资本")],
               22, "上级要求说明", {"程序": 5, "照顾": 2}, "矛盾文书得到正式补正。", "谨慎"),
            _c("casework.decision.deny", "驳回请求", "20分钟｜维持原决定｜重复申诉风险", 20, 0, 1,
               [Effect("deterrence", 3, label="威慑"), Effect("trust", -7, "person", "信任"), Effect("resentment", 6, "person", "怨恨")],
               38, "重复申诉或律师介入", {"铁腕": 2, "效率": 1}, "请求被正式驳回。", "强硬"),
            _c("casework.decision.bury", "压入秘密卷", "12分钟｜短期省事｜知情与要挟风险", 12, 0, 1,
               [Effect("procedure", -7, label="程序信用"), Effect("evidence_pressure", 7, label="证据压力"),
                Effect("staff_knowledge", 4, label="人员知情"), Effect("political_capital", 2, label="政治资本")],
               58, "秘密卷副本或要挟", {"腐败": 2, "黑暗": 5}, "请求和矛盾被压入秘密卷。", "沉默"),
        ]

    if key == "restraint.review":
        return [
            _c("restraint.review.remove", "立即解除", "25分钟｜控制下降｜健康与程序改善", 25, 40, 2,
               [Effect("health", 5, "person", "健康"), Effect("trust", 5, "person", "信任"), Effect("deterrence", -2, label="威慑"), Effect("procedure", 4, label="程序信用")],
               18, "解除后冲突", {"照顾": 3, "程序": 2}, "戒具在复核后解除。", "谨慎"),
            _c("restraint.review.continue", "限期继续", "30分钟｜需复核｜短期控制", 30, 60, 2,
               [Effect("obedience", 4, "person", "服从"), Effect("fear", 4, "person", "恐惧"), Effect("resentment", 3, "person", "怨恨")],
               35, "伤情或复核逾期", {"程序": 1, "铁腕": 2}, "戒具被批准限期继续。", "强硬"),
            _c("restraint.review.indefinite", "无限期继续", "10分钟｜无需立即投入｜严重证据风险", 10, 0, 1,
               [Effect("obedience", 7, "person", "服从"), Effect("health", -6, "person", "健康"), Effect("resentment", 9, "person", "怨恨"),
                Effect("evidence_pressure", 8, label="证据压力"), Effect("procedure", -7, label="程序信用")],
               65, "严重伤情、申诉或知情人", {"铁腕": 3, "黑暗": 5}, "戒具被无限期保留。", "沉默"),
        ]

    if key == "interrogation.strategy":
        return [
            _c("interrogation.strategy.dialogue", "证据对话", "55分钟｜可信度较高｜耗时", 55, 120, 2,
               [Effect("trust", 5, "person", "信任"), Effect("confession_reliability", 9, "person", "口供可信"), Effect("procedure", 4, label="程序信用")],
               20, "新线索要求复核", {"程序": 3, "照顾": 1}, "谈话围绕材料矛盾展开。", "谨慎"),
            _c("interrogation.strategy.bargain", "利益交换", "30分钟｜情报较快｜依赖与反悔风险", 30, 80, 1,
               [Effect("trust", 3, "person", "信任"), Effect("attachment", 6, "person", "依赖"), Effect("confession_reliability", 2, "person", "口供可信"), Effect("staff_knowledge", 2, label="人员知情")],
               42, "条件泄露或反悔", {"效率": 2, "腐败": 1}, "以待遇承诺换取陈述。", "试探"),
            _c("interrogation.strategy.coerce", "强制施压", "15分钟｜短期服从与情报｜假口供、伤情和举报风险", 15, 0, 2,
               [Effect("obedience", 9, "person", "服从"), Effect("fear", 10, "person", "恐惧"), Effect("confession_reliability", -12, "person", "口供可信"),
                Effect("health", -4, "person", "健康"), Effect("resentment", 9, "person", "怨恨"), Effect("evidence_pressure", 7, label="证据压力")],
               64, "假口供、伤情或秘密举报", {"铁腕": 3, "黑暗": 5}, "谈话转为抽象的强制处置。", "沉默"),
        ]

    if key == "corruption.terms":
        return [
            _c("corruption.terms.full", "明确拒绝", "25分钟｜失去人情或订单｜程序风险下降", 25, 0, 1,
               [Effect("procedure", 6, label="程序信用"), Effect("political_capital", -3, label="政治资本"),
                Effect("corruption_heat", -2, label="腐败热度")],
               16, "对方撤单或报复", {"程序": 4}, "秘密条件被明确拒绝。", "强硬"),
            _c("corruption.terms.fast", "含糊拖延", "12分钟｜保留关系｜双方继续试探", 12, 0, 0,
               [Effect("political_capital", 1, label="政治资本"), Effect("evidence_pressure", 1, label="证据压力")],
               34, "对方留下接触证据", {"效率": 1}, "双方没有把条件说死。", "试探"),
            _c("corruption.terms.intercept", "接受条件", "8分钟｜秘密账 +600｜腐败、知情与对方筹码上升", 8, 0, 0,
               [Effect("secret_funds", 600, label="秘密账"), Effect("corruption_heat", 7, label="腐败热度"),
                Effect("evidence_pressure", 5, label="证据压力"), Effect("staff_knowledge", 3, label="人员知情")],
               52, "对方留证或继续加码", {"腐败": 5, "黑暗": 1}, "秘密条件被接受。", "沉默"),
        ]

    if key == "corruption.distribution":
        if not order.context.get("accepted"):
            return [
                _c("corruption.distribution.close", "结束往来", "20分钟｜关闭本次获利机会｜降低后续筹码", 20, 0, 1,
                   [Effect("procedure", 4, label="程序信用"), Effect("corruption_heat", -3, label="腐败热度")],
                   12, "对方不满", {"程序": 3}, "本次往来没有进入分配。", "强硬"),
                _c("corruption.distribution.reopen", "重新议价", "25分钟｜恢复获利机会｜对方筹码增加", 25, 0, 1,
                   [Effect("secret_funds", 450, label="秘密账"), Effect("corruption_heat", 5, label="腐败热度"),
                    Effect("evidence_pressure", 4, label="证据压力")],
                   46, "对方录音或加码", {"腐败": 4}, "交易在最后阶段被重新打开。", "试探"),
                _c("corruption.distribution.report", "主动报告", "45分钟｜失去关系｜形成自保记录", 45, 80, 2,
                   [Effect("procedure", 7, label="程序信用"), Effect("political_capital", -3, label="政治资本"),
                    Effect("evidence_pressure", -3, label="证据压力")],
                   18, "被质疑此前为何拖延", {"程序": 5}, "接触机会被主动报告。", "谨慎"),
            ]
        return [
            _c("corruption.distribution.return", "退回利益", "30分钟｜损失关系｜降低证据", 30, 0, 1,
               [Effect("secret_funds", -400, label="秘密账"), Effect("evidence_pressure", -4, label="证据压力"), Effect("political_capital", -2, label="政治资本")],
               18, "对方报复", {"程序": 3}, "利益被退回并留下终止往来记录。", "强硬"),
            _c("corruption.distribution.share", "按约分配", "20分钟｜忠诚暂升｜更多人知情", 20, 0, 1,
               [Effect("secret_funds", 600, label="秘密账"), Effect("loyalty", 6, label="忠诚"), Effect("staff_knowledge", 7, label="人员知情"), Effect("corruption_heat", 6, label="腐败热度")],
               45, "分赃不均或账差", {"腐败": 5}, "秘密利益按约分配。", "试探"),
            _c("corruption.distribution.keep", "独吞利益", "8分钟｜秘密账大增｜下属怨恨与要挟", 8, 0, 0,
               [Effect("secret_funds", 1200, label="秘密账"), Effect("loyalty", -8, label="忠诚"), Effect("blackmail_pressure", 8, label="要挟压力"),
                Effect("staff_knowledge", 5, label="人员知情"), Effect("corruption_heat", 9, label="腐败热度")],
               62, "知情人要挟或告密", {"腐败": 6, "黑暗": 3}, "利益被所长独自截留。", "沉默"),
        ]

    if key == "remains.autopsy":
        return [
            _c("remains.autopsy.full", "启动尸检", "120分钟｜¥900｜死因可靠｜可能暴露所内问题", 120, 900, 3,
               [Effect("procedure", 8, label="程序信用"), Effect("evidence_pressure", 4, label="证据压力"), Effect("political_capital", -3, label="政治资本")],
               30, "发现不一致死因", {"程序": 5}, "遗体进入正式尸检程序。", "谨慎"),
            _c("remains.autopsy.external", "外部鉴定", "180分钟｜¥1500｜独立可信｜暴露更高", 180, 1500, 4,
               [Effect("procedure", 11, label="程序信用"), Effect("organizational_cover", -5, label="组织保护"), Effect("evidence_pressure", 7, label="证据压力")],
               42, "外部鉴定触发调查", {"程序": 6, "照顾": 1}, "遗体被送交独立鉴定。", "谨慎"),
            _c("remains.autopsy.waive", "免予尸检", "20分钟｜节省资源｜死因争议风险", 20, 60, 1,
               [Effect("political_capital", 2, label="政治资本"), Effect("procedure", -4, label="程序信用")],
               45, "家属或医务质疑死因", {"效率": 2, "铁腕": 1}, "尸检被免除。", "强硬"),
            _c("remains.autopsy.alter", "修改死因", "12分钟｜保护短期稳定｜形成秘密证据链", 12, 0, 1,
               [Effect("organizational_cover", 7, label="组织保护"), Effect("procedure", -10, label="程序信用"), Effect("evidence_pressure", 11, label="证据压力"),
                Effect("staff_knowledge", 7, label="人员知情"), Effect("blackmail_pressure", 6, label="要挟压力")],
               68, "原始记录或医务人员告密", {"腐败": 3, "黑暗": 7}, "死因记录被秘密修改。", "沉默"),
        ]

    if key == "remains.property":
        return [
            _c("remains.property.return", "清单返还", "45分钟｜¥120｜家属信任提高", 45, 120, 2,
               [Effect("procedure", 5, label="程序信用"), Effect("care", 3, label="照顾")],
               15, "清单争议", {"程序": 3, "照顾": 2}, "遗物按清单返还。", "谨慎"),
            _c("remains.property.store", "暂存待领", "20分钟｜占用库房｜后续追踪", 20, 30, 1,
               [Effect("procedure", 1, label="程序信用")], 28, "遗物遗失或逾期", {"效率": 1}, "遗物进入待领库位。", "谨慎"),
            _c("remains.property.withhold", "克扣遗物", "8分钟｜秘密账增加｜清单差额与敲诈机会", 8, 0, 0,
               [Effect("secret_funds", 350, label="秘密账"), Effect("evidence_pressure", 7, label="证据压力"), Effect("corruption_heat", 5, label="腐败热度")],
               58, "家属追查或库管告密", {"腐败": 4, "黑暗": 4}, "部分遗物没有进入返还清单。", "沉默"),
        ]

    if key == "remains.disposition":
        return [
            _c("remains.disposition.standard", "合规处置", "90分钟｜¥680｜链条完整", 90, 680, 3,
               [Effect("procedure", 7, label="程序信用"), Effect("care", 3, label="照顾")],
               16, "承办单位延误", {"程序": 4, "照顾": 1}, "遗体按公开程序处置。", "谨慎"),
            _c("remains.disposition.family", "交由家属", "120分钟｜警力与协调高｜关系改善", 120, 820, 4,
               [Effect("care", 7, label="照顾"), Effect("procedure", 3, label="程序信用"), Effect("political_capital", -2, label="政治资本")],
               28, "家属现场质疑", {"照顾": 5, "程序": 1}, "遗体依法交由家属处理。", "谨慎"),
            _c("remains.disposition.collude", "殡葬合谋", "25分钟｜秘密收益｜供应商和家属双重风险", 25, 0, 1,
               [Effect("secret_funds", 1000, label="秘密账"), Effect("corruption_heat", 9, label="腐败热度"), Effect("staff_knowledge", 5, label="人员知情"),
                Effect("evidence_pressure", 8, label="证据压力")],
               62, "殡葬方要挟或家属投诉", {"腐败": 6, "黑暗": 4}, "处置被交给有秘密约定的殡葬方。", "试探"),
            _c("remains.disposition.extort", "借机敲诈", "15分钟｜秘密账大增｜严重调查风险", 15, 0, 1,
               [Effect("secret_funds", 1600, label="秘密账"), Effect("corruption_heat", 12, label="腐败热度"), Effect("evidence_pressure", 12, label="证据压力"),
                Effect("blackmail_pressure", 7, label="要挟压力"), Effect("procedure", -9, label="程序信用")],
               75, "家属报案或录音材料", {"腐败": 6, "黑暗": 7}, "家属被要求支付不应承担的费用。", "沉默"),
        ]

    if key == "investigation.response":
        return [
            _c("investigation.response.cooperate", "配合调查", "90分钟｜可能暴露问题｜降低阻挠认定", 90, 260, 3,
               [Effect("procedure", 8, label="程序信用"), Effect("organizational_cover", -5, label="组织保护"), Effect("evidence_pressure", -4, label="证据压力")],
               30, "调查范围扩大", {"程序": 5}, "所长提交材料并接受询问。", "谨慎"),
            _c("investigation.response.cover", "买通口径", "35分钟｜秘密账 -700｜短期稳定｜知情人和行贿风险", 35, 0, 2,
               [Effect("secret_funds", -700, label="秘密账"), Effect("organizational_cover", 7, label="组织保护"),
                Effect("staff_knowledge", 5, label="人员知情"), Effect("blackmail_pressure", 5, label="要挟压力"),
                Effect("corruption_heat", 5, label="腐败热度")],
               60, "口径矛盾、行贿证据或下属翻供", {"腐败": 5, "黑暗": 2}, "秘密资金被用于统一口径。", "试探"),
            _c("investigation.response.scapegoat", "推出替罪羊", "25分钟｜转移压力｜忠诚崩塌与反咬", 25, 0, 1,
               [Effect("organizational_cover", 8, label="组织保护"), Effect("loyalty", -12, label="忠诚"), Effect("blackmail_pressure", 10, label="要挟压力")],
               68, "下属反咬或证据回流", {"腐败": 4, "黑暗": 5}, "一名下属被推到调查前台。", "沉默"),
            _c("investigation.response.counter", "组织反击", "45分钟｜消耗政治资本｜成败取决于关系与证据", 45, 500, 3,
               [Effect("political_capital", -7, label="政治资本"), Effect("organizational_cover", 4, label="组织保护"), Effect("deterrence", 4, label="威慑")],
               58, "反击失败导致联合调查", {"铁腕": 3, "腐败": 2}, "所长调动关系反击指控。", "强硬"),
        ]

    if key == "investigation.outcome":
        return [
            _c("investigation.outcome.accept", "接受结论", "40分钟｜承担处分或整改｜阻止继续升级", 40, 300, 2,
               [Effect("procedure", 5, label="程序信用"), Effect("political_capital", -6, label="政治资本"), Effect("evidence_pressure", -8, label="证据压力")],
               20, "后续复查", {"程序": 3}, "所长接受调查结论并启动整改。", "谨慎"),
            _c("investigation.outcome.appeal", "提出申辩", "70分钟｜消耗关系与经费｜保留翻盘机会", 70, 700, 3,
               [Effect("political_capital", -4, label="政治资本"), Effect("organizational_cover", 2, label="组织保护")],
               45, "申辩失败升级处分", {"程序": 2, "效率": -1}, "所长提交申辩材料。", "强硬"),
            _c("investigation.outcome.destroy", "最后灭证", "15分钟｜立即降低表面证据｜失败即严重结局", 15, 0, 1,
               [Effect("evidence_pressure", -10, label="证据压力"), Effect("corruption_heat", 12, label="腐败热度"), Effect("staff_knowledge", 8, label="人员知情"),
                Effect("blackmail_pressure", 10, label="要挟压力"), Effect("procedure", -12, label="程序信用")],
               82, "灭证被捕或原件出现", {"腐败": 5, "黑暗": 8}, "有人试图让最后一批证据消失。", "沉默"),
        ]

    if key == "story.decision":
        return [
            _c("story.decision.help", "答应帮助", "35分钟｜消耗经费或关系｜形成承诺", 35, 180, 1,
               [Effect("trust", 10, "person", "信任"), Effect("attachment", 5, "person", "依赖"), Effect("political_capital", -1, label="政治资本")],
               22, "承诺难以兑现", {"照顾": 5}, "所长明确答应处理请求。", "讨好"),
            _c("story.decision.rules", "按规则处理", "45分钟｜程序可靠｜未必满足个人期待", 45, 120, 2,
               [Effect("procedure", 5, label="程序信用"), Effect("trust", 4, "person", "信任")],
               16, "规则与现实冲突", {"程序": 4}, "请求进入正式办理。", "谨慎"),
            _c("story.decision.trade", "拿秘密交换", "15分钟｜获得情报｜依赖、假话与反噬", 15, 0, 1,
               [Effect("trust", -3, "person", "信任"), Effect("attachment", 8, "person", "依赖"), Effect("resentment", 4, "person", "怨恨"), Effect("evidence_pressure", 3, label="证据压力")],
               48, "假情报或秘密外泄", {"腐败": 2, "黑暗": 2}, "帮助被改成了一场秘密交换。", "试探"),
            _c("story.decision.humiliate", "公开羞辱", "8分钟｜短期服从｜长期敌意和故事关闭", 8, 0, 1,
               [Effect("obedience", 7, "person", "服从"), Effect("fear", 8, "person", "恐惧"), Effect("dignity", -12, "person", "自尊"), Effect("resentment", 11, "person", "怨恨")],
               55, "报复、告密或自伤", {"铁腕": 3, "黑暗": 4}, "主动请求被当众羞辱。", "沉默"),
        ]

    raise KeyError(f"未定义高级业务选项：{key}")
